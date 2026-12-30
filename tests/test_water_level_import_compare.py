# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a water level file: a revised depth is listed, saved only
when accepted, and two measurements of one day stay two.

Expected figures are written as literals from each file.
"""
import datetime as dt
import re
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounting.models import ReportingPeriod
from core import corrections, pending_imports
from measurements.models import WaterMeasurement
from standards.models import ObservedProperty
from tests.factories import WellFactory
from tests.import_flow import import_and_read, token_of
from wells import water_level_import

pytestmark = pytest.mark.django_db

MAPPING = {"well": "WELL_NAME", "date": "MSMT_DATE", "depth": "GSE_GWE", "reason": "WLM_QA_DESC"}
FIELDS = {f"map:{field}": column for field, column in MAPPING.items()}
DAY = dt.date(2031, 3, 5)
CASING = "Can't get tape in casing"


def rows_of(*levels):
    """``(date text, depth)`` or ``(date text, "", reason)`` for Well Seven."""
    return [
        {
            "WELL_NAME": "Well Seven", "MSMT_DATE": level[0], "GSE_GWE": level[1],
            "WLM_QA_DESC": level[2] if len(level) > 2 else "",
        }
        for level in levels
    ]


def csv_of(*levels):
    rows = rows_of(*levels)
    lines = [",".join(rows[0])] + [",".join(row.values()) for row in rows]
    return "\n".join(lines) + "\n"


@pytest.fixture
def well(db):
    ObservedProperty.objects.get_or_create(
        key="groundwater_level_depth", defaults={"name": "Depth to groundwater"}
    )
    return WellFactory(name="Well Seven")


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(
        username="hydro", email="hydro@example.com", password="x-testpass-1",
    )


@pytest.fixture
def client_in(person):
    client = Client()
    client.force_login(person)
    return client


def _preview(client, text, **extra):
    upload = SimpleUploadedFile("levels.csv", text.encode(), content_type="text/csv")
    return client.post(
        reverse("wells:water_level_import_preview"), {"file": upload, **extra},
        HTTP_HX_REQUEST="true",
    )


def _press_import(client, preview, **data):
    return import_and_read(
        client, reverse("wells:water_level_import_commit"), token_of(preview), {**FIELDS, **data},
    )


def _run(client, *levels, accept=False):
    preview = _preview(client, csv_of(*levels))
    data = {"accept_changes": _value_of(preview)} if accept else {}
    return _press_import(client, preview, **data)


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


def _plan(*levels, **kwargs):
    return water_level_import.plan_rows(rows_of(*levels), MAPPING, **kwargs)


def _compare(*levels):
    return _plan(*levels)["comparison"]


def _level(well, depth="85.2", *, hour=12, day=DAY, reason=""):
    return WaterMeasurement.objects.create(
        name="Well Seven depth to water", measurement_type="groundwater_level",
        observed_property=ObservedProperty.objects.get(key="groundwater_level_depth"),
        value=Decimal(depth) if depth else None, no_measurement_reason=reason, unit="ft",
        measurement_date=timezone.make_aware(dt.datetime(day.year, day.month, day.day, hour, 0)),
        well=well, source="manual",
    )


def _current():
    return sorted(
        WaterMeasurement.objects.current().values_list("value", flat=True),
        key=lambda v: (v is not None, v or 0),
    )


def _finalize():
    ReportingPeriod.objects.create(
        name="WY 2031", start_date=dt.date(2030, 10, 1), end_date=dt.date(2031, 9, 30),
        is_finalized=True,
    )


# -- changed, unchanged, new -----------------------------------------------------------------


def test_a_revised_depth_is_listed_and_not_saved(well):
    _level(well)

    comparison = _compare(("2031-03-05", "86.2"))

    [change] = comparison.changed
    assert (change.old_text, change.new_text) == ("85.2 ft", "86.2 ft")
    assert comparison.exit_code() == 3
    assert _current() == [Decimal("85.2")]


def test_the_screen_saves_a_revised_depth_only_when_ticked(well, client_in):
    _level(well)

    done = _run(client_in, ("2031-03-05", "86.2"))

    assert done.context["compared"]["waiting"] == 1
    assert _current() == [Decimal("85.2")]

    done = _run(client_in, ("2031-03-05", "86.2"), accept=True)

    assert done.context["compared"]["changes_saved"] == 1
    assert _current() == [Decimal("86.2")]
    assert WaterMeasurement.objects.count() == 2
    new = WaterMeasurement.objects.current().get()
    assert new.change_reason == "From the file levels.csv: 85.2 ft became 86.2 ft."


def test_a_depth_read_on_a_visit_with_none_is_one_change(well, client_in):
    _level(well, "", reason=CASING)

    done = _run(client_in, ("2031-03-05", "86.2"), accept=True)

    assert done.context["compared"]["changes_saved"] == 1
    new = WaterMeasurement.objects.current().get()
    assert (new.value, new.no_measurement_reason) == (Decimal("86.2"), "")


def test_a_reason_that_replaces_a_depth_is_one_change(well):
    _level(well)

    [change] = _compare(("2031-03-05", "", CASING)).changed

    assert (change.old_text, change.new_text) == ("85.2 ft", CASING)


def test_two_times_on_one_day_are_two_levels(well):
    _level(well, hour=9)

    plan = _plan(("2031-03-05 14:00", "86.2"))

    assert len(plan["new"]) == 1
    assert plan["comparison"].changed == []


def test_a_row_without_a_time_revises_a_level_that_has_one(well):
    _level(well, hour=9)

    comparison = _compare(("2031-03-05", "86.2"))

    assert len(comparison.changed) == 1


def test_an_equal_depth_is_paired_first(well):
    _level(well, hour=9)
    _level(well, "90", hour=14)

    plan = _plan(("2031-03-05", "90"), ("2031-03-05", "86.2"))

    assert plan["comparison"].unchanged == 1
    [change] = plan["comparison"].changed
    assert (change.old_text, change.new_text) == ("85.2 ft", "86.2 ft")


def test_two_levels_a_row_could_revise_are_unclear(well):
    _level(well, hour=9)
    _level(well, "90", hour=14)

    comparison = _compare(("2031-03-05", "86.2"))

    assert [line["rows"] for line in comparison.entries("unclear")] == [[2]]
    assert comparison.changed == []
    assert comparison.exit_code() == 1


def test_two_rows_and_one_level_are_unclear(well):
    _level(well)

    plan = _plan(("2031-03-05", "86.2"), ("2031-03-05", "87.2"), accept_changes=True, dry_run=False)

    assert len(plan["comparison"].unclear) == 2
    assert plan["new"] == []


def test_an_identical_row_is_repeated_and_two_times_are_not(well):
    plan = _plan(("2031-03-05", "86.2"), ("2031-03-05", "86.2000"))

    assert (len(plan["new"]), plan["comparison"].repeated) == (1, 1)

    plan = _plan(("2031-03-05 09:00", "86.2"), ("2031-03-05 14:00", "86.2"))

    assert (len(plan["new"]), plan["comparison"].repeated) == (2, 0)


def test_a_row_with_no_time_beside_a_timed_row_of_the_same_depth_is_one_level(well):
    plan = _plan(("2031-03-05", "86.2"), ("2031-03-05 14:00", "86.2"))

    assert (len(plan["new"]), plan["duplicates"]) == (1, 1)


# -- finalized ----------------------------------------------------------------------------------


def test_a_closed_year_repeated_in_full_has_no_errors(well):
    _level(well)
    _finalize()

    plan = _plan(("2031-03-05", "85.2"))

    assert plan["errors"] == []
    assert plan["comparison"].unchanged == 1
    assert plan["comparison"].exit_code() == 0


def test_a_revised_and_a_new_level_in_a_closed_year_are_listed_and_never_saved(well, client_in):
    _level(well)
    _finalize()

    plan = _plan(("2031-03-05", "86.2"), ("2031-04-05", "70"))

    assert [line["rows"] for line in plan["comparison"].entries("finalized")] == [[2], [3]]
    assert plan["errors"] == []
    assert plan["new"] == []

    _run(client_in, ("2031-03-05", "86.2"), ("2031-04-05", "70"))

    assert _current() == [Decimal("85.2")]


# -- kept ----------------------------------------------------------------------------------------


def test_a_voided_level_is_not_added_again(well, person):
    corrections.void(_level(well), user=person, reason="typed on the wrong record")

    plan = _plan(("2031-03-05", "85.2"))

    assert len(plan["comparison"].kept) == 1
    assert plan["new"] == []


def test_a_voided_level_with_another_depth_does_not_hold_the_row_back(well, person):
    corrections.void(_level(well), user=person, reason="typed on the wrong record")

    assert len(_plan(("2031-03-05", "86.2"))["new"]) == 1


@pytest.mark.parametrize("figure", ["85.2", "90"])
def test_a_level_a_person_corrected_is_kept(well, person, figure):
    corrections.correct(
        _level(well), user=person, reason="read the sounder again", changes={"value": Decimal("86")},
    )

    plan = _plan(("2031-03-05", figure), accept_changes=True, dry_run=False)

    assert len(plan["comparison"].kept) == 1
    assert plan["comparison"].changed == []
    assert plan["new"] == []


def test_a_level_edited_on_the_record_itself_is_kept(well):
    record = _level(well)
    record.value = Decimal("86")
    record.save()

    comparison = _compare(("2031-03-05", "90"))

    assert len(comparison.kept) == 1
    assert comparison.changed == []


@pytest.mark.parametrize("figure", ["85.2", "90"])
def test_a_level_a_person_moved_to_another_day_is_not_added_again(well, person, figure):
    corrections.correct(
        _level(well), user=person, reason="the visit was a week later",
        changes={"measurement_date": dt.date(2031, 3, 12)},
    )

    plan = _plan(("2031-03-05", figure))

    assert len(plan["comparison"].kept) == 1
    assert plan["new"] == []


# -- refused, missing ------------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["NaN", "Infinity", "1e30"])
def test_a_depth_that_cannot_be_stored_is_a_row_error(well, word):
    plan = _plan(("2031-03-05", word), ("2031-04-05", "70"))

    assert [e["line"] for e in plan["errors"]] == [2]
    assert len(plan["new"]) == 1


def test_a_correction_the_database_refuses_leaves_the_others_saved(well, client_in, monkeypatch):
    _level(well)
    _level(well, "70", day=dt.date(2031, 4, 5))
    real = corrections.correct

    def refuse_march(record, **kwargs):
        if timezone.localtime(record.measurement_date).month == 3:
            raise DatabaseError("refused for the test")
        return real(record, **kwargs)

    monkeypatch.setattr(corrections, "correct", refuse_march)

    done = _run(
        client_in, ("2031-03-05", "86.2"), ("2031-04-05", "71"), ("2031-05-05", "60"), accept=True,
    )

    assert done.context["compared"]["changes_saved"] == 1
    assert done.context["error_count"] == 1
    assert _current() == [Decimal("60"), Decimal("71"), Decimal("85.2")]


def test_a_level_on_file_and_not_in_the_file_is_listed_missing(well):
    for day, depth in [(1, "80"), (10, "81"), (20, "82")]:
        _level(well, depth, day=dt.date(2031, 3, day))
    _level(well, "99", day=dt.date(2031, 5, 1))

    comparison = _compare(("2031-03-01", "80"), ("2031-03-20", "82"))

    [line] = comparison.entries("missing")
    assert line["old"]["value"] == "81"


def test_a_day_with_an_unreadable_row_is_not_listed_missing(well):
    for day, depth in [(1, "80"), (10, "81"), (20, "82")]:
        _level(well, depth, day=dt.date(2031, 3, day))

    comparison = _compare(("2031-03-01", "80"), ("2031-03-10", "x"), ("2031-03-20", "82"))

    assert comparison.missing == []


# -- the screen ----------------------------------------------------------------------------------


def test_the_preview_shows_both_figures_an_unticked_box_and_the_button(well, client_in):
    _level(well)

    preview = _preview(client_in, csv_of(("2031-03-05", "86.2")))

    cells = _cells(preview)
    assert "85.2 ft" in cells and "86.2 ft" in cells
    [box] = _accept_boxes(preview)
    assert "checked" not in box
    html = preview.content.decode()
    # not wording: the button's own label, which a file of changes only must still offer
    assert "Save changed figures" in html
    assert html.index('name="accept_changes"') < html.index("Save changed figures</button>")


def test_update_preview_keeps_the_tick_only_for_the_same_list(well, client_in):
    _level(well)
    first = _preview(client_in, csv_of(("2031-03-05", "86.2")))
    data = {"token": token_of(first), "accept_changes": _value_of(first), **FIELDS}
    url = reverse("wells:water_level_import_preview")

    same = client_in.post(url, data)
    _level(well, "90", hour=14)  # now two levels could be the one revised
    changed = client_in.post(url, data)

    assert "checked" in _accept_boxes(same)[0]
    assert _accept_boxes(changed) == []


def test_a_tick_for_a_list_that_changed_saves_nothing(well, client_in):
    record = _level(well)
    preview = _preview(client_in, csv_of(("2031-03-05", "86.2")))
    value = _value_of(preview)
    record.value = Decimal("85.4")
    record.save()

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert _current() == [Decimal("85.4")]
    assert WaterMeasurement.objects.count() == 1


# -- times of day -----------------------------------------------------------------------------------


def _times():
    return sorted(
        (timezone.localtime(when).strftime("%H:%M"), value)
        for when, value in WaterMeasurement.objects.current()
        .values_list("measurement_date", "value")
    )


def test_a_level_is_not_its_own_history(well):
    _level(well)

    plan = _plan(("2031-03-05 09:00", "85.2"), ("2031-03-05 15:00", "85.2"))

    assert plan["comparison"].unchanged == 1
    assert plan["comparison"].kept == []
    assert [level["moment"].hour for level in plan["new"]] == [15]


def test_a_corrected_time_of_day_is_a_move(well, person):
    corrections.correct(
        _level(well, hour=9), user=person, reason="the time was written wrong",
        changes={"measurement_date": timezone.make_aware(dt.datetime(2031, 3, 5, 10, 0))},
    )

    plan = _plan(("2031-03-05 09:00", "86.2"))

    assert len(plan["comparison"].kept) == 1
    assert plan["new"] == []


def test_noon_on_file_and_another_time_with_the_same_depth_is_unchanged(well):
    _level(well)

    assert _compare(("2031-03-05 16:00", "85.2")).unchanged == 1


def test_noon_on_file_and_another_time_with_another_depth_is_unclear(well):
    _level(well)

    plan = _plan(("2031-03-05 16:00", "92"))

    assert len(plan["comparison"].unclear) == 1
    assert plan["comparison"].changed == []
    assert plan["new"] == []


def test_a_row_at_noon_revises_a_level_at_noon(well):
    _level(well)

    assert len(_compare(("2031-03-05 12:00", "92")).changed) == 1


@pytest.mark.parametrize(
    "rows",
    [["2031-03-05", "2031-03-05 16:00"], ["2031-03-05 16:00", "2031-03-05"]],
    ids=["date-first", "time-first"],
)
def test_of_two_equal_rows_the_one_with_a_time_is_saved(well, rows):
    plan = _plan(*[(when, "85.2") for when in rows])

    assert [level["moment"].hour for level in plan["new"]] == [16]


# -- kept, refused, rolled back ---------------------------------------------------------------------


def test_a_day_with_a_kept_row_is_not_listed_missing(well, person):
    corrections.void(_level(well, hour=9), user=person, reason="typed on the wrong record")
    _level(well, "90", hour=15)

    comparison = _compare(("2031-03-05 09:00", "85.2"))

    assert len(comparison.kept) == 1
    assert comparison.missing == []


def _stored(person, *levels):
    """A stored upload of these levels, as the page leaves one for the worker."""
    upload = SimpleUploadedFile("levels.csv", csv_of(*levels).encode(), content_type="text/csv")
    token = _plan(*levels)["comparison"].token
    return pending_imports.save_upload(
        person, "water_levels", upload, {"mapping": MAPPING, "accept_changes": token},
    )


def test_an_unexpected_failure_while_correcting_saves_nothing_of_the_file(
    well, person, monkeypatch,
):
    _level(well)
    pending = _stored(person, ("2031-03-05", "86.2"), ("2031-04-05", "70"))

    def fail(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(corrections, "correct", fail)

    with pytest.raises(RuntimeError):
        water_level_import.commit_stored_water_levels(pending)

    assert _current() == [Decimal("85.2")]


def test_a_new_level_the_database_refuses_leaves_the_others_saved(well, person, monkeypatch):
    pending = _stored(person, ("2031-03-05", "86.2"), ("2031-04-05", "70"))
    real = WaterMeasurement.save

    def save(self, *args, **kwargs):
        if self.value == Decimal("70"):
            raise DatabaseError("refused for the test")
        return real(self, *args, **kwargs)

    def batch(*args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(WaterMeasurement, "save", save)
    monkeypatch.setattr(type(WaterMeasurement.objects), "bulk_create", batch)

    result = water_level_import.commit_stored_water_levels(pending)

    assert (result["created"], result["error_count"]) == (1, 1)
    assert _current() == [Decimal("86.2")]


# -- the screen -------------------------------------------------------------------------------------


def test_the_import_button_is_there_while_the_columns_are_not_matched(well, client_in):
    first = _preview(client_in, csv_of(("2031-03-05", "86.2")))

    html = client_in.post(
        reverse("wells:water_level_import_preview"),
        {"token": token_of(first), "map:well": "WELL_NAME"},
    ).content.decode()

    buttons = re.findall(r'<button[^>]*class="btn-primary"[^>]*>', html)
    assert len(buttons) == 1
    assert reverse("wells:water_level_import_commit") in buttons[0]


def test_the_result_page_of_a_stale_tick_saves_nothing_and_counts_what_waits(well, client_in):
    _level(well)
    preview = _preview(client_in, csv_of(("2031-03-05", "86.2")))
    value = _value_of(preview)
    _run(client_in, ("2031-03-05", "85.4"), accept=True)

    done = _press_import(client_in, preview, accept_changes=value)

    assert done.context["compared"]["changes_saved"] == 0
    assert done.context["compared"]["waiting"] == 1
    assert _current() == [Decimal("85.4")]
    # not wording: the badge's label beside the count that waits
    assert "Changes not saved 1" in done.content.decode()


def test_giving_a_time_to_a_level_that_had_none_is_not_a_move(well, person):
    corrections.correct(
        _level(well), user=person, reason="added the time of day",
        changes={"measurement_date": timezone.make_aware(dt.datetime(2031, 3, 5, 10, 0))},
    )

    plan = _plan(("2031-03-05 10:00", "85.2"), ("2031-03-05 15:00", "92"))

    assert plan["comparison"].unchanged == 1
    assert plan["comparison"].kept == []
    assert [level["moment"].hour for level in plan["new"]] == [15]
