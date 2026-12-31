# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ONE ledger-CSV import service, shared by the CLI command and the web upload.

Before this module there were two importers with different rules, and the web
one was the weaker of the two (math eval 2026-07-18, item 3). Uploading through
the UI skipped the duplicate check entirely, so re-uploading a file doubled every
row it contained; it could write into a finalized reporting period, rewriting a
number already filed with the state; and its usage-source set omitted
``calculated``, so a positive calculated row passed validation and then failed
against the ParcelLedger sign constraint as a 500 instead of a row error.

Both callers now run this core, so a file behaves identically whichever door it
comes through. The command and the view keep only their own presentation: stdout
formatting for the CLI, the result dict the upload template renders.

Rules enforced here, in order:

1. Required columns, then per-row field validation.
2. SIGN NORMALIZATION. Usage rows debit (<= 0), supply rows credit (> 0). The
   file's magnitudes are trusted; its signs are not. We normalize rather than
   reject because meters read positive, so real district exports carry unsigned
   magnitudes and rejecting them would fail the files this exists to load. Every
   coercion is COUNTED and reported to the operator — normalizing is a judgement
   about the file, and it must never be silent. The web upload's dry-run preview
   surfaces the count before anything is written.
3. FINALIZED-PERIOD GUARD. A row dated inside a finalized period, or any row
   when the period picked for the whole file is finalized, is never saved. It
   runs on every import, the preview included, whether or not a period was
   picked (the web upload with a period picked used to skip it entirely). A row
   that matches an entry on file is unchanged, because a cumulative file repeats
   closed years every month; any other is listed. The database refuses the same
   rows anyway (accounting/locks.py).
4. WATER YEAR. Every row is filed under the reporting period its own date
   falls in. A date no period covers is kept with no period, the way every
   other record saved before a period existed is kept;
   ``attach_orphans_to_period`` files it when a period covering the date is
   created. A period named for the whole file only restricts the file: a row
   dated outside it is a row error, and it never moves a row into that period.
5. COMPARISON with what is on file (``core/import_compare.py`` states the
   order). The ledger has no unique key, so for each (use area, effective date,
   source type), with water types that are equal or blank on either side:
   an entry with the same amount is unchanged, one row to one entry; an amount
   a voided or replaced entry held is kept out; of what is left, a row with no
   entry is new (kept when a person moved the key's entry elsewhere, or the key
   holds one OpenH2O calculates), one row and one entry is a changed figure (kept when a person
   corrected the entry), and anything else is unclear and saved nowhere. Only
   an entry a person or a file wrote can be changed or reported missing; the
   rows OpenH2O calculates never are. A repeat of a row inside the file (with
   every column the import reads) is counted once; it can still stand for a second identical
   entry on file, which is then not missing. A changed figure is saved, as a correction,
   only when the caller accepts the changes.

A ledger export from a demonstration site starts with one line saying so
(``DEMONSTRATION_FILE_LINE``). The import skips that line, and only that line,
so the site's own export re-imports as downloaded (2026-10-18). A file saved from a past
reading starts with ``As of the end of Nov 3, 2026.`` (``as_of_file_line``) and is refused.
"""
from __future__ import annotations

import csv
import itertools
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, TextIO

from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.db.models import Q

from accounting.ledger_words import DEMONSTRATION_FILE_LINE, PAST_FILE_REFUSED, is_as_of_file_line
from accounting.models import ReportingPeriod, WaterType
from core import corrections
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
from parcels.models import (
    NON_POSITIVE_SOURCE_TYPES,
    POSITIVE_SOURCE_TYPES,
    Parcel,
    ParcelLedger,
)

REQUIRED_COLUMNS = {
    "parcel_number",
    "effective_date",
    "amount_acre_feet",
    "source_type",
}


#: Every column a row is read from, matched in any capitals.
READ_COLUMNS = (
    "parcel_number", "effective_date", "amount_acre_feet", "source_type", "water_type_code",
    "description", "transaction_date",
)


def headings_read(columns):
    return {c for c in columns if c.strip().lower() in READ_COLUMNS}


def parse_date(date_str):
    """Parse a date string in YYYY-MM-DD or MM/DD/YYYY format, or return None."""
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue
    return None


def _fatal(message, comparison):
    comparison.error = message
    comparison.refused = [entry([1], reason=message)]
    return {
        "comparison": comparison,
        "surface_diversion_months": [],
        "corrected_months": [],
        "created_count": 0,
        "error_count": 1,
        "errors": [{"line": 1, "messages": [message]}],
        "preview": [],
        "skipped_duplicate": 0,
        "sign_normalized": 0,
        "sign_normalized_rows": [],
    }


def _open_ledger_reader(
    text_file: TextIO, delimiter: str
) -> tuple[csv.DictReader[str] | None, int]:
    """A DictReader over the file, past the demonstration line a download may put above the columns.

    Only a line of exactly that form is skipped, once. Also returns the first data line number.
    A file saved from a past reading (its as-of line, above or below the demonstration line) gets
    no reader: its rows are compared with today's, so a row since corrected or voided would come
    back as a new entry.
    """
    first_data_line = 2
    demonstration_seen = False
    for _ in range(2):
        line = text_file.readline()
        if not line:
            break
        text = line.lstrip('\ufeff').strip().strip('"')
        if is_as_of_file_line(text):
            return None, first_data_line
        if text != DEMONSTRATION_FILE_LINE or demonstration_seen:
            text_file = itertools.chain([line], text_file)
            break
        demonstration_seen = True
        first_data_line += 1
    reader = csv.DictReader(text_file, delimiter=delimiter)
    return reader, first_data_line


def _header_failure(reader: csv.DictReader[str]) -> str | None:
    """The sentence when the file has no headers or lacks a required column, else None."""
    if reader.fieldnames is None:
        return "CSV file appears empty or has no headers."

    actual_columns = {c.strip().lower() for c in reader.fieldnames if c}
    missing = REQUIRED_COLUMNS - actual_columns
    if missing:
        return f"Missing required columns: {', '.join(sorted(missing))}"
    return None


def _lookup_parcel(
    parcel_number: str,
    parcel_cache: dict[str, Parcel | None],
    row_errors: list[str],
) -> Parcel | None:
    """The parcel for this row (cached per file), recording an error when missing or unknown."""
    parcel = None
    if not parcel_number:
        row_errors.append("missing parcel_number")
    else:
        if parcel_number not in parcel_cache:
            try:
                parcel_cache[parcel_number] = Parcel.objects.get(
                    parcel_number=parcel_number
                )
            except Parcel.DoesNotExist:
                parcel_cache[parcel_number] = None
        parcel = parcel_cache[parcel_number]
        if parcel is None:
            row_errors.append(f"unknown parcel_number: {parcel_number}")
    return parcel


def _parse_amount(amount_raw: str, row_errors: list[str]) -> Decimal | None:
    """The row's amount as a Decimal, recording an error when missing or invalid."""
    amount = None
    if not amount_raw:
        row_errors.append("missing amount_acre_feet")
    else:
        try:
            amount = Decimal(amount_raw)
        except InvalidOperation:
            row_errors.append(f"invalid amount: {amount_raw}")
        if amount is not None and not amount.is_finite():
            row_errors.append(f"invalid amount: {amount_raw}")
            amount = None
    return amount


def _normalized_sign(
    amount: Decimal,
    source_type: str,
    line_num: int,
    sign_normalized_rows: list[dict[str, Any]],
) -> Decimal:
    """The amount with the sign its source type requires, noting each coerced row."""
    if source_type in NON_POSITIVE_SOURCE_TYPES and amount > 0:
        before = amount
        amount = -amount
        sign_normalized_rows.append(
            {
                "row": line_num,
                "source_type": source_type,
                "before": before,
                "after": amount,
            }
        )
    elif source_type in POSITIVE_SOURCE_TYPES and amount < 0:
        before = amount
        amount = -amount
        sign_normalized_rows.append(
            {
                "row": line_num,
                "source_type": source_type,
                "before": before,
                "after": amount,
            }
        )
    return amount


def _outside_picked_period_error(
    effective_date: date | None, reporting_period: ReportingPeriod | None
) -> str | None:
    """The refusal when a period was named for the file and the row's date is outside it."""
    if (
        reporting_period is None
        or effective_date is None
        or reporting_period.start_date <= effective_date <= reporting_period.end_date
    ):
        return None
    return (
        f"effective_date {effective_date}: outside {reporting_period.name} "
        f"({reporting_period.start_date} to {reporting_period.end_date})"
    )


def _is_finalized(
    effective_date: date | None,
    finalized_spans: list[tuple[date, date, str]],
    picked_is_finalized: bool,
) -> bool:
    """Whether the row's date, or the period picked for the whole file, is finalized."""
    return picked_is_finalized or (
        effective_date is not None
        and any(s <= effective_date <= e for (s, e, _n) in finalized_spans)
    )


def _lookup_water_type(
    water_type_code: str,
    water_type_cache: dict[str, WaterType | None],
    row_errors: list[str],
) -> WaterType | None:
    """The optional water type for this row (cached per file), recording an error when unknown."""
    water_type = None
    if water_type_code:
        if water_type_code not in water_type_cache:
            try:
                water_type_cache[water_type_code] = WaterType.objects.get(
                    code=water_type_code
                )
            except WaterType.DoesNotExist:
                water_type_cache[water_type_code] = None
        water_type = water_type_cache[water_type_code]
        if water_type is None:
            row_errors.append(f"unknown water_type_code: {water_type_code}")
    return water_type


def _check_row(
    row: dict[str, str],
    line_num: int,
    *,
    valid_source_types: set[str],
    parcel_cache: dict[str, Parcel | None],
    water_type_cache: dict[str, WaterType | None],
    finalized_spans: list[tuple[date, date, str]],
    reporting_period: ReportingPeriod | None,
    picked_is_finalized: bool,
    sign_normalized_rows: list[dict[str, Any]],
) -> tuple[list[str], dict[str, Any]]:
    """Validate one CSV row; returns ``(row_errors, fields)`` with the parsed values."""
    row_errors: list[str] = []
    parcel_number = row.get("parcel_number", "")
    effective_date_raw = row.get("effective_date", "")
    amount_raw = row.get("amount_acre_feet", "")
    source_type = row.get("source_type", "")
    water_type_code = row.get("water_type_code", "")
    description = row.get("description", "")
    transaction_date_raw = row.get("transaction_date", "")

    parcel = _lookup_parcel(parcel_number, parcel_cache, row_errors)
    amount = _parse_amount(amount_raw, row_errors)

    # Source type
    if not source_type:
        row_errors.append("missing source_type")
    elif source_type not in valid_source_types:
        row_errors.append(f"invalid source_type: {source_type}")

    # Sign rule (see module docstring). Runs only on an otherwise-parseable
    # amount and a known source_type, so a garbage row reports its real
    # problem instead of a confusing sign message.
    if amount is not None and source_type in valid_source_types:
        amount = _normalized_sign(amount, source_type, line_num, sign_normalized_rows)

    # An allocation or a recharge credit is more than zero (the database
    # check says so too, and would fail the whole file); refuse the row here.
    if amount == 0 and source_type in POSITIVE_SOURCE_TYPES:
        row_errors.append(
            f"amount_acre_feet 0: an {source_type} amount must be more than zero"
            if source_type == "allocation"
            else f"amount_acre_feet 0: a {source_type} amount must be more than zero"
        )

    # Effective date
    effective_date = None
    if not effective_date_raw:
        row_errors.append("missing effective_date")
    else:
        effective_date = parse_date(effective_date_raw)
        if effective_date is None:
            row_errors.append(f"invalid effective_date: {effective_date_raw}")

    finalized = _is_finalized(effective_date, finalized_spans, picked_is_finalized)
    if not finalized:
        outside_error = _outside_picked_period_error(effective_date, reporting_period)
        if outside_error:
            row_errors.append(outside_error)

    water_type = _lookup_water_type(water_type_code, water_type_cache, row_errors)

    # The amount the column can hold, so the preview refuses what the save would.
    if amount is not None:
        try:
            ParcelLedger._meta.get_field("amount_acre_feet").run_validators(
                amount.quantize(Decimal("0.0001"))
            )
        except (ValidationError, InvalidOperation):
            row_errors.append(f"amount_acre_feet {amount_raw}: OpenH2O cannot hold a number this large")

    # Optional transaction date
    transaction_date = None
    if transaction_date_raw:
        transaction_date = parse_date(transaction_date_raw)
        if transaction_date is None:
            row_errors.append(
                f"invalid transaction_date: {transaction_date_raw}"
            )

    return row_errors, {
        "parcel": parcel,
        "parcel_number": parcel_number,
        "amount": amount,
        "source_type": source_type,
        "effective_date": effective_date,
        "water_type": water_type,
        "description": description,
        "transaction_date": transaction_date,
        "finalized": finalized,
    }


def _period_id_for(
    day: date, period_spans: list[tuple[date, date, int]]
) -> int | None:
    """The id of the reporting period whose dates contain ``day``, or None."""
    return next((pk for (s, e, pk) in period_spans if s <= day <= e), None)


def _new_entry(fields: dict[str, Any], reporting_period_id: int | None) -> ParcelLedger:
    """The unsaved ledger row for one valid CSV row."""
    effective_date = fields["effective_date"]
    transaction_date = fields["transaction_date"]
    if transaction_date is None:
        transaction_date = effective_date

    return ParcelLedger(
        parcel=fields["parcel"],
        transaction_date=transaction_date,
        effective_date=effective_date,
        # The column's 4dp, so a re-run's figure lines up with the stored one.
        amount_acre_feet=fields["amount"].quantize(Decimal("0.0001")),
        water_type=fields["water_type"],
        source_type=fields["source_type"],
        description=fields["description"],
        reporting_period_id=reporting_period_id,
    )


# -- Comparison with what is on file ------------------------------------------------


def _key(row: ParcelLedger) -> tuple[int, date, str]:
    return (row.parcel_id, row.effective_date, row.source_type)


def _water_agrees(one: int | None, other: int | None) -> bool:
    """Water types that are equal, or blank on either side."""
    return one is None or other is None or one == other


def _by_key(entries) -> dict[tuple[int, date, str], list]:
    found: dict[tuple[int, date, str], list] = {}
    for item in entries:
        found.setdefault(_key(item), []).append(item)
    return found


def _label(row: ParcelLedger) -> str:
    words = [row.parcel.parcel_number, row.effective_date.isoformat(), row.get_source_type_display()]
    if row.water_type_id:
        words.append(row.water_type.name)
    return ", ".join(words)


def _amount(value: Decimal) -> dict[str, Decimal]:
    return {"amount_acre_feet": value}


def _amounts(entries: list[ParcelLedger]) -> dict[str, str]:
    """What is on file for a list line: one amount, or each of several."""
    if not entries:
        return {}
    return {"amount_acre_feet": "; ".join(plain(e.amount_acre_feet) for e in entries)}


def _match_same_amounts(rows, current, taken=frozenset()) -> tuple[set[int], set[int]]:
    """Pair rows with current entries of the same amount, one to one.

    An equal water type pairs first, then a blank one. ``taken`` holds entry pks
    already paired. Returns ``(row indexes, entry pks)`` paired, ``taken`` included.
    """
    paired_rows: set[int] = set()
    paired_entries: set[int] = set(taken)
    for agrees in (lambda a, b: a == b, _water_agrees):
        for index, (_line, row, _finalized) in enumerate(rows):
            if index in paired_rows:
                continue
            for found in current.get(_key(row), []):
                if (
                    found.pk not in paired_entries
                    and found.amount_acre_feet == row.amount_acre_feet
                    and agrees(found.water_type_id, row.water_type_id)
                ):
                    paired_rows.add(index)
                    paired_entries.add(found.pk)
                    break
    return paired_rows, paired_entries


def _calculated(row: ParcelLedger) -> bool:
    """A current entry OpenH2O works out: a calculated row, or a share of a well's meter.

    A canal split row is not one: a use area's own delivery may be added beside
    it, and the recalculation then divides the canal again among the others.
    """
    return row.source_type == "calculated" or (
        row.source_type == "meter_reading" and not corrections.can_correct(row)
    )


def _struck_entries(parcels, sources) -> list[ParcelLedger]:
    """The voided and replaced entries of these use areas and source types.

    Read around the rule on purpose: an import has to see them so that it does
    not add them back.
    """
    return list(
        ParcelLedger.objects.filter(
            Q(voided_at__isnull=False) | Q(replaced_at__isnull=False),
            parcel_id__in=parcels,
            source_type__in=sources,
        ).select_related("parcel", "water_type")
    )


def _history(everything, counting, rows):
    """What the entries of the file's use areas and source types were before.

    Returns ``(held, moved, states)``: the water types an entry that still counts
    held each (use area, date, source type, amount) with; the water types of the
    entries a person moved off each (use area, date, source type); and each
    record's history.
    """
    parcels = {row.parcel_id for _n, row, _f in rows}
    sources = {row.source_type for _n, row, _f in rows}
    states = past_states(
        ParcelLedger,
        {"parcel__in": parcels, "source_type__in": sources},
        ("parcel", "effective_date", "source_type", "amount_acre_feet", "water_type"),
    )
    now = {
        row.pk: row
        for row in ParcelLedger.objects.current().filter(pk__in=list(states))
    }
    held: dict[tuple[Any, ...], set[int | None]] = {}
    moved: dict[tuple[Any, ...], set[int | None]] = {}

    def moved_off(key, water, end):
        if key != _key(end) or not _water_agrees(water, end.water_type_id):
            moved.setdefault(key, set()).add(water)

    for pk, history in states.items():
        if pk not in now:
            continue
        current = now[pk]
        for s in history:
            key = (s["parcel"], s["effective_date"], s["source_type"])
            # What the entry says now is not its history: the row it pairs with
            # takes it, and another row with its figure is another entry.
            # A water type filled in since leaves it the same entry.
            if (
                key == _key(current)
                and s["amount_acre_feet"] == current.amount_acre_feet
                and s["water_type"] in (None, current.water_type_id)
            ):
                continue
            held.setdefault((*key, s["amount_acre_feet"]), set()).add(s["water_type"])
            moved_off(key, s["water_type"], now[pk])
    # A correction writes a new row, so the old one's chain shows where it went.
    successors = {row.replaces_id: row for row in everything if row.replaces_id}
    for row in everything:
        if row.pk not in counting and row.replaced_at is not None:
            end = moved_from(row, successors, counting)
            if end is not None:
                moved_off(_key(row), row.water_type_id, end)
    return held, moved, states


def _compare_rows(
    rows: list[tuple[int, ParcelLedger, bool]],
    repeats: list[tuple[int, ParcelLedger, bool]],
    comparison: Comparison,
    unreadable: set[tuple[int, date, str]],
) -> list[tuple[int, ParcelLedger]]:
    """Put each valid row of the file in its place; returns the new rows with their lines.

    ``rows`` holds ``(line number, unsaved entry, in a finalized year)``;
    ``repeats`` holds the file's repeated rows in the same shape, and
    ``unreadable`` the keys of rows that could not be read.
    """
    if not rows:
        return []
    parcels = {row.parcel_id for _n, row, _f in rows}
    sources = {row.source_type for _n, row, _f in rows}
    counted = list(
        ParcelLedger.objects.current()
        .filter(parcel_id__in=parcels, source_type__in=sources)
        .select_related("parcel", "water_type")
    )
    gone = _struck_entries(parcels, sources)
    counting = {e.pk for e in counted}
    everything = counted + gone
    current = _by_key(counted)
    struck = _by_key(gone)

    paired_rows, paired_entries = _match_same_amounts(rows, current)
    comparison.unchanged = len(paired_rows)
    # A repeated row is not saved either.
    comparison.unchanged_lines = {rows[index][0] for index in paired_rows} | {
        line for line, _row, _finalized in repeats
    }
    # A repeated row is counted once, and can stand for a second identical entry.
    _, paired_entries = _match_same_amounts(repeats, current, paired_entries)
    left = [item for index, item in enumerate(rows) if index not in paired_rows]

    held, moved, states = _history(everything, counting, rows) if left else ({}, {}, {})

    def open_entries(row):
        """The current entries of the row's key a file may change, that no row has taken."""
        return [
            e for e in current.get(_key(row), [])
            if e.pk not in paired_entries
            and corrections.can_correct(e)
            and _water_agrees(e.water_type_id, row.water_type_id)
        ]

    # Entries a listed row speaks for, and keys a kept row speaks for: not missing.
    named: set[int] = set()
    kept_keys: set[tuple[int, date, str]] = set()
    undecided: list[tuple[int, ParcelLedger]] = []

    for line, row, finalized in left:
        figure = _amount(row.amount_acre_feet)
        found = open_entries(row)
        if finalized:
            comparison.finalized.append(entry([line], _label(row), _amounts(found), figure))
            named.update(e.pk for e in found)
        elif row.parcel.voided_at is not None:
            comparison.kept.append(entry(
                [line], _label(row), {}, figure, "This row's use area is voided in OpenH2O.",
            ))
        elif any(
            e.amount_acre_feet == row.amount_acre_feet
            and _water_agrees(e.water_type_id, row.water_type_id)
            for e in struck.get(_key(row), [])
        ) or any(
            _water_agrees(water, row.water_type_id)
            for water in held.get((*_key(row), row.amount_acre_feet), ())
        ):
            comparison.kept.append(entry(
                [line], _label(row), _amounts(found), figure,
                "A record with this figure was voided, replaced or edited in OpenH2O.",
            ))
            kept_keys.add(_key(row))
        else:
            undecided.append((line, row))

    new: list[tuple[int, ParcelLedger]] = []
    rows_of = _by_key(row for _line, row in undecided)
    for line, row in undecided:
        found = open_entries(row)
        if not found:
            figure = _amount(row.amount_acre_feet)
            if any(_water_agrees(w, row.water_type_id) for w in moved.get(_key(row), ())):
                comparison.kept.append(entry(
                    [line], _label(row), {}, figure,
                    "A person moved this record in OpenH2O; saving it would count the water twice.",
                ))
                kept_keys.add(_key(row))
            elif any(
                _calculated(e) and _water_agrees(e.water_type_id, row.water_type_id)
                for e in current.get(_key(row), [])
            ):
                comparison.kept.append(entry(
                    [line], _label(row), {}, figure,
                    "OpenH2O calculates this figure itself, so the file's figure is not saved.",
                ))
                kept_keys.add(_key(row))
            else:
                new.append((line, row))
            continue
        named.update(e.pk for e in found)
        rivals = [
            other for other in rows_of[_key(row)]
            if _water_agrees(found[0].water_type_id, other.water_type_id)
        ]
        figure = _amount(row.amount_acre_feet)
        if len(found) > 1 or len(rivals) > 1:
            comparison.unclear.append(entry(
                [line], _label(row), _amounts(found), figure,
                "OpenH2O cannot tell which ledger entry this row revises.",
            ))
            continue
        [target] = found
        old = _amount(target.amount_acre_feet)
        if corrected_by_a_person(target) or edited_fields(
            target, states.get(target.pk, []), ["amount_acre_feet"]
        ):
            comparison.kept.append(entry(
                [line], _label(target), old, figure, "A person corrected this record in OpenH2O.",
            ))
            kept_keys.add(_key(row))
        else:
            comparison.changed.append(Change([line], _label(target), target, old, figure))

    first = min(row.effective_date for _n, row, _f in rows)
    last = max(row.effective_date for _n, row, _f in rows)
    for found in sorted(everything, key=lambda e: (e.effective_date, e.parcel.parcel_number, e.pk)):
        if (
            found.pk in counting
            and found.pk not in paired_entries
            and found.pk not in named
            and _key(found) not in kept_keys
            and _key(found) not in unreadable
            and first <= found.effective_date <= last
            and corrections.can_correct(found)
        ):
            comparison.missing.append(entry([], _label(found), _amount(found.amount_acre_feet)))
    return new


def _save_new(new: list[tuple[int, ParcelLedger]], errors: list[dict[str, Any]]) -> list[ParcelLedger]:
    """Write the new rows in batches; a batch that fails is written row by row.

    A row the database refuses is appended to ``errors`` and the rest carry on.
    """
    saved: list[ParcelLedger] = []
    batch_size = 500
    for i in range(0, len(new), batch_size):
        batch = new[i : i + batch_size]
        try:
            with transaction.atomic():
                ParcelLedger.objects.bulk_create([row for _line, row in batch])
            saved.extend(row for _line, row in batch)
            continue
        except DatabaseError:
            pass
        for line, row in batch:
            try:
                with transaction.atomic():
                    row.pk = None
                    row.save(force_insert=True)
            except DatabaseError as exc:
                errors.append({"line": line, "messages": [
                    "An unexpected error stopped OpenH2O from saving this row. "
                    f"Details: {type(exc).__name__}: {exc}"
                ]})
            else:
                saved.append(row)
    return saved


def _finalized_spans() -> list[tuple[date, date, str]]:
    """The ``(start, end, name)`` of every finalized reporting period."""
    # Finalized periods are loaded once, for every import: with or
    # without a period picked, and for the preview as well as the commit, so
    # the preview never counts a row the commit would refuse.
    return list(
        ReportingPeriod.objects.filter(is_finalized=True).values_list(
            "start_date", "end_date", "name"
        )
    )


def import_ledger_rows(
    text_file,
    *,
    reporting_period=None,
    dry_run=False,
    delimiter=",",
    accept_changes=False,
    accept_token=None,
    file_name="",
    user=None,
):
    """Validate and import ledger rows from an open text-mode CSV file.

    Each created row is filed under the reporting period its date falls in
    (none when no period covers it). ``reporting_period``, when given, only
    restricts the file: a row dated outside it is refused, and a finalized one
    refuses every row. The finalized-period guard also runs per row by date,
    either way. ``dry_run`` validates and reports without writing.
    ``accept_changes`` (a command) or the ``accept_token`` of the list a screen
    showed saves a changed figure as a correction by ``user``, with
    ``file_name`` in its reason.

    Returns a dict: created_count, error_count, errors (list of
    {"line", "messages"}), preview (first 5 rows), skipped_duplicate (rows
    already on file or repeated in the file), sign_normalized,
    sign_normalized_rows, surface_diversion_months (of the new rows),
    corrected_months and comparison (core.import_compare.Comparison).
    """
    valid_source_types = {choice[0] for choice in ParcelLedger.SOURCE_TYPE_CHOICES}
    parcel_cache: dict[str, Parcel | None] = {}
    water_type_cache: dict[str, WaterType | None] = {}

    errors = []
    rows: list[tuple[int, ParcelLedger, bool]] = []
    written: set[tuple[Any, ...]] = set()
    repeats: list[tuple[int, ParcelLedger, bool]] = []
    unreadable: set[tuple[int, date, str]] = set()
    comparison = Comparison("ledger", file_name, dry_run=dry_run, accept_changes=accept_changes)
    preview = []
    # The count alone would not name which rows it touched. One entry
    # per coerced row -- the line number, the source_type that decided the
    # sign, and the value before and after -- printed by the CLI and listed
    # by the web upload, so "10 row(s) had their sign normalized" is never
    # the whole story on any door.
    sign_normalized_rows: list[dict[str, Any]] = []

    reader, first_data_line = _open_ledger_reader(text_file, delimiter)
    if reader is None:
        return _fatal(PAST_FILE_REFUSED, comparison)
    failure = _header_failure(reader)
    if failure is not None:
        return _fatal(failure, comparison)

    finalized_spans = _finalized_spans()
    period_spans = list(
        ReportingPeriod.objects.values_list("start_date", "end_date", "pk")
    )
    picked_is_finalized = bool(reporting_period and reporting_period.is_finalized)

    for line_num, row in enumerate(reader, start=first_data_line):
        # Only the columns this importer names are read: the export's calculation_method
        # column (informational) is in the row dict and never looked at.
        row = {k.strip().lower(): v.strip() for k, v in row.items() if k}
        row_errors, fields = _check_row(
            row, line_num,
            valid_source_types=valid_source_types,
            parcel_cache=parcel_cache,
            water_type_cache=water_type_cache,
            finalized_spans=finalized_spans,
            reporting_period=reporting_period,
            picked_is_finalized=picked_is_finalized,
            sign_normalized_rows=sign_normalized_rows,
        )
        if row_errors:
            errors.append({"line": line_num, "messages": row_errors})
            if fields["parcel"] and fields["effective_date"] and fields["source_type"]:
                unreadable.add(
                    (fields["parcel"].pk, fields["effective_date"], fields["source_type"])
                )
            continue

        ledger_row = _new_entry(
            fields, _period_id_for(fields["effective_date"], period_spans)
        )
        if len(preview) < 5:
            preview.append(
                {
                    "parcel_number": fields["parcel_number"],
                    "effective_date": fields["effective_date"],
                    "amount": ledger_row.amount_acre_feet,
                    "source_type": fields["source_type"],
                }
            )
        # Identical means every column the import reads.
        key = (
            *_key(ledger_row), ledger_row.amount_acre_feet, ledger_row.water_type_id,
            ledger_row.description, ledger_row.transaction_date,
        )
        if key in written:
            comparison.repeated += 1
            repeats.append((line_num, ledger_row, fields["finalized"]))
            continue
        written.add(key)
        rows.append((line_num, ledger_row, fields["finalized"]))

    new = _compare_rows(rows, repeats, comparison, unreadable)

    # One transaction so a mid-import failure can't leave a half-written ledger.
    if dry_run:
        created = [row for _line, row in new]
        apply_changes(comparison, user=user, accept_token=accept_token)
    else:
        with transaction.atomic():
            created = _save_new(new, errors)
            comparison.months |= {f"{row.effective_date:%Y-%m}" for row in created}
            apply_changes(comparison, user=user, accept_token=accept_token)
    comparison.new = len(created)

    errors.extend(
        {"line": r["rows"][0], "messages": [r["reason"]]} for r in comparison.refused
    )
    errors.sort(key=lambda e: e["line"])
    comparison.refused = [
        entry([e["line"]], reason="; ".join(e["messages"])) for e in errors
    ]

    # The months a hand-or-file delivery row landed in, so the screen
    # that saved them can start the recalculation for exactly those months.
    surface_months = sorted(
        {
            f"{row.effective_date:%Y-%m}"
            for row in created
            if row.source_type == "surface_diversion"
        }
    )
    corrected_months = sorted(
        {f"{c.record.effective_date:%Y-%m}" for c in comparison.changed if c.saved}
    )

    return {
        "surface_diversion_months": surface_months,
        "corrected_months": corrected_months,
        "comparison": comparison,
        "created_count": comparison.new,
        "error_count": len(errors),
        "errors": errors,
        "preview": preview,
        "skipped_duplicate": comparison.unchanged + comparison.repeated,
        "sign_normalized": len(sign_normalized_rows),
        "sign_normalized_rows": sign_normalized_rows,
    }
