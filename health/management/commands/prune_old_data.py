# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention management command that prunes old operational data.

An operator runs it (typically on a schedule) to delete aged published staging
records, health-check results, and sync logs past their day thresholds
(--staging-days/--health-days/--sync-days, each default 365); it defaults to a
dry-run preview and only deletes when passed --confirm. It also removes every
waiting row older than 24 hours, file and row, the same cleanup each new import
preview runs: an import upload nobody finished, a finalize run and a Setup
Wizard step each wait in one. Each kind is counted under its own name.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Exists, OuterRef
from django.utils import timezone

from core.models import PendingImport
from core.pending_imports import EXPIRY, purge_expired
from datasync.models import MANUAL_SOURCE_CODE, DataRecordStaging, DataSyncLog
from health.models import HealthCheckResult


class Command(BaseCommand):
    help = "Prune old staging, health check, and sync log data"

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Delete the old records the command finds. The command is a dry run without "
            "it: it counts what would go and deletes nothing.",
        )
        parser.add_argument(
            "--staging-days",
            type=int,
            default=365,
            help="Days to keep published staging records (default: 365; "
                 "matches the station chart's 1-year range)",
        )
        parser.add_argument(
            "--health-days",
            type=int,
            default=365,
            help="Days to keep health check results (default: 365)",
        )
        parser.add_argument(
            "--sync-days",
            type=int,
            default=365,
            help="Days to keep sync logs (default: 365)",
        )

    def handle(self, *args, **options):
        now = timezone.now()
        confirm = options["confirm"]

        staging_cutoff = now - timedelta(days=options["staging_days"])
        health_cutoff = now - timedelta(days=options["health_days"])
        sync_cutoff = now - timedelta(days=options["sync_days"])

        # A reading typed by hand is the only record of that measurement (no
        # provider holds a copy to fetch again), so it is never pruned by age.
        #
        # A reading a source revised is a chain of rows with one key (station,
        # parameter, statistic, observation date). The chain goes whole or stays
        # whole: a row is pruned only when no row with its key is newer than the
        # cutoff, so a replaced row never outlives, or is outlived by, its
        # replacement.
        recent_with_same_key = DataRecordStaging.objects.filter(
            station_id=OuterRef("station_id"),
            parameter_code=OuterRef("parameter_code"),
            statistic=OuterRef("statistic"),
            observation_date=OuterRef("observation_date"),
            created_at__gte=staging_cutoff,
        )
        staging_qs = (
            DataRecordStaging.objects.filter(status="published", created_at__lt=staging_cutoff)
            .exclude(data_source__code=MANUAL_SOURCE_CODE)
            .filter(~Exists(recent_with_same_key))
        )
        health_qs = HealthCheckResult.objects.filter(checked_at__lt=health_cutoff)
        sync_qs = DataSyncLog.objects.filter(started_at__lt=sync_cutoff)

        staging_count = staging_qs.count()
        health_count = health_qs.count()
        sync_count = sync_qs.count()
        pending = waiting_rows_by_kind(now)

        total = staging_count + health_count + sync_count + sum(pending.values())

        if not confirm:
            self.stdout.write(self.style.WARNING("DRY RUN (use --confirm to delete)"))
            self.stdout.write("")

        self.stdout.write(f"{'Data Type':<30} {'Count':<10} {'Cutoff Date'}")
        self.stdout.write("-" * 60)
        self.stdout.write(
            f"{'Published staging records':<30} {staging_count:<10} {staging_cutoff.date()}"
        )
        self.stdout.write(
            f"{'Health check results':<30} {health_count:<10} {health_cutoff.date()}"
        )
        self.stdout.write(
            f"{'Sync logs':<30} {sync_count:<10} {sync_cutoff.date()}"
        )
        for label, count in pending.items():
            self.stdout.write(f"{label:<30} {count:<10} {(now - EXPIRY).date()}")
        self.stdout.write("-" * 60)
        self.stdout.write(f"{'Total':<30} {total}")
        self.stdout.write("")

        if confirm:
            if total == 0:
                self.stdout.write(self.style.SUCCESS("Nothing to delete."))
                return

            staging_deleted, _ = staging_qs.delete()
            health_deleted, _ = health_qs.delete()
            sync_deleted, _ = sync_qs.delete()
            purge_expired(now)

            waiting = ", ".join(f"{count} {DELETED_NOUNS[label]}" for label, count in pending.items())
            self.stdout.write(
                self.style.SUCCESS(
                    f"Deleted: {staging_deleted} staging, {health_deleted} health, {sync_deleted} sync log records, "
                    f"{waiting}"
                )
            )
        else:
            if total > 0:
                self.stdout.write("Run with --confirm to delete these records.")
            else:
                self.stdout.write(self.style.SUCCESS("Nothing to prune."))


#: The waiting rows prune_old_data deletes, by kind, each under its own label.
UPLOADS = "Unfinished import uploads"
FINALIZE_RUNS = "Finalize runs"
SETUP_STEPS = "Setup Wizard steps"
#: Each label as the closing line names it.
DELETED_NOUNS = {UPLOADS: "unfinished import uploads", FINALIZE_RUNS: "finalize runs",
                 SETUP_STEPS: "Setup Wizard steps"}


def _label(kind):
    if kind == "finalize":
        return FINALIZE_RUNS
    if kind.startswith("setup_"):
        return SETUP_STEPS
    return UPLOADS


def waiting_rows_by_kind(now):
    """How many waiting rows older than a day there are, under each label, in a fixed order."""
    counts = {UPLOADS: 0, FINALIZE_RUNS: 0, SETUP_STEPS: 0}
    for kind in PendingImport.objects.filter(created_at__lt=now - EXPIRY).values_list("kind", flat=True):
        counts[_label(kind)] += 1
    return counts
