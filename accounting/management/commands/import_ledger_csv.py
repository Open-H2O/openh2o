# SPDX-License-Identifier: AGPL-3.0-or-later
"""Management command that imports ParcelLedger rows from a CSV file.

An operator runs it to bulk-load supply and use entries against existing
parcels; it validates each row, supports a ``--dry-run`` preview, refuses to
write into a finalized (state-filed) reporting period, and is idempotent so
re-importing the same CSV writes nothing. A figure the file revises is listed,
and saved as a correction only with --accept-changes. The exit code is 0 when
every row is on file or deliberately left, 1 when some rows were refused or
unclear (the good ones are saved) and 3 when changed figures wait.

The rules themselves live in ``accounting.ledger_import``, shared with the web
upload so a file behaves identically through either door. This command owns only
the CLI surface: arguments, the up-front refusal of an explicitly-named finalized
period, and stdout formatting.
"""
import os

from django.core.management.base import CommandError
from django.urls import reverse

from accounting import ledger_import
from accounting.ledger_import import import_ledger_rows
from accounting.models import ReportingPeriod
from core.import_commands import ComparingImportCommand, write_comparison


class Command(ComparingImportCommand):
    import_name = "ledger"
    loads = "Ledger entries"
    #: A download may put a line above the headings.
    heading_lines = 3
    help = "Import ledger entries from a CSV file."

    def headings_read(self, columns, options):
        return ledger_import.headings_read(columns)

    def heading_names(self, options):
        return list(ledger_import.READ_COLUMNS)

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--reporting-period",
            type=str,
            default=None,
            help="Name of a reporting period: only rows dated inside it are imported. Each row counts in the period its date falls in.",
        )
        parser.add_argument(
            "--delimiter",
            type=str,
            default=",",
            help="CSV delimiter (default: comma).",
        )

    def import_file(self, options):
        file_path = options["file_path"]
        dry_run = options["dry_run"]
        period_name = options["reporting_period"]
        delimiter = options["delimiter"]

        if not os.path.exists(file_path):
            raise CommandError(f"File not found: {file_path}")

        if dry_run:
            self.stdout.write(
                self.style.WARNING("[DRY RUN] No records will be written.")
            )

        # Resolve reporting period if specified
        reporting_period = None
        if period_name:
            try:
                reporting_period = ReportingPeriod.objects.get(name=period_name)
            except ReportingPeriod.DoesNotExist:
                # Name the place a water year is created. A
                # command line has no link, so the path is the place.
                raise CommandError(
                    f"Water year not found: {period_name}. Create it first under "
                    "Water accounting > Water Years "
                    f"({reverse('accounting:period_create')}), or pass an "
                    "existing water year's name."
                )

        # Finalized-period write guard. A finalized ReportingPeriod is a
        # number already filed with the state; importing into it would silently
        # rewrite a filed figure. Mirror the run_calculations guard: refuse up
        # front when the operator explicitly targets a finalized period, on a dry
        # run too, so it ends as the real run would. Each row is filed under the
        # period its date falls in, so the per-row guard by date below still
        # runs when a period is named.
        if reporting_period is not None and reporting_period.is_finalized:
            filed = (
                f" (filed {reporting_period.finalized_at:%Y-%m-%d})"
                if reporting_period.finalized_at
                else ""
            )
            raise CommandError(
                f"Refusing to import into reporting period "
                f"'{reporting_period.name}': it is finalized{filed}. Importing "
                f"would overwrite a number already filed with the state."
            )

        # Everything below the argument handling is the shared import service,
        # so a file behaves identically here and through the web upload (math
        # eval item 3). The per-row finalized-period guard, the sign rule and the
        # dedup all live in accounting.ledger_import.
        with open(file_path, newline="", encoding="utf-8-sig") as f:
            result = import_ledger_rows(
                f,
                reporting_period=reporting_period,
                dry_run=dry_run,
                delimiter=delimiter,
                accept_changes=options["accept_changes"],
                file_name=os.path.basename(file_path),
            )

        comparison = result["comparison"]
        if comparison.error and options["json"]:
            raise CommandError(comparison.error)
        created_count = result["created_count"]
        skipped_count = result["error_count"]
        skipped_duplicate = result["skipped_duplicate"]
        sign_normalized = result["sign_normalized"]

        # Report errors
        for err in result["errors"]:
            self.stdout.write(
                self.style.ERROR(
                    f"  Line {err['line']}: {'; '.join(err['messages'])}"
                )
            )

        action = "Would create" if dry_run else "Created"
        self.stdout.write(
            self.style.SUCCESS(
                f"{action} {created_count} entries, "
                f"{skipped_count} skipped with errors, "
                f"{skipped_duplicate} skipped as duplicates"
            )
        )
        if sign_normalized:
            # Surfaced, never silent: the operator needs to know the file's signs
            # did not match the ledger's convention before they trust the totals.
            self.stdout.write(
                self.style.WARNING(
                    f"  {sign_normalized} row(s) had their sign normalized to the "
                    f"ledger convention (usage debits, supply credits)"
                )
            )
            # Name every row the count above summarizes, one line
            # each, so "10 row(s)" is never the whole story a clerk gets.
            for row in result["sign_normalized_rows"]:
                changed_sign = f"{row['source_type']} {row['before']} -> {row['after']}"
                self.stdout.write(f"    Row {row['row']}: {changed_sign}")
                # A row already on file makes no note.
                if row["row"] not in comparison.unchanged_lines:
                    comparison.note(
                        [row["row"]], f"Sign normalized: {changed_sign}", page_lists_it=True
                    )
        write_comparison(self.stdout, comparison)
        return comparison
