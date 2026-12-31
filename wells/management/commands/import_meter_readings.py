# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import meter readings from a CSV file, one row a reading.

    python manage.py import_meter_readings FILE [--unit UNIT] [--column FIELD=COLUMN]
        [--dry-run] [--accept-changes] [--json]

``wells.meter_reading_import`` holds the rules.
"""
import os

from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from wells import meter_reading_import


class Command(import_commands.ComparingImportCommand):
    import_name = "meter_readings"
    loads = "Meter readings"
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )
    accept_changes_help = (
        "Save the changed figures as corrections, and save the readings that look too high. The command saves "
        "the other new readings and only lists these when run without this option."
    )
    help = (
        "Import meter readings from a CSV file, one row a reading: well, meter serial number, "
        "date, reading, and optionally estimated and notes."
    )

    def headings_read(self, columns, options):
        names = [name for name, _label in meter_reading_import.FIELDS]
        return import_commands.mapped_headings(
            meter_reading_import.auto_map, columns, options["column"], names
        )

    def heading_names(self, options):
        return import_commands.alias_names(meter_reading_import.ALIASES)

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--unit", choices=meter_reading_import.UNITS, default="",
            help="The unit a meter reads in, needed when the file adds a meter.",
        )
        parser.add_argument(
            "--column", action="append", metavar="FIELD=COLUMN",
            help="Name the column of the file that holds a value: well, meter, date, reading, "
                 "estimated or notes. Repeat the option for each one.",
        )

    def import_file(self, options):
        path = options["file_path"]
        dry_run = options["dry_run"]
        names = [name for name, _label in meter_reading_import.FIELDS]
        overrides = import_commands.column_overrides(options["column"], names)
        import_commands.require_file(path)
        if not path.lower().endswith(".csv"):
            raise CommandError(
                "The command imports CSV files only. Save the file as CSV and run the command again."
            )
        try:
            with open(path, "rb") as handle:
                columns, rows = meter_reading_import.parse_csv(handle, os.path.basename(path))
        except UnicodeDecodeError:
            raise CommandError("OpenH2O cannot read the file, because it is not UTF-8 text.")
        except ImportError as exc:
            raise CommandError(str(exc))
        import_commands.check_columns(overrides, columns)
        mapping = {**meter_reading_import.auto_map(columns), **overrides}
        if meter_reading_import.mapping_refusal(mapping):
            raise CommandError(
                "The import needs a column for well, date and reading. Name each with "
                "--column FIELD=COLUMN."
            )

        if dry_run:
            self.stdout.write("[DRY RUN] The command does not save any record.")
        import_commands.write_columns(self.stdout, names, mapping)
        with rolled_back(dry_run):
            comparison, errors, sentence = meter_reading_import.import_readings(
                rows, mapping, unit=options["unit"], file_name=os.path.basename(path),
                accept_changes=options["accept_changes"], dry_run=dry_run,
            )
        for error in errors:
            self.stdout.write(f"Row {error['line']}: {error['message']}")
        import_commands.write_comparison(self.stdout, comparison)
        import_commands.write_unchanged(self.stdout, comparison)
        verb = "would import" if dry_run else "imported"
        readings = import_commands.count(comparison.new, "meter reading", "meter readings")
        self.stdout.write(f"OpenH2O {verb} {readings}.")
        if sentence:
            self.stdout.write(sentence)
        return comparison
