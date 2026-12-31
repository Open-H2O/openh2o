# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import water accounts and their use areas from a CSV file: the Accounts page's
Import accounts, as a command.

    manage.py import_accounts accounts.csv --account-type farm_unit
    manage.py import_accounts accounts.csv --account-type farm_unit --column account_number=Acct

Runs the page's own functions (``accounting/account_import.py``), so it writes what the
page would. Columns are matched by their headings as on the page; ``--column
FIELD=HEADING`` names one that differs (fields: parcel_number, account_number,
account_name, contact_name, contact_email). It prints the preview's lines, then the
result line the page shows. A name, contact or email that differs on an account on
file is listed, and saved only with ``--accept-changes``.
"""
import os

from django.core.files import File
from django.core.management.base import CommandError

from accounting import account_import
from accounting.models import UNIT_KIND_CHOICES
from core import import_commands
from core.import_compare import rolled_back


class Command(import_commands.ComparingImportCommand):
    import_name = "accounts"
    loads = "Accounts and their use areas"
    help = "Import water accounts and the use areas in each from a CSV file."
    file_argument = "path"
    accept_changes_help = (
        "Save the names, contacts and emails that differ from the accounts on file. The "
        "command saves new accounts and only lists the differences when run without this "
        "option."
    )
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )

    def headings_read(self, columns, options):
        fields = [field for field, _, _ in account_import.FIELDS]
        return import_commands.mapped_headings(
            account_import.auto_map, columns, options["column"], fields
        )

    def heading_names(self, options):
        return import_commands.alias_names(account_import.HEADINGS)

    def add_import_arguments(self, parser):
        parser.add_argument("--account-type", required=True, choices=[value for value, _ in UNIT_KIND_CHOICES])
        parser.add_argument("--column", action="append", default=[])

    def import_file(self, options):
        path = options["path"]
        try:
            with open(path, "rb") as handle:
                read = account_import.read_file(File(handle, name=os.path.basename(path)))
        except (ImportError, OSError) as exc:
            raise CommandError(str(exc))
        mapping = account_import.auto_map(read["columns"])
        fields = {field for field, _, _ in account_import.FIELDS}
        for item in options["column"]:
            field, _, heading = item.partition("=")
            if field not in fields or heading not in read["columns"]:
                raise CommandError(f"--column {item}: {', '.join(sorted(fields))}; {', '.join(read['columns'])}")
            mapping[field] = heading
        plan = account_import.plan_accounts(
            read["rows"], mapping, file_name=os.path.basename(path),
            dry_run=False, accept_changes=options["accept_changes"],
        )
        comparison = plan["comparison"]
        for count, what, action in account_import.account_lines(plan):
            self.stdout.write(f"{count:,} {what}: {action}")
        if plan["bad_email"]:
            self.stdout.write(account_import.bad_email_sentence(plan))
        for count, what, action, items, _ in account_import.row_lines(plan):
            self.stdout.write(f"{count:,} {what}: {action}")
            for item in items:
                self.stdout.write(f"  {item}")
        try:
            with rolled_back(options["dry_run"]):
                made, assigned = account_import.import_accounts(plan, options["account_type"])
        except ImportError as exc:
            raise CommandError(str(exc))
        comparison.dry_run = options["dry_run"]
        import_commands.write_comparison(self.stdout, comparison, names=("changed",))
        if options["dry_run"]:
            self.stdout.write("Dry run: OpenH2O did not save anything.")
            return comparison
        self.stdout.write(account_import.result_sentence(made, assigned))
        if plan["left_out"]:
            self.stdout.write(account_import.left_out_sentence(plan["left_out"]))
        return comparison
