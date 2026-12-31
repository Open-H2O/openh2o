# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared comparison behind a second import of a file (core/import_compare.py).

It says which exit code a run gets, writes the reason a correction carries, and saves the
accepted changes one by one, so one refused change does not lose the others.
"""
import json
from datetime import date
from decimal import Decimal

import pytest

from core import corrections
from core.import_compare import (
    IMPORT_REASON_PREFIX,
    Change,
    Comparison,
    change_reason_for,
    corrected_by_a_person,
    ListChange,
    apply_changes,
    save_changes,
    save_list_changes,
    entry,
)
from surface.models import DiversionRecord
from tests.factories import PointOfDiversionFactory, WellFactory
from wells.models import WellEvent
from core import import_compare, pending_imports
from django.template.loader import render_to_string

pytestmark = pytest.mark.django_db


def _record(point, month, volume, **kwargs):
    return DiversionRecord.objects.create(
        point_of_diversion=point, month=month, diversion_type="direct_use",
        volume_acre_feet=Decimal(volume), **kwargs
    )


def _change(record, new_volume, rows=(2,)):
    return Change(
        rows=list(rows), label="Point, 2031-10", record=record,
        old={"volume_acre_feet": record.volume_acre_feet},
        new={"volume_acre_feet": Decimal(new_volume)},
    )


@pytest.mark.parametrize(
    "refused, unclear, changed, saved, expected",
    [
        (0, 0, 0, 0, 0),
        (1, 0, 0, 0, 1),
        (0, 1, 0, 0, 1),
        (1, 0, 2, 0, 1),
        (0, 0, 2, 0, 3),
        (0, 0, 2, 1, 3),
        (0, 0, 2, 2, 0),
    ],
)
def test_exit_code_for_each_mix_of_counts(refused, unclear, changed, saved, expected):
    record = DiversionRecord(volume_acre_feet=Decimal("1"))
    comparison = Comparison("ledger", "book.csv", dry_run=False, accept_changes=False)
    comparison.refused = [{"rows": [2], "record": "", "old": {}, "new": {}, "reason": "x"}] * refused
    comparison.unclear = [{"rows": [3], "record": "", "old": {}, "new": {}, "reason": "x"}] * unclear
    comparison.changed = [_change(record, "2") for _ in range(changed)]
    comparison.changes_saved = saved
    assert comparison.exit_code() == expected


def test_kept_finalized_and_missing_alone_exit_0():
    comparison = Comparison("ledger", "book.csv", dry_run=False, accept_changes=False)
    entry = {"rows": [2], "record": "r", "old": {}, "new": {}, "reason": None}
    comparison.kept = [entry]
    comparison.finalized = [entry]
    comparison.missing = [entry]
    assert comparison.exit_code() == 0


def test_the_reason_starts_with_the_prefix_and_keeps_both_figures():
    # not wording: the reason's stored form is what later imports read to tell
    # their own corrections from a person's.
    assert IMPORT_REASON_PREFIX == "From the file "
    assert change_reason_for("oct.csv", "20 AF", "40 AF") == "From the file oct.csv: 20 AF became 40 AF."


def test_a_long_file_name_is_clipped_and_the_figures_are_not():
    reason = change_reason_for("a" * 900 + ".csv", "20 AF", "40 AF")
    assert len(reason) == corrections.REASON_MAX_LENGTH == 500
    assert reason.startswith("From the file aaa")
    assert reason.endswith(": 20 AF became 40 AF.")


@pytest.mark.parametrize(
    "reason, expected",
    [
        ("", False),
        ("From the file oct.csv: 20 AF became 40 AF.", False),
        ("The gauge was misread.", True),
    ],
)
def test_corrected_by_a_person(reason, expected):
    assert corrected_by_a_person(DiversionRecord(change_reason=reason)) is expected


def test_json_round_trip_prints_figures_as_strings_and_dates_as_iso():
    record = DiversionRecord(volume_acre_feet=Decimal("20.0000"))
    comparison = Comparison("diversions", "oct.csv", dry_run=True, accept_changes=False)
    comparison.new = 1
    comparison.unchanged = 2
    comparison.repeated = 3
    comparison.changed = [_change(record, "40.0000", rows=(2, 3))]
    comparison.missing = [
        {"rows": [], "record": "Point, 2031-09", "old": {"month": date(2031, 9, 1)}, "new": {},
         "reason": None}
    ]
    out = json.loads(json.dumps(comparison.as_json()))
    assert out["import"] == "diversions"
    assert out["file"] == "oct.csv"
    assert out["dry_run"] is True
    assert out["accept_changes"] is False
    assert out["counts"] == {
        "new": 1, "changed": 1, "check": 0, "changes_saved": 0, "unchanged": 2, "repeated": 3,
        "kept": 0, "finalized": 0, "unclear": 0, "refused": 0, "missing": 1,
    }
    assert out["changed"][0]["rows"] == [2, 3]
    assert out["changed"][0]["old"] == {"volume_acre_feet": "20"}
    assert out["changed"][0]["new"] == {"volume_acre_feet": "40"}
    assert out["missing"][0]["old"] == {"month": "2031-09-01"}
    assert set(out) == {
        "import", "file", "dry_run", "accept_changes", "counts",
        "changed", "check", "kept", "finalized", "unclear", "refused", "missing", "notes",
    }


def test_a_refused_correction_leaves_the_other_corrections_saved():
    point = PointOfDiversionFactory()
    first = _record(point, date(2031, 10, 1), "20")
    second = _record(point, date(2031, 11, 1), "30")
    third = _record(point, date(2031, 12, 1), "50")
    corrections.void(second, user=None, reason="Entered for the wrong point")
    changes = [_change(first, "40"), _change(second, "60", rows=(3,)), _change(third, "70")]

    saved, months, refused = save_changes(changes, user=None, file_name="oct.csv")

    assert saved == 2
    assert months == {"2031-10", "2031-12"}
    assert [entry["rows"] for entry in refused] == [[3]]
    assert refused[0]["reason"]
    assert [c.saved for c in changes] == [True, False, True]
    current = DiversionRecord.objects.current().filter(point_of_diversion=point).order_by("month")
    assert [r.volume_acre_feet for r in current] == [Decimal("40"), Decimal("70")]
    assert current[0].change_reason == "From the file oct.csv: 20 AF became 40 AF."


# -- a list record is updated on its own row ----------------------------------------------------


def _depth_change(well, depth, rows=(2,)):
    return ListChange(
        rows=list(rows), label=well.name, record=well,
        old={"depth_ft": well.depth_ft}, new={"depth_ft": depth},
        words={"depth_ft": ("depth", "ft")},
    )


def test_a_saved_list_change_keeps_the_old_value_and_the_reason_in_the_history():
    well = WellFactory(name="Probe", depth_ft=Decimal("120"))
    change = _depth_change(well, Decimal("140"))

    saved, months, refused = save_list_changes([change], file_name="wells.csv")

    assert (saved, months, refused) == (1, set(), [])
    well.refresh_from_db()
    assert well.depth_ft == Decimal("140")
    events = WellEvent.objects.filter(pgh_obj_id=well.pk, pgh_label="before_update")
    assert [e.depth_ft for e in events] == [Decimal("120")]
    after = WellEvent.objects.filter(pgh_obj_id=well.pk).order_by("pgh_id").last()
    assert after.pgh_context.metadata["note"] == (
        "From the file wells.csv: depth 120 ft became 140 ft."
    )
    assert change.saved


def test_only_the_changed_fields_are_written():
    well = WellFactory(name="Probe", depth_ft=Decimal("120"), owner_name="Ann")
    change = _depth_change(well, Decimal("140"))
    well.owner_name = "set on this object only"  # a blank cell is not in the change

    save_list_changes([change], file_name="wells.csv")

    well.refresh_from_db()
    assert well.owner_name == "Ann"


def test_one_invalid_value_is_refused_and_the_others_are_saved():
    first = WellFactory(name="A", depth_ft=Decimal("1"))
    second = WellFactory(name="B", depth_ft=Decimal("2"))
    third = WellFactory(name="C", depth_ft=Decimal("3"))
    changes = [
        _depth_change(first, Decimal("10")),
        _depth_change(second, Decimal("99999999"), rows=(3,)),  # over the column's digits
        _depth_change(third, Decimal("30")),
    ]

    saved, _months, refused = save_list_changes(changes, file_name="wells.csv")

    assert saved == 2
    assert [entry["rows"] for entry in refused] == [[3]]
    assert "depth" in refused[0]["reason"]
    second.refresh_from_db()
    assert second.depth_ft == Decimal("2")


def test_a_comparison_of_lists_saves_through_the_same_accept_token():
    well = WellFactory(name="Probe", depth_ft=Decimal("120"))
    comparison = Comparison("wells", "w.csv", dry_run=False, accept_changes=False, lists=True)
    comparison.changed = [_depth_change(well, Decimal("140"))]
    apply_changes(comparison, user=None, accept_token="not the token")
    assert comparison.tick_stale and comparison.changes_saved == 0

    apply_changes(comparison, user=None, accept_token=comparison.token)

    assert comparison.changes_saved == 1
    well.refresh_from_db()
    assert well.depth_ft == Decimal("140")


@pytest.mark.parametrize(
    "written", ["NA", "na", "N/A", "n/a", "NaN", "nan", "None", "NONE", "Null", "null", "-", " - ", ""]
)
def test_a_blank_word_is_a_blank_cell(written):
    assert import_compare.cell(written) == ""


@pytest.mark.parametrize("written", ["0", "-5", "--", "Nan Ranch", "Anna", "none found"])
def test_a_value_that_only_looks_like_a_blank_word_is_kept(written):
    assert import_compare.cell(written) == written


def test_a_long_reason_leaves_whole_values_out_and_counts_them():
    values = {f"field_{n}": "x" * 90 for n in range(8)}
    change = ListChange(
        [2], "Record", None, dict(values), {**{k: "y" * 90 for k in values}, "location": "37, -120"},
        words={**{k: (k, "") for k in values}, "location": ("location", "")},
    )
    change.old["location"] = "38, -121"

    reason = change.reason_for("f" * 300 + ".csv")

    assert len(reason) <= 500
    assert "location 38, -121 became 37, -120" in reason
    assert reason.index("location") < reason.index("field_0")
    shown = reason.count(" became ")
    assert f"and {9 - shown} more values" in reason
    assert reason.count("x" * 90) == reason.count("y" * 90) == shown - 1


def test_the_screen_partial_names_what_was_not_saved_and_the_notes():
    comparison = Comparison("wells", "w.csv", dry_run=False, accept_changes=True, lists=True)
    comparison.refuse_at_saving(entry([2], "Well Probe", reason="refused for the test"))
    comparison.note([3], "A note for the test.")

    html = render_to_string(
        "core/partials/_import_comparison.html",
        {"compared": pending_imports.comparison_for_screen(comparison)},
    )

    assert "Well Probe" in html and "refused for the test" in html
    assert "A note for the test." in html


@pytest.mark.parametrize("lists", [True, False], ids=["lists", "figures"])
@pytest.mark.parametrize(
    "context,says,never",
    [
        ({"box_value": "token"}, "you check the box|Check the box under the list", "did not save"),
        ({}, "OpenH2O did not save these. To save them, upload the file again", "only when you"),
        ({"dry_run": True}, "To save them, clear Dry run, upload the file again", "only when you"),
    ],
    ids=["box", "no-box", "after-a-dry-run"],
)
def test_a_page_mentions_the_box_only_where_there_is_one(lists, context, says, never):
    compared = {"lists": lists, "changes_saved": 0, "changed": {"count": 1, "rows": []}}

    html = render_to_string(
        "core/partials/_import_changed.html", {"compared": compared, **context}
    )

    assert any(words in html for words in says.split("|")) and never not in html
