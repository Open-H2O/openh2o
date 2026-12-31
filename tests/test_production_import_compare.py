# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a production file: what changed is listed, saved only when
accepted, and a month is never counted twice.

Expected figures are worked out by hand from each file and written as literals:
one million gallons (MG) is 1,000,000 gallons and an acre-foot is 325,851, so
120 MG is 368.27 AF.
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
from django.db import DatabaseError
from django.test import Client
from django.urls import reverse

from accounting.models import ReportingPeriod
from core import corrections
from core.import_compare import IMPORT_REASON_PREFIX
from drinking import production_import
from drinking.models import SystemProduction
from tests.factories import SystemFacilityFactory, WaterSystemFactory
from tests.import_flow import import_and_read, token_of

pytestmark = pytest.mark.django_db

PWSID = "CA9999001"
HEADER = "PWSID,Year,Month,TypeCode,Units of Measure As Reported,Quantity as in Units Reported\n"


def csv_of(*rows):
    """``(month name, quantity)`` or ``(month name, quantity, unit)``, groundwater, 2031."""
    lines = [
        f"{PWSID},2031,{row[0]},GW,{row[2] if len(row) > 2 else 'MG'},{row[1]}" for row in rows
    ]
    return HEADER + "\n".join(lines) + "\n"


JAN_100 = csv_of(("January", "100"))
JAN_120 = csv_of(("January", "120"))
FEB_100 = csv_of(("February", "100"), ("March", "50"))


@pytest.fixture
def system(db):
    return WaterSystemFactory(pwsid=PWSID)


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(
        username="clerk", email="clerk@example.com", password="x-testpass-1",
    )


def _import(text, system, *, accept=False, dry_run=False, file_name="prod.csv", token=None):
    columns, rows = production_import.parse_csv(io.StringIO(text))
    return production_import.import_production_rows(
        columns, rows, system=system, dry_run=dry_run, accept_changes=accept,
        accept_token=token, file_name=file_name,
    )


def _command(tmp_path, text, system, *args):
    path = tmp_path / "prod.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_production", str(path), "--pwsid", system.pwsid, *args, stdout=out)
    except CommandError as exc:
        return exc.returncode, out.getvalue()
    return 0, out.getvalue()


def _current(system, month=1):
    return list(
        SystemProduction.objects.current()
        .filter(system=system, month=month)
        .values_list("volume_as_reported", flat=True)
    )


def _record(system, month, volume, *, unit="MG", year=2031, facility=None):
    return SystemProduction.objects.create(
        system=system, year=year, month=month, type_code="GW", facility=facility,
        volume_as_reported=Decimal(volume), unit_as_reported=unit, provenance="typed",
    )


def _correct(record, person, **changes):
    corrections.correct(record, user=person, reason="read the meter again", changes=changes)


def _finalize():
    ReportingPeriod.objects.create(
        name="WY 2031", start_date=date(2030, 10, 1), end_date=date(2031, 9, 30),
        is_finalized=True,
    )


# -- new, unchanged, changed --------------------------------------------------------------


def test_a_new_month_is_saved(system):
    result = _import(JAN_100, system)

    assert result["created"] == 1
    assert result["comparison"].new == 1
    assert _current(system) == [Decimal("100")]


def test_a_revised_month_is_listed_and_not_saved(system):
    _import(JAN_100, system)

    result = _import(JAN_120, system)

    comparison = result["comparison"]
    [change] = comparison.entries("changed")
    assert change["old"] == {"volume_as_reported": "100", "unit_as_reported": "MG"}
    assert change["new"] == {"volume_as_reported": "120", "unit_as_reported": "MG"}
    assert (comparison.changed[0].old_text, comparison.changed[0].new_text) == ("100 MG", "120 MG")
    assert comparison.changes_saved == 0
    assert comparison.exit_code() == 3
    assert result["created"] == 0
    assert _current(system) == [Decimal("100")]
    assert SystemProduction.objects.count() == 1


def test_an_accepted_change_is_a_correction_and_counts_alone(system):
    _import(JAN_100, system)

    result = _import(JAN_120, system, accept=True)

    assert result["comparison"].changes_saved == 1
    assert _current(system) == [Decimal("120")]
    assert SystemProduction.objects.count() == 2
    new = SystemProduction.objects.current().get(system=system)
    assert new.volume_acre_feet == Decimal("368.27")
    assert new.change_reason == "From the file prod.csv: 100 MG became 120 MG."
    assert SystemProduction.objects.get(volume_as_reported=Decimal("100")).is_struck


def test_a_dry_run_counts_the_change_and_writes_nothing(system):
    _import(JAN_100, system)

    result = _import(JAN_120, system, accept=True, dry_run=True)

    assert result["comparison"].changes_saved == 1
    assert _current(system) == [Decimal("100")]
    assert SystemProduction.objects.count() == 1


def test_the_same_volume_in_another_unit_is_unchanged(system):
    _import(JAN_100, system)

    result = _import(csv_of(("January", "100000000", "G")), system, accept=True)

    assert result["comparison"].unchanged == 1
    assert result["skipped_duplicates"] == 1
    assert result["comparison"].changed == []
    assert SystemProduction.objects.count() == 1


def test_a_change_of_unit_and_figure_prints_both_units(system):
    _import(JAN_100, system)

    [change] = _import(csv_of(("January", "120000000", "G")), system)["comparison"].changed

    assert (change.old_text, change.new_text) == ("100 MG", "120000000 gal")


def test_a_figure_an_import_corrected_can_be_revised_again(system):
    _import(JAN_100, system)
    _import(JAN_120, system, accept=True)

    result = _import(csv_of(("January", "130")), system)

    assert [c.old_text for c in result["comparison"].changed] == ["120 MG"]


# -- repeated, unclear ---------------------------------------------------------------------


def test_an_identical_row_is_repeated_in_either_unit(system):
    text = csv_of(("February", "100"), ("February", "100000000", "G"), ("March", "50"))

    result = _import(text, system)

    assert (result["created"], result["duplicate_rows_in_file"]) == (2, 1)
    assert result["comparison"].repeated == 1


def test_two_figures_for_one_month_in_one_file_are_unclear(system):
    text = csv_of(("February", "100"), ("February", "110"), ("March", "50"))

    result = _import(text, system, accept=True)

    comparison = result["comparison"]
    [line] = comparison.entries("unclear")
    assert line["rows"] == [2, 3]
    assert comparison.exit_code() == 1
    assert _current(system, 2) == []
    assert _current(system, 3) == [Decimal("50")]


def test_a_row_equal_to_the_record_is_unchanged_and_the_other_is_unclear(system):
    _record(system, 2, "100")
    text = csv_of(("February", "100"), ("February", "110"), ("March", "50"))

    comparison = _import(text, system, accept=True)["comparison"]

    assert comparison.unchanged == 1
    assert [line["rows"] for line in comparison.entries("unclear")] == [[3]]
    assert _current(system, 2) == [Decimal("100")]


def test_two_records_on_file_for_one_month_are_unclear(system):
    _record(system, 2, "100")
    _record(system, 2, "101")

    comparison = _import(csv_of(("February", "120")), system, accept=True)["comparison"]

    assert len(comparison.unclear) == 1
    assert comparison.changed == []
    assert sorted(_current(system, 2)) == [Decimal("100"), Decimal("101")]


# -- finalized ------------------------------------------------------------------------------


def test_a_closed_year_repeated_in_full_has_no_errors(system):
    _import(FEB_100, system)
    _finalize()

    result = _import(FEB_100, system)

    assert result["errors"] == []
    assert result["comparison"].unchanged == 2
    assert result["comparison"].exit_code() == 0


def test_a_differing_and_a_new_month_in_a_closed_year_are_listed_and_never_saved(system):
    _import(csv_of(("February", "100")), system)
    _finalize()

    result = _import(csv_of(("February", "120"), ("March", "50")), system, accept=True)

    comparison = result["comparison"]
    assert [line["rows"] for line in comparison.entries("finalized")] == [[2], [3]]
    assert result["errors"] == []
    assert comparison.exit_code() == 0
    assert _current(system, 2) == [Decimal("100")]
    assert _current(system, 3) == []


# -- kept -----------------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
def test_a_voided_record_is_not_added_again(system, person, accept):
    record = _record(system, 2, "100")
    corrections.void(record, user=person, reason="typed on the wrong record")

    comparison = _import(csv_of(("February", "100")), system, accept=accept)["comparison"]

    assert len(comparison.kept) == 1
    assert _current(system, 2) == []


def test_a_voided_record_with_another_figure_does_not_hold_the_row_back(system, person):
    record = _record(system, 2, "100")
    corrections.void(record, user=person, reason="typed on the wrong record")

    result = _import(csv_of(("February", "120")), system)

    assert result["created"] == 1
    assert _current(system, 2) == [Decimal("120")]


@pytest.mark.parametrize("figure", ["100", "130"])
def test_a_figure_corrected_by_a_person_is_kept(system, person, figure):
    _correct(_record(system, 2, "100"), person, volume_as_reported=Decimal("110"))

    comparison = _import(csv_of(("February", figure)), system, accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert comparison.changed == []
    assert _current(system, 2) == [Decimal("110")]


def test_a_figure_edited_on_the_record_itself_is_kept(system):
    record = _record(system, 2, "100")
    record.volume_as_reported = Decimal("110")
    record.save()

    comparison = _import(csv_of(("February", "130")), system, accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert _current(system, 2) == [Decimal("110")]


@pytest.mark.parametrize("figure", ["100", "130"])
def test_a_record_a_person_moved_to_another_month_is_not_added_again(system, person, figure):
    _correct(_record(system, 2, "100"), person, month=4)

    comparison = _import(csv_of(("February", figure)), system, accept=True)["comparison"]

    assert len(comparison.kept) == 1
    assert _current(system, 2) == []
    assert _current(system, 4) == [Decimal("100")]


@pytest.mark.parametrize("figure", ["100", "130"])
def test_a_record_a_person_moved_to_a_facility_is_kept(system, person, figure):
    facility = SystemFacilityFactory(system=system)
    _correct(_record(system, 2, "100"), person, facility=facility)

    result = _import(csv_of(("February", figure)), system, accept=True)

    assert len(result["comparison"].kept) == 1
    assert result["errors"] == []
    assert _current(system, 2) == [Decimal("100")]


# -- refused ----------------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["NaN", "Infinity", "-Infinity", "1e30"])
def test_a_figure_that_cannot_be_stored_is_a_row_error(system, word):
    result = _import(csv_of(("February", word), ("March", "50")), system)

    assert [e["line"] for e in result["errors"]] == [2]
    assert result["created"] == 1
    assert result["comparison"].exit_code() == 1


def test_a_whole_system_figure_beside_facility_figures_is_refused(system):
    _record(system, 2, "40", facility=SystemFacilityFactory(system=system))

    result = _import(csv_of(("February", "100")), system, accept=True)

    assert [e["line"] for e in result["errors"]] == ["2"]
    assert _current(system, 2) == [Decimal("40")]


def test_a_change_that_would_flip_the_whole_year_mark_is_refused(system):
    _record(system, 1, "100")  # one month on file; a January-only export says whole year

    result = _import(JAN_120, system, accept=True)

    assert result["comparison"].changed == []
    assert [e["line"] for e in result["errors"]] == ["2"]
    assert _current(system) == [Decimal("100")]


def test_a_correction_the_database_refuses_leaves_the_others_saved(system, monkeypatch):
    _import(FEB_100, system)
    real = corrections.correct

    def refuse_february(record, **kwargs):
        if record.month == 2:
            raise DatabaseError("refused for the test")
        return real(record, **kwargs)

    monkeypatch.setattr(corrections, "correct", refuse_february)

    result = _import(csv_of(("February", "120"), ("March", "60")), system, accept=True)

    comparison = result["comparison"]
    assert comparison.changes_saved == 1
    assert [line["rows"] for line in comparison.entries("refused")] == [[2]]
    assert _current(system, 2) == [Decimal("100")]
    assert _current(system, 3) == [Decimal("60")]


# -- missing ----------------------------------------------------------------------------------


def test_a_month_on_file_and_not_in_the_file_is_listed_missing(system):
    for month, volume in [(2, "100"), (3, "50"), (4, "70"), (6, "80")]:
        _record(system, month, volume)
    _record(system, 3, "5", facility=SystemFacilityFactory(system=system))

    comparison = _import(csv_of(("February", "100"), ("April", "70")), system)["comparison"]

    [line] = comparison.entries("missing")
    assert line["old"] == {"volume_as_reported": "50", "unit_as_reported": "MG"}
    assert SystemProduction.objects.current().filter(system=system).count() == 5


def test_an_unreadable_month_is_not_listed_missing(system):
    for month, volume in [(2, "100"), (3, "50"), (4, "70")]:
        _record(system, month, volume)

    result = _import(csv_of(("February", "100"), ("March", "abc"), ("April", "70")), system)

    assert result["comparison"].missing == []


# -- the accepted list -------------------------------------------------------------------------


def test_a_token_saves_only_the_list_it_was_made_from(system):
    _import(JAN_100, system)
    token = _import(JAN_120, system, dry_run=True)["comparison"].token

    stale = _import(csv_of(("January", "130")), system, token=token)["comparison"]

    assert stale.tick_stale is True
    assert stale.changes_saved == 0
    assert _current(system) == [Decimal("100")]

    fresh = _import(JAN_120, system, token=token)["comparison"]
    assert fresh.changes_saved == 1
    assert _current(system) == [Decimal("120")]


# -- the command ----------------------------------------------------------------------------------


def test_the_command_exits_3_on_a_change_that_waits_and_0_once_accepted(tmp_path, system):
    assert _command(tmp_path, JAN_100, system)[0] == 0
    assert _command(tmp_path, JAN_120, system)[0] == 3
    assert _current(system) == [Decimal("100")]
    assert _command(tmp_path, JAN_120, system, "--dry-run", "--accept-changes")[0] == 0
    assert _current(system) == [Decimal("100")]

    assert _command(tmp_path, JAN_120, system, "--accept-changes")[0] == 0
    assert _current(system) == [Decimal("120")]


def test_the_command_exits_1_on_a_bad_row_and_saves_the_good_ones(tmp_path, system):
    code, _out = _command(tmp_path, csv_of(("February", "abc"), ("March", "50")), system)

    assert code == 1
    assert _current(system, 3) == [Decimal("50")]


def test_the_command_prints_one_json_object(tmp_path, system):
    _import(JAN_100, system)

    code, out = _command(tmp_path, JAN_120, system, "--json")

    report = json.loads(out)
    assert code == 3
    assert report["import"] == "production"
    assert report["counts"]["changed"] == 1
    assert report["changed"][0]["new"]["volume_as_reported"] == "120"


def test_a_whole_file_failure_under_json_is_one_object(tmp_path, system):
    code, out = _command(tmp_path, "nothing\n", system, "--json")

    assert code == 1
    assert "error" in json.loads(out)


# -- the screen -----------------------------------------------------------------------------------


@pytest.fixture
def client_in(person):
    client = Client()
    client.force_login(person)
    return client


def _preview(client, text, **data):
    upload = SimpleUploadedFile("prod.csv", text.encode(), content_type="text/csv")
    return client.post(reverse("drinking:production_import_preview"), {"file": upload, **data})


def _press_import(client, preview, **data):
    return import_and_read(
        client, reverse("drinking:production_import_commit"), token_of(preview), data,
    )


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


def test_the_preview_shows_both_figures_with_units_and_an_unticked_box(client_in, system):
    _import(JAN_100, system)

    preview = _preview(client_in, JAN_120)

    cells = _cells(preview)
    assert "100 MG" in cells and "120 MG" in cells
    [box] = _accept_boxes(preview)
    assert "checked" not in box
    # not wording: the button's own label, which a file of changes only must still offer
    assert "Save changed figures" in preview.content.decode()


def test_import_without_the_tick_saves_no_change(client_in, system):
    _import(JAN_100, system)

    done = _press_import(client_in, _preview(client_in, JAN_120))

    assert done.context["compared"]["waiting"] == 1
    assert _current(system) == [Decimal("100")]


def test_import_with_the_tick_saves_the_change(client_in, system):
    _import(JAN_100, system)
    preview = _preview(client_in, JAN_120)

    done = _press_import(client_in, preview, accept_changes=_value_of(preview))

    assert done.context["compared"]["changes_saved"] == 1
    assert _current(system) == [Decimal("120")]
    new = SystemProduction.objects.current().get(system=system)
    assert new.change_reason.startswith(IMPORT_REASON_PREFIX)


def test_update_preview_keeps_the_tick_only_for_the_same_list(client_in, system):
    _import(JAN_100, system)
    first = _preview(client_in, JAN_120)
    data = {"token": token_of(first), "accept_changes": _value_of(first)}

    same = client_in.post(reverse("drinking:production_import_preview"), data)
    _record(system, 1, "1")  # a second January record: the list is no longer the same
    changed = client_in.post(reverse("drinking:production_import_preview"), data)

    assert "checked" in _accept_boxes(same)[0]
    assert _accept_boxes(changed) == []


# -- January and the whole year -------------------------------------------------------------------


def test_january_alone_is_a_month_when_the_site_has_another_month(system):
    _import(csv_of(("January", "100"), ("February", "90")), system)

    result = _import(JAN_120, system, accept=True)

    assert result["errors"] == []
    assert result["comparison"].changes_saved == 1
    assert _current(system) == [Decimal("120")]


def test_a_new_january_beside_another_month_on_file_is_not_the_whole_year(system):
    _import(csv_of(("February", "90")), system)

    _import(JAN_100, system)

    assert SystemProduction.objects.get(month=1).annual_in_january is False


# -- kept before unclear, kept is not missing ------------------------------------------------------


def test_a_voided_figure_is_kept_even_with_two_records_on_file(system, person):
    corrections.void(_record(system, 2, "100"), user=person, reason="typed on the wrong record")
    _record(system, 2, "80")
    _record(system, 2, "90")

    comparison = _import(csv_of(("February", "100")), system)["comparison"]

    assert (len(comparison.kept), len(comparison.unclear)) == (1, 0)


def test_a_month_with_a_kept_row_is_not_listed_missing(system, person):
    _record(system, 2, "100")
    _correct(_record(system, 3, "50"), person, volume_as_reported=Decimal("55"))

    comparison = _import(csv_of(("February", "100"), ("March", "50")), system)["comparison"]

    assert len(comparison.kept) == 1
    assert comparison.missing == []


# -- rows the database refuses, and rows that roll back --------------------------------------------


def _refuse_saving_march(monkeypatch):
    real = SystemProduction.save

    def save(self, *args, **kwargs):
        if self.month == 3:
            raise DatabaseError("refused for the test")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(SystemProduction, "save", save)


def test_a_new_month_the_database_refuses_is_refused_and_the_others_saved(
    tmp_path, system, monkeypatch,
):
    _refuse_saving_march(monkeypatch)

    code, out = _command(tmp_path, FEB_100, system, "--json")

    assert code == 1
    assert json.loads(out)["counts"]["refused"] == 1
    assert _current(system, 2) == [Decimal("100")]
    assert _current(system, 3) == []


def test_an_unexpected_failure_while_correcting_saves_nothing_of_the_file(system, monkeypatch):
    _import(csv_of(("February", "100")), system)

    def fail(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(corrections, "correct", fail)

    with pytest.raises(RuntimeError):
        _import(csv_of(("February", "120"), ("March", "50")), system, accept=True)

    assert _current(system, 2) == [Decimal("100")]
    assert _current(system, 3) == []


def test_the_result_page_of_a_stale_tick_saves_nothing_and_counts_what_waits(client_in, system):
    _import(JAN_100, system)
    preview = _preview(client_in, JAN_120)
    value = _value_of(preview)
    _import(csv_of(("January", "110")), system, accept=True)

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert done.context["compared"]["waiting"] == 1
    assert _current(system) == [Decimal("110")]
    # not wording: the badge's label beside the count that waits
    assert "Changes not saved 1" in done.content.decode()


@pytest.mark.parametrize(
    "rows", [[("January", "120")], [("January", "120"), ("February", "90")]],
    ids=["january-alone", "with-february"],
)
def test_a_january_saved_alone_is_revised_once_another_month_is_known(system, rows):
    _import(JAN_100, system)
    _record(system, 2, "90")

    result = _import(csv_of(*rows), system, accept=True)

    assert result["errors"] == []
    assert result["comparison"].changes_saved == 1
    assert _current(system) == [Decimal("120")]


# -- a figure typed for the whole year ------------------------------------------------------------


def test_a_month_beside_a_whole_year_figure_is_refused(system):
    _record(system, None, "900")

    result = _import(csv_of(("February", "100"), ("March", "50")), system, accept=True)

    assert [e["line"] for e in result["errors"]] == ["2", "3"]
    assert result["comparison"].exit_code() == 1
    assert SystemProduction.objects.current().filter(system=system).count() == 1


def test_a_month_beside_a_facility_figure_for_the_whole_year_is_refused(system):
    _record(system, None, "900", facility=SystemFacilityFactory(system=system))

    result = _import(csv_of(("February", "100")), system, accept=True)

    assert [e["line"] for e in result["errors"]] == ["2"]
    assert SystemProduction.objects.current().filter(system=system).count() == 1


def test_a_revised_month_beside_a_whole_year_figure_is_refused(system):
    _record(system, 2, "100")
    _record(system, None, "900")

    result = _import(csv_of(("February", "120")), system, accept=True)

    assert [e["line"] for e in result["errors"]] == ["2"]
    assert _current(system, 2) == [Decimal("100")]


def test_a_whole_year_figure_of_another_year_holds_nothing_back(system):
    _record(system, None, "900", year=2030)

    result = _import(csv_of(("February", "100")), system)

    assert (result["created"], result["errors"]) == (1, [])


# -- January stands for the year and the file brings other months ------------------------------

MONTHLY = csv_of(("January", "8"), ("February", "9"))


def _year(system):
    """The year as the site counts it: every current figure of 2031, in MG."""
    return sum(
        SystemProduction.objects.current()
        .filter(system=system, year=2031)
        .values_list("volume_as_reported", flat=True)
    )


def test_the_months_wait_for_januarys_change(tmp_path, system):
    _import(JAN_100, system)

    code, out = _command(tmp_path, MONTHLY, system, "--json")

    found = json.loads(out)
    assert code == 3
    assert (found["counts"]["new"], found["counts"]["changed"], found["counts"]["check"]) == (0, 1, 1)
    assert found["check"][0]["record"] == "2031-02, Groundwater"
    assert _year(system) == 100


def test_the_months_and_januarys_change_are_saved_on_one_yes(tmp_path, system):
    _import(JAN_100, system)

    code, out = _command(tmp_path, MONTHLY, system, "--json", "--accept-changes")

    counts = json.loads(out)["counts"]
    assert (code, counts["new"], counts["changes_saved"], counts["check"]) == (0, 1, 1, 1)
    assert _year(system) == 17
    # The same file again changes nothing.
    code, out = _command(tmp_path, MONTHLY, system, "--json")
    assert (code, json.loads(out)["counts"]["unchanged"]) == (0, 2)


def test_a_dry_run_of_the_yes_writes_nothing(tmp_path, system):
    _import(JAN_100, system)
    code, out = _command(tmp_path, MONTHLY, system, "--json", "--accept-changes", "--dry-run")
    assert (code, json.loads(out)["counts"]["new"]) == (0, 1)
    assert _year(system) == 100


def test_months_with_no_january_are_refused(system):
    _import(JAN_100, system)

    result = _import(csv_of(("February", "9"), ("March", "7")), system, accept=True)

    assert [item["rows"] for item in result["comparison"].refused] == [[2], [3]]
    assert result["created"] == 0
    assert _year(system) == 100


def test_months_beside_the_same_january_are_saved_as_before(system):
    _import(JAN_100, system)
    result = _import(csv_of(("January", "100"), ("February", "9")), system)
    assert (result["created"], result["errors"]) == (1, [])
    assert _year(system) == 109


def test_months_are_not_saved_beside_a_january_a_person_corrected(system, person):
    _import(JAN_100, system)
    _correct(
        SystemProduction.objects.get(system=system), person, volume_as_reported=Decimal("101")
    )

    result = _import(MONTHLY, system, accept=True)

    assert result["created"] == 0
    assert len(result["comparison"].refused) == 1
    assert _year(system) == 101


def test_a_month_that_cannot_be_saved_leaves_january_as_it_was(system, monkeypatch):
    _import(JAN_100, system)

    def refuse(**kwargs):
        raise DatabaseError("no room")

    monkeypatch.setattr(SystemProduction.objects, "create", refuse)

    result = _import(MONTHLY, system, accept=True)

    comparison = result["comparison"]
    assert (comparison.new, comparison.changes_saved, comparison.check) == (0, 0, [])
    assert comparison.exit_code() == 1
    assert _year(system) == 100


def test_the_screen_shows_the_waiting_months_and_saves_them_with_the_tick(client_in, system):
    _import(JAN_100, system)
    preview = _preview(client_in, MONTHLY)
    assert "2031-02, Groundwater" in _cells(preview)
    assert "9 MG" in _cells(preview)

    without = _press_import(client_in, preview)
    assert (without.context["compared"]["waiting"], _year(system)) == (2, 100)

    preview = _preview(client_in, MONTHLY)
    done = _press_import(client_in, preview, accept_changes=_value_of(preview))
    assert done.context["compared"]["checks_saved"] == 1
    assert _year(system) == 17


def _marked(system):
    return list(
        SystemProduction.objects.current()
        .filter(system=system, month=1)
        .values_list("annual_in_january", flat=True)
    )


@pytest.mark.parametrize("january,year", [("8", 24), ("100", 116)], ids=["changed", "the-same"])
def test_loading_januarys_row_too_is_the_way_out_of_the_refusal(system, january, year):
    _import(JAN_100, system)
    assert _import(csv_of(("February", "9"), ("March", "7")), system)["created"] == 0

    result = _import(
        csv_of(("January", january), ("February", "9"), ("March", "7")), system, accept=True
    )

    assert result["errors"] == []
    assert _year(system) == year
    assert _marked(system) == [False]


def test_a_month_loaded_alone_is_saved_once_januarys_mark_is_cleared(system, person):
    _import(JAN_100, system)
    _import(csv_of(("January", "8"), ("February", "9"), ("March", "7")), system, accept=True)
    for record in SystemProduction.objects.current().filter(system=system, month__gt=1):
        corrections.void(record, user=person, reason="loaded from the wrong book")

    result = _import(csv_of(("February", "6")), system)

    assert (result["errors"], result["created"]) == ([], 1)
    assert _year(system) == 14


def test_a_preview_leaves_januarys_mark(system):
    _import(JAN_100, system)
    _import(MONTHLY, system, accept=True, dry_run=True)
    assert _marked(system) == [True]


def test_one_types_failure_does_not_take_the_other_types_months_off_the_count(
    tmp_path, system, monkeypatch
):
    # A log: one row holds both types. Groundwater 100 and surface water 10 stand for the year.
    _record(system, 1, "100")
    _record(system, 1, "10")
    first, second = SystemProduction.objects.order_by("pk")
    SystemProduction.objects.filter(pk=first.pk).update(annual_in_january=True)
    SystemProduction.objects.filter(pk=second.pk).update(type_code="SW", annual_in_january=True)
    real = SystemProduction.objects.create

    def refuse_groundwater(**kwargs):
        if kwargs["type_code"] == "GW":
            raise DatabaseError("no room")
        return real(**kwargs)

    monkeypatch.setattr(SystemProduction.objects, "create", refuse_groundwater)
    columns, rows = production_import.parse_csv(
        io.StringIO("When,Wells,River\n2031-01,8,9\n2031-02,7,6\n")
    )

    result = production_import.import_production_rows(
        columns, rows, system=system, operator_unit="MG", accept_changes=True,
        mapping={"month": "When", "columns": {"Wells": "GW", "River": "SW"}},
    )

    comparison = result["comparison"]
    assert (len(comparison.check), comparison.checks_saved, comparison.waiting) == (1, 1, 0)
    figures = dict.fromkeys(("GW", "SW"), Decimal(0))
    for type_code, volume in SystemProduction.objects.current().values_list(
        "type_code", "volume_as_reported"
    ):
        figures[type_code] += volume
    assert figures == {"GW": Decimal("100"), "SW": Decimal("15")}
