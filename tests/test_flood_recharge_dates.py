# SPDX-License-Identifier: AGPL-3.0-or-later
"""The due dates and report states of a flood recharge record.

Each expected date and time below is worked by hand from the statute's 48 hours,
14 days and 15 days (Water Code 1242.1), never recomputed with the code's own
arithmetic. Moments are written in Pacific time; the functions are also handed
the same moments in UTC, which is how the database returns them.
"""
import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from recharge import flood

PT = ZoneInfo("America/Los_Angeles")
UTC = dt.timezone.utc


def at(*parts):
    return dt.datetime(*parts, tzinfo=PT).astimezone(UTC)


@pytest.fixture(autouse=True)
def pacific(settings):
    settings.TIME_ZONE = "America/Los_Angeles"


def wall(moment):
    return moment.strftime("%Y-%m-%d %H:%M")


def test_the_notice_window_is_48_hours_each_side_of_the_start():
    early, late = flood.notice_window(at(2026, 1, 3, 19, 53))
    assert (wall(early), wall(late)) == ("2026-01-01 19:53", "2026-01-05 19:53")


def test_the_notice_window_counts_hours_elapsed_across_the_start_of_daylight_time():
    early, late = flood.notice_window(at(2026, 3, 7, 23, 30))
    assert (wall(early), wall(late)) == ("2026-03-05 23:30", "2026-03-10 00:30")


def test_the_preliminary_report_is_due_14_days_after_the_local_start_date():
    assert flood.preliminary_due(at(2026, 1, 3, 19, 53)) == dt.date(2026, 1, 17)


def test_a_late_evening_start_keeps_its_local_date_across_daylight_time():
    assert flood.preliminary_due(at(2026, 3, 7, 23, 30)) == dt.date(2026, 3, 21)


def test_the_final_report_is_due_15_days_after_the_local_end_date():
    assert flood.final_due(at(2026, 1, 10, 23, 30)) == dt.date(2026, 1, 25)


def test_without_an_end_there_is_no_final_date():
    assert flood.final_due(None) is None


def estimate(pk, day, volume, struck=False):
    return SimpleNamespace(pk=pk, as_of=day, acre_feet=D(volume), is_struck=struck)


ESTIMATES = [estimate(2, dt.date(2026, 1, 10), "95"), estimate(1, dt.date(2026, 1, 5), "50")]


@pytest.mark.parametrize(
    "day, volume",
    [(dt.date(2026, 1, 5), "50"), (dt.date(2026, 1, 9), "50"), (dt.date(2026, 1, 12), "95")],
)
def test_a_report_carries_the_latest_estimate_on_or_before_its_date(day, volume):
    assert flood.estimate_as_of(ESTIMATES, day).acre_feet == D(volume)


def test_there_is_no_estimate_before_the_first_one():
    assert flood.estimate_as_of(ESTIMATES, dt.date(2026, 1, 4)) is None


def test_a_struck_estimate_is_passed_over():
    rows = ESTIMATES + [estimate(3, dt.date(2026, 1, 11), "300", struck=True)]
    assert flood.estimate_as_of(rows, dt.date(2026, 1, 12)).acre_feet == D("95")


def record(**values):
    fields = {
        f"{report}_sent_{recipient}_at": None
        for report in ("notice", "preliminary", "final")
        for recipient in ("board", "gsa")
    }
    fields.update(started_at=at(2026, 1, 3, 19, 53), ended_at=at(2026, 1, 10, 1, 0),
                  no_applicable_gsa=False)
    fields.update(values)
    return SimpleNamespace(**fields)


def states(rec, now):
    return {(s.report, s.recipient): s for s in flood.report_states(rec, now)}


def test_each_report_has_a_state_for_the_board_and_for_the_gsa():
    found = states(record(), at(2026, 1, 4, 12, 0))
    assert sorted(found) == [
        ("final", "board"), ("final", "gsa"), ("notice", "board"),
        ("notice", "gsa"), ("preliminary", "board"), ("preliminary", "gsa"),
    ]
    assert {s.state for s in found.values()} == {"due"}
    assert wall(found["notice", "board"].due) == "2026-01-05 19:53"
    assert found["preliminary", "gsa"].due == dt.date(2026, 1, 17)
    assert found["final", "board"].due == dt.date(2026, 1, 25)


def test_the_notice_is_past_its_date_one_minute_after_the_window_closes():
    assert states(record(), at(2026, 1, 5, 19, 53))["notice", "board"].state == "due"
    assert states(record(), at(2026, 1, 5, 19, 54))["notice", "board"].state == "past"


def test_a_dated_report_is_past_its_date_the_day_after_it():
    last_minute = states(record(), at(2026, 1, 17, 23, 59))
    next_day = states(record(), at(2026, 1, 18, 0, 0))
    assert last_minute["preliminary", "board"].state == "due"
    assert next_day["preliminary", "board"].state == "past"
    assert next_day["final", "board"].state == "due"


def test_a_report_sent_after_its_date_is_sent_with_its_time():
    sent = at(2026, 2, 20, 9, 15)
    found = states(record(preliminary_sent_board_at=sent), at(2026, 3, 1, 12, 0))
    assert (found["preliminary", "board"].state, found["preliminary", "board"].sent_at) == ("sent", sent)
    assert (found["preliminary", "gsa"].state, found["preliminary", "gsa"].sent_at) == ("past", None)


def test_without_an_end_the_final_report_has_no_date_and_is_never_past_it():
    found = states(record(ended_at=None), at(2027, 6, 1, 12, 0))
    assert (found["final", "board"].state, found["final", "board"].due) == ("no_date", None)


def test_with_no_applicable_gsa_only_the_board_side_is_listed():
    found = states(record(no_applicable_gsa=True), at(2026, 1, 4, 12, 0))
    assert sorted(found) == [("final", "board"), ("notice", "board"), ("preliminary", "board")]


@pytest.mark.parametrize(
    "start, applies",
    [((2028, 12, 31, 23, 59), True), ((2029, 1, 1, 0, 0), False)],
)
def test_the_section_applies_to_diversions_begun_before_2029(start, applies):
    assert flood.applies_before_2029(at(*start)) is applies
