# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import wells, points of diversion, storage ponds or recharge sites from a file.

    python manage.py import_infrastructure FILE --type TYPE [--column FIELD=COLUMN ...] [--dry-run]

The screen's worker calls ``infrastructure.importer.import_infrastructure``; so does this.
A record already on file is compared with the row, and a changed value is saved only
with ``--accept-changes``.
"""
import os

from django.core.files import File
from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from infrastructure import importer
from infrastructure.views import UNSUPPORTED_IMPORT_TYPE_MESSAGE, supported_add_types

NOUNS = {
    "well": ("well", "wells"),
    "diversion": ("point of diversion", "points of diversion"),
    "storage": ("storage pond", "storage ponds"),
    "recharge_site": ("recharge site", "recharge sites"),
}


class Command(import_commands.ComparingImportCommand):
    import_name = "infrastructure"
    loads = "Wells, diversions and recharge sites"
    file_argument = "file"
    file_help = "The path of the file inside the container."
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )
    accept_changes_help = (
        "Save the values that differ from the records on file. The command saves new "
        "records and only lists the differences when run without this option."
    )
    help = (
        "Import wells, points of diversion, storage ponds or recharge sites from a CSV file, "
        "a GeoJSON file, a zipped shapefile or a KML file. "
        "The Import screen reads the same files."
    )

    def headings_read(self, columns, options):
        infra_type = options["infra_type"]
        fields = [field for field, _label, _required in importer.import_fields(infra_type)]
        mapping = {
            **importer.auto_map_columns(columns, infra_type),
            **import_commands.column_overrides(options["column"], fields),
        }
        return importer.columns_read(mapping)

    def heading_names(self, options):
        return import_commands.alias_names(
            {f: n for f, n in importer.ALIASES[options["infra_type"]].items()}
        )

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--type",
            dest="infra_type",
            required=True,
            choices=list(NOUNS),
            help="The kind of record in the file: well, diversion, storage or recharge_site.",
        )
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
        infra_type = options["infra_type"]
        dry_run = options["dry_run"]
        import_commands.require_file(path)

        # The screen's own check for a type this deployment does not run.
        if infra_type not in supported_add_types():
            raise CommandError(UNSUPPORTED_IMPORT_TYPE_MESSAGE)

        try:
            with open(path, "rb") as handle:
                name = os.path.basename(path)
                parsed = importer.parse_upload(File(handle, name=name), name)
        except ImportError as exc:
            raise CommandError(str(exc))

        columns = parsed["columns"]
        fields = [field for field, _label, _required in importer.import_fields(infra_type)]
        mapping = importer.auto_map_columns(columns, infra_type)
        overrides = import_commands.column_overrides(options["column"], fields)
        import_commands.check_columns(overrides, columns)
        mapping.update(overrides)

        if dry_run:
            self.stdout.write("[DRY RUN] The command does not save any record.")
        import_commands.write_columns(self.stdout, fields, mapping)

        with rolled_back(dry_run):
            results, created, comparison = importer.import_infrastructure(
                parsed["rows"], mapping, infra_type,
                accept_changes=options["accept_changes"], file_name=os.path.basename(path),
            )
        comparison.dry_run = dry_run
        skipped = [
            {"index": r["index"], "errors": r["errors"]} for r in results if r["errors"]
        ]
        noted = [
            {"index": r["index"], "warnings": r["warnings"]}
            for r in results
            if r["warnings"] and not r["errors"]
        ]
        import_commands.write_rows(self.stdout, skipped)
        import_commands.write_rows(self.stdout, noted)
        import_commands.write_comparison(self.stdout, comparison)
        import_commands.write_unchanged(self.stdout, comparison)

        singular, plural = NOUNS[infra_type]
        skipped_text = import_commands.count(
            len(skipped) + len(comparison.unclear), "row", "rows"
        )
        if dry_run:
            would = import_commands.count(comparison.new, singular, plural)
            self.stdout.write(f"OpenH2O would create {would} and skip {skipped_text}.")
        else:
            made = import_commands.count(created, singular, plural)
            self.stdout.write(f"OpenH2O created {made} and skipped {skipped_text}.")
        return comparison
