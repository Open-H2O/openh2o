# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import zones from a map file: the Zones page's Import zones, as a command.

    manage.py import_zones gsa-boundaries.geojson --name-column GSA_Name --zone-type management_area

Runs the page's own functions (``geography/zone_import.py``), so it makes the zones the
page would. It prints the preview's lines, then the result line the page shows. A
zone on file is never changed, so the command takes no ``--accept-changes``.
"""
import os

from django.core.files import File
from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from geography import zone_import
from geography.models import Zone


class Command(import_commands.ComparingImportCommand):
    import_name = "zones"
    loads = "Zone outlines"
    help = "Import zones from a map file, one zone for each name in it."
    file_argument = "path"
    takes_accept_changes = False
    takes_column_matches = False
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )

    def add_import_arguments(self, parser):
        parser.add_argument("--name-column", default="")
        parser.add_argument(
            "--zone-type", required=True, choices=[value for value, _ in Zone.ZONE_TYPE_CHOICES]
        )

    def import_file(self, options):
        path = options["path"]
        try:
            with open(path, "rb") as handle:
                read = zone_import.read_file(File(handle, name=os.path.basename(path)))
        except (ImportError, OSError) as exc:
            raise CommandError(str(exc))
        name_column = options["name_column"] or zone_import.guess_name_column(read["columns"])
        if name_column not in read["columns"]:
            raise CommandError(f"{name_column}: {', '.join(read['columns'])}")
        # A dry run stops where the real run would.
        if zone_import.site_boundary_row() is None:
            raise CommandError(zone_import.NO_BOUNDARY_MESSAGE)
        plan = zone_import.plan_zones(
            read["features"], name_column, options["zone_type"],
            file_name=os.path.basename(path), dry_run=False,
        )
        comparison = plan["comparison"]
        for count, what, action in zone_import.preview_lines(plan):
            self.stdout.write(f"{count:,} {what}: {action}")
        for name, count in plan["shared"]:
            self.stdout.write(zone_import.shared_sentence(name, count))
        dry_run = options["dry_run"]
        try:
            with rolled_back(dry_run):
                comparison.new = zone_import.write_zones(plan, options["zone_type"])
        except ImportError as exc:
            raise CommandError(str(exc))
        comparison.dry_run = dry_run
        import_commands.write_comparison(
            self.stdout, comparison, names=("kept", "unclear")
        )
        if dry_run:
            self.stdout.write("Dry run: OpenH2O did not save anything.")
            return comparison
        self.stdout.write(zone_import.result_sentence(comparison.new, plan["left_out"]))
        return comparison
