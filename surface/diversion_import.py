# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bulk diversion-volume import against a point of diversion.

Mirrors ``accounting/ledger_import.py``'s shape (read that module first): one
service, two callers (the web upload and the management command), every
coercion counted and named per row. It is its own module rather than a branch
of ``surface/importer.py`` because that module resolves *points and rights*
from the state's fixed LIST headers; this one resolves *monthly volumes*
against a point already on file, in either of two layouts, with unit
conversions and a report-year-to-calendar-month crosswalk neither of the
other importers needs.

Two layouts, recognised by header (``recognise_layout``):

* **The state's Water Use Reported layout** -- one row per ``APPL_ID``,
  ``YEAR``, ``MONTH``, ``DIVERSION_TYPE`` (DIRECT, STORAGE, USE; COMBINED
  before 2015), ``AMOUNT`` in acre-feet. ``MONTH`` is the calendar month
  number (1 = January, 10 = October) -- the source is
  ``six-shapes-2026-09/datasets/shape-1-surface-diverter/PROVENANCE.md``
  lines 121-129. When the file carries its own ``calendar_month`` column
  (``YYYY-MM``), that column is trusted outright; otherwise the calendar
  month is computed from ``SiteConfig.diversion_report_year_rule`` (M2).
* **The operator's book layout** -- a point-ish column (``point``,
  ``local_name``, ``headgate``, ``name`` -- ``headgate`` is an alias of
  ``local_name``), a month source (``date``, first of its month, or
  ``month``), and either a volume-ish column (``volume``, ``acre_feet``,
  ``af``) or, absent that, ``flow_cfs`` and ``hours`` together (rate times
  duration, 1.9835 acre-feet per cfs-day). ``acre_feet``/``af`` are already acre-feet and need no factor
  named; ``volume`` needs a paired ``unit`` column (af / gallons / gal /
  ccf / mg / cfs_hours) to know which factor applies.

Conversions named on every row that needed one: gallons to acre-feet at
325,851 gallons per acre-foot; CCF to gallons at 748.05; MG at 1,000,000
gallons; cfs-hours to acre-feet at 1.9835 acre-feet per cfs-day.

Rules enforced here, in order:

1. Layout recognition, then per-row field validation.
2. TYPE MAPPING. DIRECT -> direct_use, STORAGE -> to_storage, COMBINED is a
   row error naming the year (pre-2015 files never file it). USE has no
   product type of its own -- the USE rule decides whether it is dropped
   (counted, never written), added to the matching DIRECT row's
   ``returned_af`` (USE minus DIRECT, floored at zero and capped at the
   diverted volume), or treated as its own direct_use row. The rule comes
   from the ``use_rule`` keyword when the caller passes one (the
   import screen's own mapping-step question, shown only when the file
   has USE rows); otherwise it falls back to the deployment's remembered
   default, ``SiteConfig.diversion_use_type_rule``.
3. WITHIN-FILE COMBINE. Two or more rows landing on the same (point, month,
   diversion type) -- a book of deliveries often carries two or more
   deliveries a month at one headgate -- are summed into ONE record, never
   written as two. Reported as "N rows combined into one month" per group.
4. POINT RESOLUTION, in order: the state's own ``APPL_POD`` column; else the
   right (``APPL_ID``) when it has exactly one point on file; else a
   point-ish column (local_name / headgate / point / name); else the
   whole-file point chosen in the mapping step. A row that resolves to none
   of these is UNRESOLVED -- reported and never written, kept apart from a
   row error because nothing about the row itself is wrong.
5. VALIDATION. Every candidate row is checked against
   ``DiversionRecord.clean()`` (returned cannot exceed the diverted volume)
   before anything is written.
6. COMPARISON with what is on file (``core/import_compare.py`` states the
   order). The key is (point, month, diversion_type), whatever day of the month
   a record carries, and a month with two records on file, neither holding the
   file's figure, is unclear. An identical row of the file is another
   delivery and is added like any other. A month with a row that cannot be
   read, but whose point, month and type can, is refused whole, because its sum
   would be short. The figures compared are the volume always, the returned
   water only when a row of the month writes it in a ``returned`` column or the
   USE rule made it from a USE row, and the peak flow only when the file gave
   one. A changed figure is saved, as a correction, only when the caller
   accepts the changes.
7. COMMIT. One outer transaction; each new record and each correction gets its
   own savepoint, so one row's unexpected failure does not lose every other row
   already validated.  The reporting period covering each row's month is
   attached the same way ``surface/views.py::diversion_record_create`` does.
"""
from __future__ import annotations

import calendar
import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from accounting.models import ReportingPeriod
from core.import_compare import (
    Change,
    Comparison,
    apply_changes,
    corrected_by_a_person,
    edited_fields,
    entry,
    moved_from,
    past_states,
    plain,
)
from core.models import SiteConfig
from surface.importer import (
    NO_COLUMNS_MESSAGE,
    NO_ROWS_MESSAGE,
    NOT_CSV_MESSAGE,
    too_large_message,
)
from surface.models import DiversionRecord, PointOfDiversion, WaterRight
from surface.points import point_named

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB, the same ceiling every other importer uses

#: The import screen's own USE-row question: same three values as
#: ``SiteConfig.DIVERSION_USE_TYPE_RULE_CHOICES``, but the copy is aimed at
#: someone looking at the rows in THIS file, not at a deployment-wide
#: default -- so the wording differs and lives here, not on the model.
USE_RULE_CHOICES = [
    ("drop", "Ignore them"),
    ("returned", "Count the difference as water returned to the stream"),
    ("as_direct", "Count them as direct diversion"),
]

#: The state's own Water Use Reported header, upper-cased for comparison
#: (recognise_layout). Presence of all five, in any column order, is what
#: marks a file as the state layout.
_STATE_REQUIRED = {"APPL_ID", "YEAR", "MONTH", "DIVERSION_TYPE", "AMOUNT"}

#: Book-layout column aliases, lower-cased. "headgate" is the ditch tender's
#: own word for a local_name; this is the one place it is accepted.
_POINT_COLUMNS = ("local_name", "headgate", "point", "name")
_VOLUME_COLUMNS = ("acre_feet", "af")

#: The conversion factors, named on every row that uses
#: them so a reader never has to trust an unlabeled number.
GALLONS_PER_ACRE_FOOT = Decimal("325851")
GALLONS_PER_CCF = Decimal("748.05")
GALLONS_PER_MG = Decimal("1000000")
#: 1 cfs-day = 1.9835 acre-feet; a cfs-hour is that figure divided by 24.
ACRE_FEET_PER_CFS_DAY = Decimal("1.9835")

_FOUR_PLACES = Decimal("0.0001")


def _figure(written: str) -> Decimal:
    """``written`` as a Decimal; raises InvalidOperation for Infinity and NaN too."""
    value = Decimal(written)
    if not value.is_finite():
        raise InvalidOperation(written)
    return value


#: Whole-file problems (bad extension, no headers, unrecognised layout) raise
#: the plain builtin ``ImportError`` -- the same convention ``surface/importer.py``
#: already uses for the same purpose, so both importers' views catch it the
#: same way.

# ---------------------------------------------------------------------------
# parse_csv / recognise_layout
# ---------------------------------------------------------------------------


def parse_csv(file_obj, filename=""):
    """Parse an uploaded (or opened) CSV into (columns, rows).

    ``rows`` is a list of raw string dicts, exactly as the file wrote them --
    layout recognition and coercion happen later. Raises ImportError on a
    non-CSV extension, an oversized file, no headers, or no data rows.
    """
    name = (filename or "").lower()
    if name and not name.endswith(".csv"):
        raise ImportError(NOT_CSV_MESSAGE)

    size = getattr(file_obj, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise ImportError(too_large_message(size, MAX_UPLOAD_BYTES))

    raw = file_obj.read()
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


#: A book's columns that are read whatever else the file has.
_BOOK_COLUMNS = ("date", "type", "returned", "flow_cfs", "appl_pod", "appl_id")
#: Columns read only when none of the columns before them is in the file.
_BOOK_IN_TURN = (
    (("date",), "month"),
    (("acre_feet",), "af"),
    (_VOLUME_COLUMNS, "volume"),
    (_VOLUME_COLUMNS, "unit"),
    (_VOLUME_COLUMNS + ("volume",), "hours"),
)
_STATE_COLUMNS = tuple(sorted(name.lower() for name in _STATE_REQUIRED)) + (
    "calendar_month", "appl_pod",
)


def headings_read(columns, rows=()):
    """The headings of a file the import takes values from, as its row readers choose
    them. The readers choose row by row, so a column is left out only when the layout
    never reads it, or some row of ``rows`` fills both it and a column read before it.
    """
    try:
        layout = recognise_layout(columns)
    except ImportError:
        return set(columns)  # The import refuses the file itself.
    if layout == "state":
        names = set(_STATE_COLUMNS)
    else:
        names = {*_BOOK_COLUMNS, "acre_feet", *(name for _before, name in _BOOK_IN_TURN)}
    names.update(_POINT_COLUMNS)

    point_of_right: dict = {}

    def gives_the_point(row_l, name):
        """Whether the row's value under ``name`` settles what a later column would."""
        value = row_l.get(name, "")
        if name != "appl_id" or not value:
            return bool(value)
        # A right with no single point falls through to the point column.
        if value not in point_of_right:
            point_of_right[value] = PointOfDiversion.objects.filter(
                water_right__right_id=value
            ).count() == 1
        return point_of_right[value]

    befores = [(before, name) for before, name in _BOOK_IN_TURN] if layout == "book" else []
    befores += [
        (("appl_pod", "appl_id", *_POINT_COLUMNS[:position]), name)
        for position, name in enumerate(_POINT_COLUMNS)
    ]
    for row in rows:
        row_l = _lower_row(row)
        names.difference_update(
            name for before, name in befores
            if row_l.get(name, "") and any(gives_the_point(row_l, one) for one in before)
        )
    return {c for c in columns if c and c.strip().lower() in names}


def heading_names():
    return list(dict.fromkeys(
        (*_BOOK_COLUMNS, "acre_feet", *(name for _before, name in _BOOK_IN_TURN),
         *_POINT_COLUMNS, *_STATE_COLUMNS)
    ))


def recognise_layout(columns):
    """'state' or 'book', by header alone. Raises ImportError naming the

    headers seen when neither is recognised -- never a silent guess.
    """
    upper = {c.strip().upper() for c in columns if c}
    if _STATE_REQUIRED <= upper:
        return "state"

    lower = {c.strip().lower() for c in columns if c}
    has_point = any(col in lower for col in _POINT_COLUMNS)
    has_month = bool({"date", "month"} & lower)
    has_volume = any(col in lower for col in _VOLUME_COLUMNS) or "volume" in lower
    has_flow_hours = {"flow_cfs", "hours"} <= lower
    # A book with no point column (one headgate) is a book: its rows take the
    # point chosen for the whole file on the preview.
    if (has_point or has_month) and (has_volume or has_flow_hours):
        return "book"

    # The import page adds "The tables below list the columns OpenH2O
    # imports." (surface/views.py LAYOUT_TABLES_SENTENCE).
    raise ImportError(
        "OpenH2O does not recognize the columns in this file: " + ", ".join(columns) + "."
    )


# ---------------------------------------------------------------------------
# Conversions -- named on every row that uses one
# ---------------------------------------------------------------------------


def _cfs_hours_to_af(flow_cfs, hours):
    return (flow_cfs * hours / Decimal("24")) * ACRE_FEET_PER_CFS_DAY


def _convert_generic_volume(amount, unit, line_num):
    """('volume' + 'unit' book rows) -> (af, conversion-dict-or-None) | (None, error).

    A blank unit is an error: it used
    to be read as acre-feet with no note, so a book kept in gallons imported
    325,851 times its water.
    """
    written = (unit or "").strip()
    unit = written.lower()
    if not unit:
        return None, "The unit is blank. Enter af, gallons, ccf, mg or cfs_hours."
    if unit in ("af", "acre_feet", "acre-feet", "acre-ft", "ac-ft", "acre feet", "acre ft"):
        return amount, None
    if unit in ("gallons", "gal", "g"):
        af = amount / GALLONS_PER_ACRE_FOOT
        return af, {
            "line": line_num, "from": f"{amount} gallons", "to": "acre-feet",
            "factor": f"{GALLONS_PER_ACRE_FOOT} gallons per acre-foot",
            "value": str(af.quantize(_FOUR_PLACES)),
        }
    if unit == "ccf":
        gallons = amount * GALLONS_PER_CCF
        af = gallons / GALLONS_PER_ACRE_FOOT
        return af, {
            "line": line_num, "from": f"{amount} CCF", "to": "acre-feet",
            "factor": f"{GALLONS_PER_CCF} gallons per CCF, "
                      f"{GALLONS_PER_ACRE_FOOT} gallons per acre-foot",
            "value": str(af.quantize(_FOUR_PLACES)),
        }
    if unit == "mg":
        gallons = amount * GALLONS_PER_MG
        af = gallons / GALLONS_PER_ACRE_FOOT
        return af, {
            "line": line_num, "from": f"{amount} MG", "to": "acre-feet",
            "factor": f"1 MG = {GALLONS_PER_MG} gallons, "
                      f"{GALLONS_PER_ACRE_FOOT} gallons per acre-foot",
            "value": str(af.quantize(_FOUR_PLACES)),
        }
    if unit == "cfs_hours":
        af = amount * (ACRE_FEET_PER_CFS_DAY / Decimal("24"))
        return af, {
            "line": line_num, "from": f"{amount} cfs-hours", "to": "acre-feet",
            "factor": f"{ACRE_FEET_PER_CFS_DAY} acre-feet per cfs-day "
                      f"({ACRE_FEET_PER_CFS_DAY}/24 per cfs-hour)",
            "value": str(af.quantize(_FOUR_PLACES)),
        }
    return None, (
        f"OpenH2O does not recognize the unit '{written}'. "
        "Use af, gallons, ccf, mg or cfs_hours."
    )


# ---------------------------------------------------------------------------
# Point resolution
# ---------------------------------------------------------------------------


def resolve_point(row_l, whole_file_point, *, right_cache, right_points_cache):
    """Resolve one row's point of diversion.

    Order: APPL_POD; else the right (APPL_ID) when it has exactly one point
    on file; else a point-ish column (local_name / headgate / point / name);
    else the whole-file point chosen in the mapping step. A right not on file
    falls through to the point column and the whole-file point.
    Returns (PointOfDiversion, None) or
    (None, reason).
    """
    choose = "choose one point of diversion for the whole file on the preview."
    appl_pod = row_l.get("appl_pod", "").strip()
    if appl_pod:
        point = PointOfDiversion.objects.filter(name=appl_pod).first()
        if point:
            return point, None
        return None, (
            f"No point of diversion on file is named '{appl_pod}'. "
            "Add the point first, or correct the name in the file."
        )

    appl_id = row_l.get("appl_id", "").strip()
    right = None
    if appl_id:
        if appl_id not in right_cache:
            right_cache[appl_id] = WaterRight.objects.filter(right_id=appl_id).first()
        right = right_cache[appl_id]
        if right is not None:
            if right.pk not in right_points_cache:
                right_points_cache[right.pk] = list(
                    PointOfDiversion.objects.filter(water_right=right)
                )
            points = right_points_cache[right.pk]
            if len(points) == 1:
                return points[0], None
        # Not on file, or 0 or several points: fall through to a point
        # column, then the whole-file point.

    for key in _POINT_COLUMNS:
        value = row_l.get(key, "").strip()
        if value:
            point = point_named(value)
            if point:
                return point, None
            return None, (
                f"No point of diversion on file has the name or local name '{value}'. "
                "Add the point first, or correct the name in the file."
            )

    if whole_file_point is not None:
        return whole_file_point, None

    if appl_id and right is None:
        return None, (
            f"No water right on file has the application number {appl_id}. "
            f"Import the water right, or {choose}"
        )
    if appl_id:
        n = len(right_points_cache[right.pk])
        if n == 0:
            return None, (
                f"Water right {appl_id} has no point of diversion on file. "
                f"{choose[0].upper()}{choose[1:]}"
            )
        return None, (
            f"Water right {appl_id} has {n} points of diversion, so OpenH2O cannot "
            f"tell which one this row belongs to. Add an APPL_POD column, or {choose}"
        )
    return None, (
        "This row does not name a point of diversion. Add a point column to the file, "
        f"or {choose}"
    )


# ---------------------------------------------------------------------------
# Report-year to calendar month (M2)
# ---------------------------------------------------------------------------


def _report_year_to_calendar_month(year, month_num, site_config):
    """(date, None) or (None, error) -- the rule stated in the preview names

    which branch ran (rule_sentence, below).
    """
    rule = site_config.diversion_report_year_rule
    if rule == "calendar_year":
        return date(year, month_num, 1), None
    if rule == "season":
        start = site_config.season_start_month
        if not start:
            return None, SEASON_WITHOUT_START
    else:
        start = 10  # water_year: October fixed.
    calendar_year = year - 1 if month_num >= start else year
    return date(calendar_year, month_num, 1), None


#: Delivery Settings now refuses it.
SEASON_WITHOUT_START = (
    "The report year on Delivery Settings is a season with no starting month. "
    "Enter the starting month on Delivery Settings."
)


def rule_sentence(site_config):
    """How YEAR and MONTH become a calendar month, said above the preview's
    settings for a Water Use Reported file only. A season is read as ending in YEAR, as a water year is.
    """
    rule = site_config.diversion_report_year_rule
    if rule == "calendar_year":
        return "OpenH2O reads YEAR and MONTH as the calendar year and month."
    if rule == "season":
        start = site_config.season_start_month
        if not start:
            return SEASON_WITHOUT_START
        start_name = calendar.month_name[start]
        if start == 1:
            span = f"a season starting in {start_name} and ending in December"
        else:
            span = (
                f"a season starting in {start_name} and ending the next "
                f"{calendar.month_name[start - 1]}"
            )
        return (
            f"OpenH2O reads YEAR as {span}, so MONTH {start} through 12 fall in "
            "the calendar year before YEAR."
        )
    return (
        "OpenH2O reads YEAR as the water year ending in September, so MONTH 10, "
        "11 and 12 fall in the calendar year before YEAR."
    )


# ---------------------------------------------------------------------------
# Row processors
# ---------------------------------------------------------------------------

_STATE_TYPE_MAP = {"DIRECT": "direct_use", "STORAGE": "to_storage", "USE": "use"}


def _lower_row(row):
    return {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}


def _calendar_month(raw):
    """``YYYY-MM`` as the first of the month, or None."""
    try:
        year, month = raw.split("-")
        return date(int(year), int(month), 1)
    except (ValueError, TypeError):
        return None


def _process_state_row(line_num, row, *, whole_file_point, right_cache,
                        right_points_cache, site_config):
    row_l = _lower_row(row)
    errors = []

    appl_id = row_l.get("appl_id", "")
    if not appl_id:
        errors.append("APPL_ID is blank.")

    year = None
    year_raw = row_l.get("year", "")
    try:
        year = int(year_raw)
    except ValueError:
        errors.append(f"YEAR '{year_raw}' is not a year.")

    month_num = None
    month_raw = row_l.get("month", "")
    try:
        month_num = int(month_raw)
        if not (1 <= month_num <= 12):
            raise ValueError
    except ValueError:
        errors.append(f"MONTH '{month_raw}' is not a month number from 1 to 12.")

    dtype_written = row_l.get("diversion_type", "").strip()
    dtype_raw = dtype_written.upper()
    # The state writes it "Combined (Direct + Storage)" (its data dictionary;
    # message B row 4), so match the word, not the whole value.
    if dtype_raw.startswith("COMBINED"):
        errors.append(
            "OpenH2O does not import Combined (Direct + Storage) rows. Direct "
            "diversion and storage need separate rows."
        )
    elif dtype_raw not in _STATE_TYPE_MAP:
        errors.append(
            f"OpenH2O does not recognize the diversion type '{dtype_written}'. "
            "Use DIRECT, STORAGE or USE."
        )

    amount = None
    amount_raw = row_l.get("amount", "")
    if not amount_raw:
        errors.append("AMOUNT is blank.")
    else:
        try:
            amount = _figure(amount_raw)
        except InvalidOperation:
            errors.append(f"AMOUNT '{amount_raw}' is not a number.")

    if errors:
        return {"line": line_num, "errors": errors}

    note = None
    calendar_month_raw = row_l.get("calendar_month", "")
    if calendar_month_raw:
        month_date = _calendar_month(calendar_month_raw)
        if month_date is not None:
            note = f"calendar_month column trusted ({calendar_month_raw})"
        else:
            return {
                "line": line_num,
                "errors": [f"calendar_month '{calendar_month_raw}' is not written YYYY-MM."],
            }
    else:
        month_date, rule_error = _report_year_to_calendar_month(year, month_num, site_config)
        if rule_error:
            return {"line": line_num, "errors": [rule_error]}

    point, point_reason = resolve_point(
        row_l, whole_file_point, right_cache=right_cache,
        right_points_cache=right_points_cache,
    )

    return {
        "line": line_num,
        "point": point,
        "point_reason": point_reason,
        "month": month_date,
        "kind": _STATE_TYPE_MAP[dtype_raw],
        "amount_af": amount,
        "returned_af": Decimal("0"),
        "max_flow_cfs": None,
        "conversions": [],
        "note": note,
        "errors": [],
    }


def _parse_book_month(raw):
    for fmt in ("%Y-%m-%d", "%Y-%m", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw, fmt).date().replace(day=1)
        except ValueError:
            continue
    return None


_BOOK_TYPE_MAP = {
    "direct": "direct_use", "direct_use": "direct_use",
    "storage": "to_storage", "to_storage": "to_storage",
    "use": "use",
}


def _process_book_row(line_num, row, *, whole_file_point, right_cache, right_points_cache):
    row_l = _lower_row(row)
    errors: list[str] = []

    month_date = _book_month(row_l, errors)
    kind = _book_kind(row_l, errors)

    conversions: list[dict[str, Any]] = []
    amount = _book_amount(row_l, line_num, errors, conversions)

    returned = Decimal("0")
    returned_raw = row_l.get("returned", "")
    if returned_raw:
        try:
            returned = _figure(returned_raw)
        except InvalidOperation:
            errors.append(f"The returned value '{returned_raw}' is not a number.")

    max_flow_cfs = _book_max_flow(row_l)

    if errors:
        return {"line": line_num, "errors": errors}

    point, point_reason = resolve_point(
        row_l, whole_file_point, right_cache=right_cache,
        right_points_cache=right_points_cache,
    )

    return {
        "line": line_num,
        "point": point,
        "point_reason": point_reason,
        "month": month_date,
        "kind": kind,
        "amount_af": amount,
        "returned_af": returned,
        "returned_written": bool(returned_raw),
        "max_flow_cfs": max_flow_cfs,
        "conversions": conversions,
        "note": None,
        "errors": [],
    }


def _book_month(row_l: dict[str, str], errors: list[str]) -> date | None:
    """The first of the row's month from its date or month column; appends to ``errors`` when unusable."""
    month_date = None
    month_source = None
    for key in ("date", "month"):
        raw = row_l.get(key, "")
        if raw:
            month_source = key
            month_date = _parse_book_month(raw)
            if month_date is None:
                errors.append(
                    f"The {key} '{raw}' is not written YYYY-MM-DD, YYYY-MM or M/D/YYYY."
                )
            break
    if month_source is None:
        errors.append("This row has no date or month.")
    return month_date


def _book_kind(row_l: dict[str, str], errors: list[str]) -> str | None:
    """The diversion type the row names (direct when blank); appends to ``errors`` when unrecognised."""
    type_written = row_l.get("type", "").strip()
    type_raw = type_written.lower()
    if not type_raw:
        kind = "direct_use"
    elif type_raw in _BOOK_TYPE_MAP:
        kind = _BOOK_TYPE_MAP[type_raw]
    else:
        errors.append(
            f"OpenH2O does not recognize the diversion type '{type_written}'. "
            "Use direct, storage or use."
        )
        kind = None
    return kind


def _book_amount(
    row_l: dict[str, str],
    line_num: int,
    errors: list[str],
    conversions: list[dict[str, Any]],
) -> Decimal | None:
    """The row's volume in acre-feet from acre_feet/af, a unit volume, or cfs and hours.

    Appends to ``errors`` and ``conversions`` as it goes.
    """
    amount = None
    acre_feet_col = "acre_feet" if row_l.get("acre_feet", "") else "af"
    acre_feet_raw = row_l.get(acre_feet_col, "")
    volume_raw = row_l.get("volume", "")
    flow_cfs_raw = row_l.get("flow_cfs", "")
    hours_raw = row_l.get("hours", "")

    if acre_feet_raw:
        try:
            amount = _figure(acre_feet_raw)
        except InvalidOperation:
            errors.append(f"The {acre_feet_col} value '{acre_feet_raw}' is not a number.")
    elif volume_raw:
        try:
            raw_amount = _figure(volume_raw)
        except InvalidOperation:
            raw_amount = None
            errors.append(f"The volume value '{volume_raw}' is not a number.")
        if raw_amount is not None:
            unit = row_l.get("unit", "")
            converted, conv = _convert_generic_volume(raw_amount, unit, line_num)
            if converted is None:
                errors.append(conv)
            else:
                amount = converted
                if conv is not None:
                    conversions.append(conv)
    elif flow_cfs_raw and hours_raw:
        flow_cfs = hours = None
        try:
            flow_cfs = _figure(flow_cfs_raw)
        except InvalidOperation:
            errors.append(f"The flow_cfs value '{flow_cfs_raw}' is not a number.")
        try:
            hours = _figure(hours_raw)
        except InvalidOperation:
            errors.append(f"The hours value '{hours_raw}' is not a number.")
        if flow_cfs is not None and hours is not None:
            amount = _cfs_hours_to_af(flow_cfs, hours)
            conversions.append({
                "line": line_num,
                "from": f"{flow_cfs} cfs x {hours} hr",
                "to": "acre-feet",
                "factor": f"{ACRE_FEET_PER_CFS_DAY} acre-feet per cfs-day "
                          f"({ACRE_FEET_PER_CFS_DAY}/24 per cfs-hour)",
                "value": str(amount.quantize(_FOUR_PLACES)),
            })
    else:
        errors.append(
            "This row has no volume. Fill in the acre_feet, af or volume column, "
            "or both the flow_cfs and hours columns."
        )
    return amount


def _book_max_flow(row_l: dict[str, str]) -> Decimal | None:
    """The row's flow_cfs as a peak flow rate, or None when absent or not a number."""
    max_flow_cfs = None
    flow_cfs_raw = row_l.get("flow_cfs", "")
    if flow_cfs_raw:
        try:
            max_flow_cfs = _figure(flow_cfs_raw)
        except InvalidOperation:
            max_flow_cfs = None
    return max_flow_cfs


# ---------------------------------------------------------------------------
# build_rows -- pure (read-only queries for point/right resolution only)
# ---------------------------------------------------------------------------


def build_rows(columns, rows, layout, *, whole_file_point=None, method="",
                data_state="provisional", site_config=None, use_rule=None):
    """Turn raw CSV rows into candidate DiversionRecord field-sets.

    ``use_rule``, when given (chosen on the import screen's
    mapping step), overrides the deployment's remembered
    ``SiteConfig.diversion_use_type_rule`` for this file only; ``None``
    (the default) falls back to the stored value exactly as before.

    Returns a dict: candidates, combined_rows, unresolved_rows, errors,
    conversions, notes, use_rows_present, use_rows_dropped, rule_sentence,
    settings. Writes nothing; ``commit_rows`` below does the dedup check and
    the save.
    """
    site_config = site_config or _default_site_config()

    use_rows_present = _count_use_rows(rows, layout)
    groups, use_groups, errors, unresolved, conversions, notes, unreadable = _group_rows(
        rows, layout, whole_file_point, site_config
    )

    # The USE rule (J3): drop, returned, or as_direct. An explicit `use_rule`
    # (the import screen's own question) overrides the
    # deployment's remembered default on SiteConfig.
    applied_use_rule = use_rule if use_rule is not None else site_config.diversion_use_type_rule
    refused_months = _refuse_short_months(
        groups, use_groups, unreadable, applied_use_rule, errors
    )
    use_rows_dropped = _apply_use_rule(groups, use_groups, applied_use_rule, errors)

    combined_rows, candidates, total_af = _candidates_from_groups(groups)

    return {
        "candidates": candidates,
        "total_af": total_af.quantize(_FOUR_PLACES),
        "combined_rows": combined_rows,
        "unresolved_rows": unresolved,
        "errors": errors,
        "conversions": conversions,
        "notes": notes,
        "refused_months": refused_months,
        "use_rows_present": use_rows_present,
        "use_rows_dropped": use_rows_dropped,
        "rule_sentence": rule_sentence(site_config),
        "settings": {
            "method": method,
            "data_state": data_state,
            "diversion_use_type_rule": applied_use_rule,
            "diversion_report_year_rule": site_config.diversion_report_year_rule,
            "season_start_month": site_config.season_start_month,
        },
    }


def _count_use_rows(rows: list[dict[str, str]], layout: str | None) -> int:
    """How many raw rows of a state-layout file type USE (0 for any other layout)."""
    # Every row the FILE types USE, counted off the raw rows before any of
    # them is resolved to a point. The import screen's own USE question is
    # shown on this count, and a row whose point is not yet chosen still
    # means the file has USE rows in it (counting only rows that had already
    # reached a point would hide the question on the first render of exactly
    # the file it is about).
    use_rows_present = 0
    if layout == "state":
        for raw_row in rows:
            if _lower_row(raw_row).get("diversion_type", "").strip().upper() == "USE":
                use_rows_present += 1
    return use_rows_present


def _group_rows(
    rows: list[dict[str, str]],
    layout: str | None,
    whole_file_point: PointOfDiversion | None,
    site_config: SiteConfig,
) -> tuple[
    dict[tuple[Any, ...], dict[str, Any]],
    dict[tuple[Any, ...], dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[tuple[Any, ...], list[dict[str, Any]]],
]:
    """Parse each row and group the good ones by point and month.

    Returns ``(groups, use_groups, errors, unresolved, conversions, notes, unreadable)``.
    ``unreadable`` holds the errors of the rows whose point, month and type
    could still be read, keyed ``(point.pk, month, kind)``.
    """
    right_cache: dict[Any, Any] = {}
    right_points_cache: dict[Any, Any] = {}
    errors: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    conversions: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    groups: dict[tuple[Any, ...], dict[str, Any]] = {}       # (point.pk, month, kind) -> group dict
    use_groups: dict[tuple[Any, ...], dict[str, Any]] = {}    # (point.pk, month) -> group dict
    unreadable: dict[tuple[Any, ...], list[dict[str, Any]]] = {}

    for line_num, row in enumerate(rows, start=2):
        if layout == "state":
            entry = _process_state_row(
                line_num, row, whole_file_point=whole_file_point,
                right_cache=right_cache, right_points_cache=right_points_cache,
                site_config=site_config,
            )
        else:
            entry = _process_book_row(
                line_num, row, whole_file_point=whole_file_point,
                right_cache=right_cache, right_points_cache=right_points_cache,
            )

        if entry.get("errors"):
            error = {"line": line_num, "message": " ".join(entry["errors"])}
            errors.append(error)
            key = _key_of_row(
                _lower_row(row), layout, site_config, whole_file_point,
                right_cache=right_cache, right_points_cache=right_points_cache,
            )
            if key is not None:
                unreadable.setdefault(key, []).append(error)
            continue

        conversions.extend(entry["conversions"])
        if entry["note"]:
            notes.append({"line": line_num, "note": entry["note"]})

        if entry["point"] is None:
            unresolved.append({"line": line_num, "reason": entry["point_reason"]})
            continue

        point = entry["point"]
        month = entry["month"]
        kind = entry["kind"]

        if kind == "use":
            g = use_groups.setdefault(
                (point.pk, month),
                {"point": point, "month": month, "amount": Decimal("0"), "lines": []},
            )
            g["amount"] += entry["amount_af"]
            g["lines"].append(line_num)
            continue

        g = groups.setdefault(
            (point.pk, month, kind),
            {
                "point": point, "month": month, "kind": kind,
                "amount": Decimal("0"), "returned": Decimal("0"),
                "lines": [], "volume_lines": [], "max_flow": None,
                "carries_returned": False,
            },
        )
        g["amount"] += entry["amount_af"]
        g["returned"] += entry["returned_af"]
        g["carries_returned"] = g["carries_returned"] or entry.get("returned_written", False)
        g["lines"].append(line_num)
        g["volume_lines"].append(line_num)
        if entry["max_flow_cfs"] is not None:
            g["max_flow"] = (
                entry["max_flow_cfs"] if g["max_flow"] is None
                else max(g["max_flow"], entry["max_flow_cfs"])
            )

    return groups, use_groups, errors, unresolved, conversions, notes, unreadable


def _key_of_row(
    row_l: dict[str, str],
    layout: str | None,
    site_config: SiteConfig,
    whole_file_point: PointOfDiversion | None,
    *,
    right_cache: dict[Any, Any],
    right_points_cache: dict[Any, Any],
) -> tuple[Any, ...] | None:
    """``(point.pk, month, kind)`` of a row that has an error, or None when one cannot be read."""
    if layout == "state":
        kind = _STATE_TYPE_MAP.get(row_l.get("diversion_type", "").upper())
        written = row_l.get("calendar_month", "")
        if written:
            month = _calendar_month(written)
        else:
            try:
                month, _error = _report_year_to_calendar_month(
                    int(row_l.get("year", "")), int(row_l.get("month", "")), site_config
                )
            except ValueError:
                month = None
    else:
        kind = _book_kind(row_l, [])
        month = _book_month(row_l, [])
    if kind is None or month is None:
        return None
    point, _reason = resolve_point(
        row_l, whole_file_point, right_cache=right_cache,
        right_points_cache=right_points_cache,
    )
    return None if point is None else (point.pk, month, kind)


def _refuse_short_months(
    groups: dict[tuple[Any, ...], dict[str, Any]],
    use_groups: dict[tuple[Any, ...], dict[str, Any]],
    unreadable: dict[tuple[Any, ...], list[dict[str, Any]]],
    applied_use_rule: str,
    errors: list[dict[str, Any]],
) -> set[tuple[Any, ...]]:
    """Take out each month that has a row that cannot be read: its sum would be short.

    The month's rows become one entry in ``errors``. A USE row counts toward
    the direct diversion of its month, unless the USE rule drops USE rows.
    Returns the refused ``(point.pk, month, kind)`` keys.
    """
    short: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for (point_pk, month, kind), found in unreadable.items():
        if kind == "use":
            if applied_use_rule == "drop":
                continue
            kind = "direct_use"
        short.setdefault((point_pk, month, kind), []).extend(found)

    for key, found in short.items():
        point_pk, month, kind = key
        lines: list[int] = []
        point = None
        parts = [groups.pop(key, None)]
        if kind == "direct_use" and applied_use_rule != "drop":
            parts.append(use_groups.pop((point_pk, month), None))
        for part in parts:
            if part:
                lines.extend(part["lines"])
                point = part["point"]
        if not lines:
            continue  # no good row to leave out: the rows' own errors say it all
        for error in found:
            errors.remove(error)
        lines.extend(error["line"] for error in found)
        said = " ".join(f"Row {error['line']}: {error['message']}" for error in found)
        errors.append({
            "line": ", ".join(str(n) for n in sorted(lines)),
            "message": (
                f"{_record_label(point, month, kind)}: at least one row cannot be read, so the "
                f"month's total would be short. OpenH2O does not save any of the month's rows. {said}"
            ),
        })
    return set(short)


def _apply_use_rule(
    groups: dict[tuple[Any, ...], dict[str, Any]],
    use_groups: dict[tuple[Any, ...], dict[str, Any]],
    applied_use_rule: str,
    errors: list[dict[str, Any]],
) -> int:
    """Fold the USE groups into ``groups`` by the rule; returns how many USE rows were dropped."""
    use_rows_dropped = 0
    for (pt_pk, month), use_group in use_groups.items():
        if applied_use_rule == "drop":
            use_rows_dropped += len(use_group["lines"])
            continue
        if applied_use_rule == "as_direct":
            g = groups.setdefault(
                (pt_pk, month, "direct_use"),
                {
                    "point": use_group["point"], "month": month, "kind": "direct_use",
                    "amount": Decimal("0"), "returned": Decimal("0"),
                    "lines": [], "volume_lines": [], "max_flow": None,
                    "carries_returned": False,
                },
            )
            g["amount"] += use_group["amount"]
            g["lines"].extend(use_group["lines"])
            g["volume_lines"].extend(use_group["lines"])
            continue
        # returned: USE minus DIRECT (floored at zero, capped at the diverted
        # volume) becomes returned_af on the matching direct_use record.
        direct_key = (pt_pk, month, "direct_use")
        if direct_key not in groups:
            errors.append({
                "line": use_group["lines"][0],
                "message": (
                    f"{use_group['point']} has a USE row for {month:%Y-%m} and no "
                    "DIRECT row, so OpenH2O cannot calculate the water returned "
                    "to the stream."
                ),
            })
            continue
        direct_group = groups[direct_key]
        delta = use_group["amount"] - direct_group["amount"]
        returned_amount = max(delta, Decimal("0"))
        returned_amount = min(returned_amount, direct_group["amount"])
        direct_group["returned"] += returned_amount
        direct_group["carries_returned"] = True
        direct_group["lines"].extend(use_group["lines"])
    return use_rows_dropped


def _candidates_from_groups(
    groups: dict[tuple[Any, ...], dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Decimal]:
    """Turn the groups into candidate field-sets; returns (combined rows, candidates, total AF)."""
    type_labels = dict(DiversionRecord.DIVERSION_TYPE_CHOICES)
    combined_rows = []
    candidates = []
    total_af = Decimal("0")
    for (_pt_pk, month, kind), g in groups.items():
        # Only the rows that added to this month's volume are "combined into
        # one month". A USE row folded in as returned water changed the
        # returned figure, not the volume, so it is not counted here.
        if len(g["volume_lines"]) > 1:
            combined_rows.append({
                "point": str(g["point"]),
                "month": f"{month:%Y-%m}",
                "diversion_type": kind,
                "type_label": type_labels.get(kind, kind),
                "row_count": len(g["volume_lines"]),
                "rows": sorted(g["volume_lines"]),
            })
        volume = g["amount"].quantize(_FOUR_PLACES)
        total_af += volume
        candidates.append({
            "point": g["point"],
            "month": month,
            "diversion_type": kind,
            "volume_acre_feet": volume,
            "returned_af": g["returned"].quantize(_FOUR_PLACES),
            "max_flow_rate_cfs": g["max_flow"],
            "carries_returned": g["carries_returned"],
            "source_lines": sorted(g["lines"]),
        })
    return combined_rows, candidates, total_af


# ---------------------------------------------------------------------------
# commit_rows -- compare, validate, save
# ---------------------------------------------------------------------------


def commit_rows(built, *, method="", data_state="provisional", dry_run=False,
                accept_changes=False, accept_token=None, file_name="", user=None):
    """Compare with the database, validate, and (unless dry_run) save.

    A month already on file is left alone when its figures match. A different
    figure is listed, and saved as a correction only with ``accept_changes`` or
    the ``accept_token`` of the same list.
    Validation runs in both modes, so a dry-run preview shows the same
    errors a real commit would refuse -- only the writes are skipped.
    """
    if method and method not in {code for code, _label in DiversionRecord.METHOD_CHOICES}:
        raise ValueError(f"method {method!r} is not one of DiversionRecord.METHOD_CHOICES")
    errors = list(built["errors"])
    comparison = Comparison(
        "diversions", file_name, dry_run=dry_run, accept_changes=accept_changes,
    )
    survivors = _compare_candidates(
        built["candidates"], comparison, errors, method, data_state,
        built["refused_months"],
    )

    periods_attached: dict[str, int] = {}
    months_created: set[str] = set()
    if dry_run:
        comparison.new = len(survivors)
        apply_changes(comparison, user=user, accept_token=accept_token)
    else:
        with transaction.atomic():
            comparison.new, periods_attached, months_created = _save_survivors(
                survivors, errors
            )
            comparison.months |= months_created
            apply_changes(comparison, user=user, accept_token=accept_token)

    errors.extend(
        {"line": ", ".join(str(n) for n in r["rows"]), "message": r["reason"]}
        for r in comparison.refused
    )
    comparison.refused = [
        entry(_line_numbers(e["line"]), reason=e["message"]) for e in errors
    ] + [entry([u["line"]], reason=u["reason"]) for u in built["unresolved_rows"]]

    return {
        "created": comparison.new,
        "skipped_duplicates": comparison.unchanged,
        "periods_attached": periods_attached,
        "months_created": sorted(months_created),
        "errors": errors,
        "comparison": comparison,
    }


def _line_numbers(line):
    """``3`` or ``"3, 4"`` as a list of row numbers."""
    return [int(part) for part in str(line).split(",")]


_KEY_FIELDS = ("point_of_diversion", "month", "diversion_type")
_FIGURE_FIELDS = ("volume_acre_feet", "returned_af", "max_flow_rate_cfs")


def _file_figures(c):
    """The figures the file carries for this month, at the columns' four places."""
    figures = {"volume_acre_feet": c["volume_acre_feet"]}
    if c["carries_returned"]:
        figures["returned_af"] = c["returned_af"]
    if c["max_flow_rate_cfs"] is not None:
        figures["max_flow_rate_cfs"] = c["max_flow_rate_cfs"].quantize(_FOUR_PLACES)
    return figures


def _record_label(point, month, diversion_type):
    kind = dict(DiversionRecord.DIVERSION_TYPE_CHOICES).get(diversion_type, diversion_type)
    return f"{point.name}, {month:%Y-%m}, {kind}"


def _month_of(day):
    return day.replace(day=1)


def _key_of(record):
    return (record.point_of_diversion_id, _month_of(record.month), record.diversion_type)


def _on_file(point_ids):
    """The points' records: ``(current by key, struck by key, keys moved from, history)``.

    A key's month is the first of it: a record may carry any day of its month.
    A current key holds a list, in date order. ``moved`` holds the keys a
    person's correction took a record from; ``history`` what every record that
    was ever at these points has said.
    """
    records = DiversionRecord.objects.filter(point_of_diversion_id__in=point_ids)
    counting = set(records.current().values_list("pk", flat=True))
    everything = list(records.select_related("point_of_diversion").order_by("month", "pk"))
    current, struck = {}, {}
    for record in everything:
        (current if record.pk in counting else struck).setdefault(_key_of(record), []).append(record)
    successors = {r.replaces_id: r for r in everything if r.replaces_id}
    moved = set()
    for key, gone in struck.items():
        for record in gone:
            end = moved_from(record, successors, counting)
            if end is not None and _key_of(end) != key:
                moved.add(key)
    states = past_states(
        DiversionRecord, {"point_of_diversion__in": point_ids}, _KEY_FIELDS + _FIGURE_FIELDS
    )
    return current, struck, moved, states


def _on_record(found, name):
    """What a month's records say of one figure: their sum, or the highest peak flow."""
    values = [getattr(record, name) for record in found if getattr(record, name) is not None]
    if not values:
        return None
    return max(values) if name == "max_flow_rate_cfs" else sum(values)


def _compare_candidates(
    candidates: list[dict[str, Any]],
    comparison: Comparison,
    errors: list[dict[str, Any]],
    method: str,
    data_state: str,
    refused_months: set[tuple[Any, ...]],
) -> list[tuple[dict[str, Any], DiversionRecord]]:
    """Put each month of the file in its place; returns the new records to save.

    Fills ``comparison``'s lists and counts. Refused months are appended to ``errors``.
    """
    current, struck, moved, states = _on_file({c["point"].pk for c in candidates})
    # What each key held at some time, on a record that still counts, and the
    # keys such a record was edited away from.
    now_at = {
        pk: (point_pk, month, kind)
        for pk, point_pk, month, kind in (
            (pk, point_pk, _month_of(day), kind)
            for pk, point_pk, day, kind in DiversionRecord.objects.current()
            .filter(pk__in=list(states))
            .values_list("pk", "point_of_diversion_id", "month", "diversion_type")
        )
    }
    held: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for pk, history in states.items():
        if pk not in now_at:
            continue
        for state in history:
            key = (
                state["point_of_diversion"], _month_of(state["month"]), state["diversion_type"],
            )
            held.setdefault(key, []).append(state)
            if key != now_at[pk]:
                moved.add(key)

    # A month inside a finalized water year is listed, in the preview as well as
    # on commit, so the preview never counts a row the commit would refuse. The
    # database lock (accounting/locks.py) refuses the same rows anyway.
    finalized_spans = list(
        ReportingPeriod.objects.filter(is_finalized=True).values_list(
            "start_date", "end_date"
        )
    )

    survivors = []
    for c in candidates:
        key = (c["point"].pk, c["month"], c["diversion_type"])
        figures = _file_figures(c)
        found = current.get(key, [])
        if found and all(_on_record(found, n) == v for n, v in figures.items()):
            comparison.unchanged += 1
            continue
        record = found[0] if found else None

        rows = c["source_lines"]
        label = _record_label(c["point"], c["month"], c["diversion_type"])
        old = {n: getattr(record, n) for n in figures} if record else {}
        if len(found) > 1:
            old = {"volume_acre_feet": "; ".join(plain(r.volume_acre_feet) for r in found)}
        if any(start <= c["month"] <= end for start, end in finalized_spans):
            comparison.finalized.append(entry(rows, label, old, figures))
            continue
        if len(found) > 1:
            comparison.unclear.append(entry(
                rows, label, old, figures, "This month has more than one diversion record on file.",
            ))
            continue
        if any(
            all(getattr(r, n) == v for n, v in figures.items()) for r in struck.get(key, [])
        ) or any(
            all(state[n] == v for n, v in figures.items()) for state in held.get(key, [])
        ):
            comparison.kept.append(entry(
                rows, label, old, figures,
                "A record with this figure was voided, replaced or edited in OpenH2O.",
            ))
            continue
        if not record and key in moved:
            comparison.kept.append(entry(
                rows, label, old, figures,
                "A person moved this record in OpenH2O; saving it would count the water twice.",
            ))
            continue
        if record and (
            corrected_by_a_person(record)
            or edited_fields(
                record, states.get(record.pk, []), [n for n in figures if old[n] != figures[n]]
            )
        ):
            comparison.kept.append(entry(
                rows, label, old, figures, "A person corrected this record in OpenH2O.",
            ))
            continue

        try:
            # The figures the columns can hold, so the preview refuses what the save would.
            for name, value in figures.items():
                DiversionRecord._meta.get_field(name).run_validators(value)
        except ValidationError as exc:
            errors.append({
                "line": ", ".join(str(n) for n in rows),
                "message": "; ".join(exc.messages),
            })
            continue
        candidate = DiversionRecord(
            point_of_diversion=c["point"],
            month=c["month"],
            volume_acre_feet=c["volume_acre_feet"],
            returned_af=figures.get("returned_af", record.returned_af if record else c["returned_af"]),
            max_flow_rate_cfs=c["max_flow_rate_cfs"],
            diversion_type=c["diversion_type"],
            method=method,
            data_state=data_state,
        )
        try:
            candidate.clean()
        except ValidationError as exc:
            errors.append({
                "line": ", ".join(str(n) for n in rows),
                "message": "; ".join(exc.messages),
            })
            continue
        if record:
            comparison.changed.append(Change(rows, label, record, old, figures))
        else:
            survivors.append((c, candidate))

    _list_missing(candidates, current, comparison, refused_months)
    return survivors


def _list_missing(candidates, current, comparison, refused_months):
    """Current records of the file's points and types, from its first month to its last,
    that the file has no row for. A refused month has rows, so it is not missing."""
    if not candidates:
        return
    points = {c["point"].pk for c in candidates}
    kinds = {c["diversion_type"] for c in candidates}
    first = min(c["month"] for c in candidates)
    last = max(c["month"] for c in candidates)
    named = {(c["point"].pk, c["month"], c["diversion_type"]) for c in candidates}
    named |= refused_months
    for key, found in sorted(current.items(), key=lambda item: (item[0][1], item[0][0], item[0][2])):
        point_pk, month, kind = key
        if key in named or point_pk not in points or kind not in kinds:
            continue
        if first <= month <= last:
            comparison.missing.extend(
                entry(
                    [], _record_label(record.point_of_diversion, month, kind),
                    {"volume_acre_feet": record.volume_acre_feet},
                )
                for record in found
            )


def _save_survivors(
    survivors: list[tuple[dict[str, Any], DiversionRecord]],
    errors: list[dict[str, Any]],
) -> tuple[int, dict[str, int], set[str]]:
    """Save each record in its own savepoint; returns (created, periods attached, months).

    A record that fails to save is appended to ``errors`` and the rest carry on.
    """
    created = 0
    periods_attached: dict[str, int] = {}
    months_created: set[str] = set()
    with transaction.atomic():
        for c, record in survivors:
            try:
                with transaction.atomic():
                    period = ReportingPeriod.objects.filter(
                        start_date__lte=c["month"], end_date__gte=c["month"],
                    ).first()
                    record.reporting_period = period
                    record.save()
                    created += 1
                    months_created.add(f"{c['month']:%Y-%m}")
                    period_name = period.name if period else "No water year assigned"
                    periods_attached[period_name] = periods_attached.get(period_name, 0) + 1
            except Exception as exc:
                errors.append({
                    "line": ", ".join(str(n) for n in c["source_lines"]),
                    "message": (
                        "An unexpected error stopped OpenH2O from saving this "
                        f"record. Details: {type(exc).__name__}: {exc}"
                    ),
                })
    return created, periods_attached, months_created


def _default_site_config():
    """The saved SiteConfig, or an unsaved one carrying only the model's own

    defaults -- read-only use, never .save()d.
    """
    return SiteConfig.objects.first() or SiteConfig()


# ---------------------------------------------------------------------------
# import_diversion_rows -- the one entry point both callers use
# ---------------------------------------------------------------------------


def import_diversion_rows(columns, rows, *, layout=None, whole_file_point=None,
                           method="", data_state="provisional", dry_run=False,
                           site_config=None, use_rule=None, accept_changes=False,
                           accept_token=None, file_name="", user=None):
    """Parse-to-commit in one call: what both the view and the command use.

    ``use_rule``, when given, overrides the deployment's remembered
    ``SiteConfig.diversion_use_type_rule`` for this file only; ``None`` (the default) uses the stored value, exactly as
    before.

    ``accept_changes`` (a command) or the ``accept_token`` of the list a screen
    showed saves a changed figure as a correction by ``user``, with
    ``file_name`` in its reason.

    Returns the full report dict: layout, created, skipped_duplicates (the
    months already on file with the same figures), comparison, combined_rows, unresolved_rows, errors, conversions, notes,
    use_rows_present, use_rows_dropped, rule_sentence, settings,
    periods_attached, dry_run.
    """
    if layout is None:
        layout = recognise_layout(columns)
    site_config = site_config or _default_site_config()

    built = build_rows(
        columns, rows, layout, whole_file_point=whole_file_point,
        method=method, data_state=data_state, site_config=site_config,
        use_rule=use_rule,
    )
    committed = commit_rows(
        built, method=method, data_state=data_state, dry_run=dry_run,
        accept_changes=accept_changes, accept_token=accept_token,
        file_name=file_name, user=user,
    )

    return {
        "layout": layout,
        "created": committed["created"],
        "skipped_duplicates": committed["skipped_duplicates"],
        "combined_rows": built["combined_rows"],
        "unresolved_rows": built["unresolved_rows"],
        "errors": committed["errors"],
        "comparison": committed["comparison"],
        "conversions": built["conversions"],
        "notes": built["notes"],
        "use_rows_present": built["use_rows_present"],
        "use_rows_dropped": built["use_rows_dropped"],
        "rule_sentence": built["rule_sentence"],
        "settings": built["settings"],
        "periods_attached": committed["periods_attached"],
        "months_created": committed["months_created"],
        "total_af": built["total_af"],
        "dry_run": dry_run,
    }
