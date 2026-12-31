# SPDX-License-Identifier: AGPL-3.0-or-later
"""``import_flood_recharge``: flood recharge records from a JSON file.

The record, its points and its APNs follow the list rules of an import (a change
is listed and saved only when accepted); its estimates follow the figure rules
(a changed figure is a correction). Sent times and files are never written.
"""
import copy
import datetime as dt
import json
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounting.models import AccountCredit, AllocationCarryover
from core import corrections
from core.changes import changes_for
from parcels.models import ParcelLedger
from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeParcel,
    FloodRechargePoint,
)

from .factories import ParcelFactory, PointOfDiversionFactory, RechargeSiteFactory

pytestmark = pytest.mark.django_db

PT = ZoneInfo("America/Los_Angeles")

RECORD = {
    "diverter_name": "Alder Farms",
    "facility_name": "North pumps",
    "waterbody": "Butte Creek",
    "county": "Butte",
    "started_at": "2026-01-03T19:53:00-08:00",
    "ended_at": "2026-01-10T01:00",
    "notice_agency": "Alder Flood District",
    "max_inundated_acres": 120.5,
    "gsas": "Alder GSA",
    "points": [
        {"name": "Pump 1", "latitude": 39.5, "longitude": -121.8},
        {"name": "Pump 2", "latitude": 39.501, "longitude": -121.801},
    ],
    "parcels": ["021-060-005-000", {"apn": "021-060-006-000"}],
    "estimates": [
        {"as_of": "2026-01-04", "acre_feet": 40},
        {"as_of": "2026-01-10", "acre_feet": 210.25, "note": "at the end"},
    ],
}


@pytest.fixture(autouse=True)
def site_zone(settings):
    settings.TIME_ZONE = "America/Los_Angeles"


def record(**changes):
    found = copy.deepcopy(RECORD)
    for name, value in changes.items():
        if value is None:
            found.pop(name, None)
        else:
            found[name] = value
    return found


@pytest.fixture
def load(tmp_path, capsys):
    """Run the command on ``data``; returns ``(exit code, the JSON object)``."""

    def run(data, *args):
        path = tmp_path / "flood.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        capsys.readouterr()
        try:
            call_command("import_flood_recharge", str(path), "--json", *args)
            code = 0
        except CommandError as exc:
            code = exc.returncode
        return code, json.loads(capsys.readouterr().out)

    return run


def counts(found, *names):
    return tuple(found["counts"][name] for name in names)


def saved():
    return tuple(
        model.objects.count()
        for model in (
            FloodRechargeDiversion, FloodRechargePoint,
            FloodRechargeParcel, FloodRechargeEstimate,
        )
    )


def reasons(found, name):
    return " | ".join(item["reason"] or "" for item in found[name])


# -- new and identical ----------------------------------------------------------


def test_a_new_record_is_saved_with_its_parts_and_credits_nothing(load):
    code, found = load({"records": [record()]})

    assert (code, counts(found, "new", "refused", "unclear")) == (0, (7, 0, 0))
    assert saved() == (1, 2, 2, 2)
    one = FloodRechargeDiversion.objects.get()
    assert one.started_at == dt.datetime(2026, 1, 3, 19, 53, tzinfo=PT)
    assert one.ended_at == dt.datetime(2026, 1, 10, 1, 0, tzinfo=PT)
    assert one.max_inundated_acres == D("120.50")
    point = one.points.get(name="Pump 1")
    assert (point.location.y, point.location.x) == (39.5, -121.8)
    assert one.estimates.get(as_of=dt.date(2026, 1, 10)).acre_feet == D("210.2500")
    assert not ParcelLedger.objects.exists()
    assert not AccountCredit.objects.exists()
    assert not AllocationCarryover.objects.exists()


@pytest.mark.parametrize("shape", [lambda r: r, lambda r: [r], lambda r: {"records": [r]}])
def test_the_same_file_twice_writes_nothing(load, shape):
    load(shape(record()))

    code, found = load(shape(record()))

    assert (code, counts(found, "new", "changed", "unchanged")) == (0, (0, 0, 7))
    assert saved() == (1, 2, 2, 2)


def test_a_dry_run_writes_nothing_and_counts_as_the_import(load):
    code, found = load(record(), "--dry-run")

    assert (code, found["dry_run"], found["counts"]["new"]) == (0, True, 7)
    assert saved() == (0, 0, 0, 0)


def test_seconds_are_dropped_so_an_edit_on_the_page_makes_no_duplicate(load):
    data = record(started_at="2026-01-03T19:53:41-08:00", ended_at="2026-01-10T01:00:12-08:00")
    load(data)
    one = FloodRechargeDiversion.objects.get()
    assert (one.started_at.second, one.ended_at.second) == (0, 0)

    code, found = load(data)

    assert (code, counts(found, "new", "changed")) == (0, (0, 0))


def test_the_key_ignores_capitals_and_spaces(load):
    load(record())

    code, found = load(record(diverter_name=" ALDER farms ", waterbody="butte creek"))

    assert (code, counts(found, "new", "changed")) == (0, (0, 0))


# -- changes --------------------------------------------------------------------


def test_a_changed_record_value_waits_and_is_saved_when_accepted(load):
    load(record())
    changed = record(county="Glenn")

    code, found = load(changed)
    assert (code, counts(found, "changed", "changes_saved")) == (3, (1, 0))
    assert FloodRechargeDiversion.objects.get().county == "Butte"

    code, found = load(changed, "--accept-changes")
    assert (code, counts(found, "changed", "changes_saved")) == (0, (1, 1))
    one = FloodRechargeDiversion.objects.get()
    assert one.county == "Glenn"
    assert one.events.order_by("pgh_id").last().pgh_context.metadata["note"] \
        == "From the file flood.json: county Butte became Glenn."


def test_a_blank_null_or_absent_value_never_clears(load):
    load(record())
    thin = record(facility_name="", county=None, gsas="NA", max_inundated_acres=None)
    thin["ended_at"] = None
    thin["notes"] = None

    code, found = load(thin)

    assert (code, counts(found, "changed", "new")) == (0, (0, 0))
    one = FloodRechargeDiversion.objects.get()
    assert (one.facility_name, one.county, one.gsas) == ("North pumps", "Butte", "Alder GSA")
    assert one.ended_at is not None


def test_a_revised_estimate_is_a_correction_saved_only_when_accepted(load):
    load(record())
    revised = record()
    revised["estimates"][1]["acre_feet"] = 230

    code, found = load(revised)
    assert (code, counts(found, "changed", "changes_saved")) == (3, (1, 0))
    assert found["changed"][0]["old"]["acre_feet"] == "210.25"
    assert FloodRechargeEstimate.objects.count() == 2

    code, found = load(revised, "--accept-changes")
    assert (code, counts(found, "changes_saved")) == (0, (1,))
    new = FloodRechargeEstimate.objects.current().get(as_of=dt.date(2026, 1, 10))
    assert new.acre_feet == D("230")
    assert new.change_reason == "From the file flood.json: 210.25 AF became 230 AF."
    assert new.replaces.acre_feet == D("210.25")

    # The old file again: the figure was replaced, so the site's own stands.
    code, found = load(record())
    assert (code, counts(found, "changed", "kept", "new")) == (0, (0, 1, 0))


def test_a_record_change_and_an_estimate_correction_are_saved_together(load):
    load(record())
    both = record(county="Glenn")
    both["estimates"][0]["acre_feet"] = 41

    code, found = load(both, "--accept-changes")

    assert (code, counts(found, "changed", "changes_saved")) == (0, (2, 2))
    assert FloodRechargeDiversion.objects.get().county == "Glenn"
    assert FloodRechargeEstimate.objects.current().get(as_of=dt.date(2026, 1, 4)).acre_feet == D("41")


def test_a_voided_estimate_with_the_files_figure_is_kept(load, django_user_model):
    load(record())
    user = django_user_model.objects.create_user(username="c", email="c@example.org", password="x")
    row = FloodRechargeEstimate.objects.get(as_of=dt.date(2026, 1, 4))
    corrections.void(row, user=user, reason="typed on the wrong record")

    code, found = load(record())

    assert (code, counts(found, "new", "kept")) == (0, (0, 1))
    assert FloodRechargeEstimate.objects.current().count() == 1


def test_an_estimate_a_person_corrected_or_moved_is_kept(load, django_user_model):
    load(record())
    user = django_user_model.objects.create_user(username="c", email="c@example.org", password="x")
    first = FloodRechargeEstimate.objects.get(as_of=dt.date(2026, 1, 4))
    second = FloodRechargeEstimate.objects.get(as_of=dt.date(2026, 1, 10))
    corrections.correct(first, user=user, reason="read the gauge again", changes={"acre_feet": D("44")})
    corrections.correct(
        second, user=user, reason="estimated a day earlier", changes={"as_of": dt.date(2026, 1, 9)}
    )
    revised = record()
    revised["estimates"] = [
        {"as_of": "2026-01-04", "acre_feet": 45}, {"as_of": "2026-01-10", "acre_feet": 215},
    ]

    code, found = load(revised, "--accept-changes")

    assert (code, counts(found, "new", "changed", "kept")) == (0, (0, 0, 2))
    assert "moved" in reasons(found, "kept") and "corrected" in reasons(found, "kept")


def test_two_estimates_of_one_date_in_the_file_are_unclear(load):
    data = record()
    data["estimates"] = [
        {"as_of": "2026-01-04", "acre_feet": 40}, {"as_of": "2026-01-04", "acre_feet": 41},
    ]

    code, found = load(data)

    assert (code, counts(found, "unclear", "new")) == (1, (2, 5))
    assert not FloodRechargeEstimate.objects.exists()


def test_an_estimate_between_the_files_dates_that_no_row_has_is_missing(load):
    data = record()
    data["estimates"].insert(1, {"as_of": "2026-01-07", "acre_feet": 100})
    load(data)

    code, found = load(record())

    assert (code, counts(found, "missing")) == (0, (1,))
    assert "2026-01-07" in found["missing"][0]["record"]
    assert FloodRechargeEstimate.objects.current().count() == 3


def test_a_part_left_out_of_the_file_is_not_missing(load):
    load(record())

    code, found = load(record(points=[], parcels=[], estimates=[]))

    assert (code, counts(found, "missing", "changed", "unchanged")) == (0, (0, 0, 1))


def test_a_new_part_on_a_record_on_file_is_saved_without_accepting(load):
    load(record())
    more = record()
    more["points"].append({"name": "Pump 3", "latitude": 39.502, "longitude": -121.802})
    more["parcels"].append("021-060-007-000")
    more["estimates"].append({"as_of": "2026-01-11", "acre_feet": 220})

    code, found = load(more)

    assert (code, counts(found, "new")) == (0, (3,))
    assert saved() == (1, 3, 3, 3)


def test_a_point_moved_over_a_metre_is_a_change_and_under_is_not(load):
    load(record())
    near = record()
    near["points"][0]["latitude"] = 39.500004
    assert load(near)[1]["counts"]["changed"] == 0

    far = record()
    far["points"][0]["latitude"] = 39.5001
    code, found = load(far, "--accept-changes")

    assert (code, counts(found, "changed", "changes_saved")) == (0, (1, 1))
    assert FloodRechargePoint.objects.get(name="Pump 1").location.y == 39.5001


def test_an_accepted_longitude_is_one_history_entry_with_both_values_and_the_file(load):
    load(record())
    moved = record()
    moved["points"][0]["longitude"] = -121.85

    code, found = load(moved, "--accept-changes")

    assert (code, counts(found, "changed", "changes_saved")) == (0, (1, 1))
    changed, added = changes_for(FloodRechargePoint.objects.get(name="Pump 1"))
    assert added.action == "added"
    assert [(c.name, c.before, c.after) for c in changed.changes] == [("Longitude", "-121.8", "-121.85")]
    assert "flood.json" in changed.note


def test_the_point_name_ignores_capitals(load):
    load(record())
    data = record()
    data["points"][0]["name"] = "PUMP 1"

    code, found = load(data)

    assert (code, counts(found, "new", "changed")) == (0, (0, 0))


# -- names on file --------------------------------------------------------------


def test_names_on_file_are_linked(load):
    site = RechargeSiteFactory(name="Alder Basin")
    pod = PointOfDiversionFactory(name="Alder Intake")
    parcel = ParcelFactory(parcel_number="UA-7")
    data = record(recharge_site="alder basin")
    data["points"][0]["point_of_diversion"] = "Alder Intake"
    data["parcels"][0] = {"apn": "021-060-005-000", "parcel": "UA-7"}

    code, _ = load(data)

    assert code == 0
    one = FloodRechargeDiversion.objects.get()
    assert one.recharge_site == site
    assert one.points.get(name="Pump 1").point_of_diversion == pod
    assert one.parcels.get(apn="021-060-005-000").parcel == parcel


def test_an_apn_is_not_linked_to_a_parcel_by_itself(load):
    ParcelFactory(parcel_number="021-060-005-000")

    load(record())

    assert FloodRechargeParcel.objects.get(apn="021-060-005-000").parcel is None


def test_a_name_not_on_file_is_refused(load):
    data = record()
    data["points"][0]["point_of_diversion"] = "No Such Intake"
    data["parcels"][0] = {"apn": "021-060-005-000", "parcel": "UA-99"}

    code, found = load(data)

    assert (code, counts(found, "refused", "new")) == (1, (2, 5))
    assert "No Such Intake" in reasons(found, "refused")
    assert "UA-99" in reasons(found, "refused")

    code, found = load(record(recharge_site="No Such Basin", diverter_name="Other"))
    assert (code, counts(found, "refused", "new")) == (1, (1, 0))
    assert "No Such Basin" in reasons(found, "refused")


# -- refusals -------------------------------------------------------------------


def test_one_bad_point_is_refused_alone(load):
    data = record()
    data["points"][0]["latitude"] = 95

    code, found = load(data)

    assert (code, counts(found, "refused", "new")) == (1, (1, 6))
    assert "Pump 1" in found["refused"][0]["record"]
    assert found["refused"][0]["rows"] == [1]
    assert saved() == (1, 1, 2, 2)


def test_rows_is_the_position_of_the_record(load):
    second = record(diverter_name="Birch Ranch", waterbody="")

    code, found = load([record(), second])

    assert (code, found["refused"][0]["rows"]) == (1, [2])


@pytest.mark.parametrize("changes", [
    {"ended_at": "2026-01-01T00:00"},
    {"max_inundated_acres": -1},
    {"notice_link": "not a link"},
    {"county": "x" * 101},
    {"county": 7},
    {"started_at": "2026-01-03"},
    {"started_at": "2026-03-08T02:30"},
    {"started_at": "2026-11-01T01:30"},
    {"started_at": "soon"},
    {"max_inundated_acres": True},
    {"max_inundated_acres": "NaN"},
    {"no_applicable_gsa": "yes"},
    {"no_applicable_gsa": True},
    {"waterbody": ""},
])
def test_a_bad_record_takes_all_its_parts_with_it(load, changes):
    code, found = load(record(**changes))

    assert (code, counts(found, "refused", "new")) == (1, (1, 0))
    assert "Its points, APNs and estimates were not saved." in found["refused"][0]["reason"]
    assert saved() == (0, 0, 0, 0)


def test_a_repeated_local_time_is_read_with_its_offset(load):
    code, _ = load(record(started_at="2025-11-02T01:30-07:00"))

    assert code == 0
    assert FloodRechargeDiversion.objects.get().started_at == dt.datetime(
        2025, 11, 2, 8, 30, tzinfo=dt.timezone.utc
    )


@pytest.mark.parametrize("figure", ["NaN", "Infinity", "-Infinity", "true", "0", "-2", "1e99"])
def test_an_estimate_that_is_no_amount_is_refused_alone(load, figure):
    text = json.dumps(record(estimates=[{"as_of": "2026-01-04", "acre_feet": 12345}]))

    code, found = load(text.replace("12345", figure))

    assert (code, counts(found, "refused", "new")) == (1, (1, 5))
    assert not FloodRechargeEstimate.objects.exists()


def test_a_figure_is_read_as_written(load):
    text = json.dumps(record(estimates=[{"as_of": "2026-01-04", "acre_feet": 12345}]))
    load(text.replace("12345", "0.1000"))

    assert FloodRechargeEstimate.objects.get().acre_feet == D("0.1")
    code, found = load(text.replace("12345", "0.1"))
    assert (code, found["counts"]["changed"]) == (0, 0)


# -- no GSA applies -------------------------------------------------------------


def test_accepting_no_gsa_applies_clears_the_gsas(load):
    load(record())
    none = record(no_applicable_gsa=True, gsas=None)

    code, found = load(none, "--accept-changes")

    assert (code, counts(found, "changed", "changes_saved")) == (0, (1, 1))
    assert set(found["changed"][0]["new"]) == {"no_applicable_gsa", "gsas"}
    one = FloodRechargeDiversion.objects.get()
    assert (one.no_applicable_gsa, one.gsas) == (True, "")


def test_gsas_on_a_record_that_says_none_applies_are_listed_and_parts_still_load(load):
    load(record(no_applicable_gsa=True, gsas=None))
    more = record()
    more["estimates"].append({"as_of": "2026-01-11", "acre_feet": 220})

    code, found = load(more)
    assert (code, counts(found, "new", "changed", "refused")) == (3, (1, 1, 0))
    assert set(found["changed"][0]["new"]) == {"no_applicable_gsa", "gsas"}
    assert FloodRechargeDiversion.objects.get().no_applicable_gsa is True
    assert FloodRechargeEstimate.objects.count() == 3

    code, found = load(more, "--accept-changes")
    assert (code, counts(found, "changes_saved")) == (0, (1,))
    one = FloodRechargeDiversion.objects.get()
    assert (one.no_applicable_gsa, one.gsas) == (False, "Alder GSA")


# -- voided and doubled records -------------------------------------------------


def test_a_voided_record_is_kept_and_nothing_under_it_is_saved(load, django_user_model):
    load(record())
    user = django_user_model.objects.create_user(username="c", email="c@example.org", password="x")
    corrections.void(FloodRechargeDiversion.objects.get(), user=user, reason="entered by mistake")
    more = record()
    more["parcels"].append("021-060-007-000")

    code, found = load(more)

    assert (code, counts(found, "kept", "new")) == (0, (1, 0))
    assert saved() == (1, 2, 2, 2)


def test_the_current_record_is_used_beside_a_voided_one(load, django_user_model):
    load(record())
    user = django_user_model.objects.create_user(username="c", email="c@example.org", password="x")
    old = FloodRechargeDiversion.objects.get()
    corrections.void(old, user=user, reason="entered by mistake")
    FloodRechargeDiversion.objects.create(
        diverter_name="Alder Farms", waterbody="Butte Creek",
        started_at=dt.datetime(2026, 1, 3, 19, 53, tzinfo=PT),
    )

    code, found = load(record(points=[], parcels=[], estimates=[]), "--accept-changes")

    assert (code, counts(found, "changed", "kept")) == (0, (1, 0))


def test_two_current_records_with_one_key_are_unclear(load):
    for _ in range(2):
        FloodRechargeDiversion.objects.create(
            diverter_name="Alder Farms", waterbody="Butte Creek",
            started_at=dt.datetime(2026, 1, 3, 19, 53, tzinfo=PT),
        )

    code, found = load(record())

    assert (code, counts(found, "unclear", "new")) == (1, (1, 0))
    assert not FloodRechargePoint.objects.exists()


def test_the_same_record_twice_in_a_file_is_repeated_and_two_that_differ_are_unclear(load):
    code, found = load([record(), record()])
    assert (code, counts(found, "new", "repeated")) == (0, (7, 1))

    code, found = load([record(county="Glenn"), record(county="Yuba")])
    assert (code, counts(found, "unclear", "changed")) == (1, (2, 0))


# -- what is never written, and the warnings ------------------------------------


def test_sent_times_files_and_unknown_keys_are_named_and_not_written(load):
    data = record(notice_sent_board_at="2026-01-04T08:00", files=["map.pdf"], facilty_name="Typo")
    data["points"][0]["lattitude"] = 1

    code, found = load(data)

    assert code == 0
    one = FloodRechargeDiversion.objects.get()
    assert one.notice_sent_board_at is None
    assert not one.files.exists()
    noted = " ".join(note["reason"] for note in found["notes"])
    for key in ("notice_sent_board_at", "files", "facilty_name", "points.lattitude"):
        assert f'"{key}"' in noted


def test_a_positive_longitude_is_saved_and_warned(load):
    data = record()
    data["points"][0]["longitude"] = 121.8

    code, found = load(data)

    assert code == 0
    assert FloodRechargePoint.objects.get(name="Pump 1").location.x == 121.8
    assert "positive" in found["notes"][0]["reason"]


def test_a_start_in_2029_is_saved_with_a_note(load):
    code, found = load(record(started_at="2029-01-03T10:00", ended_at=None, estimates=[]))

    assert code == 0
    assert "January 1, 2029" in found["notes"][0]["reason"]


# -- the printed report and whole-file failures ---------------------------------


def test_the_printed_report_names_what_was_made_and_changed(tmp_path, capsys):
    path = tmp_path / "flood.json"
    path.write_text(json.dumps(record()))
    call_command("import_flood_recharge", str(path))
    assert "1 flood recharge record, 2 points, 2 APNs and 2 estimates" in capsys.readouterr().out

    revised = record(county="Glenn")
    revised["estimates"][0]["acre_feet"] = 41
    path.write_text(json.dumps(revised))
    with pytest.raises(CommandError) as raised:
        call_command("import_flood_recharge", str(path))
    printed = capsys.readouterr().out
    assert raised.value.returncode == 3
    assert "county Butte -> county Glenn" in printed
    assert "40 AF -> 41 AF" in printed


@pytest.mark.parametrize("text", ["not json", "3", "[]", '{"records": 3}'])
def test_a_file_that_is_no_list_of_records_fails_whole(load, text):
    code, found = load(text)

    assert code == 1
    assert found["error"]


# -- an old file does not undo a change made on the site -------------------------


def _fails_to_return(load, data):
    """The old file, plain and accepting: nothing is added and nothing fails."""
    before = saved()
    for args in ((), ("--accept-changes",), ()):
        code, found = load(data, *args)
        assert (code, counts(found, "new", "changed", "refused")) == (0, (0, 0, 0))
    assert saved() == before
    return found


def test_a_removed_point_and_apn_are_not_added_again(load):
    load(record())
    FloodRechargePoint.objects.get(name="Pump 2").delete()
    FloodRechargeParcel.objects.get(apn="021-060-005-000").delete()
    data = record()
    data["points"][1]["name"] = " PUMP 2 "

    found = _fails_to_return(load, data)

    assert counts(found, "kept") == (2,)
    assert reasons(found, "kept").count("removed") == 2


def test_a_renamed_point_and_a_corrected_apn_are_kept_under_the_current_one(load):
    load(record())
    point = FloodRechargePoint.objects.get(name="Pump 2")
    point.name = "South pump"
    point.save()
    parcel = FloodRechargeParcel.objects.get(apn="021-060-005-000")
    parcel.apn = "021-060-055-000"
    parcel.save()

    found = _fails_to_return(load, record())

    assert counts(found, "kept") == (2,)
    assert "South pump" in reasons(found, "kept")
    assert "021-060-055-000" in reasons(found, "kept")


def test_a_name_a_current_row_holds_is_matched_as_usual(load):
    load(record())
    FloodRechargePoint.objects.get(name="Pump 2").delete()
    FloodRechargePoint.objects.create(
        diversion=FloodRechargeDiversion.objects.get(), name="Pump 2",
        location="SRID=4326;POINT(-121.801 39.501)",
    )

    code, found = load(record())

    assert (code, counts(found, "kept", "new", "unchanged")) == (0, (0, 0, 7))


def test_a_point_removed_from_one_record_is_new_on_another(load):
    load(record())
    FloodRechargePoint.objects.get(name="Pump 2").delete()

    code, found = load(record(diverter_name="Birch Ranch"))

    assert (code, counts(found, "new", "kept")) == (0, (7, 0))


@pytest.mark.parametrize("field, value", [
    ("diverter_name", "Alder Ranch"),
    ("waterbody", "Little Butte Creek"),
    ("started_at", dt.datetime(2025, 1, 3, 19, 53, tzinfo=PT)),
])
def test_a_record_whose_key_a_person_changed_is_not_made_again(load, field, value):
    load(record())
    one = FloodRechargeDiversion.objects.get()
    setattr(one, field, value)
    one.save()
    more = record(diverter_name=" ALDER FARMS ")
    more["parcels"].append("021-060-007-000")

    found = _fails_to_return(load, more)

    assert counts(found, "kept", "unchanged") == (1, 0)
    reason = found["kept"][0]["reason"]
    assert one.diverter_name in reason and one.waterbody in reason
    assert f"{one.started_at.astimezone(PT):%Y-%m-%d %H:%M}" in reason
    assert "Its points, APNs and estimates were not saved." in reason


def test_a_current_record_with_the_files_key_is_used_before_the_history(load):
    load(record())
    one = FloodRechargeDiversion.objects.get()
    one.diverter_name = "Alder Ranch"
    one.save()
    FloodRechargeDiversion.objects.create(
        diverter_name="Alder Farms", waterbody="Butte Creek",
        started_at=dt.datetime(2026, 1, 3, 19, 53, tzinfo=PT),
    )
    keys = ("diverter_name", "waterbody", "started_at", "points", "parcels", "estimates")

    code, found = load({key: record()[key] for key in keys})

    assert (code, counts(found, "kept", "new")) == (0, (0, 6))


# -- a point given by its point of diversion -------------------------------------


def test_a_new_point_takes_its_place_and_name_from_its_point_of_diversion(load):
    pod = PointOfDiversionFactory(name="Alder Intake")
    data = record(points=[{"point_of_diversion": "alder intake"}])

    code, found = load(data)

    assert (code, counts(found, "new", "refused")) == (0, (6, 0))
    point = FloodRechargePoint.objects.get()
    assert (point.name, point.point_of_diversion) == ("Alder Intake", pod)
    assert (point.location.x, point.location.y) == (pod.location.x, pod.location.y)

    pod.location = "SRID=4326;POINT(-121.5 39.9)"
    pod.save()
    code, found = load(data)
    assert (code, counts(found, "new", "changed", "unchanged")) == (0, (0, 0, 6))


@pytest.mark.parametrize("given", [{"latitude": 39.5}, {"longitude": -121.8}])
def test_one_coordinate_without_the_other_is_refused(load, given):
    PointOfDiversionFactory(name="Alder Intake")

    code, found = load(record(points=[{"name": "P", "point_of_diversion": "Alder Intake", **given}]))

    assert (code, counts(found, "refused")) == (1, (1,))
    assert not FloodRechargePoint.objects.exists()


# -- a note is not a figure -----------------------------------------------------


def _person(django_user_model):
    return django_user_model.objects.create_user(username="c", email="c@example.org", password="x")


def test_a_voided_estimate_stays_voided_when_only_the_note_differs(load, django_user_model):
    load(record())
    row = FloodRechargeEstimate.objects.get(as_of=dt.date(2026, 1, 4))
    corrections.void(row, user=_person(django_user_model), reason="typed on the wrong record")
    noted = record()
    noted["estimates"][0]["note"] = "first look"

    code, found = load(noted, "--accept-changes")

    assert (code, counts(found, "new", "changed", "kept")) == (0, (0, 0, 1))


def test_another_note_on_a_current_estimate_is_still_a_change(load):
    load(record())
    noted = record()
    noted["estimates"][0]["note"] = "first look"

    code, found = load(noted)

    assert (code, counts(found, "changed")) == (3, (1,))


# -- a new row that shares a name a current row once had ------------------------


def _renamed_and_back(row, field, other):
    first = getattr(row, field)
    for value in (other, first):
        setattr(row, field, value)
        row.save()


def test_a_new_point_and_apn_whose_name_a_matched_row_once_had_are_unclear(load):
    load(record())
    _renamed_and_back(FloodRechargePoint.objects.get(name="Pump 1"), "name", "Pump 3")
    _renamed_and_back(
        FloodRechargeParcel.objects.get(apn="021-060-005-000"), "apn", "021-060-009-000"
    )
    more = record()
    more["points"].append({"name": "Pump 3", "latitude": 39.502, "longitude": -121.802})
    more["parcels"].append("021-060-009-000")

    code, found = load(more)

    assert (code, counts(found, "unclear", "kept", "new")) == (1, (2, 0, 0))
    said = reasons(found, "unclear")
    assert "Pump 1" in said and "021-060-005-000" in said and "record's page" in said


def test_a_new_record_whose_key_a_matched_record_once_had_is_unclear(load):
    load(record(waterbody="Little Butte Creek"))
    one = FloodRechargeDiversion.objects.get()
    one.waterbody = "Butte Creek"
    one.save()

    code, found = load([record(), record(waterbody="Little Butte Creek")])

    assert (code, counts(found, "unclear", "kept", "new")) == (1, (1, 0, 0))
    said = reasons(found, "unclear")
    assert "Flood Diversions page" in said
    assert "Its points, APNs and estimates were not saved." in said


def test_a_kept_record_says_where_to_add_another_diversion(load):
    load(record(waterbody="Little Butte Creek"))
    one = FloodRechargeDiversion.objects.get()
    one.waterbody = "Butte Creek"
    one.save()

    code, found = load(record(waterbody="Little Butte Creek"))

    assert (code, counts(found, "kept")) == (0, (1,))
    assert "Flood Diversions page" in reasons(found, "kept")


# -- the longitude of the point as it stands ------------------------------------


def test_a_point_placed_by_its_point_of_diversion_is_warned_about(load):
    PointOfDiversionFactory(name="East Intake", location="SRID=4326;POINT(121.8 39.5)")
    data = record(points=[{"point_of_diversion": "East Intake"}])

    for _ in range(2):
        code, found = load(data)
        assert code == 0
        assert "positive" in found["notes"][0]["reason"]


def test_a_point_on_file_with_a_positive_longitude_is_warned_about(load):
    load(record())
    FloodRechargePoint.objects.filter(name="Pump 1").update(location="SRID=4326;POINT(121.8 39.5)")
    data = record(points=[{"name": "Pump 1"}])

    code, found = load(data)

    assert code == 0
    assert "positive" in found["notes"][0]["reason"]


def test_a_change_that_drops_the_minus_sign_is_warned_about_before_it_is_accepted(load):
    load(record())
    data = record()
    data["points"][0]["longitude"] = 121.8

    code, found = load(data)

    assert (code, counts(found, "changed")) == (3, (1,))
    assert "positive" in found["notes"][0]["reason"]
    assert FloodRechargePoint.objects.get(name="Pump 1").location.x == -121.8


# -- one bad value refuses only its own record or part --------------------------


@pytest.mark.parametrize("text", [
    '"started_at": "0001-01-01T00:00Z"',
    '"started_at": "9999-12-31T23:59Z"',
    '"started_at": "2026-02-01T10:00", "max_inundated_acres": 1e9999999999999999999',
    '"started_at": "2026-02-01T10:00", "max_inundated_acres": 99999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999999',
    '"started_at": "2026-02-01T10:00", "county": "\\ud800"',
    '"started_at": "\\ud800"',
], ids=["year-1", "year-9999", "huge-exponent", "huge-integer", "surrogate-text", "surrogate-time"])
def test_a_value_that_cannot_be_read_refuses_only_its_record(load, text):
    bad = '{"diverter_name": "Birch Ranch", "waterbody": "Butte Creek", ' + text + "}"

    code, found = load('{"records": [' + bad + ", " + json.dumps(record()) + "]}")

    assert (code, counts(found, "refused", "new")) == (1, (1, 7))
    assert found["refused"][0]["rows"] == [1]


@pytest.mark.parametrize("part", [
    {"parcels": [{"apn": "n1", "parcel": "a\x00b"}]},
    {"parcels": ["a\x00b"]},
    {"points": [{"name": "\ud800", "latitude": 1, "longitude": -1}]},
    {"estimates": [{"as_of": "2026-01-04", "acre_feet": 1, "note": "a\x00"}]},
])
def test_a_value_that_cannot_be_saved_refuses_only_its_part(load, part):
    data = record(points=[], parcels=[], estimates=[])
    data.update(part)

    code, found = load(data)

    assert (code, counts(found, "refused", "new")) == (1, (1, 1))


def test_an_unread_key_with_such_a_character_does_not_stop_the_report(tmp_path, capsys):
    path = tmp_path / "flood.json"
    path.write_text(json.dumps({**record(), "bad\ud800\x00": 1}))

    call_command("import_flood_recharge", str(path))

    assert "bad" in capsys.readouterr().out


def test_a_number_with_an_underscore_is_not_a_number(load):
    code, found = load(record(max_inundated_acres="1_000"))

    assert (code, counts(found, "refused", "new")) == (1, (1, 0))


def test_the_same_figures_written_two_ways_are_repeated(load):
    text = json.dumps(record())

    code, found = load(f"[{text}, {text.replace('39.5,', '39.50,').replace('120.5', '120.50')}]")

    assert (code, counts(found, "repeated", "new", "unclear")) == (0, (1, 7, 0))


def test_a_key_given_twice_in_one_object_refuses_the_file(load):
    text = json.dumps(record()).replace('"county": "Butte"', '"county": "Butte", "county": "Yuba"')

    code, found = load(text)

    assert code == 1
    assert "county" in found["error"]
    assert saved() == (0, 0, 0, 0)


# -- an overlapping record with another start -----------------------------------


@pytest.mark.parametrize("ended, started, noted", [
    ("2026-01-10T01:00", "2026-01-05T08:00", True),
    (None, "2026-03-01T08:00", True),
    ("2026-01-10T01:00", "2026-01-12T08:00", False),
])
def test_a_new_record_that_overlaps_one_on_file_is_saved_with_a_note(load, ended, started, noted):
    load(record(ended_at=ended, points=[], parcels=[], estimates=[]))
    other = record(
        diverter_name="alder  farms", started_at=started, ended_at=None,
        points=[], parcels=[], estimates=[],
    )

    code, found = load(other)

    assert (code, counts(found, "new")) == (0, (1,))
    said = " ".join(note["reason"] for note in found["notes"])
    assert ("2026-01-03 19:53" in said) is noted
    assert load(other)[1]["notes"] == []


# -- unread keys on every record ------------------------------------------------


def test_unread_keys_are_named_for_a_record_that_is_not_saved(load, django_user_model):
    bad = record(waterbody=None)
    bad["water_body"] = "Butte Creek"
    code, found = load(bad)
    assert '"water_body"' in " ".join(n["reason"] for n in found["notes"])

    load(record())
    corrections.void(
        FloodRechargeDiversion.objects.get(), user=_person(django_user_model),
        reason="entered by mistake",
    )
    code, found = load(record(estimtes=[]))
    assert '"estimtes"' in " ".join(n["reason"] for n in found["notes"])


def test_a_record_that_differs_by_an_unread_key_is_not_repeated(load):
    code, found = load([record(), record(estimtes=[1])])

    assert (code, counts(found, "repeated", "unclear")) == (1, (0, 2))
    assert '"estimtes"' in " ".join(n["reason"] for n in found["notes"])


# -- names, however they are spelled --------------------------------------------


def test_names_match_after_composing_and_single_spacing(load):
    site = RechargeSiteFactory(name="Caf\u00e9  Basin")
    pod = PointOfDiversionFactory(name="Alder   Intake")
    first = record(diverter_name="Pe\u00f1a  Farms", recharge_site="Cafe\u0301 Basin")
    first["points"][0].update(name="Pump  1", point_of_diversion="Alder Intake")
    assert load(first)[0] == 0
    one = FloodRechargeDiversion.objects.get()
    assert (one.diverter_name, one.recharge_site) == ("Pe\u00f1a  Farms", site)
    assert one.points.get(name="Pump  1").point_of_diversion == pod

    again = copy.deepcopy(first)
    again["diverter_name"] = "Pen\u0303a Farms"
    again["points"][0]["name"] = "pump 1"
    code, found = load(again)

    assert (code, counts(found, "new", "changed", "kept")) == (0, (0, 0, 0))


def test_a_voided_record_says_its_parts_were_not_saved(load, django_user_model):
    load(record())
    corrections.void(
        FloodRechargeDiversion.objects.get(), user=_person(django_user_model),
        reason="entered by mistake",
    )

    code, found = load(record())

    assert (code, counts(found, "kept", "new")) == (0, (1, 0))
    assert "Its points, APNs and estimates were not saved." in reasons(found, "kept")


def test_a_point_given_by_its_point_of_diversion_matches_the_linked_point_first(load):
    PointOfDiversionFactory(name="Alder Intake")
    data = record()
    data["points"][0]["point_of_diversion"] = "Alder Intake"
    load(data)

    code, found = load(record(points=[{"point_of_diversion": "Alder Intake"}]))

    assert (code, counts(found, "new", "changed", "kept", "refused")) == (0, (0, 0, 0, 0))
    assert FloodRechargePoint.objects.count() == 2


def test_two_rows_for_one_linked_point_are_unclear(load):
    PointOfDiversionFactory(name="Alder Intake")
    data = record()
    data["points"][0]["point_of_diversion"] = "Alder Intake"
    load(data)
    data["points"] = [data["points"][0], {"point_of_diversion": "Alder Intake"}]

    code, found = load(data)

    assert (code, counts(found, "unclear", "new")) == (1, (2, 0))


# -- queries --------------------------------------------------------------------


def test_the_queries_of_a_second_run_do_not_grow_with_the_points(load, django_assert_num_queries):
    def data(name, size):
        return record(diverter_name=name, points=[
            {"name": f"P{n}", "latitude": 39 + n / 1000, "longitude": -121.8} for n in range(size)
        ])

    small, large = data("Small", 2), data("Large", 40)
    load(small)
    load(large)
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as two:
        load(small)
    with django_assert_num_queries(len(two)):
        load(large)


# -- the name, then the change history, then the link ---------------------------


def _intake_pair(load):
    """A file with a row that gives only its point of diversion and a named one."""
    PointOfDiversionFactory(name="Alder Intake")
    data = record(points=[
        {"point_of_diversion": "Alder Intake"},
        {"name": "Pump 1", "latitude": 39.5, "longitude": -121.8,
         "point_of_diversion": "Alder Intake"},
    ])
    assert load(data)[0] == 0
    return data


def _each_of_three(load, data, expected):
    for args in ((), (), ("--accept-changes",)):
        code, found = load(data, *args)
        assert (code, counts(found, "new", "changed", "unclear", "kept")) == expected


def test_a_row_by_point_of_diversion_and_a_named_one_load_the_same_every_time(load):
    data = _intake_pair(load)

    _each_of_three(load, data, (0, (0, 0, 0, 0)))


def test_a_second_pump_added_at_the_point_of_diversion_leaves_the_file_quiet(load):
    data = _intake_pair(load)
    point = FloodRechargePoint.objects.get(name="Pump 1")
    FloodRechargePoint.objects.create(
        diversion=point.diversion, name="Pump 9", location=point.location,
        point_of_diversion=point.point_of_diversion,
    )

    _each_of_three(load, data, (0, (0, 0, 0, 0)))


def test_a_removed_point_named_for_its_point_of_diversion_is_kept(load):
    data = _intake_pair(load)
    FloodRechargePoint.objects.get(name="Alder Intake").delete()

    _each_of_three(load, data, (0, (0, 0, 0, 1)))
    assert FloodRechargePoint.objects.count() == 1


def test_the_name_is_matched_before_the_link(load):
    pod = PointOfDiversionFactory(name="Alder Intake")
    data = record()
    data["points"][0]["point_of_diversion"] = "Alder Intake"
    load(data)
    FloodRechargePoint.objects.create(
        diversion=FloodRechargeDiversion.objects.get(), name="Alder Intake", location=pod.location
    )
    alone = record(points=[{"point_of_diversion": "Alder Intake"}])

    for args in ((), (), ("--accept-changes",)):
        code, found = load(alone, *args)
        # The point of that name has no link yet, so the link is a listed change on it.
        assert counts(found, "new", "unclear", "kept") == (0, 0, 0)
        assert all(c["record"].endswith("point Alder Intake") for c in found["changed"])
    one = FloodRechargeDiversion.objects.get()
    assert one.points.get(name="Alder Intake").point_of_diversion == pod
    assert one.points.get(name="Pump 1").location.y == 39.5


def test_a_link_two_points_share_is_unclear(load):
    pod = PointOfDiversionFactory(name="Alder Intake")
    data = record()
    for point in data["points"]:
        point["point_of_diversion"] = "Alder Intake"
    load(data)

    code, found = load(record(points=[{"point_of_diversion": "Alder Intake"}]))

    assert (code, counts(found, "new", "changed", "unclear")) == (1, (0, 0, 1))
    assert FloodRechargePoint.objects.filter(point_of_diversion=pod).count() == 2


# -- an overlap is judged after the accepted changes ----------------------------


def _bare(**changes):
    return record(points=[], parcels=[], estimates=[], **changes)


@pytest.mark.parametrize("args, noted", [
    (("--accept-changes",), False),
    (("--accept-changes", "--dry-run"), False),
    ((), True),
])
def test_an_end_the_file_gives_is_counted_once_accepted(load, args, noted):
    load(_bare(ended_at=None))
    later = _bare(started_at="2026-02-10T08:00", ended_at=None)

    _, found = load([_bare(), later], *args)

    assert any("overlap" in note["reason"] for note in found["notes"]) is noted


def test_a_start_at_the_minute_another_ends_does_not_overlap(load):
    load(_bare())

    code, found = load(_bare(started_at="2026-01-10T01:00", ended_at=None))

    assert (code, counts(found, "new"), found["notes"]) == (0, (1,), [])


# -- the same text composed or decomposed ---------------------------------------


@pytest.mark.parametrize("first, again", [
    ("Pe\u00f1a pumps", "Pen\u0303a pumps"), ("Pen\u0303a pumps", "Pe\u00f1a pumps"),
])
def test_text_composed_or_decomposed_is_the_same_text(load, first, again):
    def data(text):
        found = record(facility_name=text, notes=text)
        found["estimates"][0]["note"] = text
        return found

    load(data(first))

    code, found = load(data(again))
    assert (code, counts(found, "changed", "new")) == (0, (0, 0))
    code, found = load([data(first), data(again)])
    assert (code, counts(found, "repeated", "unclear")) == (0, (1, 0))
    assert FloodRechargeDiversion.objects.get().facility_name == first


def test_a_new_figure_does_not_list_a_note_that_only_recomposed(load):
    first = record()
    first["estimates"][0]["note"] = "Pe\u00f1a"
    load(first)
    revised = record()
    revised["estimates"][0].update(note="Pen\u0303a", acre_feet=41)

    code, found = load(revised)

    assert code == 3
    assert found["changed"][0]["new_text"] == "41 AF"
