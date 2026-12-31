# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Import the state's sampling schedule (the Last and Next Sample Report).

One service, two callers: the Import the state's schedule screen
(``drinking/views/schedule_import.py``) and the ``import_schedule`` command.
``drinking/schedule_file.py`` reads the file, in the state's layout or the older one;
``import_schedule_rows`` compares its rows with the schedule and, unless ``dry_run``,
saves the new rows and the changes.

How a file row finds the schedule row it changes: the same sampling point and
either the same analyte, or no analyte and a ``group_label`` equal to the
file's ANALYTE text (ignoring case and outer spaces). The analyte wins when
both exist. A found row changes only ``frequency``, ``last_done``,
``next_due`` and ``next_due_is_month``; its notes, its label and its group are
kept. A new row saves the file's GROUP as its group.
A schedule row the file leaves out is listed and left alone.
"""
import re
from datetime import datetime

from django.db import transaction

from core.import_compare import TWO_ROWS
from core.import_compare import cell as file_cell
from drinking.models import (
    SCHEDULE_FREQUENCY_CHOICES,
    Analyte,
    SamplingPoint,
    SamplingSchedule,
)
from drinking.schedule_file import KNOWN_COLUMNS, STATE_HEADINGS, column_name

REQUIRED_COLUMNS = ["PSCODE", "ANALYTE", "FREQ MONTHS", "NEXT SAMPLE DUE"]

#: Each required column as the state's file heads it.
_STATE_NAMES = {
    "PSCODE": "PS Codes", "ANALYTE": "Analyte Name",
    "FREQ MONTHS": "Frequency", "NEXT SAMPLE DUE": "Next Due",
}

#: The state's flag for a sample already due. It is true only on the day of the export,
#: and the Schedule page works the same thing out from the date.
_DUE_NOW = "DUE NOW"

#: The note on a new row the state marks due with no date, where the page has no date to go by.
DUE_NO_DATE_NOTE = "State's file: DUE NOW, no due date"

#: The note on a new row whose frequency the state gives as 0.
NO_INTERVAL_NOTE = "State's file: frequency 0"

#: Months between samples, for the seven frequencies that have a choice of their own.
_FREQUENCY_BY_MONTHS = {
    1: "monthly",
    3: "quarterly",
    12: "annual",
    36: "every_3_years",
    72: "every_6_years",
    108: "every_9_years",
    120: "every_10_years",
}

_FREQUENCY_LABELS = dict(SCHEDULE_FREQUENCY_CHOICES)
_MONTH_FORM = re.compile(r"^(\d{4})/(\d{1,2})$")
_LABEL_LENGTH = SamplingSchedule._meta.get_field("group_label").max_length

#: The fields a found row can change, in the order a change is listed.
CHANGE_FIELDS = [
    ("frequency", "Frequency"),
    ("last_done", "Last done"),
    ("next_due", "Next due"),
]


def missing_columns_sentence(missing):
    """``This file has no PSCODE, ANALYTE or NEXT SAMPLE DUE column.``"""
    listed = missing[0] if len(missing) == 1 else f"{', '.join(missing[:-1])} or {missing[-1]}"
    return f"This file has no {listed} column."


def missing_columns_message(missing):
    """The screen's message: the sentence plus a pointer to the table below it."""
    return f"{missing_columns_sentence(missing)} The table below lists the columns OpenH2O imports."


def _column_map(columns):
    """``{the importer's name: the file's own heading}``, the first of a repeat."""
    found = {}
    for column in columns:
        found.setdefault(column_name(column), column)
    return found


def _older_layout(columns):
    """Whether the file's headings are mostly the older layout's (PSCODE, FREQ MONTHS)."""
    names = {" ".join(column.split()).upper() for column in columns}
    return len(names & set(STATE_HEADINGS.values())) > len(names & set(STATE_HEADINGS))


def headings_read(columns):
    """The headings a file's values are read from: the first of each name the import knows."""
    return {
        column for name, column in _column_map(columns).items()
        if name in KNOWN_COLUMNS
    }


def heading_names():
    return sorted(KNOWN_COLUMNS | set(STATE_HEADINGS))


def missing_columns(columns):
    """The required headings the file lacks, as its own layout names them."""
    present = _column_map(columns)
    older = _older_layout(columns)
    return [
        name if older else _STATE_NAMES[name]
        for name in REQUIRED_COLUMNS if name not in present
    ]


# ---------------------------------------------------------------------------
# Showing a value
# ---------------------------------------------------------------------------


def format_due(value, is_month):
    """``Jul 2035`` for a month, ``Mar 5, 2024`` for a day, ``No date set`` for none."""
    if value is None:
        return "No date set"
    if is_month:
        return f"{value:%b} {value.year}"
    return f"{value:%b} {value.day}, {value.year}"


def format_day(value):
    if value is None:
        return "Not recorded"
    return f"{value:%b} {value.day}, {value.year}"


def frequency_label(key):
    return _FREQUENCY_LABELS.get(key, key)


# ---------------------------------------------------------------------------
# Reading a row
# ---------------------------------------------------------------------------


def _read_day(text):
    for form in ("%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, form).date()
        except ValueError:
            continue
    return None


def _read_due(text):
    """``(date, is_month)`` or None."""
    match = _MONTH_FORM.match(text)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12 and year >= 1:
            return datetime(year, month, 1).date(), True
        return None
    day = _read_day(text)
    return (day, False) if day else None


def _lookups(system):
    points = {
        ps_code: pk
        for ps_code, pk in SamplingPoint.objects.filter(
            facility__system=system
        ).values_list("ps_code", "pk")
    }
    by_code, by_name = {}, {}
    for pk, code, name in Analyte.objects.values_list("pk", "ddw_code", "name"):
        if code:
            by_code[code] = pk
        by_name[name.strip().lower()] = pk
    return points, by_code, by_name


def build_rows(columns, rows, row_numbers, system):
    """Read every file row. One dict per row, in file order.

    Each has ``line`` (the row's number in the spreadsheet), ``errors``
    (sentences, naming a column as the file does) and, when there are none, the values to save:
    ``point_id``, ``analyte_id``, ``name``, ``frequency``, ``months``,
    ``last_done``, ``next_due``, ``next_due_is_month``, ``group`` (the
    file's GROUP) and ``notes``. ``has_interval`` is False when the file gives
    a frequency of 0, as the state does for some samples marked DUE NOW.
    """
    present = _column_map(columns)
    points, by_code, by_name = _lookups(system)

    def cell(row, heading):
        column = present.get(heading)
        return file_cell(row.get(column)) if column else ""

    def heading_of(name):
        return present.get(name, name).strip()

    built = []
    for line, row in zip(row_numbers, rows):
        errors = []
        item = {"line": line, "errors": errors}

        ps_code = cell(row, "PSCODE")
        point_id = points.get(ps_code)
        if not ps_code:
            errors.append(f"{heading_of('PSCODE')} is blank.")
        elif point_id is None:
            errors.append(
                f"No sampling point on file has the PS Code {ps_code}. Add the "
                "sampling point first, or correct the code in the file."
            )

        name = cell(row, "ANALYTE")
        code = cell(row, "ANALYTE CODE")
        analyte_id = None
        if not name:
            errors.append(f"{heading_of('ANALYTE')} is blank.")
        else:
            analyte_id = by_code.get(code) if code else None
            if analyte_id is None:
                analyte_id = by_name.get(name.lower())

        months_text = cell(row, "FREQ MONTHS")
        months = int(months_text) if re.fullmatch(r"[0-9]+", months_text) else None
        if months is None:
            errors.append(
                f"OpenH2O cannot read '{months_text}' in {heading_of('FREQ MONTHS')} "
                "as a number of months."
            )

        last_text = cell(row, "LAST SAMPLE")
        last_done = None
        if last_text:
            last_done = _read_day(last_text)
            if last_done is None:
                errors.append(
                    f"OpenH2O cannot read the date '{last_text}' in "
                    f"{heading_of('LAST SAMPLE')}. "
                    "Write the date as month, day and year, such as 08-21-2025 or 8/21/2025, "
                    "or year first, such as 2025-08-21."
                )

        due_text = cell(row, "NEXT SAMPLE DUE")
        due = _read_due(due_text) if due_text else (None, False)
        if due is None:
            errors.append(
                f"OpenH2O cannot read the month '{due_text}' in "
                f"{heading_of('NEXT SAMPLE DUE')}. "
                "OpenH2O reads a month in the form YYYY/MM."
            )

        if not errors:
            frequency = _FREQUENCY_BY_MONTHS.get(months, "other")
            lines = []
            if months == 0:
                lines.append(NO_INTERVAL_NOTE)
            elif frequency == "other":
                lines.append(f"Every {months} months")
            notes = cell(row, "NOTES")
            if notes.upper() == _DUE_NOW:
                if due[0] is None:
                    lines.append(DUE_NO_DATE_NOTE)
            elif notes:
                lines.append(notes)
            item.update(
                point_id=point_id,
                point=ps_code,
                analyte_id=analyte_id,
                name=name[:_LABEL_LENGTH],
                group=cell(row, "GROUP")[:_LABEL_LENGTH],
                frequency=frequency,
                months=months,
                has_interval=months > 0,
                last_done=last_done,
                next_due=due[0],
                next_due_is_month=due[1],
                notes="\n".join(lines),
            )
        built.append(item)
    return built


# ---------------------------------------------------------------------------
# Comparing with the schedule
# ---------------------------------------------------------------------------


def _label_key(text):
    return " ".join(text.split()).lower()


def _find_existing(item, by_analyte, by_label):
    """The schedule row this file row changes, or None. The analyte wins."""
    if item["analyte_id"] is not None:
        found = by_analyte.get((item["point_id"], item["analyte_id"]))
        if found is not None:
            return found
    return by_label.get((item["point_id"], _label_key(item["name"])))


def _changes(existing, item):
    """``[(field label, old text, new text)]`` for what the file changes."""
    changes = []
    # A frequency of 0 changes nothing: the office's own frequency stays.
    if item["has_interval"] and existing.frequency != item["frequency"]:
        changes.append((
            "Frequency", frequency_label(existing.frequency),
            frequency_label(item["frequency"]),
        ))
    # A blank date in the file changes nothing: the office's own date stays.
    if item["last_done"] is not None and existing.last_done != item["last_done"]:
        changes.append((
            "Last done", format_day(existing.last_done), format_day(item["last_done"]),
        ))
    if item["next_due"] is not None and (existing.next_due, existing.next_due_is_month) != (
        item["next_due"], item["next_due_is_month"]
    ):
        changes.append((
            "Next due",
            format_due(existing.next_due, existing.next_due_is_month),
            format_due(item["next_due"], item["next_due_is_month"]),
        ))
    return changes


def plan_rows(built, system):
    """Compare the read rows with the schedule. Saves nothing.

    Returns a dict: ``new`` (items), ``changed`` (dicts with ``item``,
    ``existing``, ``changes``), ``unchanged`` (count), ``errors``
    (``{"line", "messages"}``), ``repeats`` (count), ``left_out`` (schedule
    rows no file row named).
    """
    schedule = list(
        SamplingSchedule.objects.filter(system=system)
        .select_related("analyte", "sampling_point")
        .order_by("pk")
    )
    by_analyte, by_label = {}, {}
    for row in schedule:
        if row.sampling_point_id is None:
            continue
        if row.analyte_id is not None:
            by_analyte.setdefault((row.sampling_point_id, row.analyte_id), row)
        else:
            by_label.setdefault(
                (row.sampling_point_id, _label_key(row.group_label)), row
            )

    plan = {
        "new": [], "changed": [], "unchanged": 0, "errors": [],
        "repeats": 0, "left_out": [],
    }
    named = set()
    kept_rows, unclear = _one_row_a_sample(built, plan)
    for item in built:
        if item["errors"]:
            plan["errors"].append(
                {"line": item["line"], "messages": item["errors"]}
            )
        elif item["line"] in unclear:
            plan["errors"].append(
                {"line": item["line"], "messages": [TWO_ROWS], "unclear": True}
            )
            existing = _find_existing(item, by_analyte, by_label)
            if existing is not None:
                named.add(existing.pk)
        if item["line"] not in kept_rows:
            continue
        existing = _find_existing(item, by_analyte, by_label)
        if existing is None:
            plan["new"].append(item)
            continue
        named.add(existing.pk)
        changes = _changes(existing, item)
        if changes:
            plan["changed"].append(
                {"item": item, "existing": existing, "changes": changes}
            )
        else:
            plan["unchanged"] += 1
    plan["left_out"] = [row for row in schedule if row.pk not in named]
    return plan


#: The frequency and the dates of a row. Two rows about one sample that differ in
#: one of them cannot both be right.
_ROW_VALUES = ("months", "last_done", "next_due", "next_due_is_month")


def _one_row_a_sample(built, plan):
    """``(lines that go on, unclear lines)``; identical later rows are counted as repeats."""
    groups = {}
    for item in built:
        if item["errors"]:
            continue
        key = (
            (item["point_id"], "analyte", item["analyte_id"])
            if item["analyte_id"] is not None
            else (item["point_id"], "label", _label_key(item["name"]))
        )
        groups.setdefault(key, []).append(item)
    going, unclear = set(), set()
    for items in groups.values():
        said = {tuple(item[name] for name in _ROW_VALUES) for item in items}
        if len(said) > 1:
            unclear.update(item["line"] for item in items)
        else:
            going.add(items[0]["line"])
            plan["repeats"] += len(items) - 1
    return going, unclear


def commit_plan(plan, system):
    """Save the new rows and the changes. Returns ``(added, changed)``."""
    with transaction.atomic():
        for item in plan["new"]:
            SamplingSchedule.objects.create(
                system=system,
                sampling_point_id=item["point_id"],
                analyte_id=item["analyte_id"],
                group_label="" if item["analyte_id"] is not None else item["name"],
                sample_group=item["group"],
                frequency=item["frequency"],
                last_done=item["last_done"],
                next_due=item["next_due"],
                next_due_is_month=item["next_due_is_month"],
                notes=item["notes"],
            )
        for entry in plan["changed"]:
            row, item = entry["existing"], entry["item"]
            if item["has_interval"]:
                row.frequency = item["frequency"]
            if item["last_done"] is not None:
                row.last_done = item["last_done"]
            if item["next_due"] is not None:
                row.next_due = item["next_due"]
                row.next_due_is_month = item["next_due_is_month"]
            row.save(update_fields=[
                "frequency", "last_done", "next_due", "next_due_is_month",
                "updated_at",
            ])
    return len(plan["new"]), len(plan["changed"])


def point_text(row):
    """A schedule row's sampling point for a list."""
    return row.sampling_point.ps_code if row.sampling_point_id else "Not set"


def import_schedule_rows(file, *, system, dry_run=False):
    """Compare a ``ScheduleFile`` with the schedule and (unless ``dry_run``) save it.

    Raises ImportError with the missing-column sentence when the file lacks a
    required heading. Returns the plan plus ``row_count``, ``added`` and
    ``changed`` (the counts a dry run would save, or did save).
    """
    missing = missing_columns(file.columns)
    if missing:
        raise ImportError(missing_columns_sentence(missing))
    built = build_rows(file.columns, file.rows, file.row_numbers, system)
    plan = plan_rows(built, system)
    plan["row_count"] = len(file.rows)
    plan["error_row_count"] = len(plan["errors"])
    if dry_run:
        plan["added"], plan["changed_count"] = len(plan["new"]), len(plan["changed"])
    else:
        plan["added"], plan["changed_count"] = commit_plan(plan, system)
    return plan
