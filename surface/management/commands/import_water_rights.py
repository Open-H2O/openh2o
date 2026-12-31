# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import water rights from a CSV file, through the Water Rights Import screen's code.

    python manage.py import_water_rights FILE [--column FIELD=COLUMN ...] [--dry-run]

The screen's worker calls ``surface.importer.import_rights``; so does this. A
right already on file is compared with the row, and a changed value is saved only
with ``--accept-changes``.
"""
import os

from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from surface import importer


class Command(import_commands.ComparingImportCommand):
    import_name = "water_rights"
    loads = "Water rights"
    file_argument = "file"
    file_help = "The path of the CSV file inside the container."
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )
    accept_changes_help = (
        "Save the values that differ from the water rights on file. The command saves new "
        "rights and only lists the differences when run without this option."
    )
    help = (
        "Import water rights from the CSV list of water rights that eWRIMS exports. "
        "The Water Rights Import screen reads the same file."
    )

    def headings_read(self, columns, options):
        fields = [field for field, _label in importer.import_fields()]
        return import_commands.mapped_headings(
            importer.auto_map_columns, columns, options["column"], fields
        )

    def heading_names(self, options):
        return import_commands.alias_names(importer.RIGHT_FIELD_ALIASES)

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--column",
            action="append",
            default=[],
            help=(
                "Name the column that holds one of the values OpenH2O reads. "
                "Write OpenH2O's name for the value, an equals sign and the column name, "
                "such as net_acreage=ACRES. Give --column once for each value. "
                "A dry run lists OpenH2O's name for each value and the column "
                "the command reads for it."
            ),
        )

    def import_file(self, options):
        path = options["file"]
        dry_run = options["dry_run"]
        import_commands.require_file(path)

        try:
            with open(path, "rb") as handle:
                parsed = importer.parse_upload(handle, os.path.basename(path))
        except ImportError as exc:
            raise CommandError(str(exc))

        columns = parsed["columns"]
        fields = [field for field, _label in importer.import_fields()]
        mapping = importer.auto_map_columns(columns)
        overrides = import_commands.column_overrides(options["column"], fields)
        import_commands.check_columns(overrides, columns)
        mapping.update(overrides)

        if dry_run:
            self.stdout.write("[DRY RUN] The command does not save any record.")
        import_commands.write_columns(self.stdout, fields, mapping)

        with rolled_back(dry_run):
            outcome = importer.import_rights(
                parsed["rows"], mapping,
                accept_changes=options["accept_changes"], file_name=os.path.basename(path),
            )
        comparison = outcome["comparison"]
        comparison.dry_run = dry_run
        import_commands.write_rows(self.stdout, outcome["skipped"])
        import_commands.write_rows(self.stdout, outcome["noted"])
        import_commands.write_comparison(self.stdout, comparison)
        import_commands.write_unchanged(self.stdout, comparison)

        skipped = import_commands.count(
            len(outcome["skipped"]) + len(comparison.unclear), "row", "rows"
        )
        if dry_run:
            would = import_commands.count(
                comparison.new,
                "water right record",
                "water right records",
            )
            self.stdout.write(f"OpenH2O would create {would} and skip {skipped}.")
        else:
            made = import_commands.count(
                outcome["created"], "water right record", "water right records"
            )
            self.stdout.write(f"OpenH2O created {made} and skipped {skipped}.")

        if outcome["noted"]:
            n = len(outcome["noted"])
            if n == 1:
                self.stdout.write("1 row has a note.")
            else:
                self.stdout.write(f"{n} rows have a note.")
        return comparison
