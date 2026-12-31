# SPDX-License-Identifier: AGPL-3.0-or-later
"""Meter readings from a file, or many typed at once on one page.

``import_meter_readings`` (the command and its screen) and the Meter readings
page save through this module, so all three place a reading the same way. What
a reading states, whether it is refused and whether it looks wrong is
``measurements.readings``; the eight places a file row can land are
``core.import_compare``.

A reading's key is its meter and its local date. A meter is known here by its
serial number, because a meter the file adds has no database number yet.

The list a file gives is always worked out as if nothing in it were accepted.
Accepting saves exactly what that list showed: the changed figures, as
corrections, and the odd readings in ``check``.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import DatabaseError, transaction
from django.utils import timezone

from accounting.locks import finalized_span_message, finalized_spans
from core import pending_imports
from core.import_compare import (
    Change,
    Comparison,
    apply_changes,
    cell,
    corrected_by_a_person,
    edited_fields,
    entry,
    moved_from,
    past_states,
    plain,
)
from core.modules import is_enabled
from measurements import readings
from measurements.models import Meter, MeterReading
from wells.forms import level_moment, off_well_sentence
from wells.models import Well, WellMeter
from wells.water_level_import import group_errors, parse_csv, parse_moment

#: The units a meter a file adds may be in.
UNITS = ("acre_feet", "gallons", "cubic_feet")

#: The fields a file can carry, in the order the matching step lists them.
FIELDS = (
    ("well", "Well"),
    ("meter", "Meter serial number"),
    ("date", "Date"),
    ("reading", "Reading"),
    ("estimated", "Estimated"),
    ("notes", "Notes"),
)

#: The column names each field is matched from, lower case, best guess first.
ALIASES = {
    "well": ("well", "well_name", "well name", "name", "state_well_number",
             "state well number", "well_reg_id", "well reg id", "registration id",
             "registration_id", "wcr_number", "wcr number"),
    "meter": ("meter", "meter serial number", "meter_serial_number", "serial_number",
              "serial number", "meter_serial", "meter serial"),
    "date": ("date", "reading_date", "reading date", "read_date", "read date", "date read",
             "date_read"),
    "reading": ("reading", "meter reading", "meter_reading", "current_reading", "current reading",
                "current_value", "current value"),
    "estimated": ("estimated",),
    "notes": ("notes",),
}

MAPPING_REFUSAL = "Match a column to Well, Date and Reading, then press Import."
CFS_SENTENCE = "This meter reads in cubic feet per second. Enter its readings on the well's page."
ON_FILE_SENTENCE = readings.ON_FILE_SENTENCE
TAKEN_SENTENCE = "Another row on this page already gave this meter a reading for this date."

_YES = {"yes", "y", "true", "1", "x", "estimated"}
_NO = {"no", "n", "false", "0"}
_FOUR_PLACES = Decimal("0.0001")
#: A reading holds 14 digits, 4 after the point.
_LARGEST_READING = Decimal("10000000000")
_UNIT_WORDS = {"acre_feet": "acre-feet", "gallons": "gallons", "cubic_feet": "cubic feet"}


def auto_map(columns):
    """``{field: column}`` guessed from the column names, case and spaces aside."""
    mapping = {}
    for name, _label in FIELDS:
        for alias in ALIASES[name]:
            match = next((c for c in columns if c and c.strip().lower() == alias), None)
            if match is not None:
                mapping[name] = match
                break
    return mapping


def posted_mapping(data):
    """The ``map:<field>`` values a form posted, for the columns it named."""
    return {name: data[f"map:{name}"] for name, _label in FIELDS if data.get(f"map:{name}")}


def mapping_refusal(mapping):
    """One sentence when the mapping cannot make a reading, else an empty string."""
    if all(mapping.get(name) for name in ("well", "date", "reading")):
        return ""
    return MAPPING_REFUSAL


def parse_reading(text):
    """``text`` as a reading to four places, or raise ValueError with the sentence."""
    try:
        value = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        raise ValueError(f"{text} is not a number.") from None
    if not value.is_finite():
        raise ValueError(f"{text} is not a number.")
    # Tested again once rounded: 9999999999.99999 rounds past what a reading holds.
    if abs(value) >= _LARGEST_READING or abs(value.quantize(_FOUR_PLACES)) >= _LARGEST_READING:
        raise ValueError(f"{text} is too large.")
    return value.quantize(_FOUR_PLACES)


@dataclass(eq=False)
class Reading:
    """One reading asked for: a row of a file, or a row of the page."""

    line: int
    well_id: int
    day: dt.date
    value: Decimal
    serial: str = ""
    #: The meter on file, or an unsaved one the file adds.
    meter: Meter | None = None
    #: None when the source does not say.
    estimated: bool | None = None
    notes: str = ""
    label: str = ""
    #: Why it is refused or asked about.
    reason: str = ""
    #: It gave no serial number and one of the well's meters already holds it.
    saved: bool = False


class _ReadingChange(Change):
    """A changed reading: the figure is compared; an estimate or a note goes with it."""

    def differing(self):
        return ["current_value"]


def _day_of(moment):
    return timezone.localtime(moment).date()


class Book:
    """What is on file, read once: wells, meters, their links and readings."""

    def __init__(self):
        self.wells = {}
        self.by_key = {}
        for pk, name, registration_id, state_number, wcr_number, capacity in Well.objects.values_list(
            "pk", "name", "well_registration_id", "state_well_number", "wcr_number", "capacity_gpm"
        ):
            self.wells[pk] = (name, capacity)
            for key in (name, registration_id, state_number, wcr_number):
                if key and key.strip():
                    self.by_key.setdefault(key.strip().casefold(), set()).add(pk)
        self.meters = {meter.serial_number: meter for meter in Meter.objects.all()}
        self._folded = {}
        for serial in self.meters:
            self._folded.setdefault(serial.casefold(), []).append(serial)
        self.links_of_meter = {}
        self.current_of_well = {}
        for link in WellMeter.objects.select_related("meter").order_by("-is_current", "-pk"):
            self.links_of_meter.setdefault(link.meter.serial_number, []).append(link)
            if link.is_current:
                self.current_of_well.setdefault(link.well_id, []).append(link)
        self.spans = finalized_spans()
        #: Current readings, oldest first, by serial number.
        self.on_file = {}
        self.everything = []
        self.counting = set()
        #: ``(well, day, figure)`` to the links of the meters that hold that reading.
        self.held_by = {}

    def load_saved(self, rows):
        """Read what each well's meters already hold, for the rows with no serial number.

        Call it inside the transaction that saves. It locks those meters and the
        ones the file names together, in one order.
        """
        wells = {row.well_id for row in rows if not row.serial}
        if not wells:
            return
        links = [
            link for found in self.links_of_meter.values() for link in found
            if link.well_id in wells
        ]
        ids = {link.meter_id for link in links}
        named = (self.meter_named(row.serial) for row in rows if row.serial)
        locked = ids | {meter.pk for meter in named if meter is not None}
        list(Meter.objects.select_for_update(no_key=True).filter(pk__in=locked).order_by("pk"))
        on_meter = {}
        for meter_id, when, value in MeterReading.objects.current().filter(
            meter_id__in=ids
        ).values_list("meter_id", "reading_date", "current_value"):
            on_meter.setdefault(meter_id, []).append((_day_of(when), value))
        for link in links:
            for day, value in on_meter.get(link.meter_id, []):
                if link.counts_on(day):
                    self.held_by.setdefault((link.well_id, day, value), []).append(link)

    def holding(self, row):
        """The meter that already holds this row's reading, a current one first, or None."""
        links = self.held_by.get((row.well_id, row.day, row.value))
        return sorted(links, key=lambda link: not link.is_current)[0].meter if links else None

    def meter_named(self, serial):
        if serial in self.meters:
            return self.meters[serial]
        found = self._folded.get(serial.casefold(), [])
        return self.meters[found[0]] if len(found) == 1 else None

    def load_readings(self, serials):
        """Lock the meters on file that are named, then read their readings.

        Call it inside the transaction that saves: a second save of the same
        meter waits here, then reads what the first one wrote.
        """
        ids = [self.meters[s].pk for s in serials if s in self.meters]
        # no_key: a correction's new row still passes its foreign key check.
        list(Meter.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk"))
        records = MeterReading.objects.filter(meter_id__in=ids)
        self.counting = set(records.current().values_list("pk", flat=True))
        self.everything = list(records.select_related("meter").order_by("reading_date", "pk"))
        for record in self.everything:
            if record.pk in self.counting:
                self.on_file.setdefault(record.meter.serial_number, []).append(record)

    def finalized(self, day):
        return finalized_span_message(day, self.spans)

    def before_finalized(self, next_day):
        """Why a reading cannot go in before a saved reading dated ``next_day``, else ""."""
        year = next(
            (name for start, end, name in self.spans if start <= next_day <= end), None
        )
        return "" if year is None else readings.before_finalized_sentence(year, next_day)

    def capacity(self, row):
        """The capacity of the row's well; a row is judged only while its meter is on it."""
        return self.wells[row.well_id][1]

    def removed_after(self, row):
        """The link of the row's well removed last, when the row is dated before that."""
        found = [
            link for links in self.links_of_meter.values() for link in links
            if link.well_id == row.well_id and link.removed_date and row.day < link.removed_date
        ]
        return max(found, key=lambda link: link.removed_date, default=None)

    def link_of(self, row):
        """The link of the row's meter to the row's well, or None."""
        return next(
            (link for link in self.links_of_meter.get(row.meter.serial_number, [])
             if link.well_id == row.well_id),
            None,
        )


@dataclass
class Placed:
    new: list = field(default_factory=list)
    check: list = field(default_factory=list)
    refused: list = field(default_factory=list)
    #: ``(row, record)`` for each changed reading that can stand; ``row.reason``
    #: says why it looks wrong, else "".
    changes: list = field(default_factory=list)


def place(book, fresh, changes=()):
    """Put each new reading on its meter's timeline, and test each changed one against it."""
    placed = Placed()
    by_meter = {}
    for row in fresh:
        by_meter.setdefault(row.meter.serial_number, ([], []))[0].append(row)
    for row, record in changes:
        by_meter.setdefault(row.meter.serial_number, ([], []))[1].append((row, record))
    for serial, (rows, changed) in by_meter.items():
        _place_meter(book, book.on_file.get(serial, []), rows, changed, placed)
    for name in ("new", "check", "refused"):
        getattr(placed, name).sort(key=lambda row: row.line)
    placed.changes.sort(key=lambda pair: pair[0].line)
    return placed


def _place_meter(book, records, rows, changed, placed):
    if rows:
        meter = rows[0].meter
    else:
        meter = changed[0][0].meter
    totalizer = meter.meter_type == "totalizer"
    days = [_day_of(r.reading_date) for r in records]
    history = readings.History(meter.meter_type)
    new, check = [], []
    at = 0
    for row in sorted(rows, key=lambda r: r.day):
        while at < len(records) and days[at] < row.day:
            history.add(days[at], records[at].current_value)
            at += 1
        following = records[at] if at < len(records) else None
        judged = readings.judge(
            row.meter.unit, row.day, row.value, history,
            capacity_gpm=book.capacity(row),
            next_value=following.current_value if following else None,
        )
        if judged.refusal:
            row.reason = judged.refusal[1]
            placed.refused.append(row)
        elif following and book.finalized(days[at]):
            row.reason = book.before_finalized(days[at])
            placed.refused.append(row)
        elif judged.odd:
            row.reason = judged.odd
            check.append(row)
        else:
            new.append(row)
            history.add(row.day, row.value)

    def timeline(changes, extra):
        """``[(day, value, row or None)]`` with every change in ``changes`` made."""
        values = {record.pk: row.value for row, record in changes}
        found = [
            (day, values.get(r.pk, r.current_value), None) for day, r in zip(days, records)
        ]
        found.extend((row.day, row.value, row) for row in extra)
        return sorted(found, key=lambda item: item[0])

    # A changed reading must fit between its neighbours as they would then be.
    changed = list(changed)
    if not totalizer:
        # Its figure is its volume.
        for pair in list(changed):
            if readings.too_large(meter.unit, pair[0].value):
                pair[0].reason = readings.too_large_sentence(meter.unit)
                changed.remove(pair)
                placed.refused.append(pair[0])
    while totalizer and changed:
        line = timeline(changed, new)
        position = {day: n for n, (day, _value, row) in enumerate(line) if row is None}
        for pair in sorted(changed, key=lambda p: p[0].day):
            row = pair[0]
            n = position[row.day]
            if row.value < 0:
                row.reason = readings.BELOW_ZERO_SENTENCE
            elif n and row.value < line[n - 1][1]:
                row.reason = readings.below_sentence(line[n - 1][1])
            elif n + 1 < len(line) and row.value > line[n + 1][1]:
                row.reason = readings.above_sentence(line[n + 1][1])
            elif (n and readings.too_large(meter.unit, row.value - line[n - 1][1])) or (
                n + 1 < len(line) and readings.too_large(meter.unit, line[n + 1][1] - row.value)
            ):
                row.reason = readings.too_large_sentence(meter.unit)
            else:
                continue
            changed.remove(pair)
            placed.refused.append(row)
            break
        else:
            break

    # An odd reading that cannot stand beside the others is refused, not asked about.
    if totalizer and check:
        line = timeline(changed, new + check)
        lowest_after = None
        for _day, value, row in reversed(line):
            if row in check and lowest_after is not None and value > lowest_after:
                row.reason = readings.above_sentence(lowest_after)
                check.remove(row)
                placed.refused.append(row)
            else:
                lowest_after = value if lowest_after is None else min(value, lowest_after)
        highest_before = None
        for _day, value, row in timeline(changed, new + check):
            if row in check and highest_before is not None and value < highest_before:
                row.reason = readings.below_sentence(highest_before)
                check.remove(row)
                placed.refused.append(row)
            else:
                highest_before = value if highest_before is None else max(value, highest_before)

    if changed:
        _ask_about_changes(book, meter, changed, check, timeline(changed, new + check))

    placed.new.extend(new)
    placed.check.extend(check)
    placed.changes.extend(changed)


def _ask_about_changes(book, meter, changed, check, line):
    """Ask of each changed reading what is asked of a new one.

    ``line`` is the meter's timeline as a yes would leave it, so a change is
    measured from the reading before it there. A held or doubted reading adds
    nothing to the daily averages.
    """
    changed_on = {row.day: row for row, _record in changed}
    held = set(check)
    history = readings.History(meter.meter_type)
    for day, value, added in line:
        row = added or changed_on.get(day)
        if added is None and row is not None:
            row.reason = readings.judge(
                meter.unit, day, value, history,
                capacity_gpm=book.capacity(row), correcting=True,
            ).odd
        if row in held or (added is None and row is not None and row.reason):
            history.day, history.value = day, value
        else:
            history.add(day, value)


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------


def insert(book, rows, *, user):
    """Save new readings, the meters they add and the readings that follow them.

    Returns ``(saved, refused, months)``: ``saved`` is ``(row, MeterReading)``
    pairs, ``refused`` the rows the database would not take, ``months`` the first
    day of every month whose volumes moved. Call it inside a transaction.
    """
    if not rows:
        return [], [], set()
    _add_meters(book, rows)
    ids = {row.meter.pk for row in rows}
    on_file = {}
    for record in (
        MeterReading.objects.current().filter(meter_id__in=ids).order_by("reading_date", "pk")
    ):
        on_file.setdefault(record.meter_id, []).append(record)
    by_meter = {}
    for row in rows:
        by_meter.setdefault(row.meter.pk, []).append(row)
    author = user if getattr(user, "is_authenticated", False) else None

    def build(row):
        return MeterReading(
            meter=row.meter, reading_date=level_moment(row.day), current_value=row.value,
            quality="estimated" if row.estimated else "provisional",
            notes=row.notes, read_by=author,
        )

    def figure(record, previous, meter_type):
        record.previous_value = previous.current_value if previous else None
        record.calculated_volume = readings.volume_of(
            meter_type, record.current_value, record.previous_value
        )

    def merged(meter_id, pairs):
        """The meter's readings with the new ones among them, oldest first."""
        items = [(r.reading_date, r, False) for r in on_file.get(meter_id, [])]
        items.extend((record.reading_date, record, True) for _row, record in pairs)
        return sorted(items, key=lambda item: item[0])

    pairs = {meter_id: [(row, build(row)) for row in group] for meter_id, group in by_meter.items()}
    for meter_id, group in pairs.items():
        previous = None
        for _when, record, is_new in merged(meter_id, group):
            if is_new:
                figure(record, previous, group[0][0].meter.meter_type)
            previous = record

    refused = []
    every = [pair for group in pairs.values() for pair in group]
    try:
        with transaction.atomic():
            MeterReading.objects.bulk_create([record for _row, record in every], batch_size=1000)
    except DatabaseError:
        # One by one, each figured from the last that saved.
        for meter_id, group in pairs.items():
            saved = []
            for row, record in sorted(group, key=lambda pair: pair[1].reading_date):
                before = [
                    item for when, item, _new in merged(meter_id, saved) if when < record.reading_date
                ]
                figure(record, before[-1] if before else None, row.meter.meter_type)
                record.pk = None
                try:
                    with transaction.atomic():
                        record.save(force_insert=True)
                except DatabaseError as exc:
                    row.reason = (
                        "An unexpected error stopped OpenH2O from saving this reading. "
                        f"Details: {type(exc).__name__}: {exc}"
                    )
                    refused.append(row)
                else:
                    saved.append((row, record))
            pairs[meter_id] = saved

    followers = []
    months = set()
    for meter_id, group in pairs.items():
        if not group:
            continue
        meter_type = group[0][0].meter.meter_type
        previous, previous_is_new = None, False
        for _when, record, is_new in merged(meter_id, group):
            if previous_is_new and not is_new:
                figure(record, previous, meter_type)
                followers.append(record)
            if is_new or previous_is_new:
                months.add(_day_of(record.reading_date).replace(day=1))
            previous, previous_is_new = record, is_new
    MeterReading.objects.bulk_update(
        followers, ["previous_value", "calculated_volume"], batch_size=1000
    )
    return [pair for group in pairs.values() for pair in group], refused, months


def _add_meters(book, rows):
    """Save the meters the rows name that are not on file, each on its well.

    A file does not say when a meter went in, so a well's first meter gets no
    installed date and counts for any date. A well that has had a meter before
    gets the date of the first reading. ``_find_meters`` holds back rows dated
    before another meter of the well was removed, so where that date is on file
    the two do not count the same days.
    """
    added = {}
    for row in rows:
        if row.meter.pk is None:
            added.setdefault(row.meter.serial_number, []).append(row)
    if not added:
        return
    Meter.objects.bulk_create([group[0].meter for group in added.values()], batch_size=1000)
    had_meter = {link.well_id for links in book.links_of_meter.values() for link in links}
    WellMeter.objects.bulk_create(
        [
            WellMeter(
                well_id=group[0].well_id, meter=group[0].meter,
                installed_date=(
                    min(row.day for row in group) if group[0].well_id in had_meter else None
                ),
                is_current=True,
            )
            for group in added.values()
        ],
        batch_size=1000,
    )


def recalculate(months, *, user, trigger="ledger_saved"):
    """Ask for the months to be calculated again. Returns the sentence that says so, or ""."""
    if not months or not is_enabled("accounting"):
        return ""
    from accounting.engine_run import recalculation_sentence, request_for_months

    started = request_for_months(trigger, sorted(months), requested_by=user)
    covered = sorted({m for request in started for m in request.months})
    return recalculation_sentence(covered) if covered else ""


# ---------------------------------------------------------------------------
# A file
# ---------------------------------------------------------------------------


def _cell(row, mapping, name):
    column = mapping.get(name)
    return cell(row.get(column)) if column else ""


def _read_row(line, row, mapping, book):
    """``(Reading, "")`` or ``(None, sentence)``."""
    well_text = _cell(row, mapping, "well")
    if not well_text:
        return None, "This row needs a well."
    wells = book.by_key.get(well_text.casefold(), set())
    if not wells:
        return None, f"{well_text} does not match a well on file."
    if len(wells) > 1:
        return None, f"{well_text} matches more than one well on file."
    date_text = _cell(row, mapping, "date")
    if not date_text:
        return None, "This row has no date."
    try:
        day = _day_of(parse_moment(date_text))
    except ValueError:
        return None, f"{date_text} is not a date OpenH2O can read."
    if day > timezone.localdate():
        return None, readings.FUTURE_SENTENCE
    value_text = _cell(row, mapping, "reading")
    if not value_text:
        return None, "This row has no reading."
    try:
        value = parse_reading(value_text)
    except ValueError as exc:
        return None, str(exc)
    estimated_text = _cell(row, mapping, "estimated").casefold()
    if estimated_text and estimated_text not in _YES | _NO:
        return None, f"Write yes or no under Estimated, not {estimated_text}."
    serial = _cell(row, mapping, "meter")
    if len(serial) > Meter._meta.get_field("serial_number").max_length:
        return None, "The meter serial number is too long."
    (well_id,) = wells
    return Reading(
        line=line, well_id=well_id, day=day, value=value, serial=serial,
        estimated=estimated_text in _YES if estimated_text else None,
        notes=_cell(row, mapping, "notes"),
    ), ""


def _keys_named(rows, mapping, book):
    """The (serial, day) each unreadable row names, so its date is not listed as missing."""
    found = set()
    for row in rows:
        wells = book.by_key.get(_cell(row, mapping, "well").casefold(), set())
        try:
            day = _day_of(parse_moment(_cell(row, mapping, "date")))
        except ValueError:
            continue
        serial = _cell(row, mapping, "meter")
        meter = book.meter_named(serial) if serial else None
        for well_id in wells:
            for link in [] if serial else book.current_of_well.get(well_id, []):
                found.add((link.meter.serial_number, day))
        if meter is not None:
            found.add((meter.serial_number, day))
    return found


def _find_meters(rows, book, unit, comparison):
    """Give each row its meter; a row that has none goes to ``refused`` or ``unclear``."""
    found, adding = [], []

    def label(row, serial):
        parts = [book.wells[row.well_id][0], serial, row.day.isoformat()]
        return ", ".join(part for part in parts if part)

    def drop(where, row, sentence):
        where.append(entry([row.line], label(row, row.serial), reason=sentence))

    for row in rows:
        current = book.current_of_well.get(row.well_id, [])
        if not row.serial:
            counting = [link for link in current if link.counts_on(row.day)]
            # With two or more meters counting, a matching figure does not say which.
            held = book.holding(row) if len(counting) < 2 else None
            if held is not None:
                # Already saved: it stays on its own meter and is counted as unchanged.
                row.meter, row.saved = held, True
                found.append(row)
            elif len(counting) == 1:
                row.meter = counting[0].meter
                found.append(row)
            elif current and not counting:
                drop(comparison.unclear, row,
                     " ".join(off_well_sentence(link, row.day) for link in current))
            elif current:
                drop(comparison.unclear, row, "This row needs a serial number because the well has more than one meter.")
            else:
                drop(comparison.refused, row, "This row needs a serial number because the well does not have a current meter.")
            continue
        meter = book.meter_named(row.serial)
        if meter is None:
            before = book.removed_after(row)
            if current:
                serials = " and ".join(link.meter.serial_number for link in current)
                drop(comparison.unclear, row,
                     f"This reading is not saved. The file gives a new serial number, {row.serial}, "
                     f"and the well still has a current meter, {serials}. Correct a typing mistake "
                     f"in {row.serial} in the file. {row.serial} may instead be a new meter that "
                     f"replaced {serials}. A replaced meter needs a host administrator, who enters "
                     "the date the old meter was removed and clears Is current under Well meters "
                     "in the admin site. Then import the file again.")
            elif before:
                drop(comparison.unclear, row,
                     f"New meter {row.serial} cannot have a reading before "
                     f"{before.removed_date.isoformat()} because meter "
                     f"{before.meter.serial_number} was removed from this well on that date.")
            else:
                adding.append(row)
        elif any(
            link.well_id == row.well_id and link.counts_on(row.day)
            for link in book.links_of_meter.get(meter.serial_number, [])
        ):
            row.meter = meter
            found.append(row)
        else:
            here = [
                link for link in book.links_of_meter.get(meter.serial_number, [])
                if link.well_id == row.well_id
            ]
            drop(comparison.unclear, row, " ".join(
                off_well_sentence(link, row.day) for link in here
            ) or readings.not_on_well_sentence(row.serial, row.day))

    serials_of_well, wells_of_serial = {}, {}
    for row in adding:
        serials_of_well.setdefault(row.well_id, set()).add(row.serial.casefold())
        wells_of_serial.setdefault(row.serial.casefold(), set()).add(row.well_id)
    made = {}
    for row in adding:
        key = row.serial.casefold()
        if len(serials_of_well[row.well_id]) > 1:
            drop(comparison.unclear, row, "This file has more than one new serial number for this well.")
        elif len(wells_of_serial[key]) > 1:
            drop(comparison.unclear, row, "This file has this new serial number on more than one well.")
        elif not unit:
            drop(comparison.refused, row,
                 f"To add new meter {row.serial}, choose its unit in the menu or with --unit.")
        else:
            row.meter = made.setdefault(
                key, Meter(serial_number=row.serial, unit=unit, meter_type="totalizer")
            )
            found.append(row)

    kept = []
    for row in found:
        row.label = label(row, row.meter.serial_number)
        if row.saved:
            kept.append(row)
        elif row.meter.unit == "cfs":
            drop(comparison.refused, row, CFS_SENTENCE)
        elif unit and row.meter.unit != unit:
            drop(comparison.refused, row,
                 f"Meter {row.meter.serial_number} reads in "
                 f"{row.meter.get_unit_display().lower()}, but the unit chosen for this import "
                 f"is {_UNIT_WORDS[unit]}.")
        else:
            kept.append(row)
    return sorted(kept, key=lambda row: row.line)


def _sides(value):
    return {"current_value": value}


def _listed(records):
    if not records:
        return {}
    if len(records) == 1:
        return _sides(records[0].current_value)
    return _sides("; ".join(f"{r.current_value:f}" for r in records))


def _history_of(book):
    """``(struck, held, moved, states)`` by (serial, day), as the water level import works them out."""
    by_pk = {r.pk: r for r in book.everything}

    def key_of(record):
        return (record.meter.serial_number, _day_of(record.reading_date))

    struck = {}
    for record in book.everything:
        if record.pk not in book.counting:
            struck.setdefault(key_of(record), []).append(record)
    successors = {r.replaces_id: r for r in book.everything if r.replaces_id}
    moved = set()
    for key, gone in struck.items():
        for record in gone:
            end = moved_from(record, successors, book.counting)
            if end is not None and key_of(end) != key:
                moved.add(key)
    meter_ids = {r.meter_id for r in book.everything}
    states = past_states(
        MeterReading, {"meter__in": meter_ids}, ("meter", "reading_date", "current_value")
    )
    serial_of = {r.meter_id: r.meter.serial_number for r in book.everything}
    held = {}
    for pk, history in states.items():
        if pk not in book.counting or pk not in by_pk:
            continue
        now = (key_of(by_pk[pk]), by_pk[pk].current_value)
        for state in history:
            key = (serial_of.get(state["meter"]), _day_of(state["reading_date"]))
            if (key, state["current_value"]) != now:
                held.setdefault(key, set()).add(state["current_value"])
            if key != now[0]:
                moved.add(key)
    return struck, held, moved, states


def _compare(rows, book, comparison):
    """``(fresh, changes, matched, held_keys)``: rows new to the file's keys, and changed ones."""
    struck, held, moved, states = _history_of(book)
    groups = {}
    for row in rows:
        group = groups.setdefault((row.meter.serial_number, row.day), [])
        if any(other.value == row.value for other in group):
            comparison.repeated += 1
        else:
            group.append(row)
    fresh, changes, matched, held_keys = [], [], set(), set()
    for key, group in groups.items():
        records = [
            r for r in book.on_file.get(key[0], []) if _day_of(r.reading_date) == key[1]
        ]
        left = []
        for row in group:
            same = next(
                (r for r in records if r.pk not in matched and r.current_value == row.value), None
            )
            if same is None:
                left.append(row)
            else:
                matched.add(same.pk)
                comparison.unchanged += 1
        if not left:
            continue
        open_records = [r for r in records if r.pk not in matched]
        if len(group) > 1:
            comparison.unclear.extend(
                entry([row.line], row.label, _listed(open_records), _sides(row.value),
                      "Two or more rows have different readings for this meter on this date.")
                for row in left
            )
            matched.update(r.pk for r in records)
            held_keys.add(key)
            continue
        [row] = left
        old, new = _listed(open_records), _sides(row.value)
        matched.update(r.pk for r in records)
        if book.finalized(row.day):
            comparison.finalized.append(entry([row.line], row.label, old, new))
        elif (
            any(r.current_value == row.value for r in struck.get(key, []))
            or row.value in held.get(key, ())
        ):
            comparison.kept.append(entry(
                [row.line], row.label, old, new,
                "A reading with this figure was voided, replaced or edited in OpenH2O.",
            ))
            held_keys.add(key)
        elif not records:
            if key in moved:
                comparison.kept.append(entry(
                    [row.line], row.label, {}, new,
                    "Someone moved this meter reading to another date or meter, and this row still "
                    "has the old one. It is not saved because it may be the same reading. Add a "
                    "separate reading on the well's page.",
                ))
                held_keys.add(key)
            else:
                fresh.append(row)
        elif len(records) > 1:
            comparison.unclear.append(entry(
                [row.line], row.label, old, new, "The meter has two or more readings for this date.",
            ))
        else:
            [record] = records
            if corrected_by_a_person(record) or edited_fields(
                record, states.get(record.pk, []), ["current_value"]
            ):
                comparison.kept.append(entry(
                    [row.line], row.label, old, new, "A person corrected this reading in OpenH2O.",
                ))
                continue
            later = next(
                (r for r in book.on_file[key[0]] if _day_of(r.reading_date) > row.day), None
            )
            if later is not None and book.finalized(_day_of(later.reading_date)):
                comparison.refused.append(entry(
                    [row.line], row.label,
                    reason=book.before_finalized(_day_of(later.reading_date)),
                ))
            else:
                changes.append((row, record))
    return fresh, changes, matched, held_keys


def _change_of(row, record):
    old, new = {"current_value": record.current_value}, {"current_value": row.value}
    if row.estimated is not None and row.estimated != (record.quality == "estimated"):
        old["quality"] = record.quality
        new["quality"] = "estimated" if row.estimated else "provisional"
    if row.notes and row.notes != record.notes:
        old["notes"], new["notes"] = record.notes, row.notes
    return _ReadingChange([row.line], row.label, record, old, new, reason=row.reason or None)


def _list_missing(rows, book, comparison, matched, held_keys):
    """Current readings of the file's meters, from its first date to its last, no row matched."""
    if not rows:
        return
    first, last = min(r.day for r in rows), max(r.day for r in rows)
    wells = {r.meter.serial_number: book.wells[r.well_id][0] for r in rows}
    for serial, well in wells.items():
        for record in book.on_file.get(serial, []):
            day = _day_of(record.reading_date)
            if first <= day <= last and record.pk not in matched and (serial, day) not in held_keys:
                comparison.missing.append(entry(
                    [], f"{well}, {serial}, {day.isoformat()}", _sides(record.current_value)
                ))


def _without_serial(book, rows):
    """What the report lists for the rows that gave no serial number: the meter of each."""
    found = []
    for row in sorted((r for r in rows if not r.serial), key=lambda r: r.line):
        item = entry([row.line], row.label, {}, {"current_value": plain(row.value)})
        item.update(
            well=book.wells[row.well_id][0], date=row.day.isoformat(),
            meter=row.meter.serial_number,
        )
        found.append(item)
    return found


def import_readings(rows, mapping, *, unit="", file_name="", accept_changes=False,
                    accept_token=None, dry_run=True, user=None):
    """What importing ``rows`` does, row by row; ``dry_run`` writes nothing.

    Returns ``(comparison, errors, sentence)``: the Comparison, each row that
    could not be saved as ``{"line", "message"}`` and the sentence about the
    calculation this run asked for.
    """
    comparison = Comparison(
        "meter_readings", file_name, dry_run=dry_run, accept_changes=accept_changes
    )
    with transaction.atomic():
        book = Book()
        parsed, unread = [], []
        for index, raw in enumerate(rows):
            row, problem = _read_row(index + 2, raw, mapping, book)
            if problem:
                comparison.refused.append(entry([index + 2], reason=problem))
                unread.append(raw)
            else:
                parsed.append(row)
        book.load_saved(parsed)
        found = _find_meters(parsed, book, unit, comparison)
        book.load_readings({row.meter.serial_number for row in found})
        fresh, changes, matched, held_keys = _compare(found, book, comparison)
        held_keys |= _keys_named(unread, mapping, book)
        skipped = [name for name in (rows[0] if rows else {}) if name and name not in mapping.values()]
        if skipped:
            columns_word = "this column" if len(skipped) == 1 else "these columns"
            comparison.note([], f"OpenH2O does not read {columns_word}: {', '.join(skipped)}.")
        placed = place(book, fresh, changes)

        for row in placed.refused:
            comparison.refused.append(entry([row.line], row.label, reason=row.reason))
        comparison.check = [
            entry([row.line], row.label, {}, _sides(row.value), row.reason) for row in placed.check
        ]
        comparison.changed = [_change_of(row, record) for row, record in placed.changes]
        _list_missing(found, book, comparison, matched, held_keys)

        apply_changes(comparison, user=user, accept_token=accept_token)
        going = placed.new + (placed.check if comparison.accept_changes else [])
        adding = {}
        for row in going:
            if row.meter.pk is None:
                adding.setdefault(row.meter.serial_number, []).append(row)
        for serial, group in adding.items():
            comparison.note(
                [row.line for row in group],
                f"OpenH2O adds meter {serial} to {book.wells[group[0].well_id][0]} with "
                f"this import. The meter reads in {_UNIT_WORDS[group[0].meter.unit]}.",
            )
        months = set()
        if dry_run:
            comparison.new = len(going)
        else:
            saved, refused, months = insert(book, going, user=user)
            comparison.new = len(saved)
            for row in refused:
                comparison.refuse_at_saving(entry([row.line], row.label, reason=row.reason))
        if comparison.accept_changes:
            kept = comparison.check
            if not dry_run:
                # Only what was saved is listed as saved.
                rows_saved = {row for row, _record in saved}
                kept = [item for item, row in zip(kept, placed.check) if row in rows_saved]
            comparison.check, comparison.checks_saved = kept, len(kept)

        # A preview lists what would be given to a meter, an import what was saved.
        if dry_run:
            listed = placed.new + placed.check + [row for row, _record in placed.changes]
        else:
            changed = {line for change in comparison.changed if change.saved for line in change.rows}
            listed = [row for row, _record in saved]
            listed += [row for row, _record in placed.changes if row.line in changed]
        comparison.no_serial = _without_serial(book, listed)

    sentence = ""
    if not dry_run:
        months |= {dt.date.fromisoformat(f"{m}-01") for m in comparison.months}
        sentence = recalculate(
            months, user=user, trigger="ledger_saved" if comparison.new else "record_corrected"
        )
    errors = [
        {"line": line, "message": item["reason"]}
        for item in comparison.refused if item not in comparison.not_saved
        for line in item["rows"]
    ]
    return comparison, sorted(errors, key=lambda e: e["line"]), sentence


def commit_stored_meter_readings(pending):
    """Write the stored file with the confirmed column matches; runs in the import worker."""
    with pending_imports.stored_file(pending) as file:
        _columns, rows = parse_csv(file, pending.original_name)
    comparison, errors, sentence = import_readings(
        rows, pending.settings.get("mapping", {}), unit=pending.settings.get("unit", ""),
        file_name=pending.original_name,
        accept_token=pending.settings.get("accept_changes") or None,
        dry_run=False, user=pending.user,
    )
    groups, not_listed = pending_imports.cap_error_rows(group_errors(errors))
    return {
        "created": comparison.new,
        "skipped_duplicates": comparison.unchanged + comparison.repeated,
        "tick_stale": comparison.tick_stale,
        "compared": pending_imports.comparison_for_screen(comparison),
        "recalculation_line": sentence,
        "error_count": len(errors),
        "error_groups": groups,
        "error_groups_not_listed": not_listed,
    }


# ---------------------------------------------------------------------------
# The Meter readings page
# ---------------------------------------------------------------------------


def save_typed(rows, accepted, *, user):
    """Save readings typed on the Meter readings page.

    ``rows`` are :class:`Reading` rows with their meter; ``accepted`` maps a
    row's ``line`` to the key its box carried. Returns ``(saved, waiting,
    sentence)``: the ``(row, MeterReading)`` pairs, ``{line: (reason, key)}``
    for the rows not saved (the key is "" unless the box can save the row) and
    the calculation sentence.
    """
    waiting = {}
    with transaction.atomic():
        book = Book()
        book.load_readings({row.meter.serial_number for row in rows})
        fresh, taken = [], set()
        for row in rows:
            key = (row.meter.serial_number, row.day)
            if row.meter.unit == "cfs":
                reason = CFS_SENTENCE
            elif not book.link_of(row).counts_on(row.day):
                reason = off_well_sentence(book.link_of(row), row.day)
            elif book.finalized(row.day):
                reason = book.finalized(row.day)
            elif any(_day_of(r.reading_date) == row.day for r in book.on_file.get(key[0], [])):
                reason = ON_FILE_SENTENCE
            elif key in taken:
                reason = TAKEN_SENTENCE
            else:
                taken.add(key)
                fresh.append(row)
                continue
            waiting[row.line] = (reason, "")
        placed = place(book, fresh)
        for row in placed.refused:
            waiting[row.line] = (row.reason, "")
        going = list(placed.new)
        for row in placed.check:
            key = odd_key(row)
            if accepted.get(row.line) == key:
                going.append(row)
            else:
                waiting[row.line] = (row.reason, key)
        saved, refused, months = insert(book, going, user=user)
        for row in refused:
            waiting[row.line] = (row.reason, "")
    return saved, waiting, recalculate(months, user=user)


def odd_key(row):
    """What the box beside an odd reading carries."""
    return readings.box_key(row.day, row.value, row.reason)
