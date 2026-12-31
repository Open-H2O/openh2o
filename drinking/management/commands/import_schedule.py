# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import the state's sampling schedule through the Import the state's schedule screen's code.

    python manage.py import_schedule FILE [--dry-run] [--pwsid PWSID]

The screen's preview and its worker call ``drinking.schedule_import.import_schedule_rows``;
so does this.
"""
import os

from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import Comparison, ListChange, entry, rolled_back
from drinking import schedule_import
from drinking.models import WaterSystem
from drinking.schedule_file import read_schedule_file

#: The plan's field names: the name kept in the JSON and the words beside it.
_FIELDS = {"Frequency": "frequency", "Last done": "last_done", "Next due": "next_due"}
WORDS = {name: (words.lower(), "") for words, name in _FIELDS.items()}


def _comparison(plan, file_name, dry_run):
    """Where every row of the file went, as the other imports report it."""
    comparison = Comparison(
        "schedule", file_name, dry_run=dry_run, accept_changes=True, lists=True
    )
    comparison.new = plan["added"]
    comparison.unchanged = plan["unchanged"]
    comparison.repeated = plan["repeats"]
    for item in plan["changed"]:
        row = item["existing"]
        change = ListChange(
            [item["item"]["line"]], f"{row.label} at {schedule_import.point_text(row)}", row,
            {_FIELDS[field]: old for field, old, _new in item["changes"]},
            {_FIELDS[field]: new for field, _old, new in item["changes"]},
            words=WORDS,
        )
        change.saved = True
        comparison.changed.append(change)
    comparison.changes_saved = len(comparison.changed)
    for error in plan["errors"]:
        lines = comparison.unclear if error.get("unclear") else comparison.refused
        lines.append(entry([error["line"]], reason=" ".join(error["messages"])))
    comparison.missing = [
        entry(record=f"{row.label} at {schedule_import.point_text(row)}")
        for row in plan["left_out"]
    ]
    return comparison


class Command(import_commands.ComparingImportCommand):
    import_name = "schedule"
    loads = "Sampling schedule"
    file_argument = "file"
    file_help = "Path to the Excel (.xlsx) or CSV file inside the container."
    dry_run_help = (
        "List what the import would add and change. "
        "The command does not save any row during a dry run."
    )
    takes_accept_changes = False
    saves_at_once = True
    #: The state's schedule may put titles above its headings.
    heading_lines = 20
    help = (
        "Import the state's sampling schedule from its Last and Next Sample "
        "Report. The import screen at /drinking/schedule/import/ does the same import. "
        "Each row names a sampling point by its PS Code, and a row whose PS Code is not"
        " in OpenH2O is skipped. Only the frequency, Last done and Next due change for "
        "a row already on the schedule. The command saves at once. With --dry-run it "
        "lists each change, counts the rows it would add and saves nothing."
    )

    def headings_read(self, columns, options):
        return schedule_import.headings_read(columns)

    def heading_names(self, options):
        return schedule_import.heading_names()

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--pwsid",
            default=None,
            help=(
                "The water system's PWSID. Leave it out when the site keeps "
                "one water system."
            ),
        )

    def import_file(self, options):
        path = options["file"]
        dry_run = options["dry_run"]
        import_commands.require_file(path)

        if options["pwsid"]:
            try:
                system = WaterSystem.objects.get(pwsid=options["pwsid"])
            except WaterSystem.DoesNotExist:
                raise CommandError(f"No water system with PWSID {options['pwsid']!r}.")
        else:
            systems = WaterSystem.objects.count()
            if systems != 1:
                raise CommandError(
                    f"This deployment carries {systems} water system(s); pass "
                    "--pwsid to say which one."
                )
            system = WaterSystem.objects.get()

        try:
            with open(path, "rb") as handle:
                schedule_file = read_schedule_file(handle, path)
            with rolled_back(dry_run):
                plan = schedule_import.import_schedule_rows(schedule_file, system=system)
        except ImportError as exc:
            raise CommandError(str(exc))

        # write_rows adds 2 to an index counted from the row below the headings;
        # the reader has the spreadsheet's own row number already.
        import_commands.write_rows(
            self.stdout,
            [{"index": e["line"] - 2, "errors": e["messages"]} for e in plan["errors"]],
        )
        for found in plan["changed"]:
            item, row = found["item"], found["existing"]
            for field, old, new in found["changes"]:
                self.stdout.write(
                    f"Row {item['line']}: {row.label} at "
                    f"{schedule_import.point_text(row)}. {field}: {old} to {new}."
                )
        for row in plan["left_out"]:
            self.stdout.write(
                f"Not in this file: {row.label} at {schedule_import.point_text(row)}. "
                "OpenH2O leaves it as it is."
            )
        if plan["unchanged"]:
            self.stdout.write(
                f"{import_commands.count(plan['unchanged'], 'row', 'rows')} "
                + ("is" if plan["unchanged"] == 1 else "are")
                + " already on the schedule with the same frequency and dates."
            )

        added = import_commands.count(plan["added"], "row", "rows")
        changed = import_commands.count(plan["changed_count"], "row", "rows")
        if dry_run:
            self.stdout.write(
                f"OpenH2O would add {added} to the schedule and change {changed}."
            )
        else:
            skipped = import_commands.count(plan["error_row_count"], "row", "rows")
            self.stdout.write(
                f"OpenH2O added {added} to the schedule, changed {changed} and "
                f"skipped {skipped} with errors."
            )
        return _comparison(plan, os.path.basename(path), dry_run)
