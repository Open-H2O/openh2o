# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared pieces of the import commands.

Each helper says one thing the same way in every command that uses it. The words
a person reads in ``import_water_rights`` and ``import_infrastructure`` are
approved word for word by the maintainer.
"""
import json
import os

from django.core.management.base import CommandError

#: How many lines of one list a command prints before "and N more".
LINES_PER_LIST = 50


def require_file(path):
    """Raise a CommandError (row 30) unless ``path`` is a file."""
    if not os.path.isfile(path):
        raise CommandError(
            f"OpenH2O cannot find the file {path}. "
            "Copy the file into the container with docker compose cp first."
        )


def column_overrides(values, field_names):
    """Turn the repeated ``--column`` values into ``{field: column}``.

    ``values`` is the list argparse collected (``FIELD=COLUMN`` strings, or
    None); ``field_names`` is every name the import reads. Raises a
    CommandError for a value with no ``=`` (row 31) and for a name not in
    ``field_names`` (row 32).
    """
    names = list(field_names)
    overrides = {}
    for value in values or []:
        field, separator, column = value.partition("=")
        if not separator:
            raise CommandError(
                "Write each --column as OpenH2O's name for a value, "
                "an equals sign and a column name."
            )
        field = field.strip()
        if field not in names:
            raise CommandError(
                f"The import does not read a value named {field}. "
                f"Use one of these names: {', '.join(names)}."
            )
        overrides[field] = column.strip()
    return overrides


def check_columns(overrides, columns):
    """Raise a CommandError (row 33) for an override column the file lacks."""
    for column in overrides.values():
        if column not in columns:
            raise CommandError(
                f"The file does not have a column named {column}. "
                "Check the spelling against the file's first row."
            )


def write_columns(stdout, fields, mapping):
    """Write row 20, then one line per field: its column, or row 21."""
    stdout.write("Columns read:")
    for field in fields:
        stdout.write(f"  {field}: {mapping.get(field) or 'no column'}")


def write_rows(stdout, results):
    """Write ``Row {n}: {sentence}`` (row 22) for each error and warning.

    ``results`` are dicts with ``index`` (0-based position in the file's rows)
    and ``errors`` and / or ``warnings`` lists. ``n`` is ``index + 2``, the row
    number the import screen shows (the header line is row 1).
    """
    for result in results:
        for sentence in list(result.get("errors", [])) + list(result.get("warnings", [])):
            stdout.write(f"Row {result['index'] + 2}: {sentence}")


def add_comparison_arguments(parser):
    """``--accept-changes`` and ``--json``, for every import that compares."""
    parser.add_argument(
        "--accept-changes", action="store_true",
        help="Save the changed figures as corrections. Without it they are listed only.",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Print one JSON object with every row's place, and nothing else on stdout.",
    )


def write_json(stdout, comparison):
    stdout.write(json.dumps(comparison.as_json()))


def _comparison_line(item):
    rows = ", ".join(str(n) for n in item["rows"])
    parts = [item["record"]]
    sides = " -> ".join(
        ", ".join(f"{name} {value}" for name, value in item[side].items())
        for side in ("old", "new")
        if item[side]
    )
    if sides:
        parts.append(sides)
    if item["reason"]:
        parts.append(item["reason"])
    text = "; ".join(parts)
    return f"    Row {rows}: {text}" if rows else f"    {text}"


def write_comparison(stdout, comparison):
    """The changed, kept, finalized, unclear and missing lines, capped a list."""
    saved = comparison.changes_saved
    headings = {
        "changed": "Changed figures, saved:" if saved else "Changed figures, not saved:",
        "kept": "Kept the figure on this site:",
        "finalized": "In a finalized year, not saved:",
        "unclear": "Could not pair with one record, not saved:",
        "missing": "On this site and not in the file:",
    }
    for name, heading in headings.items():
        entries = comparison.entries(name)
        if not entries:
            continue
        stdout.write(f"  {heading}")
        for item in entries[:LINES_PER_LIST]:
            stdout.write(_comparison_line(item))
        if len(entries) > LINES_PER_LIST:
            stdout.write(f"    and {len(entries) - LINES_PER_LIST} more")


def finish(comparison):
    """End the command with the comparison's exit code (1 or 3), saying what was saved."""
    code = comparison.exit_code()
    if not code:
        return
    would = "would be saved" if comparison.dry_run else "saved"
    if code == 1:
        refused = len(comparison.refused) + len(comparison.unclear)
        message = (
            f"{count(refused, 'row was', 'rows were')} refused or unclear. "
            f"New records {would}: {comparison.new}. Changes saved: {comparison.changes_saved}."
        )
    else:
        message = (
            f"{count(comparison.waiting, 'changed figure was', 'changed figures were')} not saved. "
            f"New records {would}: {comparison.new}. Run again with --accept-changes "
            "to save the changed figures."
        )
    raise CommandError(message, returncode=code)


def count(n, singular, plural):
    """``n`` and its word: ``1 row``, ``2 rows`` (rows 28 and 29)."""
    return f"{n} {singular if n == 1 else plural}"
