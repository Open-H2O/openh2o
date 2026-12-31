# SPDX-License-Identifier: AGPL-3.0-or-later
"""Load a file the way a saved import says, or list the saved imports.

    python manage.py load_saved_import NAME FILE [--dry-run] [--accept-changes] [--json]
    python manage.py load_saved_import [--json]

It prints and ends as the saved import command does.
"""
import json

from django.core.management.base import BaseCommand, CommandError

from core import saved_imports
from core.models import SavedImport


class Command(BaseCommand):
    help = (
        "Load a file the way a saved import says. With no name, list the saved imports."
    )

    def add_arguments(self, parser):
        parser.add_argument("name", nargs="?", help="The saved import.")
        parser.add_argument("file", nargs="?", help="The path of the file inside the container.")
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Report what the load would do. No record is saved.",
        )
        parser.add_argument(
            "--accept-changes", action="store_true",
            help="Save the changed figures, as the import command does with this option.",
        )
        parser.add_argument(
            "--json", action="store_true",
            help="Print one JSON object and nothing else on standard output.",
        )

    def handle(self, *args, **options):
        if options["name"] is None:
            self._list(options["json"])
            return
        try:
            record = saved_imports.saved(options["name"])
            if options["file"] is None:
                raise CommandError("Name the file to load after the saved import.")
        except CommandError as exc:
            if options["json"]:
                self.stdout.write(json.dumps({"error": str(exc)}))
            raise
        saved_imports.load(
            record, options["file"], dry_run=options["dry_run"],
            accept_changes=options["accept_changes"], as_json=options["json"],
            stdout=self.stdout._out,
        )

    def _list(self, as_json):
        records = SavedImport.objects.order_by("name")
        if as_json:
            self.stdout.write(json.dumps(
                {"saved_imports": [saved_imports.as_dict(record) for record in records]}
            ))
            return
        if not records:
            self.stdout.write("There are no saved imports.")
        for record in records:
            saved_imports.write_record(self.stdout, record)
