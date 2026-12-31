# SPDX-License-Identifier: AGPL-3.0-or-later
"""Management command that imports DiversionRecord rows from a CSV file.

An operator (or the AI operator) runs this to bulk-load a year of
the state's own Water Use Reported figures, or a ditch tender's own book,
against a point of diversion. The rules -- layout recognition, unit
conversions, the USE-type rule, dedup -- live in ``surface.diversion_import``,
shared with the web upload (``/surface/diversion/import/``) so a file behaves
identically through either door.

A month already on file with a different figure is listed, and saved as a
correction only with --accept-changes. The exit code is 0 when every row is on
file or deliberately left, 1 when some rows were refused (the good ones are
saved) and 3 when changed figures wait.
"""
import csv
import io
import os

from django.core.management.base import CommandError

from core.import_commands import ComparingImportCommand, write_comparison
from surface import diversion_import
from surface.diversion_import import import_diversion_rows, parse_csv
from surface.models import DiversionRecord, PointOfDiversion

#: The key `surface.diversion_import` files records under when no water year covers them.
NO_WATER_YEAR = "No water year assigned"


class Command(ComparingImportCommand):
    import_name = "diversions"
    loads = "Diversion volumes"
    help = "Import diversion records (the state's Water Use Reported layout or a ditch tender's book) from a CSV file."

    def headings_read(self, columns, options):
        return diversion_import.headings_read(columns)

    def headings_taken(self, columns, options, data):
        try:
            _columns, rows = diversion_import.parse_csv(io.BytesIO(data))
        except (ImportError, UnicodeDecodeError, csv.Error):
            rows = []  # The import refuses the file itself.
        return diversion_import.headings_read(columns, rows)

    def heading_names(self, options):
        return diversion_import.heading_names()

    def could_read(self, heading, options):
        return heading.strip().lower() in self.heading_names(options)

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--point", type=int, default=None,
            help="Point of diversion pk to use for a row that has no other "
                 "way to resolve one (the whole-file point).",
        )
        parser.add_argument(
            "--method", type=str, default="",
            choices=[""] + [code for code, _label in DiversionRecord.METHOD_CHOICES],
            help="Method for every created record (blank = not stated).",
        )
        parser.add_argument(
            "--data-state", type=str, default="provisional",
            help="Data state for every created record (default: provisional).",
        )
        parser.add_argument(
            "--use-rule", type=str, default=None, choices=["drop", "returned", "as_direct"],
            help="What a USE row in this file means (drop, returned, or as_direct); "
                 "defaults to the deployment's remembered SiteConfig setting.",
        )

    def import_file(self, options):
        file_path = options["file_path"]
        dry_run = options["dry_run"]
        method = options["method"]
        data_state = options["data_state"]
        use_rule = options["use_rule"]

        if not os.path.exists(file_path):
            # A bare path only ever resolves inside the container --
            # every prior importer's docs learned this the hard way. Named
            # here so a CommandError alone is never the whole story again.
            raise CommandError(
                f"File not found: {file_path}\n"
                "The web container has no bind mount to your host filesystem. "
                "Copy the file in first: "
                f"docker compose cp {file_path} web:/tmp/, then re-run this "
                "command with the /tmp/ path inside the container."
            )

        whole_file_point = None
        if options["point"] is not None:
            try:
                whole_file_point = PointOfDiversion.objects.get(pk=options["point"])
            except PointOfDiversion.DoesNotExist:
                raise CommandError(f"No point of diversion with pk {options['point']}.")

        if dry_run:
            self.stdout.write(self.style.WARNING("[DRY RUN] No records will be written."))

        with open(file_path, newline="", encoding="utf-8-sig") as f:
            try:
                columns, rows = parse_csv(f, file_path)
            except ImportError as exc:
                raise CommandError(str(exc))

        try:
            result = import_diversion_rows(
                columns, rows,
                whole_file_point=whole_file_point,
                method=method,
                data_state=data_state,
                dry_run=dry_run,
                use_rule=use_rule,
                accept_changes=options["accept_changes"],
                file_name=os.path.basename(file_path),
            )
        except ImportError as exc:
            raise CommandError(str(exc))

        action = "Would create" if dry_run else "Created"
        self.stdout.write(f"Layout recognised: {result['layout']}")
        self.stdout.write(result["rule_sentence"])
        self.stdout.write(
            self.style.SUCCESS(
                f"{action} {result['created']} record(s), "
                f"{result['skipped_duplicates']} skipped as duplicates, "
                f"{len(result['errors'])} row(s) with errors, "
                f"{len(result['unresolved_rows'])} row(s) unresolved"
            )
        )
        comparison = result["comparison"]
        write_comparison(self.stdout, comparison)
        not_in_a_water_year = result["periods_attached"].get(NO_WATER_YEAR, 0)
        if not dry_run and not_in_a_water_year:
            self.stdout.write(
                self.style.WARNING(
                    f"{not_in_a_water_year} record(s) are not in a water year yet. "
                    "Create each water year that covers their months with "
                    "create_water_year. OpenH2O then attaches them."
                )
            )
        if result["use_rows_present"]:
            self.stdout.write(
                f"  {result['use_rows_present']} USE row(s) in this file; "
                f"rule applied: {result['settings']['diversion_use_type_rule']}"
            )
        if result["use_rows_dropped"]:
            self.stdout.write(
                f"  {result['use_rows_dropped']} USE row(s) dropped "
                "(diversion_use_type_rule = drop)"
            )
        for row in result["combined_rows"]:
            self.stdout.write(
                f"  {row['point']} {row['month']} {row['diversion_type']}: "
                f"{row['row_count']} rows combined into one month "
                f"(source rows {row['rows']})"
            )
        for conv in result["conversions"]:
            self.stdout.write(
                f"  Row {conv['line']}: {conv['from']} -> {conv['to']} "
                f"({conv['factor']}) = {conv['value']}"
            )
        for row in result["unresolved_rows"]:
            self.stdout.write(self.style.WARNING(f"  Row {row['line']}: {row['reason']}"))
        for err in result["errors"]:
            self.stdout.write(self.style.ERROR(f"  Row {err['line']}: {err['message']}"))
        for period_name, count in result["periods_attached"].items():
            if period_name == NO_WATER_YEAR:
                continue
            self.stdout.write(f"  {count} record(s) attached to '{period_name}'")
        return comparison
