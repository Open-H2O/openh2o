# SPDX-License-Identifier: AGPL-3.0-or-later
"""Due dates and report states of a flood recharge diversion (Water Code 1242.1).

Pure functions: no query and no model import. A moment may arrive in any zone
(the database returns UTC); days and times are read in the site's ``TIME_ZONE``.

The statute's three filings, each to the Board and to any applicable GSA: a
notice no later than 48 hours after the diversion begins (and 48 hours before
whenever feasible), a preliminary report no later than 14 days after it begins,
and a final report no later than 15 days after it ends.
"""
import datetime as dt
from dataclasses import dataclass

from django.utils import timezone

REPORTS = ("notice", "preliminary", "final")
RECIPIENTS = ("board", "gsa")

NOTICE_HOURS = dt.timedelta(hours=48)
PRELIMINARY_DAYS = dt.timedelta(days=14)
FINAL_DAYS = dt.timedelta(days=15)

#: The section applies only to diversions begun before this day.
SECTION_ENDS = dt.date(2029, 1, 1)

SENT = "sent"
DUE = "due"
PAST = "past"
#: The final report of a diversion with no end yet.
NO_DATE = "no_date"


@dataclass(frozen=True)
class ReportState:
    """One report to one recipient. ``due`` is a moment for the notice, a day otherwise."""

    report: str
    recipient: str
    state: str
    sent_at: dt.datetime | None
    due: dt.datetime | dt.date | None


def notice_window(started_at):
    """``(from, to)``: 48 hours elapsed before and after the start, in local time."""
    # Through UTC: adding to a zoned time counts clock hours across a daylight change.
    start = started_at.astimezone(dt.timezone.utc)
    return (
        timezone.localtime(start - NOTICE_HOURS),
        timezone.localtime(start + NOTICE_HOURS),
    )


def preliminary_due(started_at):
    return timezone.localtime(started_at).date() + PRELIMINARY_DAYS


def final_due(ended_at):
    """None while the diversion has no end."""
    if ended_at is None:
        return None
    return timezone.localtime(ended_at).date() + FINAL_DAYS


def estimate_as_of(estimates, day):
    """The latest estimate that counts and is dated on or before ``day``, or None.

    A struck estimate (voided or corrected) is passed over; of two on one day the
    later entered one stands.
    """
    found = [e for e in estimates if not e.is_struck and e.as_of <= day]
    return max(found, key=lambda e: (e.as_of, e.pk), default=None)


def report_states(record, now=None):
    """The state of each report for each recipient, in the order filed.

    With ``no_applicable_gsa`` the GSA side is left out. A sent report is never
    past its date. The notice is past once its 48 hours have gone by; the dated
    reports once the local day is after their date.
    """
    now = now or timezone.now()
    today = timezone.localtime(now).date()
    due = {
        "notice": notice_window(record.started_at)[1],
        "preliminary": preliminary_due(record.started_at),
        "final": final_due(record.ended_at),
    }
    found = []
    for report in REPORTS:
        for recipient in RECIPIENTS:
            if recipient == "gsa" and record.no_applicable_gsa:
                continue
            sent_at = getattr(record, f"{report}_sent_{recipient}_at")
            if sent_at is not None:
                state = SENT
            elif due[report] is None:
                state = NO_DATE
            else:
                moment = now if report == "notice" else today
                state = PAST if moment > due[report] else DUE
            found.append(ReportState(report, recipient, state, sent_at, due[report]))
    return found


def applies_before_2029(started_at):
    return timezone.localtime(started_at).date() < SECTION_ENDS
