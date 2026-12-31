# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a lab file: a revised result is listed, saved only when
accepted, and a second analysis of one sample stays a second result.

Expected figures are written as literals from each file.
"""
import io
import json
import re
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounting.models import ReportingPeriod
from core import corrections
from drinking import importer
from drinking.models import Analyte, SampleEvent, SampleResult
from tests.factories import SamplingPointFactory
from tests.import_flow import import_and_read, token_of

pytestmark = pytest.mark.django_db

PS = "CA9999001_001_001"
COLUMNS = ["PS Code", "Sample Date", "Analyte Name", "Result", "Units", "Reporting Level", "Analysis Date"]


def row(result="5", *, day="2031-03-05", analyte="Nitrate", unit="ug/L", level="1",
        analysed="2031-03-07", ps=PS):
    return [ps, day, analyte, result, unit, level, analysed]


def csv_of(*rows):
    return "\n".join(",".join(cells) for cells in [COLUMNS, *rows]) + "\n"


@pytest.fixture
def point(db):
    return SamplingPointFactory(ps_code=PS)


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(
        username="analyst", email="analyst@example.com", password="x-testpass-1",
    )


def _import(text, *, accept=False, file_name="lab.csv", token=None, user=None):
    parsed = importer.parse_upload(io.BytesIO(text.encode()), "lab.csv")
    return importer.import_lab_rows(
        parsed["columns"], parsed["rows"], source_file=file_name,
        accept_changes=accept, accept_token=token, user=user,
    )


def _compare(text):
    return _import(text)["comparison"]


def _current():
    return sorted(
        SampleResult.objects.current().values_list("result_value", flat=True),
        key=lambda v: (v is not None, v or 0),
    )


def _one():
    return SampleResult.objects.current().get()


def _command(tmp_path, text, *args, name="lab.csv"):
    path = tmp_path / name
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_lab_results", str(path), *args, stdout=out, stderr=io.StringIO())
    except CommandError as exc:
        return exc.returncode, out.getvalue()
    return 0, out.getvalue()


def _finalize():
    ReportingPeriod.objects.create(
        name="WY 2031", start_date=date(2030, 10, 1), end_date=date(2031, 9, 30),
        is_finalized=True,
    )


# -- changed, unchanged, second analyses ------------------------------------------------------


def test_a_revised_result_is_listed_and_not_saved(point):
    _import(csv_of(row("5")))

    comparison = _compare(csv_of(row("7")))

    [change] = comparison.changed
    assert (change.old_text, change.new_text) == ("5 ug/L", "7 ug/L")
    assert comparison.changes_saved == 0
    assert comparison.exit_code() == 3
    assert _current() == [Decimal("5")]
    assert SampleResult.objects.count() == 1


def test_an_accepted_revision_is_a_correction_and_counts_alone(point):
    _import(csv_of(row("5")))

    comparison = _import(csv_of(row("7")), accept=True, file_name="rev.csv")["comparison"]

    assert comparison.changes_saved == 1
    assert _current() == [Decimal("7")]
    assert SampleResult.objects.count() == 2
    assert _one().change_reason == "From the file rev.csv: 5 ug/L became 7 ug/L."


def test_a_revision_to_below_the_reporting_level_reads_as_less_than(point):
    _import(csv_of(row("5", level="2")))

    comparison = _import(csv_of(row("<2", level="2")), accept=True)["comparison"]

    [change] = comparison.changed
    assert (change.old_text, change.new_text) == ("5 ug/L", "less than 2 ug/L")
    saved = _one()
    assert (saved.result_value, saved.less_than_rl) == (None, True)


@pytest.mark.parametrize(
    "other",
    [{"level": "0.5"}, {"analysed": "2031-03-19"}, {"unit": "mg/L"}],
    ids=["reporting-level", "analysis-date", "unit"],
)
def test_anything_else_that_differs_is_a_second_analysis(point, other):
    _import(csv_of(row("5")))

    result = _import(csv_of(row("7", **other)), accept=True)

    assert result["comparison"].changed == []
    assert result["counts"]["results"] == 1
    assert _current() == [Decimal("5"), Decimal("7")]


def test_a_result_with_no_analysis_date_is_a_second_result(point):
    _import(csv_of(row("5", analysed="")))

    result = _import(csv_of(row("7", analysed="")), accept=True)

    assert result["comparison"].changed == []
    assert _current() == [Decimal("5"), Decimal("7")]


def test_two_rows_with_nothing_unmatched_on_file_are_two_new_results(point):
    _import(csv_of(row("5")))

    result = _import(csv_of(row("5"), row("6"), row("7")), accept=True)

    assert result["comparison"].changed == []
    assert result["comparison"].unclear == []
    assert _current() == [Decimal("5"), Decimal("6"), Decimal("7")]


@pytest.mark.parametrize(
    "on_file,rows",
    [(["5", "8"], ["6", "9"]), (["5"], ["6", "9"])],
    ids=["two-and-two", "one-and-two"],
)
def test_rows_that_could_revise_or_add_are_unclear(point, on_file, rows):
    _import(csv_of(*[row(value) for value in on_file]))

    comparison = _import(csv_of(*[row(value) for value in rows]), accept=True)["comparison"]

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2], [3]]
    assert _current() == [Decimal(value) for value in on_file]


@pytest.mark.parametrize(
    "rows",
    [[{"result": "7", "analysed": ""}], [{"result": "7"}, {"result": "8"}]],
    ids=["no-analysis-date", "two-rows"],
)
def test_a_corrected_result_holds_back_any_row_of_its_sample(point, person, rows):
    _import(csv_of(row("5", analysed=rows[0].get("analysed", "2031-03-07"))))
    corrections.correct(
        _one(), user=person, reason="read the report again", changes={"result_value": Decimal("50")},
    )

    comparison = _import(csv_of(*[row(**cells) for cells in rows]), accept=True)["comparison"]

    assert len(comparison.kept) == len(rows)
    assert _current() == [Decimal("50")]


@pytest.mark.parametrize(
    "cells",
    [{"analysed": "2031-03-20"}, {"level": "2"}, {"unit": "mg/L"}],
    ids=["another-analysis-date", "another-level", "another-unit"],
)
def test_a_second_analysis_is_saved_beside_a_corrected_result(point, person, cells):
    _import(csv_of(row("5")))
    corrections.correct(
        _one(), user=person, reason="read the report again", changes={"result_value": Decimal("50")},
    )

    comparison = _import(csv_of(row("7", **cells)))["comparison"]

    assert comparison.kept == []
    assert comparison.new == 1
    assert sorted(_current()) == [Decimal("7"), Decimal("50")]


def test_a_row_with_no_analysis_date_beside_a_corrected_dated_result_is_unclear(point, person):
    _import(csv_of(row("5")))
    corrections.correct(
        _one(), user=person, reason="read the report again", changes={"result_value": Decimal("50")},
    )

    comparison = _import(csv_of(row("7", analysed="")), accept=True)["comparison"]

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2]]
    assert comparison.exit_code() == 1
    assert _current() == [Decimal("50")]


def test_a_cumulative_file_adds_the_second_analysis_and_changes_nothing(point):
    _import(csv_of(row("5")))

    result = _import(csv_of(row("5"), row("7")), accept=True)

    assert result["comparison"].changed == []
    assert result["comparison"].unchanged == 1
    assert _current() == [Decimal("5"), Decimal("7")]


def test_the_same_file_under_another_name_is_unchanged(point):
    _import(csv_of(row("5")))

    comparison = _compare(csv_of(row("5.0000000")))

    assert comparison.unchanged == 1
    assert comparison.changed == []
    assert comparison.exit_code() == 0
    assert SampleResult.objects.count() == 1


def test_an_identical_row_of_one_file_is_repeated(point):
    comparison = _compare(csv_of(row("5"), row("5")))

    assert (comparison.new, comparison.repeated) == (1, 1)


def test_two_records_a_row_could_revise_are_unclear(point):
    _import(csv_of(row("5"), row("7")))

    comparison = _import(csv_of(row("9")), accept=True)["comparison"]

    [line] = comparison.entries("unclear")
    assert line["rows"] == [2]
    assert comparison.exit_code() == 1
    assert _current() == [Decimal("5"), Decimal("7")]


# -- finalized ---------------------------------------------------------------------------------


def test_a_closed_year_repeated_in_full_has_no_errors(point):
    _import(csv_of(row("5")))
    _finalize()

    result = _import(csv_of(row("5")))

    assert result["counts"]["skipped"] == 0
    assert result["comparison"].exit_code() == 0


def test_a_revised_and_a_new_result_in_a_closed_year_are_listed_and_never_saved(point):
    _import(csv_of(row("5")))
    _finalize()

    result = _import(csv_of(row("7"), row("3", day="2031-04-01")), accept=True)

    comparison = result["comparison"]
    assert [line["rows"] for line in comparison.entries("finalized")] == [[2], [3]]
    assert result["counts"]["skipped"] == 0
    assert comparison.exit_code() == 0
    assert _current() == [Decimal("5")]


# -- kept --------------------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
def test_a_voided_result_is_not_added_again(point, person, accept):
    _import(csv_of(row("5")))
    corrections.void(_one(), user=person, reason="typed on the wrong record")

    comparison = _import(csv_of(row("5")), accept=accept)["comparison"]

    assert len(comparison.kept) == 1
    assert _current() == []


def test_a_voided_result_with_another_figure_does_not_hold_the_row_back(point, person):
    _import(csv_of(row("5")))
    corrections.void(_one(), user=person, reason="typed on the wrong record")

    result = _import(csv_of(row("7")))

    assert result["counts"]["results"] == 1
    assert _current() == [Decimal("7")]


@pytest.mark.parametrize("figure", ["5", "9"])
def test_a_result_a_person_corrected_is_kept(point, person, figure):
    _import(csv_of(row("5")))
    corrections.correct(
        _one(), user=person, reason="read the report again", changes={"result_value": Decimal("6")},
    )

    comparison = _import(csv_of(row(figure)), accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert comparison.changed == []
    assert _current() == [Decimal("6")]


def test_a_result_edited_on_the_record_itself_is_kept(point):
    _import(csv_of(row("5")))
    record = _one()
    record.result_value = Decimal("6")
    record.save()

    comparison = _import(csv_of(row("9")), accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert _current() == [Decimal("6")]


def test_a_result_a_person_moved_to_another_unit_is_not_added_beside(point, person):
    _import(csv_of(row("5")))
    corrections.correct(
        _one(), user=person, reason="the lab reports milligrams", changes={"unit": "mg/L"},
    )

    comparison = _import(csv_of(row("9")), accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert _current() == [Decimal("5")]


# -- refused ------------------------------------------------------------------------------------


def test_a_changed_presence_result_is_refused_with_its_page(point):
    _import(csv_of(row("A", level="", unit="")))
    record = _one()

    result = _import(csv_of(row("P", level="", unit="")), accept=True)

    [item] = result["validated"]
    assert reverse("drinking:result_detail", args=[record.pk]) in item["errors"][0]
    assert result["comparison"].changed == []
    assert result["comparison"].exit_code() == 1
    assert SampleResult.objects.count() == 1


@pytest.mark.parametrize("word", ["NaN", "Infinity", "1e30"])
def test_a_result_that_cannot_be_stored_is_a_row_error(point, word):
    result = _import(csv_of(row(word), row("3", day="2031-04-01")))

    assert [bool(item["errors"]) for item in result["validated"]] == [True, False]
    assert _current() == [Decimal("3")]


def test_a_correction_the_database_refuses_leaves_the_others_saved(point, monkeypatch):
    _import(csv_of(row("5"), row("8", day="2031-04-01")))
    real = corrections.correct

    def refuse_march(record, **kwargs):
        if record.event.sample_date == date(2031, 3, 5):
            raise DatabaseError("refused for the test")
        return real(record, **kwargs)

    monkeypatch.setattr(corrections, "correct", refuse_march)

    comparison = _import(
        csv_of(row("7"), row("9", day="2031-04-01")), accept=True,
    )["comparison"]

    assert comparison.changes_saved == 1
    assert [line["rows"] for line in comparison.entries("refused")] == [[2]]
    assert _current() == [Decimal("5"), Decimal("9")]


# -- missing ------------------------------------------------------------------------------------


def test_a_result_on_file_and_not_in_the_file_is_listed_missing(point):
    _import(csv_of(
        row("1", day="2031-03-01"), row("2", day="2031-03-10"), row("3", day="2031-03-20"),
        row("4", day="2031-05-01"), row("8", day="2031-03-10", analyte="Arsenic"),
    ))

    comparison = _compare(csv_of(row("1", day="2031-03-01"), row("3", day="2031-03-20")))

    [line] = comparison.entries("missing")
    assert line["old"]["result_value"] == "2"
    assert SampleResult.objects.current().count() == 5


def test_a_day_with_an_unreadable_row_is_not_listed_missing(point):
    _import(csv_of(row("1", day="2031-03-01"), row("2", day="2031-03-10"), row("3", day="2031-03-20")))

    comparison = _compare(csv_of(
        row("1", day="2031-03-01"), row("abc", day="2031-03-10"), row("3", day="2031-03-20"),
    ))

    assert comparison.missing == []


# -- the accepted list, queries, the command ----------------------------------------------------


def test_a_token_saves_only_the_list_it_was_made_from(point):
    _import(csv_of(row("5")))
    token = _compare(csv_of(row("7"))).token

    stale = _import(csv_of(row("9")), token=token)["comparison"]

    assert stale.tick_stale is True
    assert stale.changes_saved == 0
    assert _current() == [Decimal("5")]

    fresh = _import(csv_of(row("7")), token=token)["comparison"]
    assert fresh.changes_saved == 1
    assert _current() == [Decimal("7")]


def test_the_queries_for_200_rows_do_not_grow_with_the_rows_on_file(point):
    days = [f"2031-{month:02d}-{day:02d}" for month in range(3, 11) for day in range(1, 26)]
    first = csv_of(*[row("5", day=day) for day in days])
    revised = importer.parse_upload(
        io.BytesIO(csv_of(*[row("7", day=day) for day in days]).encode()), "lab.csv",
    )
    mapping = importer.auto_map_columns(revised["columns"])

    def count():
        with CaptureQueriesContext(connection) as queries:
            validated = importer.validate_rows(revised["rows"], mapping)
            importer.compare_lab_rows(validated)
        return len(queries)

    _import(csv_of(row("5", day=days[0])))
    few = count()
    _import(first)
    many = count()

    assert len(days) == 200
    assert many <= few + 1


def test_the_command_exits_3_on_a_change_that_waits_and_0_once_accepted(tmp_path, point):
    assert _command(tmp_path, csv_of(row("5")))[0] == 0
    assert _command(tmp_path, csv_of(row("7")))[0] == 3
    assert _current() == [Decimal("5")]
    assert _command(tmp_path, csv_of(row("7")), "--dry-run", "--accept-changes")[0] == 0
    assert _current() == [Decimal("5")]

    assert _command(tmp_path, csv_of(row("7")), "--accept-changes")[0] == 0
    assert _current() == [Decimal("7")]


def test_the_command_exits_1_on_a_bad_row_and_saves_the_good_ones(tmp_path, point):
    code, _out = _command(tmp_path, csv_of(row("abc"), row("3", day="2031-04-01")))

    assert code == 1
    assert _current() == [Decimal("3")]


def test_the_command_prints_one_json_object(tmp_path, point):
    _import(csv_of(row("5")))

    code, out = _command(tmp_path, csv_of(row("7")), "--json")

    report = json.loads(out)
    assert code == 3
    assert report["import"] == "lab_results"
    assert report["counts"]["changed"] == 1
    assert report["changed"][0]["new"]["result_value"] == "7"


def test_a_whole_file_failure_under_json_is_one_object(tmp_path, point):
    code, out = _command(tmp_path, "nothing\n", "--json")

    assert code == 1
    assert "error" in json.loads(out)


# -- the screen -----------------------------------------------------------------------------------


@pytest.fixture
def client_in(person):
    client = Client()
    client.force_login(person)
    return client


def _preview(client, text):
    upload = SimpleUploadedFile("lab.csv", text.encode(), content_type="text/csv")
    return client.post(reverse("drinking:import_preview"), {"file": upload})


def _press_import(client, preview, **data):
    return import_and_read(client, reverse("drinking:import_commit"), token_of(preview), data)


def _accept_boxes(response):
    return [
        tag for tag in re.findall(r"<input[^>]*>", response.content.decode())
        if 'name="accept_changes"' in tag and 'type="checkbox"' in tag
    ]


def _value_of(response):
    [box] = _accept_boxes(response)
    return re.search(r'value="([^"]+)"', box).group(1)


def _cells(response):
    return [
        " ".join(re.sub(r"<[^>]+>", " ", cell).split())
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", response.content.decode(), re.S)
    ]


def test_the_preview_shows_both_figures_an_unticked_box_and_a_button_that_works(client_in, point):
    _import(csv_of(row("5")))

    preview = _preview(client_in, csv_of(row("7")))

    cells = _cells(preview)
    assert "5 ug/L" in cells and "7 ug/L" in cells
    [box] = _accept_boxes(preview)
    assert "checked" not in box
    html = preview.content.decode()
    button = re.search(r'<button type="submit" class="btn-primary"[^>]*>\s*([^<]*)', html)
    assert "disabled" not in button.group(0)
    # not wording: the button's own label, which a file of changes only must still offer
    assert button.group(1).strip() == "Save changed figures"
    assert html.index('name="accept_changes"') < button.start()


def test_import_without_the_tick_saves_no_change(client_in, point):
    _import(csv_of(row("5")))

    done = _press_import(client_in, _preview(client_in, csv_of(row("7"))))

    assert done.context["compared"]["waiting"] == 1
    assert _current() == [Decimal("5")]


def test_import_with_the_tick_saves_the_change(client_in, point):
    _import(csv_of(row("5")))
    preview = _preview(client_in, csv_of(row("7")))

    done = _press_import(client_in, preview, accept_changes=_value_of(preview))

    assert done.context["compared"]["changes_saved"] == 1
    assert _current() == [Decimal("7")]
    assert _one().change_reason == "From the file lab.csv: 5 ug/L became 7 ug/L."


def test_a_tick_for_a_list_that_changed_saves_nothing(client_in, point):
    _import(csv_of(row("5")))
    preview = _preview(client_in, csv_of(row("7")))
    value = _value_of(preview)
    record = _one()
    record.result_value = Decimal("5.4")
    record.save()

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert SampleResult.objects.count() == 1  # edited away since the list was shown: kept
    assert not SampleResult.objects.filter(replaces__isnull=False).exists()


# -- only the columns the file has ----------------------------------------------------------------

BARE = ["PS Code", "Sample Date", "Analyte Name", "Result", "Analysis Date"]
WITH_METHOD = [*COLUMNS, "Method"]


def _text(columns, *rows):
    return "\n".join(",".join(cells) for cells in [columns, *rows]) + "\n"


def bare(result, analysed="2031-03-07"):
    return [PS, "2031-03-05", "Nitrate", result, analysed]


def test_a_file_with_fewer_columns_matches_the_result_it_already_gave(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"]))

    comparison = _import(_text(BARE, bare("5")), accept=True)["comparison"]

    assert (comparison.unchanged, comparison.new) == (1, 0)
    assert SampleResult.objects.count() == 1


def test_a_file_with_fewer_columns_revises_and_keeps_the_rest_of_the_record(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"]))

    comparison = _import(_text(BARE, bare("7")), accept=True)["comparison"]

    assert comparison.changes_saved == 1
    record = _one()
    assert (record.result_value, record.method, record.unit) == (Decimal("7"), "EPA 300.0", "ug/L")


def test_two_results_that_differ_in_a_column_the_file_lacks_are_unclear(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"], [*row("8"), "EPA 353.2"]))

    comparison = _import(_text(BARE, bare("7")), accept=True)["comparison"]

    assert len(comparison.unclear) == 1
    assert _current() == [Decimal("5"), Decimal("8")]


@pytest.mark.parametrize("level", ["", "2"], ids=["no-level-on-file", "another-level"])
def test_a_level_read_from_the_result_cell_is_never_paired_with_another(point, level):
    _import(csv_of(row("5", level=level)))

    comparison = _import(_text(BARE, bare("<1")), accept=True)["comparison"]

    assert len(comparison.unclear) == 1
    assert comparison.changed == []
    assert _current() == [Decimal("5")]


def test_a_level_read_from_the_result_cell_revises_a_record_with_that_level(point):
    _import(csv_of(row("5", level="1")))

    comparison = _import(_text(BARE, bare("<1")), accept=True)["comparison"]

    assert comparison.changes_saved == 1
    assert _one().less_than_rl is True


# -- rows the database refuses, and rows that roll back -----------------------------------------


def _refuse_saving(monkeypatch, value):
    real = SampleResult.save

    def save(self, *args, **kwargs):
        if self.result_value == Decimal(value):
            raise DatabaseError("refused for the test")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(SampleResult, "save", save)


def test_a_new_result_the_database_refuses_is_refused_and_the_others_saved(point, monkeypatch):
    _refuse_saving(monkeypatch, "9")

    comparison = _compare(csv_of(row("3", day="2031-04-01"), row("9")))

    assert [line["rows"] for line in comparison.entries("refused")] == [[3]]
    assert comparison.exit_code() == 1
    assert _current() == [Decimal("3")]


def test_the_command_exits_1_on_a_new_result_the_database_refuses(tmp_path, point, monkeypatch):
    _refuse_saving(monkeypatch, "9")

    code, out = _command(tmp_path, csv_of(row("3", day="2031-04-01"), row("9")), "--json")

    assert code == 1
    assert json.loads(out)["counts"]["refused"] == 1
    assert _current() == [Decimal("3")]


@pytest.mark.parametrize(
    "cells",
    [{"unit": "micrograms per liter as N"}, {"analyte": "N" * 300}],
    ids=["unit", "analyte-name"],
)
def test_a_value_too_long_for_its_column_is_a_row_error_before_import(point, cells):
    parsed = importer.parse_upload(
        io.BytesIO(csv_of(row("9", **cells), row("3", day="2031-04-01")).encode()), "lab.csv",
    )

    validated = importer.validate_rows(parsed["rows"], importer.auto_map_columns(parsed["columns"]))

    assert [bool(item["errors"]) for item in validated] == [True, False]


def test_an_unexpected_failure_while_correcting_saves_nothing_of_the_file(point, monkeypatch):
    _import(csv_of(row("5")))

    def fail(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(corrections, "correct", fail)

    with pytest.raises(RuntimeError):
        _import(csv_of(row("7"), row("3", day="2031-04-01")), accept=True)

    assert _current() == [Decimal("5")]


def test_a_day_with_a_kept_row_is_not_listed_missing(point, person):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"]))
    corrections.void(_one(), user=person, reason="typed on the wrong record")
    _import(_text(WITH_METHOD, [*row("8"), "EPA 353.2"]))

    comparison = _compare(_text(WITH_METHOD, [*row("5"), "EPA 300.0"]))

    assert len(comparison.kept) == 1
    assert comparison.missing == []


def test_the_result_page_of_a_stale_tick_saves_nothing_and_counts_what_waits(client_in, point):
    _import(csv_of(row("5")))
    preview = _preview(client_in, csv_of(row("7")))
    value = _value_of(preview)
    _import(csv_of(row("6")), accept=True)

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert done.context["compared"]["waiting"] == 1
    assert _current() == [Decimal("6")]
    # not wording: the badge's label beside the count that waits
    assert "Changes not saved 1" in done.content.decode()


# -- the demonstration's loader -------------------------------------------------------------------


def test_the_demonstration_loader_reports_rows_left_out_of_a_closed_year(point):
    from drinking.management.commands import seed_merced_drinking

    _finalize()
    parsed = importer.parse_upload(io.BytesIO(csv_of(row("5")).encode()), "lab.csv")
    out = io.StringIO()
    command = seed_merced_drinking.Command(stdout=out)

    command._seed_results(parsed["rows"], parsed["columns"])

    assert "1 rows skipped" in out.getvalue()
    assert "WY 2031" in out.getvalue()


# -- what a row is compared on -----------------------------------------------------------------


@pytest.mark.parametrize("column", [True, False], ids=["blank-cell", "no-column"])
def test_a_row_with_no_analysis_date_matches_a_dated_result(point, column):
    _import(csv_of(row("5")))
    text = csv_of(row("5", analysed="")) if column else _text(COLUMNS[:-1], row("5")[:-1])

    comparison = _import(text, accept=True)["comparison"]

    assert (comparison.unchanged, comparison.new) == (1, 0)
    assert SampleResult.objects.count() == 1


def test_a_blank_method_cell_matches_a_result_with_a_method(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"]))

    comparison = _import(_text(WITH_METHOD, [*row("5"), ""]), accept=True)["comparison"]

    assert (comparison.unchanged, comparison.new) == (1, 0)


def test_one_row_matches_one_result(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"], [*row("5"), "EPA 353.2"]))

    comparison = _compare(_text(BARE, bare("5")))

    assert comparison.unchanged == 1
    assert len(comparison.missing) == 1


def test_a_row_with_fewer_fields_does_not_take_the_result_another_row_names(point):
    _import(_text(WITH_METHOD, [*row("5"), "EPA 300.0"], [*row("5"), "EPA 353.2"]))

    comparison = _compare(_text(WITH_METHOD, [*row("5"), ""], [*row("5"), "EPA 300.0"]))

    assert (comparison.unchanged, comparison.new) == (2, 0)


def _corrected_undated_to_50(person):
    _import(csv_of(row("5", analysed="")))
    record = _one()
    corrections.correct(
        record, user=person, reason="read the report again", changes={"result_value": Decimal("50")},
    )


def test_a_dated_result_is_revised_beside_a_corrected_undated_one(point, person):
    _corrected_undated_to_50(person)
    dated = _one()
    dated.pk, dated._state.adding = None, True
    dated.result_value, dated.analysis_date = Decimal("8"), date(2031, 3, 7)
    dated.replaces, dated.change_reason = None, ""
    dated.save(force_insert=True)

    comparison = _import(csv_of(row("9")), accept=True)["comparison"]

    assert [(c.old_text, c.new_text) for c in comparison.changed] == [("8 ug/L", "9 ug/L")]
    assert _current() == [Decimal("9"), Decimal("50")]


def test_a_dated_row_beside_only_a_corrected_undated_result_is_unclear(point, person):
    _corrected_undated_to_50(person)

    comparison = _import(csv_of(row("8")), accept=True)["comparison"]

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2]]
    assert comparison.exit_code() == 1
    assert _current() == [Decimal("50")]


def test_a_dated_row_beside_an_uncorrected_undated_result_is_a_second_result(point):
    _import(csv_of(row("5", analysed="")))

    comparison = _import(csv_of(row("8")), accept=True)["comparison"]

    assert (comparison.new, comparison.changed, comparison.unclear) == (1, [], [])
    assert _current() == [Decimal("5"), Decimal("8")]


@pytest.mark.parametrize("flags", [["--dry-run"], []], ids=["dry-run", "import"])
def test_a_new_analyte_with_a_code_too_long_is_saved_without_it(tmp_path, point, flags):
    columns = [*COLUMNS, "Analyte Code"]
    text = _text(columns, [*row("3"), ""], [*row("5", analyte="Brand New Thing"), "14797"])

    code, out = _command(tmp_path, text, "--json", *flags)

    counts = json.loads(out)["counts"]
    assert (code, counts["new"], counts["refused"]) == (0, 2, 0)
    assert SampleResult.objects.count() == (0 if flags else 2)
    assert not Analyte.objects.filter(ddw_code="14797").exists()


def test_two_rows_for_one_result_are_unclear_when_one_reads_its_level_from_the_cell(point):
    _import(_text(BARE, bare("5")))

    comparison = _import(_text(BARE, bare("7"), bare("<1")), accept=True)["comparison"]

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2], [3]]
    assert comparison.changed == []
    assert _current() == [Decimal("5")]


def test_filling_in_an_analysis_date_does_not_hold_back_a_later_analysis(point):
    _import(csv_of(row("5", analysed="")))
    record = _one()
    record.analysis_date = date(2031, 3, 7)
    record.save()

    comparison = _import(csv_of(row("9", analysed="2031-03-20")))["comparison"]

    assert (comparison.new, comparison.kept) == (1, [])
    assert sorted(_current()) == [Decimal("5"), Decimal("9")]


def test_a_code_too_long_to_store_is_noted_on_its_row(point):
    parsed = importer.parse_upload(io.BytesIO(_text(
        [*COLUMNS, "Analyte Code"], [*row("5", analyte="Brand New Thing"), "14797"],
    ).encode()), "lab.csv")
    mapping = importer.auto_map_columns(parsed["columns"])

    [result] = importer.validate_rows(parsed["rows"], mapping)

    assert result["errors"] == []
    assert any("14797" in note for note in result["warnings"])


# -- a fuller file over a simpler one -----------------------------------------------------------

#: The least a lab file gives, and the same file with every detail.
PLAIN = ["PS Code", "Sample Date", "Analyte Name", "Result"]
FULL = [
    *PLAIN, "Units", "Reporting Level", "Method", "Lab Name", "Analysis Date",
]


def plain_row(result="5"):
    return [PS, "2031-03-05", "Nitrate", result]


def full_row(result="5", *, method="EPA 200.8", lab="BSK", analysed="2031-03-08"):
    return [*plain_row(result), "ug/L", "2", method, lab, analysed]


def _plain_file(result="5"):
    return _text(PLAIN, plain_row(result))


def _details(record):
    return (
        record.unit, record.reporting_level, record.method, record.lab_name,
        record.analysis_date,
    )


FILLED = ("ug/L", Decimal("2"), "EPA 200.8", "BSK", date(2031, 3, 8))


def test_details_alone_are_listed_then_saved_and_the_same_file_is_then_unchanged(point):
    _import(_plain_file())
    text = _text(FULL, full_row())

    listed = _compare(text)

    [change] = listed.changed
    assert (listed.new, listed.exit_code()) == (0, 3)
    assert "method none" in change.old_text and "method EPA 200.8" in change.new_text
    assert _one().method == ""

    saved = _import(text, accept=True)["comparison"]

    assert (saved.changes_saved, saved.exit_code()) == (1, 0)
    record = _one()
    assert _details(record) == FILLED and record.result_value == Decimal("5")
    assert "method none" in record.change_reason and "EPA 200.8" in record.change_reason

    again = _import(text, accept=True)["comparison"]
    assert (again.unchanged, again.new, again.changed) == (1, 0, [])


def test_a_bare_file_loaded_again_after_the_details_were_saved_is_unchanged(point):
    _import(_plain_file())
    _import(_text(FULL, full_row()), accept=True)

    comparison = _import(_plain_file(), accept=True)["comparison"]

    assert (comparison.unchanged, comparison.new, comparison.changed) == (1, 0, [])
    assert _details(_one()) == FILLED


def test_a_figure_and_details_are_saved_together(point):
    _import(_plain_file())

    comparison = _import(_text(FULL, full_row("7", analysed="")), accept=True)["comparison"]

    assert (comparison.changes_saved, comparison.new) == (1, 0)
    record = _one()
    assert (record.result_value, record.method) == (Decimal("7"), "EPA 200.8")


def test_another_figure_with_the_analysis_date_on_one_side_is_a_second_result(point):
    _import(_plain_file())

    comparison = _import(_text(FULL, full_row("7")), accept=True)["comparison"]

    assert (comparison.new, comparison.changed) == (1, [])
    assert _current() == [Decimal("5"), Decimal("7")]


def test_two_methods_that_differ_stay_two_results(point):
    _import(_text(FULL, full_row(method="EPA 300.0")))

    comparison = _import(_text(FULL, full_row()), accept=True)["comparison"]

    assert (comparison.new, comparison.changed) == (1, [])
    assert SampleResult.objects.current().count() == 2


def test_the_row_with_the_records_figure_is_paired_first_and_the_other_is_new(point):
    _import(_plain_file())
    text = _text(
        FULL, full_row("9", method="EPA 353.2", analysed=""), full_row(analysed=""),
    )

    comparison = _import(text, accept=True)["comparison"]

    assert (comparison.changes_saved, comparison.new) == (1, 1)
    assert sorted(
        SampleResult.objects.current().values_list("result_value", "method")
    ) == [(Decimal("5"), "EPA 200.8"), (Decimal("9"), "EPA 353.2")]


def test_two_rows_with_the_records_figure_are_unclear(point):
    _import(_plain_file())
    text = _text(FULL, full_row(), full_row(method="EPA 353.2"))

    comparison = _import(text, accept=True)["comparison"]

    assert (len(comparison.unclear), comparison.new) == (2, 0)
    assert _one().method == ""


@pytest.mark.parametrize("figure, kept, unchanged", [("6", 0, 1), ("5", 1, 0), ("9", 1, 0)])
def test_a_persons_corrected_result_takes_no_details(point, person, figure, kept, unchanged):
    _import(_plain_file())
    corrections.correct(
        _one(), user=person, reason="read the report again", changes={"result_value": Decimal("6")},
    )

    comparison = _import(_text(FULL, full_row(figure)), accept=True)["comparison"]

    assert (len(comparison.kept), comparison.unchanged) == (kept, unchanged)
    assert (comparison.new, comparison.changed) == (0, [])
    record = _one()
    assert (record.result_value, record.method) == (Decimal("6"), "")
    assert record.change_reason == "read the report again"


def test_the_same_figure_with_more_details_in_a_finalized_year_is_unchanged(point):
    _import(_plain_file())
    _finalize()

    comparison = _import(_text(FULL, full_row()), accept=True)["comparison"]

    assert (comparison.unchanged, comparison.finalized, comparison.changed) == (1, [], [])
    assert _one().method == ""


def test_a_voided_result_is_not_added_again_by_a_fuller_file(point, person):
    _import(_plain_file())
    corrections.void(_one(), user=person, reason="wrong sampling point")

    comparison = _import(_text(FULL, full_row()), accept=True)["comparison"]

    assert (len(comparison.kept), comparison.new) == (1, 0)
    assert not SampleResult.objects.current().exists()


@pytest.mark.parametrize("name", ["method", "lab_name", "analysis_date"])
def test_a_correction_cannot_overwrite_a_detail_the_record_has(point, person, name):
    _import(_text(FULL, full_row()))
    other = date(2031, 4, 1) if name == "analysis_date" else "Other"

    with pytest.raises(ValueError):
        corrections.correct(
            _one(), user=person, reason="read the report again", changes={name: other},
        )

    assert _details(_one()) == FILLED


def test_the_command_prints_added_details_in_words(tmp_path, point):
    _import(_plain_file())

    code, printed = _command(tmp_path, _text(FULL, full_row()))

    assert code == 3
    assert "method none" in printed and "method EPA 200.8" in printed
    assert "method  ->" not in printed


# -- a fuller file asks what the site already did with the result -----------------------------


def _fuller_five():
    return _text(FULL, full_row(analysed=""))


def _plain_in_mg():
    return _text([*PLAIN, "Units"], [*plain_row("5"), "mg/L"])


def test_a_fuller_row_of_a_result_a_person_corrected_to_another_unit_is_kept(point, person):
    _import(_plain_in_mg())
    corrections.correct(
        _one(), user=person, reason="read again",
        changes={"result_value": Decimal("5000"), "unit": "ug/L"},
    )

    comparison = _import(
        _text(FULL, [*plain_row("5"), "mg/L", "1", "EPA 300", "BSK", ""]), accept=True
    )["comparison"]

    assert (comparison.new, len(comparison.kept)) == (0, 1)
    assert _current() == [Decimal("5000")]


def test_a_fuller_row_of_a_result_whose_unit_was_edited_is_kept(point):
    _import(_plain_in_mg())
    record = _one()
    record.unit = "ug/L"
    record.save()

    comparison = _import(
        _text(FULL, [*plain_row("5"), "mg/L", "1", "EPA 300", "BSK", ""]), accept=True
    )["comparison"]

    assert (comparison.new, len(comparison.kept)) == (0, 1)


def test_a_fuller_row_of_a_result_moved_to_another_analyte_is_kept(point):
    _import(_plain_file())
    record = _one()
    record.analyte = Analyte.objects.create(name="Another Invented Analyte")
    record.save()

    comparison = _import(_fuller_five(), accept=True)["comparison"]

    assert (comparison.new, len(comparison.kept)) == (0, 1)


def test_an_older_fuller_file_after_an_import_changed_the_figure_is_kept(point):
    _import(csv_of(row("5")))
    _import(csv_of(row("6")), accept=True)

    comparison = _import(
        _text([*COLUMNS, "Method"], [*row("5"), "EPA 300"]), accept=True
    )["comparison"]

    assert (comparison.new, comparison.changed, len(comparison.kept)) == (0, [], 1)
    assert _current() == [Decimal("6")]


def _level_file(result, level="", method=""):
    return _text([*PLAIN, "Reporting Level", "Method"], [*plain_row(result), level, method])


@pytest.mark.parametrize(
    "on_file,row_cells",
    [(("5", "2"), ("<1", "", "EPA 300")), (("<1",), ("<2", "", "EPA 300")),
     (("5",), ("<1", "", "EPA 300"))],
    ids=["level-2-on-file", "another-level-from-the-cell", "bare-result"],
)
def test_a_level_from_the_cell_is_a_figure_so_details_do_not_hide_an_unclear_row(
    point, on_file, row_cells
):
    _import(_level_file(*on_file))

    comparison = _import(_level_file(*row_cells), accept=True)["comparison"]

    assert (comparison.new, comparison.changed) == (0, [])
    assert [line["rows"] for line in comparison.entries("unclear")] == [[2]]
    assert SampleResult.objects.current().count() == 1


def test_the_same_level_from_the_cell_takes_the_details(point):
    _import(_level_file("<1"))

    comparison = _import(_level_file("<1", "", "EPA 300"), accept=True)["comparison"]

    assert (comparison.new, comparison.changes_saved) == (0, 1)
    assert _one().method == "EPA 300"


def test_each_detail_is_in_the_reason_once_and_a_long_one_does_not_stop_the_save(point):
    _import(_plain_file("5"))
    method, lab = "M" * 100, "L" * 200

    comparison = _import(
        _text(FULL, full_row("7", method=method, lab=lab, analysed="")), accept=True
    )["comparison"]

    assert (comparison.changes_saved, comparison.refused) == (1, [])
    reason = _one().change_reason
    assert len(reason) <= 500 and "5 became 7" in reason
    assert reason.count(lab) <= 1 and reason.count(method) <= 1
    assert reason.index("5 became 7") < reason.index("reporting level")
    [change] = comparison.changed
    assert change.new_text.count("laboratory") == 1 and change.new_text.count("method") == 1


def test_an_unchanged_row_makes_no_note_in_the_json(tmp_path, point):
    _command(tmp_path, csv_of(row("5")))

    code, printed = _command(tmp_path, csv_of(row("5")), "--json")

    assert code == 0 and json.loads(printed)["notes"] == []


def test_a_fuller_row_with_another_figure_in_a_closed_year_lists_both_sides(point):
    _import(_plain_file("5"))
    _finalize()

    comparison = _import(_text(FULL, full_row("7", analysed="")), accept=True)["comparison"]

    [line] = comparison.entries("finalized")
    assert line["old"]["result_value"] == "5" and line["new"]["result_value"] == "7"
    assert comparison.missing == []


# -- a result whose details were filled: what stays new and what stays kept -------------------

DETAILS = [*PLAIN, "Reporting Level", "Method", "Lab Name"]


def _detail_file(result="5", method="", lab="", columns=DETAILS, extra=()):
    return _text(columns, [*plain_row(result), "", method, lab, *extra])


def _filled(result="5", **details):
    """A bare result, then the fuller file that adds ``details`` to it."""
    _import(_plain_file(result))
    assert _import(_detail_file(result, **details), accept=True)["comparison"].changes_saved == 1


@pytest.mark.parametrize(
    "result,first,second",
    [
        ("5", {"method": "EPA 200.8"}, {"method": "EPA 300.0"}),
        ("5", {"lab": "BSK"}, {"lab": "Eurofins"}),
        ("<1", {"method": "EPA 200.8"}, {"method": "EPA 300.0"}),
    ],
    ids=["another-method", "another-laboratory", "two-non-detects-by-two-methods"],
)
def test_a_second_analysis_of_a_result_whose_details_were_filled_is_saved(
    point, result, first, second
):
    _filled(result, **first)

    comparison = _import(_detail_file(result, **second), accept=True)["comparison"]

    assert (comparison.new, comparison.kept, comparison.changed) == (1, [], [])
    assert SampleResult.objects.current().count() == 2


def test_a_second_analysis_of_a_result_a_person_added_the_method_to_is_saved(point):
    _import(_plain_file())
    record = _one()
    record.method = "EPA 200.8"
    record.save()

    comparison = _import(_detail_file(method="EPA 300.0"), accept=True)["comparison"]

    assert (comparison.new, comparison.kept) == (1, [])


def _move(record, person):
    record.analyte = Analyte.objects.create(name="Another Invented Analyte")
    record.save()


def _void(record, person):
    corrections.void(record, user=person, reason="not a sample of this point")


def _correct_unit(record, person):
    corrections.correct(record, user=person, reason="read again", changes={"unit": "ug/L"})


def _import_another_figure(record, person):
    corrections.correct(
        record, user=person, reason="From the file later.csv: 5 became 6.",
        changes={"result_value": Decimal("6")},
    )


@pytest.mark.parametrize(
    "then", [_move, _void, _correct_unit, _import_another_figure],
    ids=["moved", "voided", "unit-corrected", "an-import-changed-5-to-6"],
)
def test_a_filled_result_the_site_then_changed_is_still_kept(point, person, then):
    mg = [*DETAILS, "Units"]
    _import(_detail_file(columns=mg, extra=("mg/L",)))
    _import(_detail_file(method="EPA 200.8", columns=mg, extra=("mg/L",)), accept=True)
    then(_one(), person)

    comparison = _import(
        _detail_file(method="EPA 300.0", columns=mg, extra=("mg/L",)), accept=True
    )["comparison"]

    assert (comparison.new, len(comparison.kept)) == (0, 1)


def _dated_file(analysed="2031-03-09", columns=(), extra=()):
    return _text(
        [*PLAIN, "Analysis Date", *columns], [*plain_row("5"), analysed, *extra]
    )


def test_a_later_analysis_date_after_the_details_were_filled_is_a_second_result(point):
    _import(_plain_file())
    filled = _text([*PLAIN, "Method", "Analysis Date"], [*plain_row("5"), "EPA 200.8", "2031-03-07"])
    _import(filled, accept=True)

    comparison = _import(_dated_file(), accept=True)["comparison"]

    assert (comparison.new, comparison.kept, comparison.changed) == (1, [], [])
    assert SampleResult.objects.current().count() == 2


@pytest.mark.parametrize(
    "then", [_move, _void, _correct_unit], ids=["moved", "voided", "unit-corrected"]
)
def test_a_dated_row_of_a_filled_result_the_site_then_changed_is_kept(point, person, then):
    mg = {"columns": ("Units",), "extra": ("mg/L",)}
    _import(_text([*PLAIN, "Units"], [*plain_row("5"), "mg/L"]))
    filled = _text(
        [*PLAIN, "Method", "Analysis Date", "Units"],
        [*plain_row("5"), "EPA 200.8", "2031-03-07", "mg/L"],
    )
    _import(filled, accept=True)
    then(_one(), person)

    comparison = _import(_dated_file(**mg), accept=True)["comparison"]

    assert (comparison.new, len(comparison.kept)) == (0, 1)


def _add_on_the_row(record, person, field, value):
    setattr(record, field, value)
    record.save()


def _add_by_correction(record, person, field, value):
    corrections.correct(record, user=person, reason="read again", changes={field: value})


@pytest.mark.parametrize("add", [_add_on_the_row, _add_by_correction], ids=["row", "correction"])
@pytest.mark.parametrize(
    "columns,extra", [(["Units"], ["mg/L"]), (["Units", "Method"], ["mg/L", "EPA 300.0"])],
    ids=["bare", "with-a-method"],
)
def test_the_same_figure_in_another_unit_than_a_person_filled_is_unclear(
    point, person, add, columns, extra
):
    _import(_plain_file())
    add(_one(), person, "unit", "ug/L")

    comparison = _import(
        _text([*PLAIN, *columns], [*plain_row("5"), *extra]), accept=True
    )["comparison"]

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2]]
    assert (comparison.new, SampleResult.objects.current().count()) == (0, 1)


@pytest.mark.parametrize(
    "field,filled,column,given",
    [("reporting_level", Decimal("1"), "Reporting Level", "2"),
     ("lab_cert_no", "1001", "ELAP Cert No", "2002")],
    ids=["level", "certificate"],
)
def test_another_detail_than_a_person_filled_is_a_second_analysis(
    point, person, field, filled, column, given
):
    _import(_plain_file())
    _add_on_the_row(_one(), person, field, filled)

    comparison = _import(_text([*PLAIN, column], [*plain_row("5"), given]))["comparison"]

    assert (comparison.new, comparison.kept, comparison.entries("unclear")) == (1, [], [])


# -- a row with no sample time or type ----------------------------------------------------------


def timed_csv(*rows, columns=("Sample Time", "Sample Type")):
    """``rows`` as :func:`csv_of` takes them, each followed by a value for each of ``columns``."""
    return "\n".join(",".join(cells) for cells in [[*COLUMNS, *columns], *rows]) + "\n"


def _samples():
    return SampleEvent.objects.count()


TIMED = [*row(), "10:30", "special"]


@pytest.mark.parametrize("text", [
    csv_of(row()),
    timed_csv([*row(), "", ""]),
    timed_csv([*row(), "10:30"], columns=("Sample Time",)),
    timed_csv([*row(), "special"], columns=("Sample Type",)),
], ids=["no-columns", "blank-cells", "time-only", "type-only"])
def test_a_row_without_a_time_or_type_goes_to_the_sample_on_file(point, text):
    _import(timed_csv(TIMED))

    comparison = _compare(text)

    assert (comparison.new, comparison.unchanged) == (0, 1)
    assert (_samples(), SampleResult.objects.count()) == (1, 1)


def test_a_new_result_without_a_time_joins_the_sample_on_file(point):
    _import(timed_csv(TIMED))

    comparison = _compare(csv_of(row("7", analyte="Arsenic")))

    assert (comparison.new, _samples()) == (1, 1)
    assert str(SampleEvent.objects.get().sample_time) == "10:30:00"


def test_a_revised_result_without_a_time_is_listed(point):
    _import(timed_csv(TIMED))
    comparison = _compare(csv_of(row("6")))
    assert (len(comparison.changed), _samples(), _current()) == (1, 1, [Decimal("5")])


@pytest.mark.parametrize("result", ["7", "9"])
def test_with_two_samples_on_the_day_the_row_is_unclear(point, result):
    _import(timed_csv(TIMED, [*row("6"), "14:00", "special"]))

    comparison = _compare(csv_of(row(result)))

    assert (comparison.new, len(comparison.unclear), comparison.exit_code()) == (0, 1, 1)
    assert (_samples(), SampleResult.objects.count()) == (2, 2)


def test_a_result_one_of_two_samples_already_holds_is_unchanged(point):
    _import(timed_csv(TIMED, [*row("6"), "14:00", "special"]))
    comparison = _compare(csv_of(row("6")))
    assert (comparison.unchanged, comparison.unclear, _samples()) == (1, [], 2)


def test_a_type_picks_between_two_samples(point):
    _import(timed_csv(TIMED, [*row("6"), "14:00", "routine"]))
    comparison = _compare(timed_csv([*row("7", analyte="Arsenic"), "routine"], columns=("Sample Type",)))
    assert (comparison.new, _samples()) == (1, 2)


def test_a_row_that_gives_another_time_is_another_sample(point):
    _import(timed_csv(TIMED))
    comparison = _compare(timed_csv([*row(), "11:00", "special"]))
    assert (comparison.new, _samples()) == (1, 2)


def test_a_row_without_a_time_on_a_day_with_no_sample_is_a_new_one(point):
    _import(timed_csv(TIMED))
    comparison = _compare(csv_of(row(day="2031-04-05", analysed="2031-04-07")))
    assert (comparison.new, _samples()) == (1, 2)


def test_the_row_goes_to_the_one_sample_with_that_analyte(point):
    # One file, the time given for nitrate only: it makes two samples.
    _import(timed_csv([*row(), "08:00", ""], [*row("3", analyte="Arsenic"), "", ""]))
    assert _samples() == 2

    comparison = _compare(csv_of(row("4", analyte="Arsenic")))

    assert (len(comparison.changed), comparison.unclear, _samples()) == (1, [], 2)


def test_a_sample_whose_results_are_all_voided_does_not_count(point, person):
    _import(timed_csv(TIMED, [*row("6"), "14:00", "special"]))
    corrections.void(
        SampleResult.objects.get(result_value=Decimal("6")), user=person, reason="wrong bottle"
    )

    comparison = _compare(csv_of(row("3", analyte="Arsenic")))

    assert (comparison.new, comparison.unclear) == (1, [])
    assert str(SampleResult.objects.current().get(result_value=3).event.sample_time) == "10:30:00"


def test_an_old_file_repeating_a_voided_figure_is_kept(point, person):
    _import(timed_csv(TIMED, [*row("6"), "14:00", "special"]))
    corrections.void(
        SampleResult.objects.get(result_value=Decimal("6")), user=person, reason="wrong bottle"
    )

    comparison = _compare(csv_of(row("6")))

    assert (comparison.new, len(comparison.kept), comparison.changed, comparison.unclear) == (
        0, 1, [], []
    )


def _nitrate_at(time):
    return SampleResult.objects.current().get(analyte__name="Nitrate", event__sample_time=time)


def _two_timed_samples():
    _import(timed_csv(
        [*row("2", analyte="Arsenic"), "08:00", ""],
        [*row("5"), "08:00", ""],
        [*row("7"), "10:00", ""],
    ))
    assert _samples() == 2


def test_a_voided_figure_is_not_offered_to_the_other_samples_result(point, person):
    _two_timed_samples()
    corrections.void(_nitrate_at("08:00"), user=person, reason="wrong bottle")

    comparison = _import(csv_of(row("5")), accept=True)["comparison"]

    assert (len(comparison.kept), comparison.changed, comparison.unclear, comparison.new) == (
        1, [], [], 0
    )
    assert _nitrate_at("10:00").result_value == Decimal("7")
    assert _current() == [Decimal("2"), Decimal("7")]


@pytest.mark.parametrize("time,old,new", [("10:00", "7", "8"), ("08:00", "5", "6")])
def test_a_figure_since_corrected_is_kept_beside_another_live_sample(point, person, time, old, new):
    _two_timed_samples()
    corrections.correct(
        _nitrate_at(time), user=person, reason="read the report again",
        changes={"result_value": Decimal(new)},
    )

    comparison = _import(csv_of(row(old)), accept=True)["comparison"]

    assert (len(comparison.kept), comparison.changed, comparison.unclear, comparison.new) == (
        1, [], [], 0
    )
    assert _nitrate_at(time).result_value == Decimal(new)
