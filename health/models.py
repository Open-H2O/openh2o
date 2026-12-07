# SPDX-License-Identifier: AGPL-3.0-or-later
"""
System self-check records.

Defines HealthCheckResult: one timestamped row per subsystem check (database,
disk, sync freshness, ledger integrity, orphans, cache duplication, POD
fractions, unallocated delivery, period alignment, ET/meter agreement, SSL,
Docker, migrations, calculation, backup) with a green/yellow/red/skipped status, a message, and JSON
details. The health dashboard reads the latest row per category to report
overall system status.

``skipped`` means the check's subject belongs to a module this deployment does
not run. It is excluded from the healthy denominator and from every rollup, so
a reduced deployment reports "N applicable of M" rather than scoring its absent
subsystems as healthy.
"""
from django.contrib.gis.db import models


class HealthCheckResult(models.Model):
    CATEGORY_CHOICES = [
        ("database", "Database"),
        ("disk", "Disk"),
        ("sync_freshness", "Sync freshness"),
        ("ledger_integrity", "Ledger integrity"),
        ("orphans", "Use areas without an account"),
        # Added by the 2026-07-18 math evaluation. These four checks shipped
        # earlier the same day writing categories that were never listed here —
        # harmless at the DB level (choices are not enforced by Postgres) but
        # full_clean() rejects them and the admin dropdown cannot show them.
        ("cache_duplication", "Cache duplication"),
        ("pod_fractions", "Point of diversion shares"),
        ("unallocated_delivery", "Unallocated delivery"),
        ("period_alignment", "Period alignment"),
        ("et_meter_agreement", "ET / meter agreement"),
        ("ssl", "SSL"),
        # The check reads the
        # database's name; the stored key stays "docker".
        ("docker", "Database name"),
        ("migrations", "Migrations"),
        ("calculation", "Calculation"),
        ("backup", "Backup"),
        ("openet_waiting", "Waiting for OpenET"),
    ]
    STATUS_CHOICES = [
        ("green", "Healthy"),
        ("yellow", "Attention needed"),
        ("red", "Action required"),
        # A check whose whole subject belongs to a module this deployment does
        # not run. Its own alarm level, not a shade of green: counting a skipped
        # check as healthy let switching modules off RAISE the reported score.
        # Choices are not enforced by Postgres, so this costs one
        # choices-only AlterField and no column change.
        ("skipped", "Skipped"),
    ]

    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    message = models.TextField()
    details = models.JSONField(default=dict, blank=True)
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-checked_at"]

    def __str__(self):
        return f"{self.category}: {self.status}"
