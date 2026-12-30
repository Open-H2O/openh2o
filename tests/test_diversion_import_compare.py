# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a diversion file: what changed is listed, saved only when
accepted, and water is never counted twice.

Expected figures are worked out by hand from each file and written as literals.
"""
import io
import json
from datetime import date
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError

from accounting.models import ReportingPeriod
from core import corrections
from surface import diversion_import
from surface.models import DiversionRecord
from tests.factories import PointOfDiversionFactory

pytestmark = pytest.mark.django_db

OCT = date(2031, 10, 1)

MID_MONTH = "date,acre_feet\n2031-10-05,10\n2031-10-12,10\n"  # 20 AF
WHOLE_MONTH = (  # 40 AF
    "date,acre_feet\n2031-10-05,10\n2031-10-12,10\n2031-10-20,10\n2031-10-28,10\n"
)


@pytest.fixture
def point(db):
    return PointOfDiversionFactory(name="Head 1", status="active")


def _import(text, point, *, accept=False, dry_run=False, file_name="oct.csv"):
    columns, rows = diversion_import.parse_csv(io.StringIO(text))
    return diversion_import.import_diversion_rows(
        columns, rows, whole_file_point=point, dry_run=dry_run,
        accept_changes=accept, file_name=file_name,
    )


def _command(tmp_path, text, point, *args):
    path = tmp_path / "oct.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command(
            "import_diversion_records", str(path), "--point", str(point.pk), *args, stdout=out,
        )
    except CommandError as exc:
        return exc.returncode, out.getvalue()
    return 0, out.getvalue()


def _current(point, month=OCT):
    return list(
        DiversionRecord.objects.current()
        .filter(point_of_diversion=point, month=month)
        .values_list("volume_acre_feet", flat=True)
    )


def _total_rows():
    return DiversionRecord.objects.count()


# -- new, unchanged, changed ----------------------------------------------------


def test_a_new_month_is_saved(point):
    result = _import(MID_MONTH, point)
    assert result["created"] == 1
    assert result["comparison"].new == 1
    assert result["comparison"].months == {"2031-10"}
    assert _current(point) == [Decimal("20")]


def test_a_later_figure_is_listed_and_not_saved(point):
    _import(MID_MONTH, point)

    result = _import(WHOLE_MONTH, point)

    comparison = result["comparison"]
    assert comparison.as_json()["counts"]["changed"] == 1
    [change] = comparison.entries("changed")
    assert change["old"] == {"volume_acre_feet": "20"}
    assert change["new"] == {"volume_acre_feet": "40"}
    assert comparison.changes_saved == 0
    assert comparison.exit_code() == 3
    assert _current(point) == [Decimal("20")]
    assert _total_rows() == 1


def test_the_command_exits_3_on_a_change_that_waits(tmp_path, point):
    assert _command(tmp_path, MID_MONTH, point)[0] == 0
    code, _out = _command(tmp_path, WHOLE_MONTH, point)
    assert code == 3
    assert _current(point) == [Decimal("20")]


def test_an_accepted_change_replaces_the_record_and_counts_once(tmp_path, point):
    _import(MID_MONTH, point)

    code, _out = _command(tmp_path, WHOLE_MONTH, point, "--accept-changes")

    assert code == 0
    assert _current(point) == [Decimal("40")]
    assert _total_rows() == 2
    old = DiversionRecord.objects.get(volume_acre_feet=Decimal("20"))
    assert old.is_struck
    new = DiversionRecord.objects.current().get(point_of_diversion=point)
    assert new.change_reason == "From the file oct.csv: 20 AF became 40 AF."


def test_a_lower_month_is_listed_like_any_other_change(point):
    _import(WHOLE_MONTH, point)
    comparison = _import(MID_MONTH, point)["comparison"]
    [change] = comparison.entries("changed")
    assert (change["old"]["volume_acre_feet"], change["new"]["volume_acre_feet"]) == ("40", "20")
    assert _current(point) == [Decimal("40")]


def test_the_same_file_again_writes_nothing(tmp_path, point):
    _command(tmp_path, WHOLE_MONTH, point)
    code, _out = _command(tmp_path, WHOLE_MONTH, point, "--accept-changes")
    comparison = _import(WHOLE_MONTH, point, accept=True)["comparison"]

    assert code == 0
    assert comparison.unchanged == 1
    assert comparison.changed == []
    assert comparison.new == 0
    assert _total_rows() == 1


def test_equal_deliveries_in_a_book_all_count(point):
    text = "date,acre_feet\n2031-10-05,10\n2031-10-05,10\n2031-10-05,10\n"

    first = _import(text, point)["comparison"]

    assert (first.new, first.repeated) == (1, 0)
    assert _current(point) == [Decimal("30")]
    again = _import(text, point, accept=True)["comparison"]
    assert (again.unchanged, again.changed, again.new) == (1, [], 0)
    assert _total_rows() == 1


_STATE_HEADER = "APPL_ID,YEAR,MONTH,DIVERSION_TYPE,AMOUNT,calendar_month\n"


def _state(*rows):
    """``(diversion_type, amount)`` rows of October 2031, or with a month as a third item."""
    out = _STATE_HEADER
    for kind, amount, *month in rows:
        calendar = month[0] if month else "2031-10"
        out += f"A1,2032,{int(calendar[5:])},{kind},{amount},{calendar}\n"
    return out


def test_equal_rows_of_the_state_layout_all_count(point):
    text = _state(("DIRECT", "10"), ("DIRECT", "10"), ("DIRECT", "10"))

    first = _import(text, point)["comparison"]

    assert (first.new, first.repeated) == (1, 0)
    assert _current(point) == [Decimal("30")]
    assert _import(text, point, accept=True)["comparison"].unchanged == 1


# -- a month with a row that cannot be read -----------------------------------------------

SHORT_MONTH = "date,acre_feet\n2031-10-05,10\n2031-10-12,10\n2031-10-20,abc\n"


def _october_on_file(point, volume="40"):
    DiversionRecord.objects.create(
        point_of_diversion=point, month=OCT, diversion_type="direct_use",
        volume_acre_feet=Decimal(volume),
    )


def _refused_rows(comparison):
    return [e["rows"] for e in comparison.entries("refused")]


@pytest.mark.parametrize("accept", [False, True])
def test_a_month_with_an_unreadable_row_is_not_changed(point, accept):
    _october_on_file(point)

    comparison = _import(SHORT_MONTH, point, accept=accept)["comparison"]

    assert _current(point) == [Decimal("40")]
    assert (comparison.changed, comparison.new, comparison.missing) == ([], 0, [])
    assert _refused_rows(comparison) == [[2, 3, 4]]
    assert comparison.exit_code() == 1


def test_a_month_with_an_unreadable_row_is_not_saved_and_other_months_are(point):
    result = _import(SHORT_MONTH + "2031-11-05,7\n", point, accept=True)

    assert result["comparison"].new == 1
    assert _current(point) == []
    assert _current(point, date(2031, 11, 1)) == [Decimal("7")]
    assert _refused_rows(result["comparison"]) == [[2, 3, 4]]


def test_a_refused_month_inside_the_files_months_is_not_missing(point):
    _october_on_file(point)
    text = "date,acre_feet\n2031-09-05,3\n2031-10-05,abc\n2031-11-05,7\n"

    comparison = _import(text, point)["comparison"]

    assert comparison.missing == []
    assert _refused_rows(comparison) == [[3]]


def test_a_row_whose_month_cannot_be_read_is_refused_alone(point):
    comparison = _import("date,acre_feet\n2031-10-05,10\nsomeday,5\n", point)["comparison"]
    assert _refused_rows(comparison) == [[3]]
    assert _current(point) == [Decimal("10")]


def test_a_state_layout_month_with_an_unreadable_row_is_not_changed(point):
    _october_on_file(point)
    text = _state(("DIRECT", "10"), ("DIRECT", "abc"), ("STORAGE", "6"))

    comparison = _import(text, point, accept=True)["comparison"]

    assert _refused_rows(comparison) == [[2, 3]]
    assert comparison.new == 1  # the storage month is another record
    assert comparison.changed == []


def _import_state(text, point, use_rule):
    columns, rows = diversion_import.parse_csv(io.StringIO(text))
    return diversion_import.import_diversion_rows(
        columns, rows, whole_file_point=point, use_rule=use_rule, accept_changes=True,
    )["comparison"]


def test_an_unreadable_use_row_the_rule_drops_refuses_only_itself(point):
    comparison = _import_state(_state(("DIRECT", "10"), ("USE", "abc")), point, "drop")
    assert _refused_rows(comparison) == [[3]]
    assert _current(point) == [Decimal("10")]


@pytest.mark.parametrize("use_rule", ["returned", "as_direct"])
def test_an_unreadable_use_row_the_rule_uses_refuses_the_month(point, use_rule):
    _october_on_file(point)

    comparison = _import_state(_state(("DIRECT", "10"), ("USE", "abc")), point, use_rule)

    assert _refused_rows(comparison) == [[2, 3]]
    assert comparison.changed == []
    assert _current(point) == [Decimal("40")]


def test_an_unreadable_direct_row_refuses_the_use_row_with_it(point):
    comparison = _import_state(_state(("DIRECT", "abc"), ("USE", "12")), point, "returned")
    assert _refused_rows(comparison) == [[2, 3]]
    assert _total_rows() == 0


# -- kept -------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
def test_an_old_file_after_an_accepted_change_is_kept(point, accept):
    _import(MID_MONTH, point)
    _import(WHOLE_MONTH, point, accept=True)

    comparison = _import(MID_MONTH, point, accept=accept)["comparison"]

    assert [e["old"]["volume_acre_feet"] for e in comparison.entries("kept")] == ["40"]
    assert comparison.changed == []
    assert comparison.missing == []
    assert comparison.exit_code() == 0
    assert _current(point) == [Decimal("40")]
    assert _total_rows() == 2


@pytest.mark.parametrize("accept", [False, True])
def test_a_figure_corrected_by_a_person_is_kept(point, accept):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    corrections.correct(
        row, user=None, reason="The gauge was misread.", changes={"volume_acre_feet": Decimal("35")},
    )

    comparison = _import(WHOLE_MONTH, point, accept=accept)["comparison"]

    [kept] = comparison.entries("kept")
    assert (kept["old"]["volume_acre_feet"], kept["new"]["volume_acre_feet"]) == ("35", "40")
    assert comparison.changed == []
    assert comparison.exit_code() == 0
    assert _current(point) == [Decimal("35")]


@pytest.mark.parametrize("accept", [False, True])
def test_a_figure_edited_on_the_record_itself_is_kept(point, accept):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    row.volume_acre_feet = Decimal("35")  # as the Edit screen saves it
    row.save()

    comparison = _import(WHOLE_MONTH, point, accept=accept)["comparison"]

    assert [e["old"]["volume_acre_feet"] for e in comparison.entries("kept")] == ["35"]
    assert _current(point) == [Decimal("35")]
    assert _total_rows() == 1


def test_a_record_edited_to_another_month_is_not_added_again(point):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    row.month = date(2031, 11, 1)
    row.save()

    comparison = _import(MID_MONTH, point, accept=True)["comparison"]

    assert len(comparison.entries("kept")) == 1
    assert comparison.new == 0
    assert _total_rows() == 1


@pytest.mark.parametrize("accept", [False, True])
def test_a_voided_record_is_not_added_again(point, accept):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    corrections.void(row, user=None, reason="Entered for the wrong point")

    comparison = _import(MID_MONTH, point, accept=accept)["comparison"]

    assert [e["new"]["volume_acre_feet"] for e in comparison.entries("kept")] == ["20"]
    assert comparison.new == 0
    assert _current(point) == []
    assert _total_rows() == 1


# -- finalized --------------------------------------------------------------------


def _finalize_2032_water_year():
    return ReportingPeriod.objects.create(
        name="WY 2032", start_date=date(2031, 10, 1), end_date=date(2032, 9, 30),
        is_finalized=True,
    )


def test_a_matching_figure_in_a_finalized_year_is_unchanged(point):
    _import(MID_MONTH, point)
    _finalize_2032_water_year()

    comparison = _import(MID_MONTH, point, accept=True)["comparison"]

    assert comparison.unchanged == 1
    assert comparison.finalized == []
    assert comparison.exit_code() == 0


def test_a_different_figure_in_a_finalized_year_is_listed_and_never_saved(tmp_path, point):
    _import(MID_MONTH, point)
    _finalize_2032_water_year()

    code, _out = _command(tmp_path, WHOLE_MONTH, point, "--accept-changes")
    comparison = _import(WHOLE_MONTH, point, accept=True)["comparison"]

    assert code == 0
    [row] = comparison.entries("finalized")
    assert (row["old"]["volume_acre_feet"], row["new"]["volume_acre_feet"]) == ("20", "40")
    assert comparison.refused == []
    assert _current(point) == [Decimal("20")]
    assert _total_rows() == 1


def test_a_new_month_in_a_finalized_year_is_listed_and_not_saved(point):
    _finalize_2032_water_year()
    comparison = _import(MID_MONTH, point)["comparison"]
    assert [e["new"]["volume_acre_feet"] for e in comparison.entries("finalized")] == ["20"]
    assert comparison.new == 0
    assert _total_rows() == 0


# -- only what the file carries ---------------------------------------------------


def _with_returned(point, volume, returned, peak=None):
    return DiversionRecord.objects.create(
        point_of_diversion=point, month=OCT, diversion_type="direct_use",
        volume_acre_feet=Decimal(volume), returned_af=Decimal(returned),
        max_flow_rate_cfs=Decimal(peak) if peak else None,
    )


def test_a_book_with_no_returned_column_leaves_returned_alone(point):
    _with_returned(point, "20", "5", peak="3")

    _import(WHOLE_MONTH, point, accept=True)

    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    assert (row.volume_acre_feet, row.returned_af, row.max_flow_rate_cfs) == (
        Decimal("40"), Decimal("5"), Decimal("3"),
    )


def test_a_returned_column_is_compared(point):
    _with_returned(point, "20", "5")
    text = "date,acre_feet,returned\n2031-10-05,20,2\n"
    [change] = _import(text, point)["comparison"].entries("changed")
    assert (change["old"]["returned_af"], change["new"]["returned_af"]) == ("5", "2")


def test_a_peak_flow_is_compared_only_when_the_file_gives_one(point):
    _with_returned(point, "20", "0", peak="3")
    text = "date,acre_feet,flow_cfs\n2031-10-05,20,4.5\n"
    [change] = _import(text, point)["comparison"].entries("changed")
    assert change["old"] == {"volume_acre_feet": "20", "max_flow_rate_cfs": "3"}
    assert change["new"] == {"volume_acre_feet": "20", "max_flow_rate_cfs": "4.5"}


def test_the_use_rule_compares_returned_only_for_a_month_that_has_a_use_row(point):
    _with_returned(point, "20", "5")
    columns, rows = diversion_import.parse_csv(io.StringIO(
        "APPL_ID,YEAR,MONTH,DIVERSION_TYPE,AMOUNT,calendar_month\n"
        "A1,2032,10,DIRECT,20,2031-10\n"
    ))
    comparison = diversion_import.import_diversion_rows(
        columns, rows, whole_file_point=point, use_rule="returned", accept_changes=True,
    )["comparison"]
    assert comparison.unchanged == 1
    assert DiversionRecord.objects.current().get(point_of_diversion=point).returned_af == 5


# -- refused, missing -------------------------------------------------------------


def test_a_correction_the_model_refuses_is_refused(point):
    _with_returned(point, "20", "15")

    comparison = _import("date,acre_feet\n2031-10-05,10\n", point, accept=True)["comparison"]

    assert [e["rows"] for e in comparison.entries("refused")] == [[2]]
    assert comparison.changed == []
    assert comparison.exit_code() == 1
    assert _current(point) == [Decimal("20")]


def test_a_bad_row_exits_1_and_the_good_rows_are_saved(tmp_path, point):
    text = "date,acre_feet\n2031-10-05,10\n2031-11-05,abc\n2031-12-05,7\n"

    code, _out = _command(tmp_path, text, point)

    assert code == 1
    assert _current(point) == [Decimal("10")]
    assert _current(point, date(2031, 12, 1)) == [Decimal("7")]
    comparison = _import(text, point)["comparison"]
    assert [e["rows"] for e in comparison.entries("refused")] == [[3]]


def test_a_figure_too_large_is_refused_in_the_preview_as_on_import(point):
    text = "date,acre_feet\n2031-10-05,10\n2031-11-05,1000000000\n"
    assert _import(text, point, dry_run=True)["created"] == 1
    comparison = _import(text, point)["comparison"]
    assert [e["rows"] for e in comparison.entries("refused")] == [[3]]
    assert comparison.exit_code() == 1
    assert _current(point) == [Decimal("10")]


def test_a_record_the_database_refuses_leaves_the_others_saved(point, monkeypatch):
    save = DiversionRecord.save

    def refuse_nine(row, *args, **kwargs):
        if row.volume_acre_feet == Decimal("9"):
            raise DatabaseError("refused for the test")
        return save(row, *args, **kwargs)

    monkeypatch.setattr(DiversionRecord, "save", refuse_nine)

    comparison = _import("date,acre_feet\n2031-10-05,10\n2031-11-05,9\n", point)["comparison"]

    assert (comparison.new, [e["rows"] for e in comparison.entries("refused")]) == (1, [[3]])
    assert _current(point) == [Decimal("10")]


def test_a_row_with_no_point_is_refused():
    comparison = _import("date,acre_feet\n2031-10-05,10\n", None)["comparison"]
    assert [e["rows"] for e in comparison.entries("refused")] == [[2]]
    assert comparison.exit_code() == 1


def test_a_month_on_file_and_not_in_the_file_is_listed_missing(point):
    for month, volume in ((10, "10"), (11, "11"), (12, "12")):
        DiversionRecord.objects.create(
            point_of_diversion=point, month=date(2031, month, 1), diversion_type="direct_use",
            volume_acre_feet=Decimal(volume),
        )

    comparison = _import(
        "date,acre_feet\n2031-10-05,10\n2031-12-05,12\n", point, accept=True,
    )["comparison"]

    [gone] = comparison.entries("missing")
    assert gone["old"]["volume_acre_feet"] == "11"
    assert comparison.exit_code() == 0
    assert _total_rows() == 3


# -- dry run, json, one transaction ------------------------------------------------


def test_a_dry_run_counts_what_import_does_and_writes_nothing(point):
    _import(MID_MONTH, point)
    text = WHOLE_MONTH + "2031-11-03,4\n"

    dry = _import(text, point, accept=True, dry_run=True)["comparison"]

    assert (dry.new, len(dry.changed), dry.changes_saved, dry.exit_code()) == (1, 1, 1, 0)
    assert _total_rows() == 1
    real = _import(text, point, accept=True)["comparison"]
    assert (real.new, len(real.changed), real.changes_saved, real.exit_code()) == (1, 1, 1, 0)
    assert real.months == {"2031-10", "2031-11"}


def test_json_prints_one_object_and_nothing_else(tmp_path, point):
    _import(MID_MONTH, point)

    code, out = _command(tmp_path, WHOLE_MONTH, point, "--json")

    assert code == 3
    report = json.loads(out)
    assert report["import"] == "diversions"
    assert report["file"] == "oct.csv"
    assert report["counts"]["changed"] == 1
    assert report["changed"][0]["new"] == {"volume_acre_feet": "40"}


# -- a record dated after the first of its month ----------------------------------------------


def _mid_month_record(point, day, volume):
    return DiversionRecord.objects.create(
        point_of_diversion=point, month=date(2031, 10, day), diversion_type="direct_use",
        volume_acre_feet=Decimal(volume),
    )


def _october(point):
    return list(
        DiversionRecord.objects.current()
        .filter(point_of_diversion=point, month__year=2031, month__month=10)
        .values_list("volume_acre_feet", flat=True)
    )


def test_a_record_dated_mid_month_is_that_months_record(point):
    _mid_month_record(point, 15, "20")

    same = _import(MID_MONTH, point, accept=True)["comparison"]
    later = _import(WHOLE_MONTH, point, accept=True)["comparison"]

    assert (same.unchanged, same.new, same.missing) == (1, 0, [])
    assert (later.new, later.changes_saved) == (0, 1)
    assert _october(point) == [Decimal("40")]


def test_two_records_in_one_month_with_neither_figure_are_unclear(point):
    _mid_month_record(point, 1, "12")
    _mid_month_record(point, 15, "9")

    comparison = _import(WHOLE_MONTH, point, accept=True)["comparison"]

    assert len(comparison.entries("unclear")) == 1
    assert (comparison.new, comparison.changed, comparison.exit_code()) == (0, [], 1)
    assert sorted(_october(point)) == [Decimal("9"), Decimal("12")]


# -- a returned column left blank --------------------------------------------------------------


def test_a_returned_column_blank_in_every_row_leaves_returned_alone(point):
    _with_returned(point, "20", "5")
    text = "date,acre_feet,returned\n2031-10-05,20,\n2031-10-12,20,\n"

    [change] = _import(text, point, accept=True)["comparison"].entries("changed")

    assert change["new"] == {"volume_acre_feet": "40"}
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    assert (row.volume_acre_feet, row.returned_af) == (Decimal("40"), Decimal("5"))


def test_a_written_zero_returned_is_compared(point):
    _with_returned(point, "20", "5")
    text = "date,acre_feet,returned\n2031-10-05,20,0\n"
    [change] = _import(text, point)["comparison"].entries("changed")
    assert (change["old"]["returned_af"], change["new"]["returned_af"]) == ("5", "0")


def test_a_new_record_from_a_blank_returned_holds_zero(point):
    _import("date,acre_feet,returned\n2031-10-05,20,\n", point)
    assert DiversionRecord.objects.current().get(point_of_diversion=point).returned_af == 0


# -- a dry run that would accept ----------------------------------------------------------------


def test_a_dry_run_with_accept_changes_ends_as_the_real_run_would(tmp_path, point):
    _import(MID_MONTH, point)

    dry = _import(WHOLE_MONTH, point, accept=True, dry_run=True)["comparison"]
    code, out = _command(tmp_path, WHOLE_MONTH, point, "--accept-changes", "--dry-run", "--json")

    assert (dry.exit_code(), dry.changes_saved) == (0, 1)
    assert (code, json.loads(out)["counts"]["changes_saved"]) == (0, 1)
    assert _current(point) == [Decimal("20")]
    assert _total_rows() == 1


# -- the token of a shown list ------------------------------------------------------------------


def _with_token(text, point, token):
    columns, rows = diversion_import.parse_csv(io.StringIO(text))
    return diversion_import.import_diversion_rows(
        columns, rows, whole_file_point=point, accept_token=token, file_name="oct.csv",
    )["comparison"]


def test_changes_are_saved_only_for_the_token_of_the_list_that_was_shown(point):
    _import(MID_MONTH, point)
    shown = _import(WHOLE_MONTH, point, dry_run=True)["comparison"].token

    stale = _with_token(WHOLE_MONTH.replace("28,10", "28,11"), point, shown)
    assert (stale.changes_saved, stale.tick_stale, _current(point)) == (0, True, [Decimal("20")])

    fresh = _with_token(WHOLE_MONTH, point, shown)
    assert (fresh.changes_saved, fresh.tick_stale, _current(point)) == (1, False, [Decimal("40")])


# -- a month with two records on file -------------------------------------------------------------


def _two_records(point, returned=("0", "0"), peaks=(None, None)):
    for day, back, peak in zip((1, 15), returned, peaks):
        DiversionRecord.objects.create(
            point_of_diversion=point, month=date(2031, 10, day), diversion_type="direct_use",
            volume_acre_feet=Decimal("10"), returned_af=Decimal(back),
            max_flow_rate_cfs=Decimal(peak) if peak else None,
        )


def test_two_records_whose_sum_is_the_files_sum_are_unchanged(point):
    _two_records(point, returned=("1", "2"), peaks=("3", "5"))
    text = "date,acre_feet,returned,flow_cfs\n2031-10-01,10,1,5\n2031-10-15,10,2,4\n"

    comparison = _import(text, point, accept=True)["comparison"]

    assert (comparison.unchanged, comparison.unclear, comparison.new) == (1, [], 0)


@pytest.mark.parametrize(
    "text",
    [
        "date,acre_feet\n2031-10-01,10\n",
        "date,acre_feet,returned\n2031-10-01,20,1\n",
        "date,acre_feet,flow_cfs\n2031-10-01,20,4\n",
    ],
)
def test_two_records_whose_sum_differs_are_unclear(point, text):
    _two_records(point, returned=("1", "2"), peaks=("3", "5"))

    comparison = _import(text, point, accept=True)["comparison"]

    assert (len(comparison.unclear), comparison.unchanged, comparison.changed) == (1, 0, [])


# -- --json when the whole file fails -----------------------------------------------------------


@pytest.fixture
def keep_connection(monkeypatch):
    """The command line closes every database connection as it leaves; a test keeps its own."""
    monkeypatch.setattr("django.core.management.base.connections.close_all", lambda: None)


def _failure(tmp_path, capsys, text, *args, name="oct.csv", write=True):
    """Run the command as the command line does; returns (exit code, stdout)."""
    from surface.management.commands.import_diversion_records import Command

    path = tmp_path / name
    if write:
        path.write_text(text)
    capsys.readouterr()
    with pytest.raises(SystemExit) as ended:
        Command().run_from_argv(
            ["manage.py", "import_diversion_records", str(path), *args, "--json"]
        )
    return ended.value.code, capsys.readouterr().out


@pytest.mark.parametrize(
    "text, args, write",
    [
        ("a,b\n1,2\n", (), True),
        ("", (), False),
        (MID_MONTH, ("--method", "bogus"), True),
        (MID_MONTH, ("--point", "999999"), True),
        (MID_MONTH, ("--no-such-option",), True),
    ],
)
def test_json_prints_one_object_when_the_whole_file_fails(
    tmp_path, capsys, keep_connection, text, args, write,
):
    code, out = _failure(tmp_path, capsys, text, *args, write=write)

    report = json.loads(out)
    assert code == 1
    assert set(report) == {"import", "file", "error"}
    assert (report["import"], report["file"]) == ("diversions", "oct.csv")
    assert report["error"]
    assert _total_rows() == 0


# -- moved by a person --------------------------------------------------------------------------


def _moved_by_correction(point, **changes):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    corrections.correct(row, user=None, reason="Entered against the wrong one.", changes=changes)


@pytest.mark.parametrize("accept", [False, True])
@pytest.mark.parametrize(
    "changes", [{"month": date(2031, 11, 1)}, {"diversion_type": "to_storage"}]
)
def test_a_revised_figure_for_a_record_a_person_moved_is_kept(point, accept, changes):
    _moved_by_correction(point, **changes)

    comparison = _import(WHOLE_MONTH, point, accept=accept)["comparison"]

    assert [e["new"]["volume_acre_feet"] for e in comparison.entries("kept")] == ["40"]
    assert (comparison.new, comparison.changed) == (0, [])
    assert _total_rows() == 2


@pytest.mark.parametrize("field", ["month", "point"])
def test_a_revised_figure_for_a_record_edited_elsewhere_is_kept(point, field):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    if field == "month":
        row.month = date(2031, 11, 1)
    else:
        row.point_of_diversion = PointOfDiversionFactory()
    row.save()  # as the Edit screen or the admin saves it

    comparison = _import(WHOLE_MONTH, point, accept=True)["comparison"]

    assert len(comparison.entries("kept")) == 1
    assert comparison.new == 0
    assert _total_rows() == 1


def test_a_voided_record_with_another_figure_in_the_file_is_new(point):
    _import(MID_MONTH, point)
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    corrections.void(row, user=None, reason="The wrong file was loaded")

    comparison = _import(WHOLE_MONTH, point)["comparison"]

    assert (comparison.new, comparison.kept) == (1, [])
    assert _current(point) == [Decimal("40")]
