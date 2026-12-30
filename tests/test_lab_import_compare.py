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
from drinking.models import SampleResult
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


def test_two_rows_of_one_file_that_differ_in_the_result_stay_two(point):
    _import(csv_of(row("5")))

    result = _import(csv_of(row("6"), row("7")), accept=True)

    assert result["comparison"].changed == []
    assert _current() == [Decimal("5"), Decimal("6"), Decimal("7")]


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
    record.lab_name = "Another lab"
    record.save()

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert SampleResult.objects.count() == 1  # edited away since the list was shown: kept
    assert not SampleResult.objects.filter(replaces__isnull=False).exists()
