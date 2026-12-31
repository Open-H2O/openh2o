# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Production-by-month bulk import.

Mirrors ``surface/diversion_import.py``'s shape, which itself mirrors
``accounting/ledger_import.py``: one service, two callers (the web upload and
the management command), every coercion counted and named. Two real-world
layouts, recognised by header:

* **The state's eAR export** -- one row per PWSID, Year, Month, TypeCode
  (``GW``, ``SW``, ``Purchased``, ``Sold``, ``Recycled``, ``NonPotable``,
  ``NonPotableSold``), Units of Measure As Reported (``G``, ``MG``, ``AF``,
  ``CCF``, or blank), Quantity as in Units Reported. All seven codes land,
  ``NonPotableSold`` as its own type, never folded into ``NonPotable``;
  any other code is a row error naming it. A blank unit is a row
  error until the mapping step's "unit for blank rows" is set.
* **The operator's monthly log** -- the Small Water System eAR template's own
  Section 5 layout: a ``Date/Month`` column carrying the twelve month names,
  plus ``Maximum Day``, ``Annual Total`` and ``Percent Treated`` rows, none of
  them a month and each skipped and named rather than misread as a
  thirteenth month. One column per source ("Water Produced from Groundwater
  (Wells)", "...Surface Water", "Finished Water Purchased...", "Water Sold
  to Another PWS", "Non-potable...", "Recycled"); "Total Amount of Potable
  Water" is a computed total on the printed form, never a source, and is
  never read as one. The file carries no PWSID, no year and no per-row unit
  -- the report year and the whole-file unit (default gallons) are the
  mapping step's own questions.

* **A log with its own column headings** -- any other headings. The person (or
  the command's ``--column`` options) says which column holds the month and
  which type of water each other column holds: ``mapping`` is
  ``{"month": heading, "columns": {heading: type_code}}``. One column per type
  of water, one unit for the whole file with no default, every saved row for
  the whole system (no facility), provenance ``operator_log``.

Conversions: 1,000,000 gallons per MG, 748.05 gallons per CCF, 325,851
gallons per acre-foot -- the same figures ``drinking.models.SystemProduction``
computes at save, and the same figures ``surface/diversion_import.py`` carries
for its own domain (module independence means the constant is restated, not
shared -- see ``drinking/models.py``'s comment on this).

A second import of a file follows ``core/import_compare.py``. The key is the
system, year, month and type of water, for the whole system; the figure is the
volume with its unit, compared in acre-feet at the column's own precision.
Repeated keys WITHIN one file with the same figure (the eAR's own M9: a key can
repeat up to five times, always as an exact copy) are collapsed and counted as
``duplicate_rows_in_file``; with different figures they are listed as unclear.
"""
import csv
import datetime as dt
import io
import math
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db import DatabaseError, transaction

from accounting.locks import finalized_span_message, finalized_spans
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
    save_changes,
)

from drinking.models import (
    PRODUCTION_TYPE_CHOICES,
    PRODUCTION_UNIT_CHOICES,
    SystemProduction,
)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB, the ceiling every importer here uses


# The whole-file messages use the surface and lab imports' words. The size is
# rounded UP, so a file over the cap never reads as equal to it.
def too_large_message(size):
    mb = 1024 * 1024
    return (
        f"This file is {math.ceil(size / mb)} MB. "
        f"OpenH2O imports files of up to {MAX_UPLOAD_BYTES // mb} MB."
    )


_UNIT_CODES = {code for code, _label in PRODUCTION_UNIT_CHOICES}

#: The first figure and first gallon count the columns cannot hold.
_TOO_MANY_UNITS = Decimal("1e12")
_TOO_MANY_GALLONS = Decimal("1e16")

#: The eAR's own TypeCode -> this product's type_code, all seven.
#: A code not listed here is a row error naming it, never a silent drop.
_EAR_TYPE_MAP = {
    "GW": "GW",
    "SW": "SW",
    "Purchased": "PU",
    "Sold": "SO",
    "Recycled": "RC",
    "NonPotable": "NP",
    "NonPotableSold": "NS",
}

#: The operator log's own column headers -> this product's type_code.
#: "Total Amount of Potable Water" is a computed total on the printed form
#: (groundwater plus surface plus purchased) and is deliberately absent --
#: reading it as a source would double the GW/SW/PU figures it already sums.
_OPERATOR_SOURCE_COLUMNS = {
    "Water Produced from Groundwater (Wells)": "GW",
    "Water Produced from Surface Water": "SW",
    "Finished Water Purchased or Received from another PWS": "PU",
    "Water Sold to Another PWS": "SO",
    "Non-potable (exclude recycled)": "NP",
    "Recycled": "RC",
}

_MONTH_NAMES = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
}

#: Headers that mark a file as the state's eAR layout. Presence of all five,
#: in any column order, is what recognise_layout keys on.
_EAR_REQUIRED = {"PWSID", "Year", "Month", "TypeCode", "Quantity as in Units Reported"}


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
        raise ImportError(
            "This page imports CSV files only. Save the file as CSV and upload "
            "it again."
        )

    size = getattr(file_obj, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise ImportError(too_large_message(size))

    raw = file_obj.read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    columns = list(reader.fieldnames or [])
    if not columns:
        raise ImportError("This file has no column names on its first line.")
    rows = [{k: ("" if v is None else v) for k, v in row.items() if k is not None} for row in reader]
    if not rows:
        raise ImportError("This file has column names but no rows below them.")
    return columns, rows


def recognise_layout(columns):
    """'ear', 'operator_log' or 'mapped', by header alone.

    Headings that are neither of the first two are 'mapped': the person says
    what each column holds, so no heading is refused here.
    """
    present = {c.strip() for c in columns if c}
    if _EAR_REQUIRED <= present:
        return "ear"

    if "Date/Month" in present and any(col in present for col in _OPERATOR_SOURCE_COLUMNS):
        return "operator_log"

    return "mapped"


def headings_read(columns, mapped):
    """The headings of a file the figures are read from, by its exact names.

    ``mapped`` are the headings the person named, for a log with its own.
    DateStartOfMonth is left out: the Month column is read in its place.
    """
    layout = recognise_layout(columns)
    if layout == "ear":
        names = (*_EAR_REQUIRED, "Units of Measure As Reported")
    elif layout == "operator_log":
        names = ("Date/Month", *_OPERATOR_SOURCE_COLUMNS)
    else:
        names = mapped
    return set(columns) & set(names)


def heading_names(mapped):
    return [
        *sorted(_EAR_REQUIRED), "Units of Measure As Reported",
        "Date/Month", *_OPERATOR_SOURCE_COLUMNS, *mapped,
    ]


def normalise_unit(value):
    """The unit code for ``value`` upper-cased, or None for a blank one.

    Raises ImportError (the import's row 101 sentence) for a unit it does not know.
    """
    written = (value or "").strip()
    if not written:
        return None
    code = written.upper()
    if code not in _UNIT_CODES:
        raise ImportError(
            f"OpenH2O does not recognize the unit '{written}'. Use G, MG, AF or CCF."
        )
    return code


_MONTH_ABBREVIATIONS = {name[:3]: number for name, number in _MONTH_NAMES.items()}


def _month_by_name(word):
    word = word.strip().lower().rstrip(".")
    return _MONTH_NAMES.get(word) or (
        _MONTH_ABBREVIATIONS.get(word) if len(word) == 3 else None
    )


def read_month(cell):
    """Read a month cell: ``(year, month)``, ``(None, month)`` for a month name
    that carries no year, or None when the cell cannot be read.

    Reads ``2024-01``, ``1/2024``, ``January 2024``, ``1/1/2024``, ``2024-01-15``
    and a bare month name.
    """
    text = (cell or "").strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?", text)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        return (year, month) if 1 <= month <= 12 else None
    match = re.fullmatch(r"(\d{1,2})/(?:\d{1,2}/)?(\d{4})", text)
    if match:
        # M/YYYY, or M/D/YYYY (the first number is the month, as the eAR writes it).
        month, year = int(match.group(1)), int(match.group(2))
        return (year, month) if 1 <= month <= 12 else None
    match = re.fullmatch(r"([A-Za-z.]+),?\s+(\d{4})", text)
    if match:
        month = _month_by_name(match.group(1))
        return (int(match.group(2)), month) if month else None
    month = _month_by_name(text)
    if month:
        return (None, month)
    return None


def month_needs_year(rows, month_column):
    """True when a cell of the month column is a month name with no year."""
    if not month_column:
        return False
    for row in rows:
        read = read_month(row.get(month_column))
        if read is not None and read[0] is None:
            return True
    return False


def mapping_refusals(mapping, unit):
    """The sentences (rows 74, 75, 76, 73, in that order) that stop a mapped
    import before it reads a row; an empty list when the mapping is complete."""
    mapping = mapping or {}
    refusals = []
    if not mapping.get("month"):
        refusals.append("Choose the column that holds the month.")
    typed = mapping.get("columns") or {}
    if not typed:
        refusals.append("Choose the type of water in at least one column.")
    labels = dict(PRODUCTION_TYPE_CHOICES)
    by_type = {}
    for heading, code in typed.items():
        by_type.setdefault(code, []).append(heading)
    for code, headings in by_type.items():
        if len(headings) > 1:
            label = labels.get(code, code)
            refusals.append(
                f"{headings[0]} and {headings[1]} are both set to {label}. "
                f"OpenH2O keeps one {label.lower()} figure a month. "
                "Add the two columns together in the file first."
            )
    if not unit:
        refusals.append("Choose the unit of the figures in this file.")
    return refusals


# ---------------------------------------------------------------------------
# Row processors -- pure, no queries, no writes
# ---------------------------------------------------------------------------


def _read_volume(name, raw, unit):
    """``(figure, None)``, or ``(None, sentence)`` for one the columns cannot hold."""
    try:
        volume = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        volume = None
    if volume is None or not volume.is_finite():
        return None, f"{name} '{raw}' is not a number."
    if abs(volume) >= _TOO_MANY_UNITS or (
        unit and abs(_computed(volume, unit, gallons_only=True)) >= _TOO_MANY_GALLONS
    ):
        return None, f"{name} '{raw}' is too large."
    return volume, None


def _computed(volume, unit, *, gallons_only=False):
    """The model's own gallons or acre-feet for a figure and its unit."""
    record = SystemProduction(volume_as_reported=volume, unit_as_reported=unit)
    if gallons_only:
        return record._gallons()
    return record.computed_volumes()[1]


def _process_ear_row(line_num, row, *, system, unit_for_blank):
    errors = []

    # The row errors: each a sentence, values as the file writes them.
    pwsid_raw = (row.get("PWSID") or "").strip()
    pwsid = pwsid_raw.upper()
    if not pwsid:
        errors.append("PWSID is blank.")
    elif pwsid != system.pwsid.strip().upper():
        errors.append(
            f"This row's PWSID {pwsid_raw} does not match the water system's "
            f"PWSID {system.pwsid}."
        )

    year = None
    year_raw = (row.get("Year") or "").strip()
    if not year_raw:
        errors.append("Year is blank.")
    else:
        try:
            year = int(year_raw)
        except ValueError:
            errors.append(f"Year '{year_raw}' is not a year.")

    month_written = (row.get("Month") or "").strip()
    month_num = _MONTH_NAMES.get(month_written.lower())
    if month_num is None:
        # Fall back to DateStartOfMonth (M/D/YYYY, the eAR's own date column)
        # -- the same order of precedence the state's own file would need if
        # its Month column were ever absent or unreadable.
        date_raw = (row.get("DateStartOfMonth") or "").strip()
        for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                month_num = datetime.strptime(date_raw, fmt).month
                break
            except ValueError:
                continue
        if month_num is None:
            errors.append(
                f"OpenH2O cannot read a month from Month '{month_written}' or "
                f"DateStartOfMonth '{date_raw}'."
            )

    type_raw = (row.get("TypeCode") or "").strip()
    type_code = _EAR_TYPE_MAP.get(type_raw)
    if type_code is None:
        errors.append(
            f"OpenH2O does not recognize the TypeCode '{type_raw}'. Use GW, SW, "
            "Purchased, Sold, Recycled, NonPotable or NonPotableSold."
        )

    unit_written = (row.get("Units of Measure As Reported") or "").strip()
    unit_raw = unit_written.upper()
    unit = None
    if not unit_raw:
        if unit_for_blank:
            unit = unit_for_blank
        else:
            errors.append(
                "Units of Measure As Reported is blank. Choose a unit for blank "
                "rows in the settings above, then press Update preview."
            )
    elif unit_raw in _UNIT_CODES:
        unit = unit_raw
    else:
        errors.append(
            f"OpenH2O does not recognize the unit '{unit_written}'. "
            "Use G, MG, AF or CCF."
        )

    volume = None
    qty_raw = (row.get("Quantity as in Units Reported") or "").strip()
    if not qty_raw:
        errors.append("Quantity as in Units Reported is blank.")
    else:
        volume, wrong = _read_volume("Quantity as in Units Reported", qty_raw, unit)
        if wrong:
            errors.append(wrong)

    if errors:
        key = (year, month_num, type_code)
        return {"line": line_num, "errors": errors, "key": None if None in key else key}

    return {
        "line": line_num,
        "year": year,
        "month": month_num,
        "type_code": type_code,
        "unit": unit,
        "volume": volume,
        "errors": [],
    }


def _process_operator_log_row(line_num, row, *, year, unit):
    label = (row.get("Date/Month") or "").strip()
    month_num = _MONTH_NAMES.get(label.lower())
    if month_num is None:
        # "Maximum Day", "Annual Total", "Percent Treated" -- none of them a
        # month. Skipped and named, never guessed at as a thirteenth month.
        return {"line": line_num, "skipped": label or "(blank)"}

    entries = []
    errors = []
    keys = []
    for column, type_code in _OPERATOR_SOURCE_COLUMNS.items():
        raw = row.get(column)
        if raw is None:
            continue
        raw = raw.strip()
        if raw == "":
            continue
        keys.append((year, month_num, type_code))
        volume, wrong = _read_volume(column, raw, unit)
        if wrong:
            errors.append(wrong)
            continue
        entries.append(
            {
                "year": year,
                "month": month_num,
                "type_code": type_code,
                "unit": unit,
                "volume": volume,
            }
        )

    return {"line": line_num, "entries": entries, "errors": errors, "keys": keys}


def _process_mapped_row(line_num, row, *, mapping, year, unit):
    month_column = mapping["month"]
    if not any((value or "").strip() for value in row.values()):
        return {"line": line_num, "entries": [], "errors": []}
    cell = (row.get(month_column) or "").strip()
    read = read_month(cell)
    if read is None:
        return {
            "line": line_num,
            "entries": [],
            "errors": [f"OpenH2O cannot read a month from {month_column} '{cell}'."],
        }
    row_year = read[0] if read[0] is not None else year
    entries = []
    errors = []
    keys = []
    for column, type_code in mapping["columns"].items():
        raw = (row.get(column) or "").strip()
        if raw == "":
            continue
        keys.append((row_year, read[1], type_code))
        volume, wrong = _read_volume(column, raw, unit)
        if wrong:
            errors.append(wrong)
            continue
        entries.append(
            {
                "year": row_year,
                "month": read[1],
                "type_code": type_code,
                "unit": unit,
                "volume": volume,
            }
        )
    return {"line": line_num, "entries": entries, "errors": errors, "keys": keys}


# ---------------------------------------------------------------------------
# build_rows -- pure (no writes); commit_rows -- dedup, save
# ---------------------------------------------------------------------------


def build_rows(columns, rows, layout, *, system, unit_for_blank=None,
                operator_year=None, operator_unit=None, mapping=None):
    """Turn raw CSV rows into candidate SystemProduction field-sets.

    Returns a dict: candidates, skipped_rows, duplicate_rows_in_file, errors,
    unreadable (the (year, month, type) of the rows with errors, where they can
    be told) and year_missing. Writes nothing -- ``commit_rows`` below compares
    and saves. ``candidates`` carries plain dicts keyed the same way the model's
    own fields are named, so ``commit_rows`` needs no second mapping.
    """
    errors = []
    skipped_rows = []
    candidates_by_key = {}
    duplicate_rows_in_file = 0
    unreadable = set()

    def collect(item, line_num):
        """Keep one candidate per key; an identical repeat is counted, another figure held."""
        nonlocal duplicate_rows_in_file
        key = (item["year"], item["month"], item["type_code"])
        row = {
            "year": item["year"],
            "month": item["month"],
            "type_code": item["type_code"],
            "unit_as_reported": item["unit"],
            "volume_as_reported": item["volume"],
            "source_lines": [line_num],
        }
        first = candidates_by_key.get(key)
        if first is None:
            candidates_by_key[key] = row
            return
        figure = _computed(item["volume"], item["unit"])
        if any(
            _computed(other["volume_as_reported"], other["unit_as_reported"]) == figure
            for other in [first, *first.get("rivals", [])]
        ):
            duplicate_rows_in_file += 1
        else:
            first.setdefault("rivals", []).append(row)

    unit_for_blank = normalise_unit(unit_for_blank)
    operator_unit = normalise_unit(operator_unit)
    if layout == "operator_log":
        # The Section 5 log keeps its gallons default.
        operator_unit = operator_unit or "G"

    year_missing = False
    if layout == "mapped":
        mapping = mapping or {}
        if mapping_refusals(mapping, operator_unit):
            pass
        elif operator_year is None and month_needs_year(rows, mapping["month"]):
            year_missing = True
        else:
            for line_num, row in enumerate(rows, start=2):
                entry = _process_mapped_row(
                    line_num, row, mapping=mapping, year=operator_year, unit=operator_unit
                )
                if entry["errors"]:
                    errors.append(
                        {"line": line_num, "message": " ".join(entry["errors"])}
                    )
                    unreadable.update(entry.get("keys", ()))
                    continue
                for item in entry["entries"]:
                    collect(item, line_num)
    elif layout == "ear":
        for line_num, row in enumerate(rows, start=2):
            entry = _process_ear_row(line_num, row, system=system, unit_for_blank=unit_for_blank)
            if entry.get("errors"):
                errors.append({"line": line_num, "message": " ".join(entry["errors"])})
                if entry["key"]:
                    unreadable.add(entry["key"])
                continue
            collect(entry, line_num)
    else:
        if operator_year is None:
            # Said once under the Report year box, never
            # as an error on a "Row 1" the file does not have.
            year_missing = True
        else:
            for line_num, row in enumerate(rows, start=2):
                entry = _process_operator_log_row(
                    line_num, row, year=operator_year, unit=operator_unit
                )
                if "skipped" in entry:
                    skipped_rows.append({"line": line_num, "label": entry["skipped"]})
                    continue
                if entry["errors"]:
                    errors.append(
                        {"line": line_num, "message": " ".join(entry["errors"])}
                    )
                    unreadable.update(entry.get("keys", ()))
                    continue
                for item in entry["entries"]:
                    collect(item, line_num)

    # Annual-in-January (the model's own field): a January row for a
    # (year, type_code) that has no other month present in THIS FILE at all
    # stands for the whole year, not one month of it.
    months_present = {}
    for key in candidates_by_key:
        year, month, type_code = key
        months_present.setdefault((year, type_code), set()).add(month)
    for key, candidate in candidates_by_key.items():
        year, month, type_code = key
        # Only the state's own layouts put a whole year in the January row. A log
        # with its own headings that holds only January means January.
        if layout != "mapped" and month == 1 and months_present.get((year, type_code)) == {1}:
            candidate["annual_in_january"] = True
        else:
            candidate["annual_in_january"] = False

    return {
        "candidates": list(candidates_by_key.values()),
        "skipped_rows": skipped_rows,
        "duplicate_rows_in_file": duplicate_rows_in_file,
        "errors": errors,
        "unreadable": unreadable,
        "year_missing": year_missing,
    }


def commit_rows(built, *, system, provenance, dry_run=False, accept_changes=False,
                accept_token=None, file_name="", user=None):
    """Compare with the records on file, and (unless dry_run) save.

    A month already on file is left alone when its volume matches. A different
    one is listed, and saved as a correction only with ``accept_changes`` or the
    ``accept_token`` of the same list. ``facility`` is always None here -- no
    layout names one -- so a new month and type that already holds figures for
    named facilities is refused: the two would add up to the same water twice.
    """
    errors = list(built["errors"])
    comparison = Comparison(
        "production", file_name, dry_run=dry_run, accept_changes=accept_changes,
    )
    comparison.repeated = built["duplicate_rows_in_file"]
    comparison.check_noun = _WAITING_NOUN
    comparison.check_headings = _WAITING_HEADINGS
    survivors = _compare_candidates(built, system, comparison, errors)
    survivors, held = _hold_for_january(built, system, comparison, survivors, errors)

    if accept_token:
        # Read before anything is taken off the list the token was made from.
        if accept_token == comparison.token:
            comparison.accept_changes = True
        else:
            comparison.tick_stale = True
    if comparison.accept_changes:
        # A January that months wait on is saved with them, not on its own.
        with_months = [change for change, _months, _listed in held]
        comparison.changed = [c for c in comparison.changed if c not in with_months]

    if dry_run:
        comparison.new = len(survivors)
        apply_changes(comparison, user=user)
        if comparison.accept_changes:
            for change, months, _listed in held:
                comparison.changed.append(change)
                comparison.changes_saved += 1
                comparison.new += len(months)
                comparison.checks_saved += len(months)
    else:
        with transaction.atomic():
            comparison.new = _save_survivors(survivors, system, provenance, errors)
            apply_changes(comparison, user=user)
            if comparison.accept_changes:
                for change, months, listed in held:
                    _save_with_january(
                        change, months, listed, comparison, system, provenance, user=user
                    )
            _clear_year_marks(system, built)

    errors.extend(
        {"line": ", ".join(str(n) for n in r["rows"]), "message": r["reason"]}
        for r in comparison.refused
    )
    comparison.refused = [
        entry([int(n) for n in str(e["line"]).split(",")], reason=e["message"])
        for e in errors
    ]
    return {
        "created": comparison.new,
        "skipped_duplicates": comparison.unchanged,
        "errors": errors,
        "comparison": comparison,
    }


_HISTORY_FIELDS = ("year", "month", "type_code", "facility", "volume_acre_feet")


def _key_of(record):
    return (record.year, record.month, record.type_code, record.facility_id)


def _on_file(system):
    """The system's records: ``(current by key, struck by key, figures held, keys moved from, history)``.

    A key is (year, month, type, facility). ``held`` is what each record that
    still counts has said at some time; ``moved`` the keys a person's
    correction or edit took a record from.
    """
    records = SystemProduction.objects.filter(system=system)
    counting = set(records.current().values_list("pk", flat=True))
    everything = list(records.select_related("facility").order_by("year", "month", "pk"))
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
    states = past_states(SystemProduction, {"system__in": [system.pk]}, _HISTORY_FIELDS)
    now_at = {r.pk: _key_of(r) for r in everything if r.pk in counting}
    held = {}
    for pk, history in states.items():
        if pk not in now_at:
            continue
        for state in history:
            key = (state["year"], state["month"], state["type_code"], state["facility"])
            held.setdefault(key, []).append(state["volume_acre_feet"])
            if key != now_at[pk]:
                moved.add(key)
    return current, struck, held, moved, states


def _figures(item):
    """A record's or a file row's figure, as a correction takes it."""
    read = item.get if isinstance(item, dict) else lambda name: getattr(item, name)
    return {name: read(name) for name in ("volume_as_reported", "unit_as_reported")}


def _listed(figures):
    """What a list line says: one volume with its unit, or each of several."""
    if len(figures) == 1:
        return figures[0]
    if not figures:
        return {}
    return {"volume_as_reported": "; ".join(figures_text(f) for f in figures)}


def _type_label(type_code):
    return dict(PRODUCTION_TYPE_CHOICES).get(type_code, type_code)


def _label(year, month, type_code):
    when = f"{year}-{month:02d}" if month else str(year)
    return f"{when}, {_type_label(type_code)}"


def _compare_candidates(built, system, comparison, errors):
    """Put each month of the file in its place; returns the new candidates.

    Fills ``comparison``'s lists and counts. Refused rows are appended to ``errors``.
    """
    candidates = built["candidates"]
    current, struck, held, moved, states = _on_file(system)
    by_facility = {}
    for (year, month, type_code, facility_id), found in current.items():
        if facility_id is None:
            continue
        for record in found:
            by_facility.setdefault((year, month, type_code), set()).add(
                record.facility.name or record.facility.facility_id
            )
    # Empty inside accounting.locks.override(), the recorded door into a closed year.
    spans = finalized_spans()

    # The years and types for which the site holds a month other than January.
    other_months = {
        (year, type_code) for year, month, type_code, _facility in current
        if month not in (None, 1)
    }
    # And those for which the file or the site holds one.
    known_months = other_months | {
        (c["year"], c["type_code"]) for c in candidates if c["month"] not in (None, 1)
    }
    survivors = []
    for c in candidates:
        year, month, type_code = c["year"], c["month"], c["type_code"]
        # A January row alone stands for the whole year only when neither the
        # file nor the site has another month of that year and type.
        if (year, type_code) in other_months:
            c = {**c, "annual_in_january": False}
        key = (year, month, type_code, None)
        found = current.get(key, [])
        on_record = {record.volume_acre_feet for record in found}
        rows_of_key = [c, *c.get("rivals", [])]
        left = [
            row for row in rows_of_key
            if _computed(row["volume_as_reported"], row["unit_as_reported"]) not in on_record
        ]
        comparison.unchanged += len(rows_of_key) - len(left)
        if not left:
            continue

        lines = sorted(n for row in left for n in row["source_lines"])
        label = _label(year, month, type_code)
        record = found[0] if found else None
        old = _listed([_figures(r) for r in found])
        new = _listed([_figures(row) for row in left])
        figure = _computed(left[0]["volume_as_reported"], left[0]["unit_as_reported"])

        if finalized_span_message(dt.date(year, month or 1, 1), spans):
            comparison.finalized.append(entry(lines, label, old, new))
        elif len(rows_of_key) == 1 and (
            any(r.volume_acre_feet == figure for r in struck.get(key, []))
            or figure in held.get(key, [])
        ):
            comparison.kept.append(entry(
                lines, label, old, new,
                "A record with this figure was voided, replaced or edited in OpenH2O.",
            ))
        elif len(rows_of_key) > 1:
            comparison.unclear.append(entry(
                lines, label, old, new, "The file gives two different figures for this month.",
            ))
        elif len(found) > 1:
            comparison.unclear.append(entry(
                lines, label, old, new, "This month has two records on file.",
            ))
        elif not record and key in moved:
            comparison.kept.append(entry(
                lines, label, old, new,
                "A person moved this record in OpenH2O; saving it would count the water twice.",
            ))
        elif record and (
            corrected_by_a_person(record)
            or edited_fields(record, states.get(record.pk, []), ["volume_acre_feet"])
        ):
            comparison.kept.append(entry(
                lines, label, old, new, "A person corrected this record in OpenH2O.",
            ))
        elif not record and (year, month, type_code) in by_facility:
            when = datetime(2000, month, 1).strftime("%B") + f" {year}" if month else str(year)
            named = ", ".join(sorted(by_facility[(year, month, type_code)]))
            errors.append({
                "line": ", ".join(str(n) for n in lines),
                "message": (
                    f"{_type_label(type_code)} for {when} is already on file by facility ({named}). "
                    "A figure from a file is for the whole system, so this one was not saved: "
                    "it would count the same water twice."
                ),
            })
        # A figure typed for the whole year, with no month, already counts.
        elif month and (
            (year, None, type_code, None) in current or (year, None, type_code) in by_facility
        ):
            when = datetime(2000, month, 1).strftime("%B") + f" {year}"
            errors.append({
                "line": ", ".join(str(n) for n in lines),
                "message": (
                    f"{_type_label(type_code)}, {when}: this year has a whole-year figure entered on "
                    "the Production page, and the year's figure and the file's months would both "
                    "count, so the months are not saved. Void the whole-year figure and import "
                    "the file again."
                ),
            })
        # With another month known, January is one month, whatever its record says.
        elif record and (year, type_code) not in known_months and (
            record.annual_in_january != c.get("annual_in_january", False)
        ):
            errors.append({
                "line": ", ".join(str(n) for n in lines),
                "message": (
                    "OpenH2O reads January as the whole year's production in the file or in the record "
                    "on file, and as one month in the other. If the file is right, void the record "
                    "on file and import the file again."
                ),
            })
        elif record:
            comparison.changed.append(Change(lines, label, record, old, new))
        else:
            survivors.append(c)

    _list_missing(candidates, built.get("unreadable", set()), current, comparison)
    return survivors


#: What ``check`` holds for this import, as a command names it.
_WAITING_NOUN = ("month that waits with January", "months that wait with January")
_WAITING_HEADINGS = (
    "Months that wait with January's change, not saved:",
    "Months that would be saved with January's change:",
    "Months saved with January's change:",
)


def _hold_for_january(built, system, comparison, survivors, errors):
    """``(the months to save now, [(January's change, the months that wait on it)])``.

    A January on file that stands for the whole year already counts the other
    months, so a new month saved beside it would count that water twice. When the
    file's January differs, the months wait in ``check`` and are saved with that
    change or not at all. When the file has no January, or its January cannot be
    saved, the months are refused. When the file's January is the figure on file,
    they are saved as any new month is.
    """
    current = _on_file(system)[0]
    counted = {
        (year, type_code) for year, month, type_code, _facility in current
        if month not in (None, 1)
    }
    groups = {}
    for c in survivors:
        year, month, type_code = c["year"], c["month"], c["type_code"]
        january = current.get((year, 1, type_code, None), [])
        if (
            month not in (None, 1) and (year, type_code) not in counted
            and any(record.annual_in_january for record in january)
        ):
            groups.setdefault((year, type_code), []).append(c)

    held = []
    waiting = []
    for (year, type_code), months in groups.items():
        records = current[(year, 1, type_code, None)]
        january = next(
            (c for c in built["candidates"]
             if (c["year"], c["month"], c["type_code"]) == (year, 1, type_code)),
            None,
        )
        on_record = {record.volume_acre_feet for record in records}
        if january is not None and all(
            _computed(row["volume_as_reported"], row["unit_as_reported"]) in on_record
            for row in (january, *january.get("rivals", []))
        ):
            continue
        change = next((c for c in comparison.changed if c.record in records), None)
        waiting.extend(months)
        if change is not None:
            listed = []
            held.append((change, months, listed))
            for c in months:
                listed.append(entry(
                    c["source_lines"], _label(year, c["month"], type_code), new=_figures(c),
                    reason=(
                        "January's old figure stands for the whole year, so this month is saved "
                        "only with January's change."
                    ),
                ))
            comparison.check.extend(listed)
            continue
        unreadable = (year, 1, type_code) in built.get("unreadable", set())
        kind = _type_label(type_code)
        for c in months:
            when = datetime(2000, c["month"], 1).strftime("%B") + f" {year}"
            if january is None and not unreadable:
                message = (
                    f"OpenH2O cannot save {kind} for {when} because it cannot find a January "
                    f"{kind} figure for that year in this file. The year's figure on file and the "
                    "months would count the same water twice. Load a file that has January's row "
                    "as well."
                )
            else:
                message = (
                    f"OpenH2O cannot save {kind} for {when} because the January figure in this "
                    "file cannot be saved. The year's figure on file and the months would count "
                    "the same water twice."
                )
            errors.append({
                "line": ", ".join(str(n) for n in c["source_lines"]), "message": message,
            })
    return [c for c in survivors if c not in waiting], held


class _NotTogether(Exception):
    pass


def _clear_year_marks(system, built):
    """A January saved with other months of its year and type is one month, so its
    whole-year mark is cleared."""
    for year, type_code in {
        (c["year"], c["type_code"]) for c in built["candidates"] if c["month"] not in (None, 1)
    }:
        of_the_year = SystemProduction.objects.current().filter(
            system=system, year=year, type_code=type_code, facility=None
        )
        marked = list(of_the_year.filter(month=1, annual_in_january=True).values_list(
            "pk", flat=True
        ))
        if not marked or not of_the_year.filter(month__gt=1).exists():
            continue
        try:
            with transaction.atomic():
                SystemProduction.objects.filter(pk__in=marked).update(annual_in_january=False)
        except DatabaseError:
            pass  # A January in a finalized year keeps its mark.


def _save_with_january(change, months, listed, comparison, system, provenance, *, user):
    """Save January's change and the months that wait on it, or none of them."""
    lines = [c["source_lines"] for c in months]
    problems = []
    try:
        with transaction.atomic():
            _saved, touched, refused = save_changes(
                [change], user=user, file_name=comparison.file_name
            )
            problems = [item["reason"] for item in refused]
            if not problems:
                _save_survivors(months, system, provenance, failed := [])
                problems = [item["message"] for item in failed]
            if problems:
                raise _NotTogether
    except _NotTogether:
        change.saved, change.reason = False, None
        # By entry: in a log one row holds several types.
        comparison.check = [
            item for item in comparison.check if not any(item is one for one in listed)
        ]
        reason = (
            "January's change and the months that wait on it are saved together or not at all. "
            + " ".join(problems)
        )
        comparison.refused.extend(
            entry(rows, reason=reason) for rows in [change.rows, *lines]
        )
        return
    comparison.changed.append(change)
    comparison.changes_saved += 1
    comparison.months |= touched
    comparison.new += len(months)
    comparison.checks_saved += len(months)


def _list_missing(candidates, unreadable, current, comparison):
    """Current whole-system records of the file's types, from its first month to its
    last, that the file has no row for. A month with an unreadable row is not missing."""
    if not candidates:
        return
    kinds = {c["type_code"] for c in candidates}
    months = [(c["year"], c["month"]) for c in candidates if c["month"]]
    if not months:
        return
    first, last = min(months), max(months)
    named = {(c["year"], c["month"], c["type_code"]) for c in candidates} | unreadable
    for key, found in current.items():
        year, month, type_code, facility_id = key
        if facility_id is not None or month is None or type_code not in kinds:
            continue
        if key[:3] in named or not first <= (year, month) <= last:
            continue
        comparison.missing.extend(
            entry([], _label(year, month, type_code), _figures(record)) for record in found
        )


def _save_survivors(survivors, system, provenance, errors):
    """Save each new month in its own savepoint; returns how many were saved."""
    created = 0
    for c in survivors:
        try:
            with transaction.atomic():
                SystemProduction.objects.create(
                    system=system,
                    year=c["year"],
                    month=c["month"],
                    type_code=c["type_code"],
                    facility=None,
                    volume_as_reported=c["volume_as_reported"],
                    unit_as_reported=c["unit_as_reported"],
                    provenance=provenance,
                    annual_in_january=c.get("annual_in_january", False),
                )
                created += 1
        except Exception as exc:
            month_name = datetime(2000, c["month"], 1).strftime("%B")
            errors.append({
                "line": ", ".join(str(n) for n in c["source_lines"]),
                "message": (
                    "An unexpected error stopped OpenH2O from saving the "
                    f"{_type_label(c['type_code']).lower()} figure for {month_name} {c['year']}. "
                    f"Details: {type(exc).__name__}: {exc}"
                ),
            })
    return created


def import_production_rows(columns, rows, *, system, layout=None,
                            unit_for_blank=None, operator_year=None,
                            operator_unit=None, mapping=None, dry_run=False,
                            accept_changes=False, accept_token=None, file_name="",
                            user=None):
    """Parse-to-commit in one call: what both the view and the command use.

    ``accept_changes`` (a command) or the ``accept_token`` of the list a screen
    showed saves a changed figure as a correction by ``user``, with
    ``file_name`` in its reason.

    Returns the full report dict: layout, created, skipped_duplicates (the
    months already on file with the same volume), skipped_rows,
    duplicate_rows_in_file, errors, comparison, year_missing, refusals, dry_run.
    """
    if layout is None:
        layout = recognise_layout(columns)

    provenance = "ear_export" if layout == "ear" else "operator_log"

    unit_for_blank = normalise_unit(unit_for_blank)
    operator_unit = normalise_unit(operator_unit)
    refusals = (
        mapping_refusals(mapping, operator_unit) if layout == "mapped" else []
    )

    built = build_rows(
        columns, rows, layout, system=system, unit_for_blank=unit_for_blank,
        operator_year=operator_year, operator_unit=operator_unit, mapping=mapping,
    )
    committed = commit_rows(
        built, system=system, provenance=provenance, dry_run=dry_run,
        accept_changes=accept_changes, accept_token=accept_token,
        file_name=file_name, user=user,
    )

    return {
        "layout": layout,
        "created": committed["created"],
        "skipped_duplicates": committed["skipped_duplicates"],
        "skipped_rows": built["skipped_rows"],
        "duplicate_rows_in_file": built["duplicate_rows_in_file"],
        "errors": committed["errors"],
        "comparison": committed["comparison"],
        "year_missing": built["year_missing"],
        "refusals": refusals,
        "dry_run": dry_run,
    }
