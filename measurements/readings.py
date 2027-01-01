# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a new meter reading states, whether it is refused and whether it looks wrong.

The well page's form, the import of a file and the Meter readings page all ask
:func:`judge`. Nothing here reads the database: a :class:`History` is fed the
meter's earlier readings, oldest first.

A reading is **odd** when the water it states is more than the well's capacity
could pump in the days since the reading before. A well with no capacity on
file is compared with its own past instead: more than three times the highest
daily average of the meter, once it has three. An odd reading may be right, so
a person is asked before it is saved.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

from django.utils import timezone

_PER_ACRE_FOOT = {
    "acre_feet": Decimal("1"),
    "gallons": Decimal("325851"),
    "cubic_feet": Decimal("43560"),
}
_GALLONS_PER_ACRE_FOOT = _PER_ACRE_FOOT["gallons"]

#: A stored volume holds 14 digits, 4 after the point.
_LARGEST_VOLUME = Decimal("10000000000")
#: A ledger amount holds 12 digits, so a reading's water stays under this.
_LARGEST_ACRE_FEET = Decimal("100000000")
_UNIT_WORDS = {
    "acre_feet": "acre-feet", "gallons": "gallons", "cubic_feet": "cubic feet",
    "cfs": "cubic feet per second",
}

FUTURE_SENTENCE = "The date is after today. Enter the date the meter was read."
BELOW_ZERO_SENTENCE = "This meter's reading cannot be below zero."
ON_FILE_SENTENCE = "This meter already has a reading for this date. Correct that reading instead."


def not_on_well_sentence(meter, day):
    return f"Meter {meter} was not on this well on {day.isoformat()}."


def _largest_volume(unit):
    """The volume, in ``unit``, that a reading's has to stay under."""
    per = _PER_ACRE_FOOT.get(unit)
    return _LARGEST_VOLUME if per is None else min(_LARGEST_VOLUME, _LARGEST_ACRE_FEET * per)


def too_large_sentence(unit):
    limit = f"{_largest_volume(unit):,} {_UNIT_WORDS.get(unit, unit)}"
    return f"The volume must be under {limit}."


def before_finalized_sentence(year, next_day):
    """Why a reading cannot go in before a saved reading of ``next_day``, in finalized ``year``."""
    return (
        f"This reading is not saved because {year} is finalized and cannot change. The reading "
        f"comes before a saved reading from {next_day.isoformat()}, a date in {year}, and would "
        f"change the water use already counted for {next_day.isoformat()}. An administrator can "
        f"reopen {year} on the water year page. Then enter the reading again."
    )


def too_large(unit, volume):
    """Whether ``volume``, in the meter's unit, is past what can be stored."""
    return volume is not None and abs(volume) >= _largest_volume(unit)


def refuse_too_large(unit, volume):
    """Raise ``ValueError`` with the sentence when ``volume`` cannot be stored."""
    if too_large(unit, volume):
        raise ValueError(too_large_sentence(unit))


def box_key(day, value, reason):
    """What the box beside an odd reading carries: the date, the figure and the question.

    A change to the reading before, the capacity or the unit changes the
    question, so a box ticked before the change no longer answers it.
    """
    digest = hashlib.sha256(reason.encode()).hexdigest()[:12]
    return f"{day.isoformat()}:{value:.4f}:{digest}"


def below_sentence(previous):
    return (
        f"This reading is not saved because it is lower than the one before it, {previous:,.2f}. "
        "Correct a wrong reading or date. A replaced meter needs a host administrator, who enters "
        "the date the old meter was removed and clears Is current under Well meters in the admin "
        "site. Then import the new meter's readings from a file that gives its serial number."
    )


def above_sentence(following):
    return (
        f"This reading cannot be higher than the later reading of {following:,.2f}. "
        "Check this reading and its date."
    )


def acre_feet(unit, volume):
    """``volume`` in the meter's unit as acre-feet, or None for a rate or no volume."""
    per = _PER_ACRE_FOOT.get(unit)
    return None if volume is None or per is None else volume / per


def volume_of(meter_type, value, previous_value):
    """The volume a reading states, in the meter's unit, or None.

    A totalizer states the change from the reading before it, and none when
    there is no reading before it or the change is below zero. Any other meter
    states its reading. The same rule as ``core.corrections.refigure_next_reading``.
    """
    if meter_type != "totalizer":
        return value
    if previous_value is None or value < previous_value:
        return None
    return value - previous_value


def days_between(earlier, later):
    """The difference of two local calendar dates, at least 1."""
    return max((later - earlier).days, 1)


class History:
    """A meter's readings up to now: the last one and the daily averages before it."""

    def __init__(self, meter_type):
        self.meter_type = meter_type
        self.day: dt.date | None = None
        self.value: Decimal | None = None
        self.averages = 0
        self.highest = Decimal("0")

    def add(self, day, value):
        volume = volume_of(self.meter_type, value, self.value)
        if self.day is not None and volume is not None:
            self.averages += 1
            self.highest = max(self.highest, volume / days_between(self.day, day))
        self.day, self.value = day, value


@dataclass
class Judgment:
    #: In the meter's unit.
    volume: Decimal | None = None
    #: ``("date" or "value", sentence)`` when the reading cannot be saved.
    refusal: tuple[str, str] | None = None
    #: Why the reading looks wrong, else "".
    odd: str = ""


def judge(unit, day, value, history, *, capacity_gpm=None, next_value=None, today=None,
          correcting=False):
    """The :class:`Judgment` of a new reading of ``value`` on ``day``.

    ``history`` holds the readings before ``day``; ``next_value`` is the
    meter's next reading after it, when there is one. A correction
    (``correcting``) may still state what it could before.
    """
    if day > (today or timezone.localdate()):
        return Judgment(refusal=("date", FUTURE_SENTENCE))
    totalizer = history.meter_type == "totalizer"
    if totalizer and value < 0 and not correcting:
        return Judgment(refusal=("value", BELOW_ZERO_SENTENCE))
    if totalizer and next_value is not None and value > next_value:
        return Judgment(refusal=("value", above_sentence(next_value)))
    if totalizer and history.value is not None and value < history.value:
        return Judgment(refusal=("value", below_sentence(history.value)))
    volume = volume_of(history.meter_type, value, history.value)
    # A totalizer's next reading is measured from this one, so its volume counts too.
    follows = next_value - value if totalizer and next_value is not None else None
    if too_large(unit, volume) or too_large(unit, follows):
        return Judgment(refusal=("value", too_large_sentence(unit)))
    return Judgment(volume=volume, odd=_odd(unit, day, volume, history, capacity_gpm))


def _odd(unit, day, volume, history, capacity_gpm):
    water = acre_feet(unit, volume)
    if water is None or history.day is None:
        return ""
    days = days_between(history.day, day)
    span = "1 day" if days == 1 else f"{days} days"
    if capacity_gpm:
        limit = capacity_gpm * 1440 * days / _GALLONS_PER_ACRE_FOOT
        if water <= limit:
            return ""
        before = history.value if history.meter_type == "totalizer" else Decimal("0")
        most = _highest(before, limit * _PER_ACRE_FOOT[unit])
        return (
            f"{_figure(water)} AF in {span}. Highest likely reading: {most} "
            f"({capacity_gpm.normalize():,f} gpm)."
        )
    # The averages are in the meter's own unit, so compare in that unit.
    if history.averages < 3 or volume / days <= 3 * history.highest:
        return ""
    if not history.highest:
        shown, _nothing = _apart(water, Decimal("0"))
        return (
            f"{shown} AF in {span}. Highest before: 0 AF."
        )
    rate, highest = _apart(water / days, acre_feet(unit, history.highest))
    return (
        f"{_figure(water)} AF in {span}, {rate} AF a day. Highest before: {highest} AF a day."
    )


def _highest(before, allowed):
    """``before`` plus ``allowed``, rounded down so that typing it is accepted."""
    step = Decimal("1") if allowed >= 100 else Decimal("0.01")
    return f"{(before + allowed).quantize(step, rounding=ROUND_FLOOR):,f}"


def _figure(value, places=1):
    """``value`` to ``places`` decimal places, or to as many as keep it above zero."""
    shown = f"{value:,.{places}f}"
    while value and not Decimal(shown.replace(",", "")):
        places += 1
        shown = f"{value:,.{places}f}"
    return shown


def _apart(first, second):
    """Both figures to one decimal place, or to as many as tell them apart, neither
    one above zero shown as zero.
    """
    for places in (1, 2, 3, 4):
        shown = _figure(first, places), _figure(second, places)
        if shown[0] != shown[1]:
            break
    return shown
