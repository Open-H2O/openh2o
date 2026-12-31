# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Lab sample-result import engine.

Four UI-independent functions the import views are thin glue over, deliberately
mirroring ``infrastructure/importer.py``'s contract so the codebase has ONE
import idiom:

  parse_upload(file, filename)   -> {"columns": [...], "rows": [...]}
  auto_map_columns(columns)      -> {logical_field: source_column}
  validate_rows(rows, mapping)   -> [{index, data, errors, warnings}]
  commit_rows(valid_results)     -> {"events": n, "results": n, "analytes": n, ...}

**Architecture mirrored, code not shared.** This module imports nothing from
``infrastructure``. A module-scope import of ``infrastructure.importer`` would
make dropping the ``infrastructure`` app crash ``drinking`` — the exact coupling
this module avoids. Lab CSVs need none of the GDAL/shapefile machinery
anyway, so this is stdlib ``csv`` only.

The file layout is DDW's, so a raw California export maps with zero clicks. The
column names come from the *Data Dictionary for SDWIS.CSV Files* (rev 12/2021),
but the **files themselves are now tab-delimited `SDWIS1-4.tab` inside `.zip`**
— the EDT Library retired the `.CSV` extracts the dictionary describes. Both
are accepted: the delimiter is chosen from the extension (see `_DELIMITERS`).

**California is the reference implementation, not the only target.** This
platform is meant to serve agencies in any state, so it is worth knowing which
parts of this module are national and which are one state's shape:

  NATIONAL (expected to work anywhere, do not "de-Californianize" these):
    - `_parse_lab_date` — ISO plus the ordinary US month-first convention.
    - `_SDWIS_SAMPLE_TYPES` — EPA's own CMDP codes, verified in four states.
    - Non-detect handling — a blank result plus a below-reporting-level flag
      plus a bound is general lab practice, not a DDW invention.
    - Delimiter selection — driven by extension, so a state shipping `.csv`
      or `.txt` already works.

  CALIFORNIA-SHAPED (expect to generalize these when a second state is real):
    - `ALIASES` — tuned to DDW's header spellings. Extensible by adding
      entries; other states mostly need names added, not code changed.
    - `Analyte.ddw_code` — the state-side analyte code. The DESIGN is right
      (a state code and the federal `storet_code` stored side by side); only
      the field name assumes California.
    - PS Code composition, which lives in the onboarding wizard rather than
      here. That one is genuinely per-state.

Verified against the live `SDWIS4.tab` on 2026-07-19: 29 columns,
two more than the dictionary lists. `Water System Classification` split into
`Federal`/`State` variants, and `Sample Type` is present in the real file
though absent from the 2021 layout. All are system- or event-level; every
required field still maps through `ALIASES` unchanged.

Three rules govern what this engine will and will not do.

**Facilities and sampling points are deliberate setup, not import side effects.**
An unknown ``PS Code`` is a ROW ERROR. Inventing a sampling point (and the
facility and water system above it) from a lab file would let a typo silently
manufacture system structure that then looks like a real monitoring location.

**Analytes are the regulator's vocabulary, so the file may extend it.** An
unknown analyte IS created — from the file's own ``Analyte Code`` + ``Analyte
Name``, which is DDW's vocabulary rather than ours — and the preview says so.
Every seeded ``ddw_code`` is NULL because DDW publishes no code list, so
name is the workhorse match and a code arriving in a file is *learned*.

**Prepare, never determine.** The DDW layout carries ``MCL`` and ``DLR``
columns. Until 2026-09-22 this importer read neither, on the argument that a
limit stored beside the value is one template change away from a compliance
verdict. They are now stored **beside** the finding: the two columns are
stored on the result exactly as the file carried them
(``mcl_as_reported``, ``dlr_as_reported``), with the file's name and the import
date, and shown beside the finding as what "the laboratory's file carried".
What is still NOT done, and must not be: nothing compares a finding with
either number, nothing colours a row by it, no screen says a verdict word, and
``RegulatoryLimit`` (the versioned federal table) is still rendered nowhere.
The two limits are provenance rather than measurement, so they sit outside the
duplicate identity (``_NOT_IDENTITY_FIELDS``).
"""

import csv
import io
import datetime as dt
import math
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import NamedTuple

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time

from accounting.locks import finalized_span_message, finalized_spans
from core.import_compare import (
    Change,
    Comparison,
    apply_changes,
    corrected_by_a_person,
    edited_fields,
    entry as list_entry,
    figures_text,
    fitted_reason,
    plain,
    moved_from,
    past_states,
)

from drinking.models import (
    RESULT_KIND_NUMERIC,
    RESULT_KIND_PRESENCE_ABSENCE,
    SAMPLE_TYPE_CHOICES,
    Analyte,
    SampleEvent,
    SampleResult,
    SamplingPoint,
    WaterSystem,
)

# Raw-upload byte ceiling: a file is checked for size before it is parsed, so
# a 5GB file never reaches the parser. The state's whole Merced three-year
# file is about 20 MB, well inside this. There is no row cap: the commit runs
# in its own process (core/pending_imports.py).
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


# The whole-file messages, in the words the surface water imports
# carry. The size is rounded UP, so a file over the cap never reads as equal to
# it (a 25.5 MB file read "File is too large (25 MB); the upload cap is 25 MB.").
def too_large_message(size):
    mb = 1024 * 1024
    return (
        f"This file is {math.ceil(size / mb)} MB. "
        f"OpenH2O imports files of up to {MAX_UPLOAD_BYTES // mb} MB."
    )


#: Each required field by the name the Division of Drinking Water's file gives
#: its column, the name the import page's column table lists.
REQUIRED_COLUMN_NAMES = {
    "ps_code": "PS Code",
    "sample_date": "Sample Date",
    "analyte_name": "Analyte Name",
    "result": "Result",
}


def missing_columns_sentence(fields):
    """``This file has no Sample Date, Analyte Name or Result column.``"""
    names = [REQUIRED_COLUMN_NAMES[field] for field in fields]
    listed = names[0] if len(names) == 1 else (
        f"{', '.join(names[:-1])} or {names[-1]}"
    )
    return f"This file has no {listed} column."


def missing_columns_message(fields):
    """The screen's message: the sentence plus a pointer to the table below it."""
    return (
        f"{missing_columns_sentence(fields)} "
        "The table below lists the columns OpenH2O imports."
    )

# Result-column tokens meaning "present" / "absent".
#
# NOTE: the DDW dictionary documents `Result` as "Numerical result of analysis"
# and defines NO presence/absence convention — microbiological P/A findings
# arrive by lab convention, not by published spec. These tokens are therefore an
# honest best-effort read of what labs actually write, not a transcription of a
# valid-value table. Anything outside these sets and outside numeric parsing is
# a row ERROR, never coerced to zero.
_PRESENT_TOKENS = {"p", "present", "pos", "positive", "detected"}
_ABSENT_TOKENS = {"a", "absent", "neg", "negative", "nd", "non-detect"}

_SAMPLE_TYPES = {code for code, _label in SAMPLE_TYPE_CHOICES}

# FEDERAL sample-type codes -> this platform's vocabulary. Keyed lowercase.
#
# These are EPA's, NOT California's. They come from CMDP (the Compliance
# Monitoring Data Portal — the federal system labs submit sampling data through,
# which feeds national SDWIS), and states across the country report with them.
# VERIFIED 2026-07-20 against primary sources in four states: Vermont's
# monitoring instructions define them verbatim ("Routine 'RT', Special Purpose
# 'SP', Triggered 'TG', or Repeat 'RP'"), and the Texas TCEQ CMDP reference
# guide, Virginia's reporting template and Ohio EPA's lab reporting tips carry
# the same set. So this map is NOT a California quirk to be swapped out per
# state — it is the one part of the import path that already travels.
#
# MEASURED (2026-07-20): all 40 rows of the real California `SDWIS4.tab`
# slice carry `RT`. Without this map a genuine export warns on EVERY row, which
# teaches an operator to ignore the warning column — the one place a real
# problem would show up.
#
# `TG` (triggered source monitoring — a groundwater source sample required after
# a coliform-positive routine sample) maps to its OWN vocabulary entry,
# `triggered`. It carries its own regulatory meaning under the
# Ground Water Rule, so it is NOT folded into `routine` or `special` — that would
# be the silent-relabeling failure this whole map exists to avoid. It earned a
# `SAMPLE_TYPE_CHOICES` entry rather than a convenience mapping.
#
# Extend this map from EPA's published CMDP code set or an OBSERVED real export.
# Never by inference: a wrongly-mapped code is a confident wrong answer, which is
# strictly worse than the warning it replaces.
_SDWIS_SAMPLE_TYPES = {
    "rt": "routine",
    "rp": "repeat",
    "sp": "special",
    "tg": "triggered",
}


# ---------------------------------------------------------------------------
# parse_upload
# ---------------------------------------------------------------------------


# Accepted extensions and the delimiter each implies.
#
# Extension-first, sniffing only where the extension genuinely cannot say.
# DDW's EDT Library publishes `SDWIS1-4.tab` — tab-delimited — and retired the
# `SDWIS*.CSV` files the 2021 dictionary described. Both must work: operators
# hold archived .csv exports as well as today's .tab downloads.
#
# `None` means "ambiguous, go sniff." Only `.txt` earns that, because only
# `.txt` says nothing about its own delimiter.
_DELIMITERS = {".csv": ",", ".tab": "\t", ".txt": None}


def parse_upload(file, filename):
    """Parse an uploaded lab file into {"columns": [...], "rows": [dict, ...]}.

    Delimited text only — a lab result file is tabular by nature and the
    spatial formats the infrastructure importer accepts have no meaning here.
    Accepts `.csv` (comma), `.tab` (tab, the state's current export), and
    `.txt` (sniffed).

    Raises ImportError on: oversize upload, unsupported extension, or no rows.
    """
    name = (filename or "").lower()

    # Reject an oversized file before parsing it. (Django's
    # DATA_UPLOAD_MAX_MEMORY_SIZE does not cover file uploads.)
    size = getattr(file, "size", None)
    if size is not None and size > MAX_UPLOAD_BYTES:
        raise ImportError(too_large_message(size))

    extension = next((ext for ext in _DELIMITERS if name.endswith(ext)), None)
    if extension is None:
        raise ImportError(
            "This page imports .csv, .tab and .txt files only. Save the file "
            "as CSV and upload it again."
        )

    rows, columns = _parse_csv(file, _DELIMITERS[extension])

    if not columns:
        raise ImportError("This file has no column names on its first line.")
    if not rows:
        raise ImportError("This file has column names but no rows below them.")

    return {"columns": columns, "rows": rows}


def _sniff_delimiter(sample):
    """Comma or tab for an extension that will not say which. `.txt` only.

    Deliberately NOT run on every upload. ``csv.Sniffer`` raises
    ``_csv.Error: Could not determine delimiter`` on a small or single-column
    sample, so sniffing unconditionally would turn a working .csv upload into a
    hard failure — trading a known bug for an unknown one. Tab is the fallback
    because a `.txt` lab extract in the wild is overwhelmingly a renamed state
    export.
    """
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t").delimiter
    except csv.Error:
        return "\t"


def _parse_csv(file, delimiter=","):
    raw = file.read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")  # tolerate a BOM from Excel exports
    if delimiter is None:
        delimiter = _sniff_delimiter(raw[:8192])
    reader = csv.DictReader(io.StringIO(raw), delimiter=delimiter)
    columns = list(reader.fieldnames or [])
    rows = []
    for row in reader:
        # Normalize None values (short rows) to empty strings, and drop the
        # None key DictReader uses for surplus cells on a long row.
        rows.append(
            {k: ("" if v is None else v) for k, v in row.items() if k is not None}
        )
    return rows, columns


# ---------------------------------------------------------------------------
# auto_map_columns
# ---------------------------------------------------------------------------

# Logical field -> accepted source-column spellings, in priority order (a
# tuple, never a set: a file carrying two spellings of one field maps to the
# earlier one every run), matched case- and punctuation-insensitively. The FIRST alias of each is the exact DDW
# SDWIS.CSV header, so a raw state export maps with no manual assignment; the
# rest accommodate the spellings commercial labs actually ship.
ALIASES = {
    "ps_code": ("ps code", "ps_code", "pscode", "sampling point id", "station"),
    "sampling_point_name": ("sampling point name", "sample point name"),
    "sample_date": ("sample date", "collection date", "date sampled", "sampled"),
    "sample_time": ("sample time", "collection time", "time sampled"),
    "sample_type": ("sample type", "type of sample"),
    "analysis_date": ("analysis date", "analyzed date", "date analyzed"),
    "lab_cert_no": ("elap cert#", "elap cert", "elap cert no", "lab cert", "cert no"),
    "lab_name": ("lab name", "laboratory", "laboratory name"),
    "ddw_code": ("analyte code", "analyte_code", "storet", "storet code"),
    "analyte_name": ("analyte name", "analyte", "parameter", "constituent"),
    "result": ("result", "result value", "finding", "concentration"),
    "counting_error": ("counting error (±)", "counting error", "count error"),
    "unit": ("units of measure", "units", "unit", "uom"),
    "less_than_rl": (
        "less than reporting level",
        "less than rl",
        "lt rl",
        "non-detect",
    ),
    "reporting_level": ("reporting level", "rl", "reporting limit"),
    "method": ("method", "analytical method", "method code"),
    "collector": ("collector", "sampled by", "collected by"),
    # Not a result field: read once per FILE by `record_regulating_agency`
    # after the commit, never per row.
    "regulating_agency": ("regulating agency",),
    # Limits are stored as reported, never compared.
    "mcl_as_reported": ("mcl",),
    "dlr_as_reported": ("dlr",),
}

#: Fields matched to a column that no row's value is read from.
NEVER_READ = frozenset({"sampling_point_name"})

# Human-readable labels for the preview's "columns we recognised" summary.
FIELD_LABELS = {
    "ps_code": "PS Code",
    "sampling_point_name": "Sampling point name",
    "sample_date": "Sample date",
    "sample_time": "Sample time",
    "sample_type": "Sample type",
    "analysis_date": "Analysis date",
    "lab_cert_no": "ELAP certificate number",
    "lab_name": "Lab name",
    "ddw_code": "Analyte code",
    "analyte_name": "Analyte name",
    "result": "Result",
    "counting_error": "Counting error",
    "unit": "Units of measure",
    "less_than_rl": "Less than reporting level",
    "reporting_level": "Reporting level",
    "method": "Method",
    "collector": "Collector",
    "regulating_agency": "Regulating agency",
    "mcl_as_reported": "MCL",
    "dlr_as_reported": "DLR",
}

# Without these four a row cannot become a result at all.
REQUIRED_FIELDS = ["ps_code", "sample_date", "analyte_name", "result"]


def import_fields():
    """Ordered [(logical_field, label)] this importer understands."""
    return [(field, FIELD_LABELS.get(field, field)) for field in ALIASES]


def _normalize(col):
    """Lowercase, strip, collapse any run of non-alphanumerics to single '_'."""
    out = []
    prev_us = False
    for ch in col.strip().lower():
        if ch.isalnum():
            out.append(ch)
            prev_us = False
        elif not prev_us:
            out.append("_")
            prev_us = True
    return "".join(out).strip("_")


def auto_map_columns(columns):
    """Best-effort {logical_field: source_column}; unmatched fields absent.

    Deterministic: iterates the alias table in definition order and, for each
    field, takes the first source column whose normalized form matches one of
    that field's aliases.
    """
    norm_to_source = {}
    for col in columns:
        norm = _normalize(col)
        norm_to_source.setdefault(norm, col)  # first spelling wins, deterministic

    mapping = {}
    for field, aliases in ALIASES.items():
        for alias in aliases:
            norm_alias = _normalize(alias)
            if norm_alias in norm_to_source:
                mapping[field] = norm_to_source[norm_alias]
                break
    return mapping


def headings_read(columns):
    """The headings a file's values are read from."""
    return {
        column for field, column in auto_map_columns(columns).items() if field not in NEVER_READ
    }


def missing_required(mapping):
    """Required logical fields the mapping does not cover, as labels."""
    return [
        FIELD_LABELS[field] for field in REQUIRED_FIELDS if not mapping.get(field)
    ]


# ---------------------------------------------------------------------------
# validate_rows
# ---------------------------------------------------------------------------


# The two date formats this importer accepts, in the order it tries them.
_DATE_FORMAT_HELP = "YYYY-MM-DD, MM-DD-YYYY or M/D/YYYY"


def _parse_lab_date(raw):
    """A date from an ISO or a US month-first cell, or None if it is neither.

    NOT California-specific: `MM-DD-YYYY` is the ordinary US convention, so this
    is expected to serve any state's lab export. ISO is accepted alongside it.

    TWO explicit formats, in a fixed order — ISO first (the layout the retired
    `SDWIS*.CSV` extracts and our own fixtures use), then `%m-%d-%Y` (the layout
    the live `SDWIS*.tab` extracts use). No `dateutil`, no sniffing, no fallback
    chain.

    The strictness is the point, and it only gets MORE important as more states
    are supported: more format variance means more chances for a permissive
    parser to guess silently and wrongly.

    MEASURED (2026-07-20) on the real 40-row CA1010001 slice: 32 of the
    40 sample dates carry a second component greater than 12 (`01-13-2026` and
    the like), which is impossible to read as `DD-MM`. That is what proves the
    state writes month-first — it was not assumed. A permissive parser that
    ALSO accepted `DD-MM-YYYY` would resolve
    the remaining 8 by guessing, and a guess that swaps month and day misdates
    lab evidence while looking perfectly well-formed. The ambiguity is invisible
    for 12 days of every month, so it would not surface as a bug report; it
    would surface as a wrong sampling history years later.

    An unreadable date is therefore None, and the caller says so out loud.
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        parsed = parse_date(text)
    except ValueError:
        # `parse_date` lets a well-formed-but-impossible ISO date (`2023-13-01`)
        # raise. An unreadable cell is a row error, never a 500.
        parsed = None
    if parsed is not None:
        return parsed
    # M/D/YYYY, how a spreadsheet saves a US date (3/5/2024).
    # Still month first, so it adds no ambiguity to the rule above.
    for fmt in ("%m-%d-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


#: The first figure a result's columns (16 digits, 6 after the point) cannot hold.
_TOO_LARGE = Decimal("1e10")
_SIX_PLACES = Decimal("0.000001")


def _decimal_or_none(raw):
    """Decimal from a lab-formatted number, or None if it is not one.

    Tolerates thousands separators and a leading '+' — both appear in real lab
    exports. Deliberately does NOT strip a '<': the caller handles non-detects
    explicitly, because silently dropping the operator turns a bound into a
    measurement.
    """
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").lstrip("+")
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or abs(value) >= _TOO_LARGE:
        return None
    return value


def _parse_result(raw_result, raw_lt_rl, raw_rl, errors):
    """Read one Result cell into the model's honest shape.

    Returns a dict of SampleResult fields, or None when the cell is neither a
    number nor a recognised presence/absence token — in which case an error is
    appended. Nothing is ever coerced to zero: "we could not read this" and
    "the lab measured zero" are different claims.
    """
    text = (raw_result or "").strip()
    lt_flag = (raw_lt_rl or "").strip().lower() in {"y", "yes", "true", "1"}
    reporting_level = _decimal_or_none(raw_rl)

    # --- blank cell: sometimes a non-detect, sometimes an absence -----------
    #
    # MEASURED (2026-07-20): 30 of the 40 rows in the real
    # `SDWIS4.tab` slice report a non-detect exactly this way — an EMPTY
    # `Result` cell with `Less Than Reporting Level = Y` and the bound carried
    # in `Reporting Level`. The check used to fire before `lt_flag` was ever
    # consulted, so three quarters of a genuine state export errored out.
    #
    # Reordered, not duplicated: this is the same non-detect shape the `<0.5`
    # branch below produces, and `result_value` stays NULL in both. A
    # non-detect is a BOUND. It is never zero.
    if not text:
        if lt_flag and reporting_level is not None:
            return {
                "result_kind": RESULT_KIND_NUMERIC,
                "presence": None,
                "result_value": None,
                "less_than_rl": True,
                "reporting_level": reporting_level,
            }
        if lt_flag:
            # A bound with nothing to bound against is not information. The DB
            # would take it and `_result_value.html` would render it as
            # "< None", so it is refused here instead.
            errors.append(
                "This row reports the result as below the reporting level "
                "but does not give a reporting level."
            )
            return None
        # No flag: the lab did not report a finding. That is not the same claim
        # as "the lab looked and found nothing below its reporting level."
        errors.append("Result is blank.")
        return None

    # --- presence / absence -------------------------------------------------
    token = text.lower()
    if token in _PRESENT_TOKENS or token in _ABSENT_TOKENS:
        # 'ND' / 'non-detect' is a chemistry non-detect, not a microbiological
        # absence, so it only reads as "absent" when nothing numeric is in play.
        return {
            "result_kind": RESULT_KIND_PRESENCE_ABSENCE,
            "presence": token in _PRESENT_TOKENS,
            "result_value": None,
            # A presence/absence row may not carry the non-detect flag: "absent"
            # is not "below reporting level". The DB CheckConstraint enforces
            # this too; we simply never set it.
            "less_than_rl": False,
            "reporting_level": None,
        }

    # --- numeric non-detect: "<0.5", or the LT-RL column set -----------------
    explicit_lt = text.startswith("<")
    number = _decimal_or_none(text[1:] if explicit_lt else text)

    if number is None:
        errors.append(
            f"OpenH2O does not recognize the result '{text}'. Use a number, a "
            "value below the reporting level such as <0.005, or P or A."
        )
        return None

    if explicit_lt or lt_flag:
        # A non-detect is a BOUND, not a value. `result_value` stays NULL: the
        # number on a non-detect row is the level the lab could report down to,
        # not a concentration anybody measured. Storing it as a value would
        # invent data, and `_result_value.html` renders "< {reporting_level}"
        # precisely so a bound never reads as a measurement.
        return {
            "result_kind": RESULT_KIND_NUMERIC,
            "presence": None,
            "result_value": None,
            "less_than_rl": True,
            # Prefer the file's own Reporting Level column; fall back to the
            # number carried on the result cell itself.
            "reporting_level": reporting_level if reporting_level is not None else number,
        }

    return {
        "result_kind": RESULT_KIND_NUMERIC,
        "presence": None,
        "result_value": number,
        "less_than_rl": False,
        "reporting_level": reporting_level,
    }


#: Every field beyond (event, analyte) that a `SampleResult` row asserts, and so
#: every field that can make two rows two different analyses rather than one
#: repeated one. Deliberately the SAME list `commit_rows` writes — see
#: `test_identity_covers_every_field_the_writer_sets`, which compares the two and
#: fails when a new column is added to one and not the other.
#:
#: **This list is what keeps a re-analysis from being dropped as a repeat.** A
#: guard keyed on (event, analyte, method) alone is not a description of a
#: measurement: it cannot tell a re-analysis from a repeat. Over the City of Merced's own
#: three-year lab file that discarded 56 rows, and NOT ONE of them was a clerical
#: duplicate — 27 carried a different `Result`, and the remaining 29 differed in
#: `reporting_level` (26) or `analysis_date` (3). Four of the 56 stored a
#: non-detect and threw away a detection, including 300 µg/L of free copper at a
#: Lead and Copper Rule tap.
_IDENTITY_FIELDS = (
    "result_kind",
    "result_value",
    "presence",
    "unit",
    "less_than_rl",
    "reporting_level",
    "counting_error",
    "analysis_date",
    "method",
    "lab_name",
    "lab_cert_no",
)

#: Fields ``commit_rows`` writes that are deliberately NOT part of a result's
#: identity. The limits the laboratory's file carried and where and when they arrived describe the file, not the
#: measurement: a re-import of the same results on another day, under another
#: file name, is the same measurement and must be skipped, not doubled.
#: ``tests/test_drinking_import.py`` pins that every written field is in
#: exactly one of the two tuples.
_NOT_IDENTITY_FIELDS = (
    "mcl_as_reported",
    "dlr_as_reported",
    "limits_source_file",
    "limits_file_date",
)

#: The identity fields that are free text, and so need normalizing before
#: comparison. A trailing space is not a second analysis.
_IDENTITY_TEXT_FIELDS = frozenset({"unit", "method", "lab_name", "lab_cert_no"})


def _result_identity(event_id, analyte_id, values):
    """What makes a result THIS result, for the re-import guard.

    Two rows are the same result only when they say the same thing about the
    same analyte at the same collection — same value, same limits, same method,
    same laboratory, analysed the same day. Anything else is a second analysis
    of one sample, which is a real laboratory event with real meaning, and the
    platform's job is to carry it rather than to choose between it and its twin
    ("prepare, never determine", `drinking/models.py`).

    Keeping re-import idempotent is why this is a widened key rather than no key
    at all: loading the same file twice still produces identical identities, so
    every row on the second pass is recognised and skipped.

    `values` is a mapping of `_IDENTITY_FIELDS` to their values, from either a
    parsed row or the database. Decimals compare and hash by numeric value in
    Python, so `Decimal("0.5")` read back as `Decimal("0.500000")` matches.
    """
    return (event_id, analyte_id) + tuple(
        _identity_value(field, values.get(field)) for field in _IDENTITY_FIELDS
    )


def _identity_value(field, value):
    """One field as it is compared: text without case or edge spaces, figures at
    the column's six places."""
    if field in _IDENTITY_TEXT_FIELDS:
        return (value or "").strip().lower()
    if isinstance(value, Decimal) and abs(value) < _TOO_LARGE:
        return value.quantize(_SIX_PLACES)
    return value


#: The result itself. The other identity fields say which analysis it is.
_FIGURE_FIELDS = ("result_value", "less_than_rl", "presence")
#: Which analysis, in the fields a row is compared on only when it gives them.
#: The analysis date is apart: it is compared when both sides have one.
_ANALYSIS_FIELDS = (
    "unit", "reporting_level", "counting_error", "method", "lab_name", "lab_cert_no",
)
#: What a fuller file can add to a result, and the words for each.
_DETAIL_WORDS = {
    "unit": "unit",
    "reporting_level": "reporting level",
    "counting_error": "counting error",
    "method": "method",
    "lab_name": "laboratory",
    "lab_cert_no": "certificate number",
    "analysis_date": "analysis date",
}


def _level(values):
    return _identity_value("reporting_level", values.get("reporting_level"))


def _agrees(data, values):
    """Whether ``values`` (a result, now or before) agrees with every field the
    row gives, the analysis date aside. A level read from the result cell is
    part of the figure, not of this."""
    if values["result_kind"] != data["result_kind"]:
        return False
    for field in _ANALYSIS_FIELDS:
        if field == "reporting_level" and data.get("level_from_cell"):
            continue
        given = _identity_value(field, data.get(field))
        if given not in (None, "") and _identity_value(field, values.get(field)) != given:
            return False
    return True


def _dates_agree(data, values):
    """The analysis date counts only when both give one."""
    return None in (data.get("analysis_date"), values["analysis_date"]) or (
        data["analysis_date"] == values["analysis_date"]
    )


def _blank(value):
    return value in (None, "")


def _conflicts_in_nothing(data, values):
    """Whether no detail the row and ``values`` both give differs. A level read
    from the result cell is part of the figure, not a detail."""
    if values["result_kind"] != data["result_kind"]:
        return False
    for field in _DETAIL_WORDS:
        if field == "reporting_level" and data.get("level_from_cell"):
            continue
        given = _identity_value(field, data.get(field))
        held = _identity_value(field, values.get(field))
        if not _blank(given) and not _blank(held) and given != held:
            return False
    return True


def _filled_since(data, old, now, sample):
    """What the past state ``old`` says about the row, given that it became ``now``.

    "another" when ``now`` is the same sample, analyte and figure and the row
    differs from it only in details ``old`` left blank: the row is another
    analysis. "unit" when one of those details is the unit, so the figures may
    not be the same amount. "" when ``old`` holds the row back.
    """
    if now is None or (now["event_id"], now["analyte_id"]) != sample:
        return ""
    if now["result_kind"] != data["result_kind"] or not _same_figure(data, now):
        return ""
    verdict = "another"
    for field in _DETAIL_WORDS:
        if field == "reporting_level" and data.get("level_from_cell"):
            continue
        given = _identity_value(field, data.get(field))
        held = _identity_value(field, now.get(field))
        if _blank(given) or _blank(held) or given == held:
            continue
        if not _blank(_identity_value(field, old.get(field))):
            return ""
        if field == "unit":
            verdict = "unit"
    return verdict


def _adds_to(data, values):
    """Whether the row gives a detail that ``values`` leaves blank. An analysis
    date alone adds nothing."""
    return any(
        not _blank(_identity_value(f, data.get(f)))
        and _blank(_identity_value(f, values.get(f)))
        for f in _ANALYSIS_FIELDS
    )


def _same_figure(data, values):
    """Whether ``values`` has the row's own result."""
    if data.get("level_from_cell") and _level(values) != _level(data):
        return False
    return all(
        _identity_value(field, values.get(field)) == _identity_value(field, data.get(field))
        for field in _FIGURE_FIELDS
    )


class _Record(NamedTuple):
    """What the chain of corrections reads of a result."""

    pk: int
    change_reason: str


_RECORD_COLUMNS = (
    "pk", "event_id", "analyte_id", "replaces_id", "change_reason", "voided_at",
    *_IDENTITY_FIELDS,
)


def _batch_lookups() -> dict:
    """Everything a batch needs from the DB, fetched once rather than per row."""
    known_points = {
        code: pk
        for pk, code in SamplingPoint.objects.values_list("pk", "ps_code")
    }
    known_analytes_by_name = {
        name.strip().lower(): pk
        for pk, name in Analyte.objects.values_list("pk", "name")
    }
    known_analytes_by_code = {
        code: pk
        for pk, code in Analyte.objects.exclude(ddw_code__isnull=True)
        .exclude(ddw_code="")
        .values_list("pk", "ddw_code")
    }

    # Existing results, keyed the way the duplicate guard keys them — through the
    # SAME helper the row side uses, so the two can never drift apart.
    #
    by_sample: dict = {}
    records: dict = {}
    for stored in SampleResult.objects.current().order_by("pk").values(*_RECORD_COLUMNS):
        sample = (stored["event_id"], stored["analyte_id"])
        by_sample.setdefault(sample, []).append(stored)
        records[stored["pk"]] = stored
    # Voided and replaced results, read around the rule on purpose: an import
    # has to see them so that it does not add them back.
    gone = list(
        SampleResult.objects.filter(
            Q(voided_at__isnull=False) | Q(replaced_at__isnull=False)
        ).values(*_RECORD_COLUMNS)
    )
    existing_events = {}
    events_by_day: dict = {}
    for pk, point_id, date, time, stype in SampleEvent.objects.order_by("pk").values_list(
        "pk", "sampling_point_id", "sample_date", "sample_time", "sample_type"
    ):
        existing_events[(point_id, date, time, stype)] = pk
        events_by_day.setdefault((point_id, date), []).append((time, stype, pk))
    return {
        "known_points": known_points,
        "known_analytes_by_name": known_analytes_by_name,
        "known_analytes_by_code": known_analytes_by_code,
        "by_sample": by_sample,
        "records": records,
        "gone": gone,
        "existing_events": existing_events,
        "events_by_day": events_by_day,
        "events_with_results": {event for event, _analyte in by_sample},
        # The finalized water years, read once: a result sampled inside one is
        # refused as a row error (empty inside accounting.locks.override()).
        "finalized_spans": finalized_spans(),
    }


def _row_reader(row: dict, mapping: dict) -> Callable[[str], str]:
    """A function that reads one mapped field of `row`, stripped, or "" if unmapped."""

    def src(field: str) -> str:
        col = mapping.get(field)
        if not col:
            return ""
        return (row.get(col) or "").strip()

    return src


def _check_sampling_point(
    src: Callable[[str], str],
    mapping: dict,
    known_points: dict,
    data: dict,
    errors: list,
) -> None:
    """Sampling point: must already exist."""
    ps_code = src("ps_code")
    # A blank required cell is
    # named by the file's own column (a file missing the column is refused
    # before the preview, so "unmapped" never reached a row).
    if not ps_code:
        errors.append(f"{mapping.get('ps_code') or 'PS Code'} is blank.")
    elif ps_code not in known_points:
        errors.append(
            f"No sampling point on file has the PS Code {ps_code}. Add the "
            "sampling point first, or correct the code in the file."
        )
    else:
        data["sampling_point_id"] = known_points[ps_code]
    data["ps_code"] = ps_code


def _read_event_identity(
    src: Callable[[str], str],
    mapping: dict,
    data: dict,
    errors: list,
    warnings: list,
) -> tuple[dt.date | None, dt.time | None, str]:
    """Event identity: date, time, type and collector. Returns (date, time, type)."""
    raw_date = src("sample_date")
    sample_date = _parse_lab_date(raw_date) if raw_date else None
    date_column = mapping.get("sample_date") or "Sample Date"
    if not raw_date:
        errors.append(f"{date_column} is blank.")
    elif sample_date is None:
        errors.append(
            f"{date_column} '{raw_date}' is not a date written "
            f"{_DATE_FORMAT_HELP}."
        )
    data["sample_date"] = sample_date

    # parse_time raises on a well-formed but
    # impossible time (25:99), which was a 500 on the preview; it is the
    # same note as any unreadable time.
    raw_time = src("sample_time")
    try:
        sample_time = parse_time(raw_time) if raw_time else None
    except ValueError:
        sample_time = None
    if raw_time and sample_time is None:
        warnings.append(
            f"OpenH2O cannot read the {mapping.get('sample_time') or 'Sample Time'} "
            f"'{raw_time}' and will import this result without a time."
        )
    data["sample_time"] = sample_time

    # Keep the raw spelling for the warning: an operator searches their own
    # file for the string we show them, and `rt` does not appear in a file
    # that says `RT`.
    raw_sample_type = src("sample_type")
    sample_type = raw_sample_type.lower() or "routine"
    if sample_type not in _SAMPLE_TYPES:
        # EPA's federal CMDP code vocabulary, before we give up and warn.
        sample_type = _SDWIS_SAMPLE_TYPES.get(sample_type, sample_type)
    if sample_type not in _SAMPLE_TYPES:
        warnings.append(
            f"OpenH2O does not recognize the sample type '{raw_sample_type}' "
            "and will record this sample as routine."
        )
        sample_type = "routine"
    data["sample_type"] = sample_type
    # Whether the file says each; a blank one is not compared with the sample on file.
    data["time_given"] = sample_time is not None
    data["type_given"] = bool(raw_sample_type)
    data["collector"] = src("collector")
    return sample_date, sample_time, sample_type


def _match_analyte(
    src: Callable[[str], str],
    mapping: dict,
    lookups: dict,
    data: dict,
    errors: list,
    warnings: list,
) -> str:
    """Analyte: match by DDW code then name, or warn that the file adds one. Returns the name."""
    analyte_name = src("analyte_name")
    ddw_code = src("ddw_code")
    data["analyte_name"] = analyte_name
    data["ddw_code"] = ddw_code

    if not analyte_name:
        errors.append(
            f"{mapping.get('analyte_name') or 'Analyte Name'} is blank."
        )
    else:
        key = analyte_name.lower()
        analyte_pk = (
            lookups["known_analytes_by_code"].get(ddw_code) if ddw_code else None
        )
        if analyte_pk is None:
            analyte_pk = lookups["known_analytes_by_name"].get(key)
        if analyte_pk is not None:
            data["analyte_id"] = analyte_pk
        else:
            # Not an error. DDW's own file is the vocabulary source; the
            # warning tells the operator the file is extending it before
            # they commit.
            warnings.append(
                f"No analyte on file is named {analyte_name}. OpenH2O will "
                f"add {analyte_name} as a new analyte."
            )
            if ddw_code and _storable_code(data) is None:
                warnings.append(
                    f"OpenH2O adds the analyte without the code {ddw_code}, because the code "
                    "is too long to store."
                )
    return analyte_name


def _read_finding(src: Callable[[str], str], data: dict, errors: list) -> None:
    """The finding itself: the result, its unit, method, laboratory and counting error."""
    parsed = _parse_result(
        src("result"), src("less_than_rl"), src("reporting_level"), errors
    )
    if parsed:
        data.update(parsed)
        # "<1" with no level column, or a blank cell in it.
        data["level_from_cell"] = (
            parsed["less_than_rl"] and _decimal_or_none(src("reporting_level")) is None
        )

    data["unit"] = src("unit")
    data["method"] = src("method")
    data["lab_name"] = src("lab_name")
    data["lab_cert_no"] = src("lab_cert_no")
    data["counting_error"] = _decimal_or_none(src("counting_error"))


def _read_limits_and_analysis_date(
    src: Callable[[str], str], mapping: dict, data: dict, warnings: list
) -> None:
    """The limits the file carried, then the analysis date."""
    # Stored as reported and nothing more. An unreadable cell is a
    # warning, never an error: the finding is still the finding, and a
    # limit this importer cannot read is simply not stored.
    for field, label, without in (
        ("mcl_as_reported", "MCL", "an MCL"),
        ("dlr_as_reported", "DLR", "a DLR"),
    ):
        raw_limit = src(field)
        value = _decimal_or_none(raw_limit)
        if raw_limit and value is None:
            warnings.append(
                f"OpenH2O cannot read the {label} '{raw_limit}' and will "
                f"import this result without {without}."
            )
        data[field] = value

    raw_analysis = src("analysis_date")
    analysis_date = _parse_lab_date(raw_analysis) if raw_analysis else None
    if raw_analysis and analysis_date is None:
        warnings.append(
            f"OpenH2O cannot read the {mapping.get('analysis_date') or 'Analysis Date'} "
            f"'{raw_analysis}' and will import this result without an "
            "analysis date."
        )
    data["analysis_date"] = analysis_date


#: The text a row carries that a column of fixed length holds.
_TEXT_COLUMNS = (
    ("analyte_name", Analyte, "name"),
    ("unit", SampleResult, "unit"),
    ("method", SampleResult, "method"),
    ("lab_name", SampleResult, "lab_name"),
    ("lab_cert_no", SampleResult, "lab_cert_no"),
    ("collector", SampleEvent, "collector"),
)


def _check_lengths(data: dict, mapping: dict, errors: list) -> None:
    """A value too long for its column is refused as the row is read, so the
    preview shows it and the database never has to."""
    for name, model, column in _TEXT_COLUMNS:
        value = data.get(name) or ""
        limit = model._meta.get_field(column).max_length
        if len(value) > limit:
            errors.append(
                f"{mapping.get(name) or FIELD_LABELS[name]} '{value}' is longer than the "
                f"{limit} characters OpenH2O can store."
            )


_WHICH_SAMPLE = (
    "Two or more samples on file are from this point and day, and the row does not say which "
    "with its sample time and type."
)
_ON_FILE_WARNING = "The same result is already on file, so OpenH2O will skip this row."
_REPEAT_WARNING = "An earlier row in this file has the same result, so OpenH2O will skip this row."


def _batch_key(data: dict) -> tuple:
    """What makes two rows of one file the same row."""
    # The event has no pk yet for a collection this file is introducing, so
    # the key names it by its natural key, and the analyte by its name.
    return (
        data.get("sampling_point_id"),
        data["sample_date"],
        data["sample_time"],
        data["sample_type"],
        data["analyte_name"].lower(),
    ) + _result_identity(None, data.get("analyte_id"), data)


def _join_sample(data, lookups):
    """Point a row that gives no sample time or no type at the sample on file.

    Among the samples of its point and day that agree with what the row does give:
    the only one; else the only one with a current result for the row's analyte;
    else the only one with any current result, since a sample whose results are all
    voided does not count as on file. A row repeating such a sample's voided figure
    goes to that sample, so the figure is not added back. With two or more left the
    row names them all in ``candidate_events``. With none it stays as read.
    """
    if data["time_given"] and data["type_given"]:
        return
    found = {
        pk: (time, stype)
        for time, stype, pk in lookups["events_by_day"].get(
            (data["sampling_point_id"], data["sample_date"]), ()
        )
        if (not data["time_given"] or time == data["sample_time"])
        and (not data["type_given"] or stype == data["sample_type"])
    }
    chosen = list(found)
    if len(chosen) > 1:
        analyte = data.get("analyte_id")
        having = [pk for pk in found if lookups["by_sample"].get((pk, analyte))]
        live = [pk for pk in found if pk in lookups["events_with_results"]]
        said = any(
            _same_figure(data, record)
            for pk in having for record in lookups["by_sample"][(pk, analyte)]
        )
        voided = [] if said else [
            record["event_id"] for record in lookups["gone"]
            if record["event_id"] in found and record["event_id"] not in live
            and record["analyte_id"] == analyte and _same_figure(data, record)
        ]
        chosen = voided[:1] or having or live
    if len(chosen) == 1:
        data["sample_time"], data["sample_type"] = found[chosen[0]]
    elif chosen:
        data["candidate_events"] = chosen


def _event_pk(data, lookups):
    if data.get("candidate_events"):
        return None
    return lookups["existing_events"].get(
        (data["sampling_point_id"], data["sample_date"], data["sample_time"], data["sample_type"])
    )


def _on_file_of(data, event_pk, lookups):
    """The current results of the row's sample and analyte, or of each sample the row
    could mean."""
    events = data.get("candidate_events") or ([] if event_pk is None else [event_pk])
    if data.get("analyte_id") is None:
        return []
    return [
        record
        for event in events
        for record in lookups["by_sample"].get((event, data["analyte_id"]), [])
    ]


def _pair_with_file(good, lookups, compare):
    """Mark the rows a current result already says, one row to one result.

    The rows that are word for word a result are paired first, then those of the
    same analysis date, then any that agree; a row that gives more fields is
    paired before one that gives fewer, and an earlier row before its repeat.
    With ``compare`` False only a result saying exactly what the row says
    counts, and it counts for every such row.
    """
    seen: set = set()
    order = []
    for position, (result, event_pk) in enumerate(good):
        data = result["data"]
        key = _batch_key(data)
        given = sum(
            _identity_value(f, data.get(f)) not in (None, "")
            for f in (*_ANALYSIS_FIELDS, "analysis_date")
        )
        order.append((key in seen, -given, position, result, event_pk))
        seen.add(key)
    order.sort(key=lambda item: item[:3])

    def exactly(data, event_pk, record):
        sample = (event_pk, data["analyte_id"])
        return _result_identity(*sample, data) == _result_identity(*sample, record)

    def same_date(data, event_pk, record):
        return (
            _agrees(data, record) and _same_figure(data, record)
            and data.get("analysis_date") == record["analysis_date"]
        )

    def agreeing(data, event_pk, record):
        return _agrees(data, record) and _same_figure(data, record) and _dates_agree(data, record)

    taken: set = set()
    for says in (exactly, same_date, agreeing) if compare else (exactly,):
        for *_order, result, event_pk in order:
            data = result["data"]
            if data.get("is_duplicate"):
                continue
            for record in _on_file_of(data, event_pk, lookups):
                if record["pk"] not in taken and says(data, event_pk, record):
                    data["is_duplicate"] = True
                    data["matched_pks"] = [record["pk"]]
                    result["warnings"].append(_ON_FILE_WARNING)
                    if compare:
                        taken.add(record["pk"])
                    break
    return taken


def _flag_repeats(good):
    """Mark a row that repeats an earlier row of this same file."""
    seen: dict = {}
    for result, _event in good:
        data = result["data"]
        key = _batch_key(data)
        if not data.get("is_duplicate") and key in seen:
            data["is_duplicate"] = True
            # A repeat of a row whose result is already on file is that, and only that.
            if seen[key]:
                result["warnings"].append(_ON_FILE_WARNING)
            else:
                data["repeat_in_file"] = True
                result["warnings"].append(_REPEAT_WARNING)
        seen[key] = seen.get(key, False) or "matched_pks" in data


def _validate_row(
    index: int,
    row: dict,
    mapping: dict,
    lookups: dict,
) -> dict:
    """Validate one row into {index, data, errors, warnings}."""
    errors: list = []
    warnings: list = []
    data: dict = {}
    src = _row_reader(row, mapping)

    _check_sampling_point(src, mapping, lookups["known_points"], data, errors)
    _read_event_identity(src, mapping, data, errors, warnings)
    _match_analyte(src, mapping, lookups, data, errors, warnings)
    _read_finding(src, data, errors)
    _read_limits_and_analysis_date(src, mapping, data, warnings)
    _check_lengths(data, mapping, errors)

    return {"index": index, "data": data, "errors": errors, "warnings": warnings}


def validate_rows(rows, mapping, compare=True):
    """Validate + coerce a batch into writer-ready `data` dicts.

    Returns a list of {index, data, errors, warnings}. A row with any errors is
    skipped by commit_rows; warnings never block a commit.

    Warning taxonomy the preview surfaces:
      - "new analyte"  -> this file will extend the analyte vocabulary
      - "duplicate"    -> an IDENTICAL result already exists (or repeats within
                          this same file); committing will skip it. Identical
                          means every field matches — see `_result_identity`. A
                          row differing only in its result, its reporting level
                          or its analysis date is a second analysis of the same
                          sample and is KEPT.

    Each row's ``data["outcome"]`` says when a commit leaves it out for another
    reason: "finalized" (a closed water year), and with ``compare`` "changed"
    (it revises one result on file), "kept" (the site's own result stands) or
    "unclear". ``compare=False`` is for one file loaded in parts, where a row
    that differs from an earlier part is a second analysis.
    """
    lookups = _batch_lookups()

    results = [
        _validate_row(index, row, mapping, lookups)
        for index, row in enumerate(rows)
    ]
    _compare_with_file(results, lookups, compare)
    return results


def _figures_of(values):
    """A result's figure as a list line and a correction carry it."""
    if values.get("result_kind") == RESULT_KIND_PRESENCE_ABSENCE:
        shown = {True: "present", False: "absent", None: "not stated"}[values.get("presence")]
        return {"result_value": shown}
    return {
        name: values.get(name)
        for name in ("result_value", "less_than_rl", "reporting_level", "unit")
    }


def _listed_figures(found):
    """One result's figure, or each of several."""
    if len(found) == 1:
        return _figures_of(found[0])
    if not found:
        return {}
    return {"result_value": "; ".join(figures_text(_figures_of(v)) for v in found)}


_CANNOT_TELL = (
    "OpenH2O cannot tell which result this row revises, or whether it is a second analysis."
)


def _compare_with_file(results, lookups, compare):
    """Mark the rows a commit must leave out: already on file, repeated, and
    with ``data["outcome"]`` the rest.

    The whole file is read first, so that a result one row matches is never
    also revised by another row.
    """
    if compare:
        for result in results:
            if not result["errors"]:
                _join_sample(result["data"], lookups)
    good = [
        (result, _event_pk(result["data"], lookups))
        for result in results if not result["errors"]
    ]
    taken = _pair_with_file(good, lookups, compare)
    _flag_repeats(good)

    open_rows = []
    for result, event_pk in good:
        data = result["data"]
        if data.get("is_duplicate"):
            continue
        if finalized_span_message(data["sample_date"], lookups["finalized_spans"]):
            on_file = [
                record for record in _on_file_of(data, event_pk, lookups)
                if record["pk"] not in taken
            ]
            found = [r for r in on_file if _agrees(data, r) and _dates_agree(data, r)]
            # A fuller row with another figure still speaks of the result it adds to.
            found = found or [
                r for r in on_file
                if _conflicts_in_nothing(data, r) and _adds_to(data, r)
            ]
            fuller = [
                r for r in on_file
                if _conflicts_in_nothing(data, r) and _adds_to(data, r)
                and _same_figure(data, r)
            ]
            if fuller:
                # The figure as filed is on file; a closed year takes no details.
                _already_on_file(result, fuller[0], taken)
            else:
                _list_row(data, "finalized", found)
        elif data.get("candidate_events"):
            _list_row(data, "unclear", _on_file_of(data, None, lookups), _WHICH_SAMPLE)
        elif compare and event_pk is not None and data.get("analyte_id") is not None:
            open_rows.append((result, event_pk))
    if open_rows:
        _compare_open_rows(open_rows, lookups, taken)


def _already_on_file(result, record, taken):
    """Mark a row as said by ``record``."""
    data = result["data"]
    data["is_duplicate"] = True
    data["matched_pks"] = [record["pk"]]
    result["warnings"].append(_ON_FILE_WARNING)
    taken.add(record["pk"])


def _list_row(data, outcome, found, reason=None):
    data["outcome"] = outcome
    data["listed"] = (_listed_figures(found), _figures_of(data), reason)
    data["named_pks"] = [record["pk"] for record in found]


def _what_was_said(open_rows, lookups):
    """``(moved_from_here, states, became)`` for the rows' samples.

    ``became`` holds, by (event, analyte), what each voided, replaced or edited
    result said before, as a pair (what it said, the current result it became or
    None). ``moved_from_here`` holds, by the same, a pair (what it said, what
    counts now) for each result a person's correction or edit changed.
    ``states`` is the change history of the current results, by pk.
    """
    records = lookups["records"]
    gone = lookups["gone"]
    pairs: dict = {}
    # A correction writes a new row, so the old one's chain shows where it went.
    everything = {
        r["pk"]: _Record(r["pk"], r["change_reason"]) for r in [*records.values(), *gone]
    }
    successors = {
        r["replaces_id"]: everything[r["pk"]]
        for r in [*records.values(), *gone] if r["replaces_id"]
    }
    became: dict = {}
    for old in gone:
        last = old["pk"]
        while last in successors:
            last = successors[last].pk
        became.setdefault((old["event_id"], old["analyte_id"]), []).append(
            (old, records.get(last))
        )
        end = moved_from(everything[old["pk"]], successors, records.keys())
        if end is not None:
            sample = (old["event_id"], old["analyte_id"])
            pairs.setdefault(sample, []).append((old, records[end.pk]))
    # What an edit on the result's own row leaves behind, in one query.
    states = past_states(
        SampleResult,
        {"event__in": sorted({event_pk for _result, event_pk in open_rows})},
        ("event", "analyte", *_IDENTITY_FIELDS),
    )
    for pk, history in states.items():
        if pk not in records:
            continue
        now = records[pk]
        now_says = _result_identity(now["event_id"], now["analyte_id"], now)
        for state in history:
            # What the result says now is not its history.
            if _result_identity(state["event"], state["analyte"], state) == now_says:
                continue
            sample = (state["event"], state["analyte"])
            pairs.setdefault(sample, []).append((state, now))
            became.setdefault(sample, []).append((state, now))
    return pairs, states, became


def _compare_open_rows(open_rows, lookups, taken):
    """Rows for a result on file's sample that no current result already says."""
    pairs, states, became = _what_was_said(open_rows, lookups)

    def by_a_person(record):
        return corrected_by_a_person(
            _Record(record["pk"], record["change_reason"])
        ) or edited_fields(
            SimpleNamespace(**record), states.get(record["pk"], []),
            ["result_value", "less_than_rl"],
        )

    def could_be(data, values):
        return _agrees(data, values) and _dates_agree(data, values)

    # First what is held back whatever is on file, then the rows of each result
    # they could revise are counted, then each row is placed.
    waiting = []
    for result, event_pk in open_rows:
        data = result["data"]
        sample = (event_pk, data["analyte_id"])
        unmatched = [
            record for record in _on_file_of(data, event_pk, lookups)
            if record["pk"] not in taken and could_be(data, record)
        ]
        same = [r for r in unmatched if r["analysis_date"] == data.get("analysis_date")]
        since = [
            (_filled_since(data, old, now, sample), now)
            for old, now in became.get(sample, [])
            if could_be(data, old) and _same_figure(data, old)
        ]
        other_unit = [now for verdict, now in since if verdict == "unit"]
        if any(not verdict for verdict, _now in since):
            _list_row(
                data, "kept", same or unmatched,
                "A result with this figure was voided, replaced or edited in OpenH2O.",
            )
        elif other_unit and not unmatched:
            _list_row(data, "unclear", other_unit[:1], _CANNOT_TELL)
        elif not unmatched and any(
            could_be(data, old)
            and not (
                (now["event_id"], now["analyte_id"]) == sample and _agrees(data, now)
                # Giving a date to a result that had none is not a move.
                and (_dates_agree(data, now) or old["analysis_date"] is None)
            )
            for old, now in pairs.get(sample, [])
        ):
            _list_row(
                data, "kept", [],
                "A person changed this result's unit or reporting level in OpenH2O, so the file's "
                "figure for the earlier unit or level is not saved.",
            )
        else:
            waiting.append((result, unmatched, same))

    def of_this_level(data, found):
        if not data.get("level_from_cell"):
            return found
        return [r for r in found if _level(r) == _level(data)]

    # A row whose own level differs still speaks of the result.
    rows_for: dict = {}
    for result, _unmatched, same in waiting:
        for record in same:
            rows_for[record["pk"]] = rows_for.get(record["pk"], 0) + 1

    for result, unmatched, same in waiting:
        data = result["data"]
        pool = of_this_level(data, same)
        only = pool if pool else same
        if same:
            if len(only) == 1 and by_a_person(only[0]):
                _list_row(data, "kept", only, "A person corrected this result in OpenH2O.")
            # A level read from the result cell cannot be saved onto another
            # level, and a correction cannot change one.
            elif not pool or len(pool) > 1 or rows_for[pool[0]["pk"]] > 1:
                _list_row(
                    data, "unclear", same, _CANNOT_TELL,
                )
            elif data.get("analysis_date") is not None:
                _revise(result, pool[0])
        # Only one side gives an analysis date: a second result, unless a
        # person's figure may be the one the row speaks of.
        elif any(by_a_person(record) for record in unmatched):
            _list_row(
                data, "unclear", unmatched,
                _CANNOT_TELL,
            )

    _match_fuller(open_rows, lookups, taken, became, states)


def _match_fuller(open_rows, lookups, taken, became, states):
    """Pair a row that would be saved as new with a result that has fewer details.

    Only results no other row matched or named, that conflict in nothing and
    lack a detail the row gives. Rows with the result's own figure are paired
    first, and add only their details. A row with another figure revises the
    figure too, unless only one side gives an analysis date.
    """
    used = set(taken)
    for result, _event_pk in open_rows:
        used.update(result["data"].get("named_pks", ()))
    waiting = []
    for result, event_pk in open_rows:
        data = result["data"]
        if result["errors"] or data.get("is_duplicate") or data.get("outcome"):
            continue
        found = [
            record for record in _on_file_of(data, event_pk, lookups)
            if record["pk"] not in used and _conflicts_in_nothing(data, record)
            and _adds_to(data, record)
        ]
        # A figure the site voided, replaced, corrected, edited or moved is
        # asked about here as it is above, a blank being no conflict.
        sample = (event_pk, data["analyte_id"])
        since = [
            (_filled_since(data, old, now, sample), now)
            for old, now in became.get(sample, [])
            if _conflicts_in_nothing(data, old) and _same_figure(data, old)
        ]
        other_unit = [now for verdict, now in since if verdict == "unit"]
        on_file = any(_same_figure(data, r) for r in found)
        if other_unit and not on_file and all(verdict for verdict, _now in since):
            _list_row(data, "unclear", other_unit[:1], _CANNOT_TELL)
            continue
        if any(not verdict for verdict, _now in since) and not on_file:
            _list_row(
                data, "kept", found,
                "A result with this figure was voided, replaced or edited in OpenH2O.",
            )
            continue
        if data.get("level_from_cell"):
            # A level from the cell is a figure: where the bare row would be
            # unclear against another level, the row with details is too.
            another = [
                r for r in found
                if _level(r) != _level(data) and r["analysis_date"] == data.get("analysis_date")
            ]
            found = [r for r in found if _level(r) == _level(data)]
            if another and not found:
                _list_row(data, "unclear", another, _CANNOT_TELL)
        if found and not data.get("outcome"):
            waiting.append((result, found))

    def by_a_person(record):
        return corrected_by_a_person(
            _Record(record["pk"], record["change_reason"])
        ) or edited_fields(
            SimpleNamespace(**record), states.get(record["pk"], []),
            [*_FIGURE_FIELDS, *_DETAIL_WORDS],
        )

    def one_side_dated(data, record):
        return (data.get("analysis_date") is None) != (record["analysis_date"] is None)

    claimed: set = set()
    for same_figure in (True, False):
        pairs = []
        for result, found in waiting:
            data = result["data"]
            if data.get("is_duplicate") or data.get("outcome"):
                continue
            could = [
                r for r in found
                if r["pk"] not in claimed and _same_figure(data, r) == same_figure
                and (same_figure or by_a_person(r) or not one_side_dated(data, r))
            ]
            if could:
                pairs.append((result, could))
        rows_for: dict = {}
        for _result, could in pairs:
            for record in could:
                rows_for[record["pk"]] = rows_for.get(record["pk"], 0) + 1
        for result, could in pairs:
            data = result["data"]
            record = could[0]
            claimed.update(r["pk"] for r in could)
            if len(could) > 1 or rows_for[record["pk"]] > 1:
                _list_row(data, "unclear", could, _CANNOT_TELL)
            elif by_a_person(record):
                # Details saved now would put an import's reason over the person's.
                if same_figure:
                    _already_on_file(result, record, taken)
                else:
                    _list_row(data, "kept", could, "A person corrected this result in OpenH2O.")
            else:
                _fill(result, record, revises=not same_figure)


def _fill(result, record, *, revises):
    """List the row as a change that adds its details to ``record``, and its figure
    when ``revises``."""
    data = result["data"]
    if revises and data["result_kind"] == RESULT_KIND_PRESENCE_ABSENCE:
        _revise(result, record)
        return
    filled = {
        field: data[field] for field in _DETAIL_WORDS
        if not _blank(data.get(field)) and _blank(record[field])
    }
    old = {field: record[field] for field in filled}
    new = dict(filled)
    if revises:
        for field in ("result_value", "less_than_rl", "reporting_level", "unit"):
            old.setdefault(field, record[field])
            new.setdefault(field, record[field])
        new["result_value"] = data["result_value"]
        new["less_than_rl"] = data["less_than_rl"]
    _list_row(data, "changed", [record])
    data["listed"] = (old, new, None)


class _LabChange(Change):
    """A lab result's change, its added details in words."""

    def _words(self, values):
        parts = [self._figure(values)] if self._figure_differs() else []
        parts += [
            f"{_DETAIL_WORDS[field]} {plain(values[field]) or 'none'}"
            for field in self._details()
        ]
        return ", ".join(parts)

    def _figure_differs(self):
        return bool({"result_value", "less_than_rl"} & set(self.differing()))

    def _figure(self, values):
        """The result alone, with its unit and level."""
        figure = {
            name: values[name]
            for name in ("result_value", "less_than_rl", "reporting_level", "unit")
            if name in values
        }
        return figures_text(figure, [name for name in self.differing() if name in figure])

    def _details(self):
        """The details that differ and that the figure does not already print."""
        differing = self.differing()
        printed = set()
        if self._figure_differs():
            printed.add("unit")
            if self.new.get("less_than_rl"):
                printed.add("reporting_level")
        return [f for f in _DETAIL_WORDS if f in differing and f not in printed]

    def reason_for(self, file_name):
        """The figure first, then each detail, so a long one is the part left out."""
        parts = []
        if self._figure_differs():
            parts.append(f"{self._figure(self.old)} became {self._figure(self.new)}")
        parts += [
            f"{_DETAIL_WORDS[field]} {plain(self.old[field]) or 'none'} became "
            f"{plain(self.new[field]) or 'none'}"
            for field in self._details()
        ]
        return fitted_reason(file_name, parts)

    def as_entry(self):
        item = super().as_entry()
        # A change of the figure alone prints as every other import's does.
        if set(self.differing()) - {"result_value", "less_than_rl"}:
            item.update(old_text=self.old_text, new_text=self.new_text)
        return item

    @property
    def old_text(self):
        return self._words(self.old)

    @property
    def new_text(self):
        return self._words(self.new)


def _revise(result, record):
    """List the row as a revision of ``record``; a presence result is refused."""
    data = result["data"]
    if data["result_kind"] == RESULT_KIND_PRESENCE_ABSENCE:
        result["errors"].append(
            "This row's present or absent result differs from the one on file, and OpenH2O "
            "does not change this result from a file. Void the result on its page, "
            f"{reverse('drinking:result_detail', args=[record['pk']])}, and import the "
            "file again to save the new one."
        )
        data["named_pks"] = [record["pk"]]
        return
    _list_row(data, "changed", [record])
    # The unit and reporting level stay as the record has them.
    data["listed"] = (
        _figures_of(record),
        {
            **_figures_of(record),
            "result_value": data["result_value"],
            "less_than_rl": data["less_than_rl"],
        },
        None,
    )


# ---------------------------------------------------------------------------
# commit_rows
# ---------------------------------------------------------------------------


def _import_counts(valid_results: list) -> dict:
    """The starting tally for a commit: duplicates, skipped and repeats counted up front."""
    return {
        "events": 0,
        "results": 0,
        "analytes": 0,
        "duplicates": sum(
            1 for r in valid_results if r["data"].get("is_duplicate")
        ),
        "skipped": sum(1 for r in valid_results if r["errors"]),
        # Of ``duplicates``, the rows that repeat an earlier row of this file
        # rather than a result on file.
        "repeats": sum(
            1 for r in valid_results if r["data"].get("repeat_in_file")
        ),
    }


def _to_be_saved(result):
    """Whether a commit writes this row as a new result."""
    data = result["data"]
    return not result["errors"] and not data.get("is_duplicate") and not data.get("outcome")


def _storable_code(data: dict) -> str | None:
    """The file's DDW code, or None for one the column cannot hold."""
    code = data.get("ddw_code")
    limit = Analyte._meta.get_field("ddw_code").max_length
    return code if code and len(code) <= limit else None


def _analyte_id_for(data: dict, analyte_cache: dict, counts: dict) -> int:
    """The analyte pk for a row: match, or learn from the file's own vocabulary."""
    analyte_id = data.get("analyte_id")
    if analyte_id is None:
        key = data["analyte_name"].strip().lower()
        if key in analyte_cache:
            analyte_id = analyte_cache[key]
        else:
            analyte, made = Analyte.objects.get_or_create(
                name=data["analyte_name"].strip(),
                defaults={"ddw_code": _storable_code(data)},
            )
            if made:
                counts["analytes"] += 1
            analyte_id = analyte.pk
            analyte_cache[key] = analyte_id
    return analyte_id


def _learn_ddw_code(analyte_id: int, data: dict) -> None:
    """Record the file's DDW code on an analyte that has none yet."""
    # Every seeded ddw_code is NULL because DDW publishes no code
    # list. When a file carries a code for an analyte we already know
    # by name, LEARN it — but only if no other analyte already holds
    # that code, because ddw_code is unique.
    code = _storable_code(data)
    if code:
        Analyte.objects.filter(pk=analyte_id, ddw_code__isnull=True).exclude(
            pk__in=Analyte.objects.filter(ddw_code=code).values("pk")
        ).update(ddw_code=code)


def _event_id_for(data: dict, event_cache: dict, counts: dict) -> int:
    """The event pk for a row: one per (point, date, time, type)."""
    event_key = (
        data["sampling_point_id"],
        data["sample_date"],
        data["sample_time"],
        data["sample_type"],
    )
    if event_key in event_cache:
        event_id = event_cache[event_key]
    else:
        event, made = SampleEvent.objects.get_or_create(
            sampling_point_id=data["sampling_point_id"],
            sample_date=data["sample_date"],
            sample_time=data["sample_time"],
            sample_type=data["sample_type"],
            defaults={"collector": data.get("collector", "")},
        )
        if made:
            counts["events"] += 1
        event_id = event.pk
        event_cache[event_key] = event_id
    return event_id


def commit_rows(valid_results, source_file="", imported_on=None):
    """Create events + results from the coerced `data` of error-free rows.

    Returns {"events", "results", "analytes", "duplicates", "skipped"}.

    ``source_file`` and ``imported_on`` (default: today) are written to every
    result created, as the file its limits (or its lack of them) came from.

    Wrapped in a single transaction: a lab file lands whole or not at all. Rows
    carrying errors, and rows flagged as duplicates, are skipped.
    """
    clean = [r for r in valid_results if _to_be_saved(r)]

    counts = _import_counts(valid_results)

    if imported_on is None:
        imported_on = timezone.localdate()

    # Caches so a 5000-row file does not re-query per row.
    analyte_cache: dict = {}
    event_cache: dict = {}

    with transaction.atomic():
        for result in clean:
            data = result["data"]
            analyte_id = _analyte_id_for(data, analyte_cache, counts)
            _learn_ddw_code(analyte_id, data)
            event_id = _event_id_for(data, event_cache, counts)

            # --- the result --------------------------------------------------
            # Per-row savepoint: one row that trips a CheckConstraint is rolled
            # back and reported, not allowed to poison the whole file.
            limits = _limits_as_reported(data, source_file, imported_on)
            try:
                with transaction.atomic():
                    SampleResult.objects.create(
                        event_id=event_id,
                        analyte_id=analyte_id,
                        result_kind=data["result_kind"],
                        result_value=data["result_value"],
                        presence=data["presence"],
                        unit=data["unit"],
                        less_than_rl=data["less_than_rl"],
                        reporting_level=data["reporting_level"],
                        counting_error=data["counting_error"],
                        analysis_date=data["analysis_date"],
                        method=data["method"],
                        lab_name=data["lab_name"],
                        lab_cert_no=data["lab_cert_no"],
                        mcl_as_reported=limits["mcl_as_reported"],
                        dlr_as_reported=limits["dlr_as_reported"],
                        limits_source_file=limits["limits_source_file"],
                        limits_file_date=limits["limits_file_date"],
                    )
                counts["results"] += 1
            except Exception as exc:
                result["errors"].append(
                    "An unexpected error stopped OpenH2O from saving this "
                    f"result. Details: {type(exc).__name__}: {exc}"
                )
                counts["skipped"] += 1

    return counts


def _limits_as_reported(data, source_file, imported_on):
    """The four ``_NOT_IDENTITY_FIELDS`` for one row, as ``create()`` kwargs.

    The file and date are written on EVERY row this importer creates, limit
    or none, because they are what tell two blank limits apart: a row with a
    date and no MCL is one whose file carried none.
    """
    return {
        "mcl_as_reported": data.get("mcl_as_reported"),
        "dlr_as_reported": data.get("dlr_as_reported"),
        "limits_source_file": (source_file or "")[:255],
        "limits_file_date": imported_on,
    }


# ---------------------------------------------------------------------------
# record_regulating_agency
# ---------------------------------------------------------------------------

#: The three things the commit report can say, plus silence.
AGENCY_RECORDED = "recorded"
AGENCY_ALREADY_SET = "already_set"
AGENCY_FILE_DISAGREES = "file_disagrees"


def regulating_agency_outcomes(rows, mapping, validated):
    """What :func:`record_regulating_agency` would record, writing nothing.

    The read-only half: the preview calls it to say beforehand the
    one line the commit will say, and the commit calls it through
    :func:`record_regulating_agency`, so the two can never disagree. An
    ``AGENCY_RECORDED`` outcome here means "would be recorded"; the system row
    is not touched. Same return shape and the same three rules as the commit.
    """
    column = mapping.get("regulating_agency")
    if not column:
        return None
    values = sorted({
        (row.get(column) or "").strip()
        for row in rows
        if (row.get(column) or "").strip()
    })
    if not values:
        return None

    point_ids = {
        item["data"]["sampling_point_id"]
        for item in validated
        if item["data"].get("sampling_point_id") is not None
    }
    systems = WaterSystem.objects.filter(
        facilities__sampling_points__id__in=point_ids
    ).distinct().order_by("pwsid")

    outcomes = []
    for system in systems:
        existing = (system.regulating_agency or "").strip()
        if len(values) > 1:
            outcome = AGENCY_FILE_DISAGREES
        elif existing:
            outcome = AGENCY_ALREADY_SET
        else:
            outcome = AGENCY_RECORDED
        outcomes.append({
            "system": system,
            "outcome": outcome,
            "value": values[0] if len(values) == 1 else "",
            "values": values,
            "existing": existing,
        })
    return outcomes or None


def record_regulating_agency(rows, mapping, validated):
    """Fill a blank ``WaterSystem.regulating_agency`` from the lab file, once.

    The state's lab layout carries ``Regulating Agency`` on every row (Le
    Grand's 160 rows all say ``DISTRICT 11 - MERCED``), while a system
    onboarded from EPA's record shows it as "Not recorded". The file is the
    better source for this one field, so the import writes it, under three
    rules:

    * the system is the one the file's rows resolved to (through their PS
      Codes); rows that reached no known sampling point say nothing about a
      system, so a file that reaches none writes nothing;
    * the system's field is blank. A value already there, whoever wrote it,
      is never overwritten;
    * the file agrees with itself: every non-blank ``Regulating Agency`` cell
      carries the same value. Two values means the file does not say which,
      and neither is written.

    Returns ``None`` when the file carries no such column or no value in it
    (the report then says nothing about the agency), else a dict:
    ``{"outcome", "value", "values", "existing"}``, one per system the rows
    reached, as a list.

    The decision is :func:`regulating_agency_outcomes`'s (the preview shows the
    same outcomes before the commit); this function only writes the
    ``AGENCY_RECORDED`` ones.
    """
    outcomes = regulating_agency_outcomes(rows, mapping, validated)
    for entry in outcomes or ():
        if entry["outcome"] == AGENCY_RECORDED:
            system = entry["system"]
            system.regulating_agency = entry["value"]
            system.save(update_fields=["regulating_agency"])
    return outcomes


def preview_counts(validated):
    """The counts a preview shows (and a dry run reports) for validated rows.

    ``duplicate_count`` is rows already on file, with the rows that only
    repeat an earlier row of the same file taken out; those are
    ``repeat_count``. ``new_analytes`` is the sorted names the commit would
    add. ``committable`` is the rows a commit would turn into results.
    """
    repeat_count = sum(
        1 for item in validated if item["data"].get("repeat_in_file")
    )
    duplicate_count = sum(
        1 for item in validated if item["data"].get("is_duplicate")
    ) - repeat_count
    new_analytes = sorted(
        {
            item["data"]["analyte_name"]
            for item in validated
            if not item["errors"] and item["data"].get("analyte_id") is None
            and item["data"].get("analyte_name")
        }
    )
    committable = sum(1 for item in validated if _to_be_saved(item))
    return {
        "error_count": sum(1 for item in validated if item["errors"]),
        "duplicate_count": duplicate_count,
        "repeat_count": repeat_count,
        "new_analytes": new_analytes,
        "committable": committable,
    }


def unknown_ps_codes(validated):
    """The sorted PS Codes the rows name that no sampling point carries.

    Detected structurally (a row that carried a PS Code but got no
    ``sampling_point_id``) rather than by matching the error string, so a
    reworded message cannot silently switch this off.
    """
    return sorted(
        {
            item["data"]["ps_code"]
            for item in validated
            if item["data"].get("ps_code")
            and item["data"].get("sampling_point_id") is None
        }
    )


def compare_lab_rows(validated, *, file_name="", dry_run=False, accept_changes=False):
    """Where every row of one lab file went, for validated rows (``validate_rows``)."""
    comparison = Comparison(
        "lab_results", file_name, dry_run=dry_run, accept_changes=accept_changes,
    )
    counts = preview_counts(validated)
    comparison.new = counts["committable"]
    comparison.unchanged = counts["duplicate_count"]
    comparison.repeated = counts["repeat_count"]
    changing = SampleResult.objects.select_related("event").in_bulk(
        [
            item["data"]["named_pks"][0]
            for item in validated
            if item["data"].get("outcome") == "changed"
        ]
    )
    for item in validated:
        data, line = item["data"], item["index"] + 2
        if item["errors"]:
            comparison.refused.append(list_entry([line], reason="; ".join(item["errors"])))
            continue
        outcome = data.get("outcome")
        if not outcome:
            continue
        label = f"{data['ps_code']}, {data['sample_date'].isoformat()}, {data['analyte_name']}"
        old, new, reason = data["listed"]
        if outcome == "changed":
            record = changing[data["named_pks"][0]]
            comparison.changed.append(_LabChange([line], label, record, old, new))
        else:
            getattr(comparison, outcome).append(list_entry([line], label, old, new, reason))
    _list_missing(validated, comparison)
    return comparison


def _list_missing(validated, comparison):
    """Current results of the file's points and analytes, from its first sample date
    to its last, that no row matched. A sample day with a kept or unreadable row
    is not missing."""
    rows = [
        item for item in validated
        if item["data"].get("sampling_point_id") and item["data"].get("analyte_id")
        and item["data"].get("sample_date")
    ]
    if not rows:
        return
    days = [item["data"]["sample_date"] for item in rows]
    points = {item["data"]["sampling_point_id"] for item in rows}
    analytes = {item["data"]["analyte_id"] for item in rows}
    matched: set = set()
    held_days: set = set()
    for item in rows:
        data = item["data"]
        matched.update(data.get("matched_pks", ()))
        matched.update(data.get("named_pks", ()))
        if item["errors"] or data.get("outcome") == "kept":
            held_days.add((data["sampling_point_id"], data["analyte_id"], data["sample_date"]))
    on_file = (
        SampleResult.objects.current()
        .filter(
            event__sampling_point_id__in=points,
            analyte_id__in=analytes,
            event__sample_date__range=(min(days), max(days)),
        )
        .order_by("event__sample_date", "event__sampling_point__ps_code", "analyte__name", "pk")
        .values(
            "pk", "analyte_id", "analyte__name", "event__sample_date",
            "event__sampling_point_id", "event__sampling_point__ps_code", *_IDENTITY_FIELDS,
        )
    )
    for found in on_file:
        day = (found["event__sampling_point_id"], found["analyte_id"], found["event__sample_date"])
        if found["pk"] in matched or day in held_days:
            continue
        label = (
            f"{found['event__sampling_point__ps_code']}, "
            f"{found['event__sample_date'].isoformat()}, {found['analyte__name']}"
        )
        comparison.missing.append(list_entry([], label, _figures_of(found)))


def import_lab_rows(columns, rows, source_file="", *, accept_changes=False,
                    accept_token=None, user=None):
    """Map, validate and write a parsed lab file; the one path screen and command share.

    ``accept_changes`` (a command) or the ``accept_token`` of the list a screen
    showed saves a revised result as a correction by ``user``, with
    ``source_file`` in its reason.

    Returns ``{"mapping", "validated", "counts", "agency", "comparison"}``. Rows
    are validated from scratch here, and the regulating agency is recorded after
    the commit so a file that lands nothing still records the agency it names.
    """
    mapping = auto_map_columns(columns)
    validated = validate_rows(rows, mapping)
    comparison = compare_lab_rows(
        validated, file_name=source_file, accept_changes=accept_changes,
    )
    # New results and corrections of one file are saved together.
    with transaction.atomic():
        counts = commit_rows(validated, source_file=source_file)
        comparison.new = counts["results"]
        # A row the database refused while it was being saved is refused too.
        listed = {item["rows"][0] for item in comparison.refused}
        comparison.refused.extend(
            list_entry([item["index"] + 2], reason="; ".join(item["errors"]))
            for item in validated
            if item["errors"] and item["index"] + 2 not in listed
        )
        apply_changes(comparison, user=user, accept_token=accept_token)
    agency = record_regulating_agency(rows, mapping, validated)
    return {
        "mapping": mapping,
        "validated": validated,
        "counts": counts,
        "agency": agency,
        "comparison": comparison,
    }
