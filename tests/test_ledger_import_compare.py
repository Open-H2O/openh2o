# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a ledger file: what changed is listed, saved only when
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

from accounting import ledger_import
from accounting.ledger_import import import_ledger_rows
from accounting.models import ReportingPeriod, WaterType
from core import corrections
from parcels.models import ParcelLedger
from tests.factories import ParcelFactory

pytestmark = pytest.mark.django_db

DAY = date(2031, 10, 31)
HEADER = "parcel_number,effective_date,amount_acre_feet,source_type,water_type_code\n"


@pytest.fixture
def parcel(db):
    return ParcelFactory(parcel_number="UA-1")


@pytest.fixture
def water_types(db):
    ground, _ = WaterType.objects.get_or_create(code="T-GW", defaults={"name": "Ground test"})
    surface, _ = WaterType.objects.get_or_create(code="T-SW", defaults={"name": "Surface test"})
    return ground, surface


def _file(*lines):
    """Each line is ``(amount, source_type, water_type_code, date, parcel_number)``."""
    out = HEADER
    for line in lines:
        amount, source, water, day, number = (*line, *("csv_import", "", DAY, "UA-1")[len(line) - 1:])
        out += f"{number},{day},{amount},{source},{water}\n"
    return out


def _import(text, *, accept=False, dry_run=False):
    return import_ledger_rows(
        io.StringIO(text), dry_run=dry_run, accept_changes=accept, file_name="book.csv",
    )


def _command(tmp_path, text, *args):
    path = tmp_path / "book.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_ledger_csv", str(path), *args, stdout=out)
    except CommandError as exc:
        return exc.returncode, out.getvalue()
    return 0, out.getvalue()


def _entry(parcel, amount, source="csv_import", water=None, day=DAY, **kwargs):
    return ParcelLedger.objects.create(
        parcel=parcel, effective_date=day, transaction_date=day,
        amount_acre_feet=Decimal(amount), source_type=source, water_type=water, **kwargs
    )


def _current(parcel, day=DAY):
    return sorted(
        ParcelLedger.objects.current()
        .filter(parcel=parcel, effective_date=day)
        .values_list("amount_acre_feet", flat=True)
    )


def _sides(comparison, name):
    return [
        (e["old"].get("amount_acre_feet"), e["new"].get("amount_acre_feet"))
        for e in comparison.entries(name)
    ]


# -- new, unchanged, changed ------------------------------------------------------


def test_a_new_row_is_saved(parcel):
    result = _import(_file(("-5",)))
    assert result["created_count"] == 1
    assert result["comparison"].new == 1
    assert _current(parcel) == [Decimal("-5")]


def test_a_revised_figure_is_listed_and_the_month_still_reads_the_old_one(parcel):
    _import(_file(("-5",)))

    result = _import(_file(("-7",)))

    comparison = result["comparison"]
    assert _sides(comparison, "changed") == [("-5", "-7")]
    assert comparison.exit_code() == 3
    assert result["created_count"] == 0
    assert _current(parcel) == [Decimal("-5")]


def test_the_command_exits_3_on_a_change_that_waits(tmp_path, parcel):
    assert _command(tmp_path, _file(("-5",)))[0] == 0
    assert _command(tmp_path, _file(("-7",)))[0] == 3
    assert _current(parcel) == [Decimal("-5")]


def test_an_accepted_change_reads_seven_and_not_twelve(tmp_path, parcel):
    _import(_file(("-5",)))

    code, _out = _command(tmp_path, _file(("-7",)), "--accept-changes")

    assert code == 0
    assert _current(parcel) == [Decimal("-7")]
    new = ParcelLedger.objects.current().get(parcel=parcel)
    assert new.change_reason == "From the file book.csv: -5 AF became -7 AF."
    assert ParcelLedger.objects.get(amount_acre_feet=Decimal("-5")).is_struck


def test_the_same_file_again_writes_nothing(tmp_path, parcel):
    _import(_file(("-5",)))
    code, _out = _command(tmp_path, _file(("-5",)), "--accept-changes")
    result = _import(_file(("-5",)), accept=True)
    assert code == 0
    assert (result["created_count"], result["skipped_duplicate"]) == (0, 1)
    assert result["comparison"].unchanged == 1
    assert ParcelLedger.objects.count() == 1


def test_an_identical_row_repeated_in_the_file_counts_once(parcel):
    result = _import(_file(("-5",), ("-5",)))
    assert result["comparison"].repeated == 1
    assert result["skipped_duplicate"] == 1
    assert _current(parcel) == [Decimal("-5")]


def test_a_repeated_row_speaks_for_a_second_identical_entry(parcel):
    _entry(parcel, "-5")
    _entry(parcel, "-5")

    comparison = _import(_file(("-5",), ("-5",)), accept=True)["comparison"]

    assert comparison.missing == []
    assert (comparison.unchanged, comparison.repeated, comparison.new) == (1, 1, 0)
    assert _current(parcel) == [Decimal("-5"), Decimal("-5")]


def test_the_history_is_looked_up_by_key_not_read_through_for_every_row(parcel, monkeypatch):
    days = [date(2031, 10, n) for n in range(1, 21)]
    for day in days:
        _entry(parcel, "-5", day=day)
    calls = []
    agrees = ledger_import._water_agrees

    def counted(one, other):
        calls.append(None)
        return agrees(one, other)

    monkeypatch.setattr(ledger_import, "_water_agrees", counted)

    _import(_file(*[("-7", "csv_import", "", day) for day in days]), dry_run=True)

    # 20 changed rows: a handful of comparisons each, not 20 history entries each
    assert len(calls) <= 200


def test_groundwater_and_surface_rows_of_one_amount_both_land(parcel, water_types):
    text = _file(("-5", "csv_import", "T-GW"), ("-5", "csv_import", "T-SW"))
    result = _import(text)
    assert result["created_count"] == 2
    assert _current(parcel) == [Decimal("-5"), Decimal("-5")]
    again = _import(text, accept=True)["comparison"]
    assert (again.unchanged, again.new) == (2, 0)


def test_a_blank_water_type_matches_a_typed_row(parcel, water_types):
    _entry(parcel, "-5")
    comparison = _import(_file(("-5", "csv_import", "T-GW")))["comparison"]
    assert (comparison.unchanged, comparison.new) == (1, 0)


def test_two_allocations_of_one_day_imported_twice_are_unchanged(parcel):
    text = _file(("100", "allocation"), ("40", "allocation"))
    _import(text)
    comparison = _import(text, accept=True)["comparison"]
    assert (comparison.unchanged, comparison.new, len(comparison.changed)) == (2, 0, 0)
    assert _current(parcel) == [Decimal("40"), Decimal("100")]


def test_a_correction_changes_the_amount_only(parcel, water_types):
    ground, _surface = water_types
    _entry(parcel, "-5", water=ground, description="Meter 4")

    _import(_file(("-7",)), accept=True)

    row = ParcelLedger.objects.current().get(parcel=parcel)
    assert (row.amount_acre_feet, row.water_type, row.description) == (
        Decimal("-7"), ground, "Meter 4",
    )


# -- unclear ----------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
def test_two_rows_against_one_entry_with_neither_amount_are_unclear(parcel, accept):
    _entry(parcel, "-5")

    comparison = _import(_file(("-6",), ("-7",)), accept=accept)["comparison"]

    assert [e["rows"] for e in comparison.entries("unclear")] == [[2], [3]]
    assert comparison.changed == []
    assert comparison.new == 0
    assert comparison.exit_code() == 1
    assert _current(parcel) == [Decimal("-5")]


def test_one_row_against_two_entries_is_unclear_on_the_command(tmp_path, parcel):
    _entry(parcel, "-3")
    _entry(parcel, "-4")
    code, _out = _command(tmp_path, _file(("-6",)), "--accept-changes")
    assert code == 1
    assert _current(parcel) == [Decimal("-4"), Decimal("-3")]
    [unclear] = _import(_file(("-6",)))["comparison"].entries("unclear")
    assert (unclear["rows"], unclear["new"]) == ([2], {"amount_acre_feet": "-6"})


# -- kept -------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
def test_a_figure_corrected_by_hand_stands_against_the_old_file(parcel, accept):
    row = _entry(parcel, "-7")
    corrections.correct(
        row, user=None, reason="The meter was misread.", changes={"amount_acre_feet": Decimal("-6")},
    )

    comparison = _import(_file(("-7",)), accept=accept)["comparison"]

    assert _sides(comparison, "kept") == [("-6", "-7")]
    assert comparison.exit_code() == 0
    assert comparison.missing == []
    assert _current(parcel) == [Decimal("-6")]


@pytest.mark.parametrize("accept", [False, True])
def test_a_figure_corrected_by_hand_stands_against_a_new_figure(parcel, accept):
    row = _entry(parcel, "-7")
    corrections.correct(
        row, user=None, reason="The meter was misread.", changes={"amount_acre_feet": Decimal("-6")},
    )

    comparison = _import(_file(("-8",)), accept=accept)["comparison"]

    assert _sides(comparison, "kept") == [("-6", "-8")]
    assert comparison.changed == []
    assert _current(parcel) == [Decimal("-6")]


def test_an_old_file_after_an_accepted_change_is_kept(parcel):
    _import(_file(("-5",)))
    _import(_file(("-7",)), accept=True)

    comparison = _import(_file(("-5",)), accept=True)["comparison"]

    assert len(comparison.entries("kept")) == 1
    assert comparison.new == 0
    assert _current(parcel) == [Decimal("-7")]


def test_an_amount_edited_on_the_entry_itself_is_kept(parcel):
    row = _entry(parcel, "-7")
    row.amount_acre_feet = Decimal("-6")  # as the admin saves it
    row.save()

    comparison = _import(_file(("-8",)), accept=True)["comparison"]

    assert _sides(comparison, "kept") == [("-6", "-8")]
    assert _current(parcel) == [Decimal("-6")]


@pytest.mark.parametrize("accept", [False, True])
def test_a_voided_entry_stays_out(parcel, accept):
    row = _entry(parcel, "-5")
    corrections.void(row, user=None, reason="Entered for the wrong use area")

    comparison = _import(_file(("-5",)), accept=accept)["comparison"]

    assert len(comparison.entries("kept")) == 1
    assert comparison.new == 0
    assert _current(parcel) == []
    assert ParcelLedger.objects.count() == 1


def test_a_row_for_a_voided_use_area_is_kept_and_not_saved(parcel):
    corrections.void(parcel, user=None, reason="This use area was retired")
    comparison = _import(_file(("-5",)), accept=True)["comparison"]
    assert len(comparison.entries("kept")) == 1
    assert ParcelLedger.objects.count() == 0


# -- finalized --------------------------------------------------------------------


def _finalize_2032_water_year():
    return ReportingPeriod.objects.create(
        name="WY 2032", start_date=date(2031, 10, 1), end_date=date(2032, 9, 30),
        is_finalized=True,
    )


def test_a_finalized_year_repeated_in_full_exits_0(tmp_path, parcel):
    text = _file(("-5",), ("-9", "csv_import", "", date(2031, 11, 30)))
    _import(text)
    _finalize_2032_water_year()

    code, _out = _command(tmp_path, text, "--accept-changes")
    comparison = _import(text)["comparison"]

    assert code == 0
    assert (comparison.unchanged, len(comparison.finalized), len(comparison.refused)) == (2, 0, 0)


def test_a_different_figure_in_a_finalized_year_is_listed_and_never_saved(tmp_path, parcel):
    _import(_file(("-5",)))
    _finalize_2032_water_year()

    code, _out = _command(tmp_path, _file(("-7",)), "--accept-changes")
    result = _import(_file(("-7",)), accept=True)

    assert code == 0
    assert _sides(result["comparison"], "finalized") == [("-5", "-7")]
    assert result["error_count"] == 0
    assert _current(parcel) == [Decimal("-5")]
    assert ParcelLedger.objects.count() == 1


def test_a_new_row_in_a_finalized_year_is_listed_and_not_saved(parcel):
    _finalize_2032_water_year()
    comparison = _import(_file(("-5",)))["comparison"]
    assert _sides(comparison, "finalized") == [(None, "-5")]
    assert comparison.new == 0
    assert ParcelLedger.objects.count() == 0


# -- refused, engine rows, missing ------------------------------------------------


def test_an_unknown_use_area_exits_1_and_the_other_rows_are_saved(tmp_path, parcel):
    text = _file(("-5",), ("-9", "csv_import", "", DAY, "NOPE"))

    code, _out = _command(tmp_path, text)

    assert code == 1
    assert _current(parcel) == [Decimal("-5")]
    comparison = _import(text)["comparison"]
    assert [e["rows"] for e in comparison.entries("refused")] == [[3]]


def test_a_figure_too_large_is_refused_in_the_preview_as_on_import(parcel):
    text = _file(("-5",), ("-1000000000", "csv_import", "", date(2031, 11, 30)))
    assert _import(text, dry_run=True)["created_count"] == 1
    result = _import(text)
    assert result["created_count"] == 1
    assert [e["line"] for e in result["errors"]] == [3]
    assert result["comparison"].exit_code() == 1
    assert _current(parcel) == [Decimal("-5")]


def test_a_row_the_database_refuses_leaves_the_others_saved(parcel, monkeypatch):
    save = ParcelLedger.save

    def refuse_nine(row, *args, **kwargs):
        if row.amount_acre_feet == Decimal("-9"):
            raise DatabaseError("refused for the test")
        return save(row, *args, **kwargs)

    def refuse_batch(*args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(ParcelLedger, "save", refuse_nine)
    monkeypatch.setattr(ParcelLedger.objects, "bulk_create", refuse_batch)

    result = _import(_file(("-5",), ("-9", "csv_import", "", date(2031, 11, 30))))

    assert (result["created_count"], [e["line"] for e in result["errors"]]) == (1, [3])
    assert _current(parcel) == [Decimal("-5")]


_SHARE = {"description": "From the well's meter: share of 10 AF"}


@pytest.mark.parametrize(
    "source, extra, new, kept",
    [
        ("calculated", {}, 1, 1),
        ("meter_reading", _SHARE, 1, 1),
        ("surface_diversion", {"divided_from_headgate": True}, 2, 0),
    ],
)
def test_an_entry_openh2o_wrote_is_never_changed_or_missing(parcel, source, extra, new, kept):
    _entry(parcel, "-5", source=source, **extra)
    _entry(parcel, "-2", source=source, day=date(2031, 11, 15), **extra)
    text = _file(("-7", source), ("-1", source, "", date(2031, 11, 30)))

    comparison = _import(text, accept=True)["comparison"]

    assert (comparison.new, len(comparison.changed), len(comparison.missing)) == (new, 0, 0)
    assert len(comparison.kept) == kept
    assert _current(parcel) == ([Decimal("-5")] if kept else [Decimal("-7"), Decimal("-5")])


def test_an_entry_on_file_and_not_in_the_file_is_listed_missing(parcel):
    _entry(parcel, "-5")
    _entry(parcel, "-6", day=date(2031, 11, 15))
    _entry(parcel, "-7", day=date(2031, 11, 30))
    text = _file(("-5",), ("-7", "csv_import", "", date(2031, 11, 30)))

    comparison = _import(text, accept=True)["comparison"]

    assert _sides(comparison, "missing") == [("-6", None)]
    assert comparison.exit_code() == 0
    assert ParcelLedger.objects.current().count() == 3


# -- months, dry run, json ----------------------------------------------------------


def test_the_months_of_new_rows_and_corrections(parcel):
    _import(_file(("-5", "surface_diversion")))
    result = _import(
        _file(("-7", "surface_diversion"), ("-1", "surface_diversion", "", date(2031, 12, 31))),
        accept=True,
    )
    assert result["surface_diversion_months"] == ["2031-12"]
    assert result["corrected_months"] == ["2031-10"]
    assert result["comparison"].months == {"2031-10", "2031-12"}


def test_a_dry_run_counts_what_import_does_and_writes_nothing(parcel):
    _import(_file(("-5",)))
    text = _file(("-7",), ("-1", "csv_import", "", date(2031, 11, 30)))

    dry = _import(text, accept=True, dry_run=True)["comparison"]

    assert (dry.new, len(dry.changed), dry.changes_saved, dry.exit_code()) == (1, 1, 1, 0)
    assert ParcelLedger.objects.count() == 1
    real = _import(text, accept=True)["comparison"]
    assert (real.new, len(real.changed), real.changes_saved, real.exit_code()) == (1, 1, 1, 0)


def test_json_prints_one_object_and_nothing_else(tmp_path, parcel):
    _import(_file(("-5",)))

    code, out = _command(tmp_path, _file(("-7",)), "--json")

    assert code == 3
    report = json.loads(out)
    assert report["import"] == "ledger"
    assert report["file"] == "book.csv"
    assert report["counts"]["changed"] == 1
    assert report["changed"][0]["new"] == {"amount_acre_feet": "-7"}


# -- a dry run that would accept ----------------------------------------------------------------


def test_a_dry_run_with_accept_changes_ends_as_the_real_run_would(tmp_path, parcel):
    _import(_file(("-5",)))

    dry = _import(_file(("-7",)), accept=True, dry_run=True)["comparison"]
    code, out = _command(tmp_path, _file(("-7",)), "--accept-changes", "--dry-run", "--json")

    assert (dry.exit_code(), dry.changes_saved) == (0, 1)
    assert (code, json.loads(out)["counts"]["changes_saved"]) == (0, 1)
    assert _current(parcel) == [Decimal("-5")]


def test_changes_are_saved_only_for_the_token_of_the_list_that_was_shown(parcel):
    _import(_file(("-5",)))
    shown = _import(_file(("-7",)), dry_run=True)["comparison"].token

    def with_token(text):
        return import_ledger_rows(io.StringIO(text), accept_token=shown)["comparison"]

    stale = with_token(_file(("-9",)))
    assert (stale.changes_saved, stale.tick_stale, _current(parcel)) == (0, True, [Decimal("-5")])
    fresh = with_token(_file(("-7",)))
    assert (fresh.changes_saved, fresh.tick_stale, _current(parcel)) == (1, False, [Decimal("-7")])


# -- identical means every column -------------------------------------------------------------


def _described(*rows):
    """Each row is ``(amount, description, transaction_date)``."""
    header = "parcel_number,effective_date,amount_acre_feet,source_type,description,transaction_date\n"
    return header + "".join(f"UA-1,2031-10-31,{a},csv_import,{d},{t}\n" for a, d, t in rows)


@pytest.mark.parametrize(
    "text",
    [
        _described(("-5", "morning run", ""), ("-5", "evening run", "")),
        _described(("-5", "", "2031-11-01"), ("-5", "", "2031-11-02")),
    ],
)
def test_rows_that_differ_in_any_column_are_two_entries(parcel, text):
    first = _import(text)
    assert (first["created_count"], first["comparison"].repeated) == (2, 0)
    assert _current(parcel) == [Decimal("-5"), Decimal("-5")]

    again = _import(text, accept=True)["comparison"]

    assert (again.unchanged, again.new, again.missing) == (2, 0, [])
    assert ParcelLedger.objects.count() == 2


# -- --json when the whole file fails -----------------------------------------------------------


@pytest.mark.parametrize(
    "text, args, write",
    [
        ("a,b\n1,2\n", (), True),
        ("", (), False),
        (HEADER, ("--reporting-period", "no such year"), True),
        (HEADER, ("--no-such-option",), True),
    ],
)
def test_json_prints_one_object_when_the_whole_file_fails(
    tmp_path, capsys, monkeypatch, text, args, write,
):
    from accounting.management.commands.import_ledger_csv import Command

    # The command line closes every database connection as it leaves; the test keeps its own.
    monkeypatch.setattr("django.core.management.base.connections.close_all", lambda: None)

    path = tmp_path / "book.csv"
    if write:
        path.write_text(text)
    capsys.readouterr()

    with pytest.raises(SystemExit) as ended:
        Command().run_from_argv(["manage.py", "import_ledger_csv", str(path), *args, "--json"])

    report = json.loads(capsys.readouterr().out)
    assert ended.value.code == 1
    assert set(report) == {"import", "file", "error"}
    assert (report["import"], report["file"]) == ("ledger", "book.csv")
    assert report["error"]


# -- moved by a person --------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [False, True])
@pytest.mark.parametrize("moved", ["date", "water type"])
def test_a_revised_figure_for_an_entry_a_person_moved_is_kept(parcel, water_types, accept, moved):
    ground, surface = water_types
    row = _entry(parcel, "-5", water=ground)
    changes = (
        {"effective_date": date(2031, 11, 30)} if moved == "date" else {"water_type": surface}
    )
    corrections.correct(row, user=None, reason="Entered against the wrong one.", changes=changes)

    comparison = _import(_file(("-7", "csv_import", "T-GW")), accept=accept)["comparison"]

    assert _sides(comparison, "kept") == [(None, "-7")]
    assert (comparison.new, comparison.changed) == (0, [])
    assert ParcelLedger.objects.count() == 2


@pytest.mark.parametrize("field", ["effective_date", "parcel"])
def test_a_revised_figure_for_an_entry_edited_elsewhere_is_kept(parcel, field):
    row = _entry(parcel, "-5")
    if field == "parcel":
        row.parcel = ParcelFactory(parcel_number="UA-2")
    else:
        row.effective_date = date(2031, 11, 30)
    row.save()  # as the admin saves it

    comparison = _import(_file(("-7",)), accept=True)["comparison"]

    assert _sides(comparison, "kept") == [(None, "-7")]
    assert comparison.new == 0
    assert ParcelLedger.objects.count() == 1


def test_a_voided_entry_with_another_figure_in_the_file_is_new(parcel):
    row = _entry(parcel, "-5")
    corrections.void(row, user=None, reason="The wrong file was loaded")

    comparison = _import(_file(("-7",)))["comparison"]

    assert (comparison.new, comparison.kept) == (1, [])
    assert _current(parcel) == [Decimal("-7")]


# -- a row that cannot be read --------------------------------------------------------------


def test_the_entry_of_a_row_that_cannot_be_read_is_not_missing(parcel):
    for day in (1, 2, 3):
        _entry(parcel, "-1", day=date(2031, 10, day))
    text = _file(
        ("-1", "csv_import", "", date(2031, 10, 1)),
        ("oops", "csv_import", "", date(2031, 10, 2)),
        ("-1", "csv_import", "", date(2031, 10, 3)),
    )

    comparison = _import(text)["comparison"]

    assert comparison.missing == []
    assert [e["rows"] for e in comparison.entries("refused")] == [[3]]


@pytest.mark.parametrize("written", ["NaN", "Infinity"])
@pytest.mark.parametrize("source", ["csv_import", "meter_reading"])
def test_an_amount_that_is_not_a_number_is_refused_as_such(parcel, written, source):
    result = _import(_file((written, source)))

    assert [e["messages"] for e in result["errors"]] == [[f"invalid amount: {written}"]]
    assert ParcelLedger.objects.count() == 0


# -- rows that differ only in what does not pair them -------------------------------------------


@pytest.mark.parametrize(
    "column,first,second",
    [("description", "A", "B"), ("transaction_date", "2031-10-01", "2031-10-02")],
)
def test_the_second_of_two_rows_with_one_figure_is_new_and_then_unchanged(
    parcel, column, first, second
):
    head = f"parcel_number,effective_date,amount_acre_feet,source_type,{column}\n"
    one = f"UA-1,{DAY},-5,csv_import,{first}\n"
    two = f"UA-1,{DAY},-5,csv_import,{second}\n"
    _import(head + one)

    added = _import(head + one + two)["comparison"]
    again = _import(head + one + two)["comparison"]

    assert (added.unchanged, added.new, added.kept) == (1, 1, [])
    assert (again.unchanged, again.new, again.kept) == (2, 0, [])
    assert _current(parcel) == [Decimal("-5"), Decimal("-5")]


@pytest.mark.parametrize("dry_run", [(), ("--dry-run",)], ids=["real", "dry-run"])
def test_a_finalized_named_period_is_refused_by_a_dry_run_as_by_a_real_run(
    tmp_path, parcel, dry_run
):
    ReportingPeriod.objects.create(
        name="WY closed", start_date=date(2031, 10, 1), end_date=date(2032, 9, 30),
        is_finalized=True,
    )

    code, _ = _command(tmp_path, _file(("-5",)), "--reporting-period", "WY closed", *dry_run)

    assert code == 1
    assert _current(parcel) == []


def test_a_water_type_filled_on_file_does_not_hold_a_second_entry_back(parcel, water_types):
    ground, _ = water_types
    head = "parcel_number,effective_date,amount_acre_feet,source_type,water_type_code,description\n"
    a = f"UA-1,{DAY},10,csv_import,T-GW,a\n"
    b = f"UA-1,{DAY},10,csv_import,T-GW,b\n"
    _import(head + a.replace("T-GW", ""))
    row = ParcelLedger.objects.get()
    row.water_type = ground
    row.save()

    comparison = _import(head + a + b)["comparison"]

    assert (comparison.unchanged, comparison.new, comparison.kept) == (1, 1, [])
