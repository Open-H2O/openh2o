# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import water levels from a CSV file, through the Import water levels screen's code.

    python manage.py import_water_levels FILE [--column FIELD=COLUMN]
        [--dry-run] [--accept-changes] [--json]

``wells.water_level_import`` holds the rules.
"""
import os

from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from wells import water_level_import


class Command(import_commands.ComparingImportCommand):
    import_name = "water_levels"
    loads = "Water levels"
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )
    accept_changes_help = (
        "Save the changed levels as corrections. The command saves new levels and only lists "
        "the changed ones when run without this option."
    )
    help = (
        "Import water levels from a CSV file: DWR's groundwater level export or a field sheet. "
        "The Import water levels screen reads the same files."
    )

    def headings_read(self, columns, options):
        names = [name for name, _label in water_level_import.FIELDS]
        return import_commands.mapped_headings(
            water_level_import.auto_map, columns, options["column"], names
        )

    def heading_names(self, options):
        return import_commands.alias_names(water_level_import.ALIASES)

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--column", action="append", metavar="FIELD=COLUMN",
            help="Name the column of the file that holds a value: well, date, depth, reason, "
                 "method or notes. Repeat the option for each one.",
        )

    def import_file(self, options):
        path = options["file_path"]
        dry_run = options["dry_run"]
        names = [name for name, _label in water_level_import.FIELDS]
        overrides = import_commands.column_overrides(options["column"], names)
        import_commands.require_file(path)
        if not path.lower().endswith(".csv"):
            raise CommandError(
                "The command imports CSV files only. Save the file as CSV and run the command again."
            )
        try:
            with open(path, "rb") as handle:
                columns, rows = water_level_import.parse_csv(handle, os.path.basename(path))
        except UnicodeDecodeError:
            raise CommandError("OpenH2O cannot read the file, because it is not UTF-8 text.")
        except ImportError as exc:
            raise CommandError(str(exc))
        import_commands.check_columns(overrides, columns)
        mapping = {**water_level_import.auto_map(columns), **overrides}
        if water_level_import.mapping_refusal(mapping):
            raise CommandError(
                "The import needs a column for well and date, and one for depth or reason. "
                "Name each with --column FIELD=COLUMN."
            )

        if dry_run:
            self.stdout.write("[DRY RUN] The command does not save any record.")
        import_commands.write_columns(self.stdout, names, mapping)
        with rolled_back(dry_run):
            plan = water_level_import.import_levels(
                rows, mapping, file_name=os.path.basename(path),
                accept_changes=options["accept_changes"],
            )
        comparison = plan["comparison"]
        comparison.dry_run = dry_run
        for error in plan["errors"]:
            self.stdout.write(f"Row {error['line']}: {error['message']}")
        import_commands.write_comparison(self.stdout, comparison)
        import_commands.write_unchanged(self.stdout, comparison)
        verb = "would import" if dry_run else "imported"
        levels = import_commands.count(comparison.new, "water level", "water levels")
        self.stdout.write(f"OpenH2O {verb} {levels}.")
        return comparison
