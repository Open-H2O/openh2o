# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import flood recharge records from a JSON file.

    python manage.py import_flood_recharge FILE [--dry-run] [--accept-changes] [--json]

``recharge.flood_import`` holds the rules.
"""
import os

from django.core.management.base import CommandError

from core import import_commands
from core.import_compare import rolled_back
from recharge import flood_import


def _counted(counts):
    """``1 flood recharge record, 2 points and 1 estimate``, or "" when all are zero."""
    parts = [
        import_commands.count(n, *flood_import.KIND_WORDS[kind])
        for kind, n in counts.items() if n
    ]
    if len(parts) < 2:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


class Command(import_commands.ComparingImportCommand):
    takes_column_matches = False
    import_name = "flood_recharge"
    loads = "Flood diversion records"
    file_argument = "file"
    file_help = "The path of the JSON file inside the container."
    dry_run_help = (
        "Report what the import would do. "
        "The command does not save any record during a dry run."
    )
    accept_changes_help = (
        "Save the values that differ from the flood recharge records on file. The command "
        "saves new records and only lists the differences when run without this option."
    )
    help = (
        "Import flood recharge records, with their points of diversion, APNs and estimates, "
        "from a JSON file. The command does not record sent times or files."
    )

    def add_import_arguments(self, parser):
        pass

    def import_file(self, options):
        path = options["file"]
        dry_run = options["dry_run"]
        import_commands.require_file(path)
        try:
            with open(path, encoding="utf-8-sig") as handle:
                records, extra_keys = flood_import.read_file(handle.read())
        except UnicodeDecodeError:
            raise CommandError("OpenH2O cannot read the file, because it is not UTF-8 text.")
        except ValueError as exc:
            raise CommandError(str(exc))

        if dry_run:
            self.stdout.write("[DRY RUN] The command does not save any record.")
        with rolled_back(dry_run):
            comparison, made, same = flood_import.import_flood_records(
                records, extra_keys, file_name=os.path.basename(path),
                accept_changes=options["accept_changes"],
            )
        comparison.dry_run = dry_run
        import_commands.write_comparison(self.stdout, comparison)
        if _counted(same):
            self.stdout.write(f"Already on file and unchanged: {_counted(same)}.")
        verb = "would create" if dry_run else "created"
        self.stdout.write(f"OpenH2O {verb} {_counted(made) or 'no new record'}.")
        return comparison
