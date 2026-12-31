# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import water levels from a CSV file: DWR's groundwater level export or a field sheet.

The page (``wells/views.py``) saves the upload through ``core/pending_imports.py``
(kind ``water_levels``) and this module does the two jobs the page needs:

* ``parse_csv`` and ``auto_map`` read the file and guess which column holds
  which field, from DWR's column names and a few plain ones;
* ``plan_rows`` puts every row in one place (``core/import_compare.py``): a new
  level, one already on file, a revision of one, or an error with a sentence;
  ``commit_stored_water_levels`` writes the new ones and the accepted
  revisions. The preview and the commit run the same ``plan_rows``, so what the
  preview counts is what Import writes.

A well can be measured twice in one day, so a row is paired with the levels of
its well and local date: an equal depth or reason first, and where both carry a
time of day, a different time is another measurement. One row and one level
left over is a revision.

A row is one of two things, like the well page's form: a depth, or a visit
where no depth could be read and a reason says why. DWR's quality column is a
reason for no measurement on some rows and a note about a measured row on
others, so a reason beside a depth is kept in the notes, never refused.
"""
import csv
import datetime as dt
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone

from accounting.locks import finalized_span_message, finalized_spans
from core import pending_imports
from core.import_compare import (
    Change,
    Comparison,
    apply_changes,
    corrected_by_a_person,
    edited_fields,
    entry,
    figures_text,
    moved_from,
    past_states,
)
from core.geofiles import MAX_UPLOAD_BYTES, too_large_message
from measurements.models import (
    NO_MEASUREMENT_REASONS,
    WATER_LEVEL_METHODS,
    WaterMeasurement,
)
from standards.models import ObservedProperty
from wells.forms import DEPTH_PROPERTY_KEY, level_moment
from wells.models import Well

NO_FILE_MESSAGE = "Choose a file to upload."
NOT_CSV_MESSAGE = "This page imports CSV files only. Save the file as CSV and upload it again."
NO_COLUMNS_MESSAGE = "This file has no column names on its first line."
NO_ROWS_MESSAGE = "This file has column names but no rows below them."
MAPPING_REFUSAL = (
    "Match a column to Well and Date, and to Depth or Reason, then press Import."
)

#: The fields a file can carry, in the order the matching step lists them.
FIELDS = (
    ("well", "Well"),
    ("date", "Date"),
    ("depth", "Depth"),
    ("reason", "Reason"),
    ("method", "Method"),
    ("notes", "Notes"),
)

#: The column names each field is matched from, lower case, best guess first.
#: DWR's own export names lead each list.
ALIASES = {
    "well": ("well_name", "well", "name", "state_well_number", "wcr_number"),
    "date": ("msmt_date", "date", "measurement_date"),
    "depth": ("gse_gwe", "depth", "depth_to_water"),
    "reason": ("wlm_qa_desc", "wlm_qa_detail", "reason", "no_measurement_reason"),
    "method": ("wlm_desc", "wlm_mthd_desc", "method"),
    "notes": ("msmt_cmt", "notes"),
}

#: How many of a message's rows the Row errors table lists before it stops.
ROW_ERROR_FIRST_ROWS = 5

_REASONS = {value.casefold(): value for value, _label in NO_MEASUREMENT_REASONS}
_METHODS = {value.casefold(): value for value, _label in WATER_LEVEL_METHODS}

_ISO_DATE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})"
    r"(?:[T ]+(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?$"
)
_US_DATE = re.compile(
    r"^(\d{1,2})/(\d{1,2})/(\d{4})"
    r"(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([AaPp])[Mm])?)?$"
)
_FOUR_PLACES = Decimal("0.0001")
#: Any depth at or above this rounds past what the column holds (14 digits, 4 after the point).
_LARGEST_DEPTH = Decimal("9999999999.99995")


# ---------------------------------------------------------------------------
# Reading the file
# ---------------------------------------------------------------------------


def parse_csv(file, filename=""):
    """``(columns, rows)`` of an uploaded or stored CSV; rows are dicts of strings.

    Raises ImportError with the sentence the page shows for a file that is not
    a CSV, is over the size ceiling, has no column names or has no rows.
    """
    name = (filename or "").lower()
    if name and not name.endswith(".csv"):
        raise ImportError(NOT_CSV_MESSAGE)
    size = getattr(file, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise ImportError(too_large_message(size))
    raw = file.read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    columns = list(reader.fieldnames or [])
    if not columns:
        raise ImportError(NO_COLUMNS_MESSAGE)
    rows = [{k: ("" if v is None else v) for k, v in row.items()} for row in reader]
    if not rows:
        raise ImportError(NO_ROWS_MESSAGE)
    return columns, rows


def auto_map(columns):
    """``{field: column}`` guessed from the column names, case and spaces aside."""
    mapping = {}
    for field, _label in FIELDS:
        for alias in ALIASES[field]:
            match = next((c for c in columns if c and c.strip().lower() == alias), None)
            if match is not None:
                mapping[field] = match
                break
    return mapping


def posted_mapping(data):
    """The ``map:<field>`` values a form posted, for the columns it named."""
    mapping = {}
    for field, _label in FIELDS:
        column = data.get(f"map:{field}", "")
        if column:
            mapping[field] = column
    return mapping


def mapping_refusal(mapping):
    """One sentence when the mapping cannot make a level, else an empty string."""
    if not mapping.get("well") or not mapping.get("date"):
        return MAPPING_REFUSAL
    if not mapping.get("depth") and not mapping.get("reason"):
        return MAPPING_REFUSAL
    return ""


# ---------------------------------------------------------------------------
# Reading a cell
# ---------------------------------------------------------------------------


def parse_moment(text):
    """The aware date and time of ``text``: YYYY-MM-DD or M/D/YYYY, with or without a time.

    A time is kept in the site's time zone; a date alone is noon. Raises
    ValueError for anything else, including a day that is not on the calendar.
    """
    text = text.strip()
    match = _ISO_DATE.match(text)
    if match:
        year, month, day, hour, minute, second = match.groups()
        ampm = None
    else:
        match = _US_DATE.match(text)
        if not match:
            raise ValueError(text)
        month, day, year, hour, minute, second, ampm = match.groups()
    if hour is None:
        return level_moment(dt.date(int(year), int(month), int(day)))
    hour = int(hour)
    if ampm:
        if not 1 <= hour <= 12:
            raise ValueError(text)
        hour = hour % 12 + (12 if ampm.lower() == "p" else 0)
    naive = dt.datetime(int(year), int(month), int(day), hour, int(minute), int(second or 0))
    return timezone.make_aware(naive)


def _canonical(table, text):
    return table.get(text.strip().replace("’", "'").casefold())


def _cell(row, mapping, field):
    column = mapping.get(field)
    if not column:
        return ""
    return (row.get(column) or "").strip()


# ---------------------------------------------------------------------------
# Deciding what each row is
# ---------------------------------------------------------------------------


def _well_lookup():
    """``(by_key, labels)``: well ids for each name, state well number or WCR number, and each well's record name."""
    by_key = {}
    labels = {}
    for pk, name, registration_id, state_number, wcr_number in Well.objects.values_list(
        "pk", "name", "well_registration_id", "state_well_number", "wcr_number"
    ):
        labels[pk] = f"{registration_id or name} depth to water"
        for key in (name, state_number, wcr_number):
            if key and key.strip():
                by_key.setdefault(key.strip().casefold(), set()).add(pk)
    return by_key, labels


_DEPTH_LEVELS = Q(observed_property__key=DEPTH_PROPERTY_KEY) | Q(
    measurement_type="groundwater_level"
)
_NOON = dt.time(12, 0)


#: Why a row is listed as unclear, for a caller that prints the reasons.
_CANNOT_TELL = (
    "This could be a revision of a saved level or another measurement."
)


def _figure(value, reason):
    """What a level says: its depth, or the reason none was read."""
    if value is not None:
        return ("depth", value.quantize(_FOUR_PLACES))
    return ("reason", reason)


def _day_of(moment):
    return timezone.localtime(moment).date()


def _time_of(moment):
    """The time of day a level on file carries, or None: noon is what a date alone is given."""
    local = timezone.localtime(moment).time()
    return None if local == _NOON else local


def _same_time(row_time, on_file_time):
    """A different time is another measurement only when both carry one."""
    return row_time is None or on_file_time is None or row_time == on_file_time


def _is_a_move(before, now):
    """Whether a level left the (date key, time of day) ``before``. Giving a time
    to a level that had none is not a move."""
    (key, when), (key_now, when_now) = before, now
    return key != key_now or (when is not None and when != when_now)


def _on_file(well_ids):
    """The wells' depth levels: ``(current, struck, held, moved, states)``.

    ``current`` and ``struck`` are records by (well, local date); ``held`` what
    each level that still counts said before and says no longer, by the same
    key; ``moved`` the times of day, by the same key, that a person's correction
    or edit took a level from.
    """
    records = WaterMeasurement.objects.filter(well_id__in=well_ids)
    depth = records.filter(_DEPTH_LEVELS)
    counting = set(depth.current().values_list("pk", flat=True))
    everything = list(depth.order_by("measurement_date", "pk"))

    def key_of(record):
        return (record.well_id, _day_of(record.measurement_date))

    current, struck = {}, {}
    for record in everything:
        (current if record.pk in counting else struck).setdefault(key_of(record), []).append(record)
    def place(record):
        return key_of(record), _time_of(record.measurement_date)

    successors = {r.replaces_id: r for r in everything if r.replaces_id}
    moved = {}
    for key, gone in struck.items():
        for record in gone:
            end = moved_from(record, successors, counting)
            if end is not None and _is_a_move(place(record), place(end)):
                moved.setdefault(key, set()).add(_time_of(record.measurement_date))
    states = past_states(
        WaterMeasurement, {"well__in": well_ids},
        ("well", "measurement_date", "value", "no_measurement_reason"),
    )
    now_at = {
        r.pk: (*place(r), _figure(r.value, r.no_measurement_reason))
        for r in everything if r.pk in counting
    }
    held = {}
    for pk, history in states.items():
        if pk not in now_at:
            continue
        for state in history:
            key = (state["well"], _day_of(state["measurement_date"]))
            when = _time_of(state["measurement_date"])
            figure = _figure(state["value"], state["no_measurement_reason"])
            # What the level says now is not its history.
            if (key, when, figure) != now_at[pk]:
                held.setdefault(key, []).append((figure, when))
            if _is_a_move((key, when), now_at[pk][:2]):
                moved.setdefault(key, set()).add(when)
    return current, struck, held, moved, states


def _sides(value, reason):
    return {"value": value, "no_measurement_reason": reason}


def _listed(records):
    """What is on file for a list line: one level, or each of several."""
    if len(records) == 1:
        return _sides(records[0].value, records[0].no_measurement_reason)
    if not records:
        return {}
    texts = [figures_text(_sides(r.value, r.no_measurement_reason)) for r in records]
    return _sides("; ".join(texts), "")


def plan_rows(rows, mapping, *, file_name="", accept_changes=False, dry_run=True):
    """What importing ``rows`` with ``mapping`` would do, row by row.

    Returns ``{"new": [...], "duplicates": n, "errors": [...], "comparison"}``.
    Each new level is a dict ready to save; each error is ``{"line", "message"}``
    with ``line`` the row's number as a spreadsheet counts it (the header is row
    1). ``duplicates`` counts the levels already on file or repeated in the file.
    ``comparison`` (core.import_compare.Comparison) lists the revisions and the
    levels left alone; nothing is written here.
    """
    by_key, labels = _well_lookup()
    parsed = []
    errors = []
    unreadable = set()
    for index, row in enumerate(rows):
        line = index + 2
        outcome = _read_row(row, mapping, by_key)
        if isinstance(outcome, str):
            errors.append({"line": line, "message": outcome})
            day = _day_named(row, mapping, by_key)
            if day:
                unreadable.add(day)
        else:
            outcome["line"] = line
            outcome["name"] = labels[outcome["well_id"]]
            parsed.append(outcome)

    comparison = Comparison(
        "water_levels", file_name, dry_run=dry_run, accept_changes=accept_changes,
    )
    new = _compare_levels(parsed, comparison, unreadable)
    comparison.new = len(new)
    comparison.refused = [entry([e["line"]], reason=e["message"]) for e in errors]
    return {
        "new": new,
        "duplicates": comparison.unchanged + comparison.repeated,
        "errors": errors,
        "comparison": comparison,
    }


def _day_named(row, mapping, by_key):
    """The (well id, date) a row that could not be read names, or None."""
    wells = by_key.get(_cell(row, mapping, "well").casefold(), set())
    try:
        moment = parse_moment(_cell(row, mapping, "date"))
    except ValueError:
        return None
    if len(wells) != 1:
        return None
    return (next(iter(wells)), _day_of(moment))


def _split_repeats(parsed):
    """``(rows, repeats)``. Rows of one date with one depth or reason are one
    level for each time of day they give; a row with no time adds none where
    another gives one."""
    groups = {}
    for level in parsed:
        groups.setdefault((*level["key"], level["figure"]), []).append(level)
    kept = set()
    for group in groups.values():
        times = {}
        for level in group:
            if level["time"] is not None:
                times.setdefault(level["time"], level)
        chosen = list(times.values()) or [group[0]]
        kept.update(level["line"] for level in chosen)
    return (
        [level for level in parsed if level["line"] in kept],
        [level for level in parsed if level["line"] not in kept],
    )


def _compare_levels(parsed, comparison, unreadable):
    """Put each readable row in its place; returns the new levels."""
    if not parsed:
        return []
    current, struck, held, moved, states = _on_file({level["well_id"] for level in parsed})
    spans = finalized_spans()

    for level in parsed:
        level["day"] = _day_of(level["moment"])
        level["key"] = (level["well_id"], level["day"])
        level["time"] = timezone.localtime(level["moment"]).time() if level["timed"] else None
        level["figure"] = _figure(level["value"], level["reason"])

    # An equal depth or reason is paired first, one level to one row, a repeated
    # row included: it can stand for a second identical level.
    rows, repeats = _split_repeats(parsed)
    taken = set()

    def pair(level):
        for exact in (True, False):
            for record in current.get(level["key"], []):
                when = _time_of(record.measurement_date)
                if (
                    record.pk not in taken
                    and _figure(record.value, record.no_measurement_reason) == level["figure"]
                    and (when == level["time"] if exact else _same_time(level["time"], when))
                ):
                    taken.add(record.pk)
                    return True
        return False

    left = []
    for level in rows:
        if pair(level):
            comparison.unchanged += 1
        else:
            left.append(level)
    comparison.repeated = len(repeats)
    for level in repeats:
        pair(level)

    def open_levels(level):
        return [
            r for r in current.get(level["key"], [])
            if r.pk not in taken and _same_time(level["time"], _time_of(r.measurement_date))
        ]

    named = set()
    kept_keys = set()
    undecided = []
    for level in left:
        found = open_levels(level)
        label = f"{level['name']}, {level['day'].isoformat()}"
        figure = _sides(level["value"], level["reason"])
        if finalized_span_message(level["day"], spans):
            comparison.finalized.append(entry([level["line"]], label, _listed(found), figure))
            named.update(r.pk for r in found)
        elif any(
            _figure(r.value, r.no_measurement_reason) == level["figure"]
            and _same_time(level["time"], _time_of(r.measurement_date))
            for r in struck.get(level["key"], [])
        ) or any(
            said == level["figure"] and _same_time(level["time"], when)
            for said, when in held.get(level["key"], [])
        ):
            comparison.kept.append(entry(
                [level["line"]], label, _listed(found), figure,
                "A level with this depth or reason was voided, replaced or edited in OpenH2O.",
            ))
            kept_keys.add(level["key"])
        else:
            undecided.append(level)

    rows_of = {}
    for level in undecided:
        rows_of.setdefault(level["key"], []).append(level)
    new = []
    for level in undecided:
        found = open_levels(level)
        label = f"{level['name']}, {level['day'].isoformat()}"
        figure = _sides(level["value"], level["reason"])
        if not found:
            if any(_same_time(level["time"], when) for when in moved.get(level["key"], ())):
                comparison.kept.append(entry(
                    [level["line"]], label, {}, figure,
                    "Someone moved this water level to another date or time, and this row still has "
                    "the old one. It is not saved because it may be the same visit. Add a level "
                    "from a separate visit on the well's page.",
                ))
                kept_keys.add(level["key"])
            else:
                new.append(level)
            continue
        named.update(r.pk for r in found)
        rivals = [
            other for other in rows_of[level["key"]]
            if _same_time(other["time"], _time_of(found[0].measurement_date))
        ]
        if len(found) > 1 or len(rivals) > 1:
            comparison.unclear.append(entry(
                [level["line"]], label, _listed(found), figure,
                _CANNOT_TELL,
            ))
            continue
        [record] = found
        old = _sides(record.value, record.no_measurement_reason)
        if corrected_by_a_person(record) or edited_fields(
            record, states.get(record.pk, []), ["value", "no_measurement_reason"]
        ):
            comparison.kept.append(entry(
                [level["line"]], label, old, figure, "A person corrected this level in OpenH2O.",
            ))
            kept_keys.add(level["key"])
        # Noon on file may be a date with no time, so a row at another time may
        # be that level revised or another measurement.
        elif level["time"] not in (None, _NOON) and _time_of(record.measurement_date) is None:
            comparison.unclear.append(entry(
                [level["line"]], label, old, figure,
                _CANNOT_TELL,
            ))
        else:
            comparison.changed.append(Change([level["line"]], label, record, old, figure))

    _list_missing(parsed, current, comparison, taken | named, kept_keys | unreadable)
    return new


def _list_missing(parsed, current, comparison, matched, held_keys):
    """Current levels of the file's wells, from its first date to its last, that no
    row matched. A date with a kept or unreadable row is not missing."""
    wells = {level["well_id"] for level in parsed}
    names = {level["well_id"]: level["name"] for level in parsed}
    first = min(level["day"] for level in parsed)
    last = max(level["day"] for level in parsed)
    for (well_id, day), found in sorted(current.items(), key=lambda item: (item[0][1], item[0][0])):
        if well_id not in wells or not first <= day <= last or (well_id, day) in held_keys:
            continue
        comparison.missing.extend(
            entry(
                [], f"{names[well_id]}, {day.isoformat()}",
                _sides(record.value, record.no_measurement_reason),
            )
            for record in found if record.pk not in matched
        )


def _read_row(row, mapping, by_key):
    """A level dict for a good row, or the sentence that says what is wrong with it."""
    well_text = _cell(row, mapping, "well")
    if not well_text:
        return "This row needs a well."
    wells = by_key.get(well_text.casefold(), set())
    if not wells:
        return f"{well_text} does not match a well on file."
    if len(wells) > 1:
        return f"{well_text} matches more than one well on file."
    (well_id,) = wells

    date_text = _cell(row, mapping, "date")
    if not date_text:
        return "This row has no date."
    try:
        moment = parse_moment(date_text)
    except ValueError:
        return f"{date_text} is not a date OpenH2O can read."

    depth_text = _cell(row, mapping, "depth")
    reason_text = _cell(row, mapping, "reason")
    notes = [_cell(row, mapping, "notes")]
    value = None
    reason = ""
    if depth_text:
        try:
            value = Decimal(depth_text)
        except InvalidOperation:
            return f"{depth_text} is not a number."
        if not value.is_finite():
            return f"{depth_text} is not a number."
        if abs(value) >= _LARGEST_DEPTH:
            return f"{depth_text} is too large."
        value = value.quantize(_FOUR_PLACES)
        if reason_text:
            notes.append(f"DWR quality: {reason_text}")
    elif not reason_text:
        return "This row needs a depth or a reason."
    else:
        reason = _canonical(_REASONS, reason_text)
        if reason is None:
            return f"{reason_text} is not one of the reasons on the well page."

    method_text = _cell(row, mapping, "method")
    method = _canonical(_METHODS, method_text) if method_text else ""
    if method is None:
        method = ""
        notes.append(f"Method: {method_text}")

    return {
        "well_id": well_id,
        "moment": moment,
        # Whether the file gave a time of day, not only a date.
        "timed": ":" in date_text,
        "value": value,
        "reason": reason,
        "method": method,
        "notes": "\n".join(part for part in notes if part),
    }


def group_errors(errors):
    """The row errors one entry per distinct message, in the order first met.

    Each entry is ``{"message", "count", "first_rows", "more"}``: how many rows
    carry the message and the lowest of their row numbers.
    """
    groups = {}
    for error in errors:
        groups.setdefault(error["message"], []).append(error["line"])
    return [
        {
            "message": message,
            "count": len(lines),
            "first_rows": sorted(lines)[:ROW_ERROR_FIRST_ROWS],
            "more": len(lines) > ROW_ERROR_FIRST_ROWS,
        }
        for message, lines in groups.items()
    ]


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


def import_levels(rows, mapping, *, file_name="", accept_changes=False, accept_token=None,
                  user=None, dry_run=False):
    """Plan the file and write its new levels and accepted revisions; the one path
    the screen and ``import_water_levels`` share.

    Returns the plan, with ``errors`` holding also the rows refused at saving.
    """
    plan = plan_rows(
        rows, mapping, file_name=file_name, accept_changes=accept_changes, dry_run=dry_run,
    )
    comparison, errors = plan["comparison"], list(plan["errors"])
    prop = ObservedProperty.objects.filter(key=DEPTH_PROPERTY_KEY).first()
    levels = [
        (level["line"], WaterMeasurement(
            name=level["name"],
            measurement_type="groundwater_level",
            observed_property=prop,
            value=level["value"],
            unit="ft",
            measurement_date=level["moment"],
            well_id=level["well_id"],
            source="imported",
            recorded_by_id=user.pk if user else None,
            notes=level["notes"],
            method=level["method"],
            no_measurement_reason=level["reason"],
        ))
        for level in plan["new"]
    ]
    # New levels and revisions of one file are saved together.
    with transaction.atomic():
        unsaved = len(errors)
        comparison.new = _save_new(levels, errors)
        comparison.refused.extend(
            entry([e["line"]], reason=e["message"]) for e in errors[unsaved:]
        )
        before = len(comparison.refused)
        apply_changes(comparison, user=user, accept_token=accept_token)
    errors.extend(
        {"line": item["rows"][0], "message": item["reason"]}
        for item in comparison.refused[before:]
    )
    return {**plan, "errors": errors}


def commit_stored_water_levels(pending):
    """Write the new levels of the stored file with the confirmed column matches,
    and the revisions that were ticked.

    Runs in the import worker (``core/pending_imports.py``); returns the
    context the result block shows.
    """
    with pending_imports.stored_file(pending) as file:
        _columns, rows = parse_csv(file, pending.original_name)
    plan = import_levels(
        rows, pending.settings.get("mapping", {}), file_name=pending.original_name,
        accept_token=pending.settings.get("accept_changes") or None, user=pending.user,
    )
    comparison, errors = plan["comparison"], plan["errors"]
    groups, not_listed = pending_imports.cap_error_rows(group_errors(errors))
    return {
        "created": comparison.new,
        "skipped_duplicates": plan["duplicates"],
        "tick_stale": comparison.tick_stale,
        "compared": pending_imports.comparison_for_screen(comparison),
        "error_count": len(errors),
        "error_groups": groups,
        "error_groups_not_listed": not_listed,
    }


def _save_new(levels, errors):
    """Write the new levels in one batch, or one by one when the batch fails, so a
    level the database refuses leaves the others saved. Returns how many."""
    try:
        with transaction.atomic():
            WaterMeasurement.objects.bulk_create(
                [level for _line, level in levels], batch_size=1000
            )
        return len(levels)
    except DatabaseError:
        pass
    saved = 0
    for line, level in levels:
        try:
            with transaction.atomic():
                level.pk = None
                level.save(force_insert=True)
            saved += 1
        except DatabaseError as exc:
            errors.append({"line": line, "message": (
                "An unexpected error stopped OpenH2O from saving this water level. "
                f"Details: {type(exc).__name__}: {exc}"
            )})
    return saved
