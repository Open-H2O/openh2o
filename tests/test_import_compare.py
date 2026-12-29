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
    save_changes,
)
from surface.models import DiversionRecord
from tests.factories import PointOfDiversionFactory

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
        "new": 1, "changed": 1, "changes_saved": 0, "unchanged": 2, "repeated": 3,
        "kept": 0, "finalized": 0, "unclear": 0, "refused": 0, "missing": 1,
    }
    assert out["changed"][0]["rows"] == [2, 3]
    assert out["changed"][0]["old"] == {"volume_acre_feet": "20"}
    assert out["changed"][0]["new"] == {"volume_acre_feet": "40"}
    assert out["missing"][0]["old"] == {"month": "2031-09-01"}
    assert set(out) == {
        "import", "file", "dry_run", "accept_changes", "counts",
        "changed", "kept", "finalized", "unclear", "refused", "missing",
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
