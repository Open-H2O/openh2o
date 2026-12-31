# SPDX-License-Identifier: AGPL-3.0-or-later
"""Save how one file is loaded, change it or remove it.

    python manage.py save_import NAME --command import_x [--location TEXT]
        [--how-to-get TEXT] [--column THEIRS=FILE] [--option KEY=VALUE]
    python manage.py save_import NAME --remove

``load_saved_import NAME FILE`` follows what is saved. A part left out of a
change stays as it was.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core import saved_imports
from core.models import SavedImport


class Command(BaseCommand):
    help = "Save how one file is loaded, so the next load follows it."

    def create_parser(self, prog_name, subcommand, **kwargs):
        """A word argparse does not know is never printed back: it may hold a password."""
        parser = super().create_parser(prog_name, subcommand, **kwargs)
        report = parser.error

        def error(message):
            if message.startswith(("unrecognized arguments", "ambiguous option")):
                message = "The command does not know one of the words. See --help."
            report(message)

        parser.error = error
        return parser

    def add_arguments(self, parser):
        parser.add_argument("name", help="What the saved import is called.")
        parser.add_argument(
            "--command", dest="import_command",
            help="The import command that reads the file, such as import_wells.",
        )
        parser.add_argument("--location", help="Where the file lives.")
        parser.add_argument(
            "--how-to-get", help="How to fetch the file and prepare it.",
        )
        parser.add_argument(
            "--column", action="append", metavar="THEIRS=FILE",
            help="The heading the import reads, an equals sign and the file's heading, for a "
                 "CSV file. Repeat the option for each one.",
        )
        parser.add_argument(
            "--option", action="append", metavar="KEY=VALUE",
            help="An option of the import command, without its dashes, such as unit=gallons. "
                 "Repeat the option for each one.",
        )
        parser.add_argument("--remove", action="store_true", help="Remove the saved import.")

    def handle(self, *args, **options):
        name = options["name"].strip()
        with transaction.atomic():
            record = SavedImport.objects.select_for_update().filter(name=name).first()
            if options["remove"]:
                if record is None:
                    saved_imports.saved(name)
                record.delete()
                self.stdout.write("The saved import is removed.")
                return
            if record is None:
                if not options["import_command"]:
                    raise CommandError("A new saved import needs --command.")
                record = SavedImport(name=name)
            if not name or len(name) > SavedImport._meta.get_field("name").max_length:
                raise CommandError("Give a name of 1 to 100 characters.")
            if options["import_command"]:
                record.command = options["import_command"].strip()
            if options["location"] is not None:
                record.location = options["location"].strip()
            if options["how_to_get"] is not None:
                record.how_to_get = options["how_to_get"].strip()
            # Secrets first, so no later refusal is about a value that holds one.
            saved_imports.refuse_secrets(
                [("value of an option", word) for word in options["option"] or []]
                + [("column match", word) for word in options["column"] or []]
            )
            if options["column"] is not None:
                record.columns = saved_imports.read_columns(options["column"])
            if options["option"] is not None:
                record.options = saved_imports.read_options(record.command, options["option"])
            saved_imports.check_record(record)
            record.save()
        saved_imports.write_record(self.stdout, record)
