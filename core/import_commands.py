# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared pieces of the import commands.

Each helper says one thing the same way in every command that uses it. The words
a person reads in ``import_water_rights`` and ``import_infrastructure`` are
approved word for word by the maintainer.
"""
import io
import json
import os
import sys

from django.core.management.base import BaseCommand, CommandError, OutputWrapper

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


def mapped_headings(auto_map, columns, values, field_names):
    """The headings a ``{field: column}`` import reads: its own guess, then ``--column``."""
    return set({**auto_map(columns), **column_overrides(values, field_names)}.values())


def alias_names(table):
    """Every name in an import's own ``{field: names}`` table, in its order."""
    found = []
    for names in table.values():
        found.extend(sorted(names) if isinstance(names, (set, frozenset)) else names)
    return list(dict.fromkeys(found))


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


#: The endings of the files any import reads, so a failure can name the file.
FILE_ENDINGS = (".csv", ".tab", ".txt", ".geojson", ".json", ".kml", ".zip", ".shp", ".xlsx")


def _file_named_in(words):
    """The file a command line names, for the JSON of a command that did not start."""
    paths = [w.split("=", 1)[1] if w.startswith("--file=") else w for w in words]
    paths = [w for w in paths if not w.startswith("-") and "=" not in w]
    for path in paths:
        if path.lower().endswith(FILE_ENDINGS):
            return path
    return next((p for p in paths if os.path.splitext(p)[1]), "")


class ComparingImportCommand(BaseCommand):
    """An import command that says where every row of its file went.

    A subclass names ``import_name``, adds its own arguments in
    ``add_import_arguments`` and does the work in ``import_file``, which writes
    its report to ``self.stdout`` and returns the Comparison. This class adds
    ``--accept-changes`` and ``--json``, keeps everything but the one JSON object
    off stdout, and ends with the comparison's exit code. Under ``--json`` a
    whole-file failure, a wrong option included, prints one object too.

    A subclass that takes its file under another name sets ``file_argument`` and
    ``file_flags``. One that only lists changes, or saves them at once, sets
    ``takes_accept_changes`` to False; ``saves_at_once`` says which.
    """

    import_name = ""
    #: What the file holds, as the Saved imports page names it.
    loads = ""
    file_argument = "file_path"
    file_flags = None
    file_help = "Path to the CSV file."
    dry_run_help = "Validate and report only; write nothing."
    takes_accept_changes = True
    saves_at_once = False
    #: A saved import may rename the file's headings. False for a command that reads
    #: no delimited text.
    takes_column_matches = True
    #: How many of the file's first records may be the one holding the headings.
    heading_lines = 1
    #: The last run's Comparison, or None when the whole file failed.
    result_comparison = None
    accept_changes_help = (
        "Save the changed figures as corrections. The command saves new records and "
        "only lists changed figures when run without this option."
    )

    def headings_read(self, columns, options):
        """Which of a CSV file's headings this import reads its values from.

        Every command that takes column matches answers with its import's own
        matching code.
        """
        raise NotImplementedError

    def headings_taken(self, columns, options, data):
        """:meth:`headings_read` for this file, ``data`` being its bytes.

        An import whose rows choose between columns looks at them; the others
        answer from the headings.
        """
        return self.headings_read(columns, options)

    def heading_names(self, options):
        """The headings the import reads, for a person to choose from."""
        raise NotImplementedError

    def could_read(self, heading, options):
        """Whether any file could have its values read from ``heading``."""
        return heading in self.headings_read([heading], options)

    def add_arguments(self, parser):
        if self.file_flags:
            parser.add_argument(
                *self.file_flags, dest=self.file_argument, required=True, help=self.file_help
            )
        else:
            parser.add_argument(self.file_argument, type=str, help=self.file_help)
        parser.add_argument("--dry-run", action="store_true", help=self.dry_run_help)
        self.add_import_arguments(parser)
        if self.takes_accept_changes:
            parser.add_argument(
                "--accept-changes", action="store_true", help=self.accept_changes_help
            )
        parser.add_argument(
            "--json", action="store_true",
            help="Print one JSON object and nothing else on standard output. It has a count for "
             "each kind of row and lists the changes and the rows not saved.",
        )

    def add_import_arguments(self, parser):
        raise NotImplementedError

    def import_file(self, options):
        raise NotImplementedError

    def _write_failure(self, stdout, file_path, message):
        stdout.write(json.dumps({
            "import": self.import_name,
            "file": os.path.basename(file_path),
            "error": message,
        }))

    def create_parser(self, prog_name, subcommand, **kwargs):
        """A wrong option is refused before ``handle`` runs, so it is answered here."""
        parser = super().create_parser(prog_name, subcommand, **kwargs)
        read = parser.parse_args

        def parse_args(args=None, namespace=None):
            words = [str(word) for word in args or []]
            if "--json" not in words:
                return read(args, namespace)
            command_line = parser.called_from_command_line
            parser.called_from_command_line = False  # raise, not print and leave
            try:
                return read(args, namespace)
            except CommandError as exc:
                file_path = _file_named_in(words)
                self._write_failure(self.stdout, file_path, str(exc))
                if not command_line:
                    raise
                self.stderr.write(f"CommandError: {exc}")
                sys.exit(1)
            finally:
                parser.called_from_command_line = command_line

        parser.parse_args = parse_args
        return parser

    def handle(self, *args, **options):
        report = self.stdout
        self.result_comparison = None
        if not self.takes_accept_changes:
            options["accept_changes"] = self.saves_at_once
        if options["json"]:
            self.stdout = OutputWrapper(io.StringIO())
        try:
            comparison = self.import_file(options)
        except Exception as exc:
            if not options["json"]:
                raise
            known = isinstance(exc, CommandError)
            message = str(exc) if known else f"{type(exc).__name__}: {exc}"
            self._write_failure(report, options[self.file_argument], message)
            if known:
                raise
            raise CommandError(message) from exc
        self.result_comparison = comparison
        if options["json"]:
            report.write(json.dumps(comparison.as_json()))
        finish(comparison)


def write_comparison(stdout, comparison, names=None, *, notes=True):
    """The changed, kept, finalized, unclear and missing lines, capped a list,
    then the records not saved and the notes the command has not printed.

    ``names`` limits the first lists, for a command that prints the others itself.
    ``notes`` False leaves the notes to the command.
    """
    saved = comparison.changes_saved
    lists = comparison.lists
    headings = {
        "changed": (
            "Changes that would be saved:" if saved and comparison.dry_run
            else "Changes saved:" if saved
            else "Values that differ from the records on file:"
        ),
        "kept": "Values OpenH2O keeps as they are:",
        "unclear": "Rows OpenH2O could not match to one record:",
        "missing": "Records on file that no row matches:",
    } if lists else {
        "changed": (
            "Changed figures that would be saved as corrections:" if saved and comparison.dry_run
            else "Changed figures saved as corrections:" if saved
            else "Figures that differ from the records on file:"
        ),
        "kept": "Figures OpenH2O keeps as they are:",
        "finalized": "Rows in a finalized water year:",
        "unclear": "Rows OpenH2O could not match to one record:",
        "missing": "Records on file that no row matches:",
    }
    if comparison.check:
        kept_back = comparison.checks_saved < len(comparison.check)
        headings = {
            "changed": headings.pop("changed"),
            "check": comparison.check_headings[
                0 if kept_back else 1 if comparison.dry_run else 2
            ],
            **headings,
        }
    for name, heading in headings.items():
        if names is not None and name not in names:
            continue
        # A list record's sides print in words, so the unplain entries are read.
        entries = (
            [c.as_entry() for c in comparison.changed] if name == "changed" and lists
            else getattr(comparison, name) if lists
            else comparison.entries(name)
        )
        _write_list(stdout, heading, entries, _comparison_line)
    _write_list(
        stdout, "Readings with no serial number, given to the well's current meter:",
        comparison.no_serial or [], _serial_line,
    )
    _write_list(stdout, "Records OpenH2O did not save:", comparison.not_saved, _reason_line)
    if notes:
        _write_list(stdout, "Notes on rows:", comparison.unlisted_notes, _reason_line)


def _write_list(stdout, heading, entries, line):
    if not entries:
        return
    stdout.write(f"  {heading}")
    for item in entries[:LINES_PER_LIST]:
        stdout.write(line(item))
    if len(entries) > LINES_PER_LIST:
        stdout.write(f"    and {len(entries) - LINES_PER_LIST} more")


def _serial_line(item):
    return f"    Row {item['rows'][0]}: {item['record']}; {item['new']['current_value']}"


def _reason_line(item):
    record = item.get("record")
    text = f"{record}; {item['reason']}" if record else item["reason"]
    rows = ", ".join(str(n) for n in item["rows"])
    return f"    Row {rows}: {text}" if rows else f"    {text}"


def _comparison_line(item):
    rows = ", ".join(str(n) for n in item["rows"])
    parts = [item["record"]]
    sides = " -> ".join(
        item.get(f"{side}_text") or ", ".join(f"{name} {value}" for name, value in item[side].items())
        for side in ("old", "new")
        if item[side]
    )
    if sides:
        parts.append(sides)
    if item["reason"]:
        parts.append(item["reason"])
    text = "; ".join(parts)
    return f"    Row {rows}: {text}" if rows else f"    {text}"


def write_unchanged(stdout, comparison):
    """The line for the rows whose record on file already holds what they say."""
    n = comparison.unchanged
    if n:
        stdout.write(
            "1 row is already on file and unchanged." if n == 1
            else f"{n} rows are already on file and unchanged."
        )


def finish(comparison):
    """End the command with the comparison's exit code (1 or 3), saying what was saved."""
    code = comparison.exit_code()
    if not code:
        return
    saved = "Would save" if comparison.dry_run else "Saved"
    new = count(comparison.new, "new record", "new records")
    one, many = (
        ("changed record", "changed records") if comparison.lists
        else ("changed figure", "changed figures")
    )
    changes = len(comparison.changed) - comparison.changes_saved
    odd = len(comparison.check) - comparison.checks_saved
    listed = [count(changes, one, many)] if changes else []
    if odd:
        listed.append(count(odd, *comparison.check_noun))
    if code == 1:
        # A refused month holds several rows of the file in one entry.
        refused = sum(
            max(len(item["rows"]), 1) for item in comparison.refused + comparison.unclear
        )
        changed = count(comparison.changes_saved, one, many)
        message = (
            f"{count(refused, 'row not saved because it has', 'rows not saved because they have')} "
            f"errors or could not be matched. {saved} {new} and {changed}."
        )
        if listed:
            message += f" {' and '.join(listed)} waiting."
    else:
        if comparison.lists or odd:
            them = "it" if comparison.waiting == 1 else "them"
        else:
            them = "it as a correction" if comparison.waiting == 1 else "them as corrections"
        message = (
            f"{' and '.join(listed)} waiting; "
            f"{saved.lower()} {new}. Run the command again with --accept-changes to save "
            f"{them}; records already saved are left as they are."
        )
    raise CommandError(message, returncode=code)


def count(n, singular, plural):
    """``n`` and its word: ``1 row``, ``2 rows`` (rows 28 and 29)."""
    return f"{n} {singular if n == 1 else plural}"
