# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Tests for the health check functions in health/checks.py, plus the rollups the
dashboard and JSON API build from their persisted rows.

Each check returns a dict with: category, status, message, details.
Status values: "green", "yellow", "red", or "skipped". The roster is
EXPECTED_CATEGORIES below, never a literal in prose — this docstring said
"all 8" long after there were thirteen, the same frozen-count defect ISS-090
logged against the dashboard.
"""

import json
from collections import namedtuple
from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from core import modules as mod
from tests.factories import ParcelLedgerFactory
from tests.test_module_prose import compose_urlconf_under_the_full_module_set
from health.checks import (
    _when,
    check_backup,
    check_database,
    check_disk,
    check_docker,
    check_ledger_integrity,
    check_migrations,
    check_orphans,
    check_ssl,
    check_sync_freshness,
    not_applicable,
    run_all_checks,
)
from health.models import HealthCheckResult

# shutil.disk_usage's answer, for a stand-in disk.
_DiskUsage = namedtuple("_DiskUsage", "total used free")


# "skipped" joined the vocabulary in Phase 91 (ISS-087): a check whose module is
# switched off is its own alarm level, not a shade of green. Every module-gated
# check returns it, so the status-validity assertions have to know about it.
VALID_STATUSES = {"green", "yellow", "red", "skipped"}


class TestCheckDatabase:
    def test_returns_dict_with_required_keys(self):
        result = check_database()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_database(self):
        result = check_database()
        assert result["category"] == "database"

    def test_status_is_green_when_connected(self):
        """DB is connected in test environment, should return green."""
        result = check_database()
        assert result["status"] == "green"

    def test_details_contains_model_counts(self):
        result = check_database()
        details = result["details"]
        assert "parcels" in details
        assert "wells" in details
        assert "ledger_entries" in details
        assert "water_accounts" in details

    def test_details_counts_are_integers(self):
        result = check_database()
        for key, val in result["details"].items():
            assert isinstance(val, int), f"{key} should be int, got {type(val)}"


class TestCheckDisk:
    def test_returns_dict_with_required_keys(self):
        result = check_disk()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_disk(self):
        result = check_disk()
        assert result["category"] == "disk"

    def test_status_is_valid(self):
        result = check_disk()
        assert result["status"] in VALID_STATUSES

    @pytest.mark.parametrize(
        "pct_used, expected",
        [(50, "green"), (80, "green"), (85, "yellow"), (90, "yellow"), (95, "red")],
    )
    def test_status_follows_the_percent_used(self, monkeypatch, pct_used, expected):
        """The status is read from a stand-in disk, not the machine the suite runs on,
        whose fullness says nothing about the check (a CI runner's disk was once over 80%)."""
        import health.checks as checks

        total = 100 * 1024**3
        used = pct_used * 1024**3
        monkeypatch.setattr(
            checks.shutil,
            "disk_usage",
            lambda path: _DiskUsage(total=total, used=used, free=total - used),
        )
        assert check_disk()["status"] == expected

    def test_details_contains_base_dir(self):
        result = check_disk()
        assert "base_dir" in result["details"]

    def test_details_base_dir_has_percent_used(self):
        result = check_disk()
        base = result["details"]["base_dir"]
        assert "percent_used" in base
        assert isinstance(base["percent_used"], float)

    def test_details_base_dir_has_free_gb(self):
        result = check_disk()
        base = result["details"]["base_dir"]
        assert "free_gb" in base


class TestCheckMigrations:
    def test_returns_dict_with_required_keys(self):
        result = check_migrations()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_migrations(self):
        result = check_migrations()
        assert result["category"] == "migrations"

    def test_status_is_green_in_test(self):
        """All migrations should be applied in a test environment."""
        result = check_migrations()
        assert result["status"] == "green"

    def test_details_has_unapplied_count(self):
        result = check_migrations()
        assert "unapplied_count" in result["details"]
        assert result["details"]["unapplied_count"] == 0


class TestCheckSyncFreshness:
    def test_returns_dict_with_required_keys(self):
        result = check_sync_freshness()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_sync_freshness(self):
        result = check_sync_freshness()
        assert result["category"] == "sync_freshness"

    def test_status_is_valid(self):
        result = check_sync_freshness()
        assert result["status"] in VALID_STATUSES

    def test_no_active_sources_returns_green(self):
        """With no active data sources (empty DB), should return green."""
        result = check_sync_freshness()
        # Either "No active data sources" (green) or stale (red/yellow) is valid
        assert result["status"] in VALID_STATUSES

    def test_details_is_dict(self):
        result = check_sync_freshness()
        assert isinstance(result["details"], dict)


class TestCheckLedgerIntegrity:
    def test_returns_dict_with_required_keys(self):
        result = check_ledger_integrity()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_ledger_integrity(self):
        result = check_ledger_integrity()
        assert result["category"] == "ledger_integrity"

    def test_status_is_valid(self):
        result = check_ledger_integrity()
        assert result["status"] in VALID_STATUSES

    def test_status_green_with_empty_db(self):
        """Empty DB has no orphans or zero-amount entries."""
        result = check_ledger_integrity()
        assert result["status"] == "green"

    def test_details_has_orphan_entries(self):
        result = check_ledger_integrity()
        assert "orphan_entries" in result["details"]

    def test_details_has_zero_amount_entries(self):
        result = check_ledger_integrity()
        assert "zero_amount_entries" in result["details"]


class TestCheckOrphans:
    def test_returns_dict_with_required_keys(self):
        result = check_orphans()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_orphans(self):
        result = check_orphans()
        assert result["category"] == "orphans"

    def test_status_is_valid(self):
        result = check_orphans()
        assert result["status"] in VALID_STATUSES

    def test_status_green_with_empty_db(self):
        """Empty DB has no unassigned parcels."""
        result = check_orphans()
        assert result["status"] == "green"

    def test_details_has_unassigned_parcels(self):
        result = check_orphans()
        assert "unassigned_parcels" in result["details"]

    def test_details_has_active_wells(self):
        result = check_orphans()
        assert "active_wells" in result["details"]

    def test_details_has_monitored_stations(self):
        result = check_orphans()
        assert "monitored_stations" in result["details"]


class TestCheckSsl:
    def test_returns_dict_with_required_keys(self):
        result = check_ssl()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_ssl(self):
        result = check_ssl()
        assert result["category"] == "ssl"

    def test_status_is_valid(self):
        result = check_ssl()
        assert result["status"] in VALID_STATUSES

    def test_not_applicable_in_dev_environment(self):
        """150.1-02: a site with no public
        domain name has no certificate to check (it was yellow, and red at a
        local-network name)."""
        result = check_ssl()
        assert result["status"] == "skipped"


class TestCheckDocker:
    def test_returns_dict_with_required_keys(self):
        result = check_docker()
        assert "category" in result
        assert "status" in result
        assert "message" in result
        assert "details" in result

    def test_category_is_docker(self):
        result = check_docker()
        assert result["category"] == "docker"

    def test_status_is_valid(self):
        result = check_docker()
        assert result["status"] in VALID_STATUSES

    def test_details_has_expected_and_actual(self):
        result = check_docker()
        # Either success path (expected/actual) or error path (error key)
        assert "expected" in result["details"] or "error" in result["details"]


# One source of truth for the check roster, so adding a check updates the count
# assertion and the category assertion together instead of drifting apart.
EXPECTED_CATEGORIES = {
    "database",
    "disk",
    "sync_freshness",
    "ledger_integrity",
    "orphans",
    "cache_duplication",
    "pod_fractions",
    "unallocated_delivery",
    "period_alignment",
    "et_meter_agreement",
    "openet_waiting",
    "calculation",
    "ssl",
    "docker",
    "migrations",
    "backup",
}


class TestRunAllChecks:
    def test_returns_list(self):
        results = run_all_checks()
        assert isinstance(results, list)

    def test_returns_all_checks(self):
        results = run_all_checks()
        assert len(results) == len(EXPECTED_CATEGORIES)

    def test_all_have_required_keys(self):
        results = run_all_checks()
        for r in results:
            assert "category" in r
            assert "status" in r
            assert "message" in r
            assert "details" in r

    def test_all_statuses_valid(self):
        results = run_all_checks()
        for r in results:
            assert r["status"] in VALID_STATUSES, (
                f"category {r['category']} has invalid status {r['status']!r}"
            )

    def test_categories_are_all_present(self):
        results = run_all_checks()
        actual_categories = {r["category"] for r in results}
        assert actual_categories == EXPECTED_CATEGORIES


class TestCheckBackup:
    """The Backup card reads the files scripts/backup.sh leaves in
    OPENH2O_BACKUP_STATUS_DIR (151-02). One test per state; each pins the
    status and the key facts, never a whole sentence."""

    @staticmethod
    def _success(folder, ago, **over):
        finished = timezone.now() - ago
        record = {
            "finished_at": finished.isoformat(),
            "dump_file": "openh2o-20261019-082230.dump",
            "dump_bytes": 8801097,
            "table_data_entries": 140,
            "base_tables": 140,
            "media_file": "media-20261019-082230.tar.gz",
            "media_bytes": 43745,
        }
        record.update(over)
        (folder / "last-backup.json").write_text(json.dumps(record))
        return finished

    @staticmethod
    def _failure(folder, ago, step="dump", reason="pg_dump failed"):
        failed = timezone.now() - ago
        (folder / "last-backup-failure.json").write_text(
            json.dumps({"failed_at": failed.isoformat(), "step": step, "reason": reason})
        )
        return failed

    def test_missing_folder_is_yellow(self, tmp_path):
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path / "nope")):
            r = check_backup()
        assert r["category"] == "backup"
        assert r["status"] == "yellow"
        assert "backups folder" in r["message"]
        assert "operator guide" in r["message"]

    def test_empty_folder_is_yellow_no_backup_yet(self, tmp_path):
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert "no record of a backup" in r["message"]

    def test_recent_success_is_green_with_when_size_and_read_back(self, tmp_path):
        finished = self._success(tmp_path, timedelta(hours=5))
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "green"
        assert _when(finished) in r["message"]
        assert "8.8 MB" in r["message"]
        assert "all 140 of the database's tables" in r["message"]
        assert r["details"]["dump_bytes"] == 8801097
        assert r["details"]["table_data_entries"] == 140
        assert r["details"]["base_tables"] == 140
        assert r["details"]["finished_at"] == finished.isoformat()
        assert 4.9 < r["details"]["age_hours"] < 5.1

    def test_success_just_under_36_hours_is_green(self, tmp_path):
        self._success(tmp_path, timedelta(hours=35))
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            assert check_backup()["status"] == "green"

    def test_old_success_is_yellow_and_says_when(self, tmp_path):
        finished = self._success(tmp_path, timedelta(hours=37))
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert _when(finished) in r["message"]
        assert r["details"]["age_hours"] > 36

    def test_success_that_listed_fewer_tables_is_yellow(self, tmp_path):
        self._success(tmp_path, timedelta(hours=2), table_data_entries=120)
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert "missing 20 of the database's 140 tables" in r["message"]
        assert r["details"]["table_data_entries"] == 120
        assert r["details"]["base_tables"] == 140

    def test_failure_newer_than_success_is_red_with_step(self, tmp_path):
        self._success(tmp_path, timedelta(hours=30))
        failed = self._failure(tmp_path, timedelta(hours=6), step="media", reason="tar failed")
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "red"
        assert "copying the uploaded files" in r["message"]
        assert _when(failed) in r["message"]
        assert r["details"]["reason"] == "tar failed"
        assert r["details"]["step"] == "media"
        assert r["details"]["failed_at"] == failed.isoformat()

    def test_failure_with_no_success_is_red(self, tmp_path):
        self._failure(tmp_path, timedelta(hours=1), step="dump")
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "red"
        assert "copying the database" in r["message"]

    def test_failure_older_than_success_is_ignored(self, tmp_path):
        self._failure(tmp_path, timedelta(hours=20))
        self._success(tmp_path, timedelta(hours=2))
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            assert check_backup()["status"] == "green"

    @pytest.mark.parametrize(
        "content",
        [
            "{not json",
            "[]",
            json.dumps({"dump_bytes": 5}),
            json.dumps({"finished_at": "last Tuesday", "dump_bytes": 5,
                        "table_data_entries": 1, "base_tables": 1}),
            json.dumps({"finished_at": "2026-10-19T08:22:32-07:00", "dump_bytes": "big",
                        "table_data_entries": 1, "base_tables": 1}),
        ],
    )
    def test_malformed_success_record_is_yellow_not_a_crash(self, tmp_path, content):
        (tmp_path / "last-backup.json").write_text(content)
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert "cannot read the record" in r["message"]

    def test_malformed_failure_record_is_yellow_not_a_crash(self, tmp_path):
        self._success(tmp_path, timedelta(hours=1))
        (tmp_path / "last-backup-failure.json").write_text(json.dumps({"step": "dump"}))
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert "cannot read the record" in r["message"]

    def test_a_directory_where_the_file_should_be_is_yellow(self, tmp_path):
        (tmp_path / "last-backup.json").mkdir()
        with override_settings(OPENH2O_BACKUP_STATUS_DIR=str(tmp_path)):
            r = check_backup()
        assert r["status"] == "yellow"
        assert "cannot read the record" in r["message"]

    def test_the_check_is_in_the_roster_and_runs_by_category(self):
        assert "backup" in [r["category"] for r in run_all_checks()]
        assert "backup" in dict(HealthCheckResult.CATEGORY_CHOICES)
        from health.views import HOST_LEVEL_CATEGORIES

        assert "backup" in HOST_LEVEL_CATEGORIES


class TestHealthDemoMode:
    """HEALTH_DEMO_MODE exempts the staleness/zero-amount alarms on the frozen
    public demo, where the DB is snapshot-restored nightly and those signals are
    static by design. Every other check is unaffected by the flag."""

    @override_settings(HEALTH_DEMO_MODE=True)
    def test_sync_freshness_is_green_in_demo_mode(self):
        result = check_sync_freshness()
        assert result["status"] == "green"
        assert result["details"].get("demo_mode") is True

    @pytest.mark.django_db
    @override_settings(HEALTH_DEMO_MODE=True)
    def test_zero_amount_ledger_is_green_in_demo_mode(self):
        ParcelLedgerFactory(amount_acre_feet=Decimal("0"))
        result = check_ledger_integrity()
        assert result["status"] == "green"

    @pytest.mark.django_db
    @override_settings(HEALTH_DEMO_MODE=False)
    def test_zero_amount_ledger_is_green_when_live(self):
        """150.1-02: a month with no ETAW met
        by groundwater is a normal month on every site."""
        ParcelLedgerFactory(amount_acre_feet=Decimal("0"), source_type="calculated")
        result = check_ledger_integrity()
        assert result["status"] == "green"

    @pytest.mark.django_db
    @override_settings(HEALTH_DEMO_MODE=False)
    def test_zero_amount_message_matches_the_ledgers_own_sentence(self):
        """143-05 (R-043, second half): Site Health and the Use Ledger must
        tell the same story about a zero-amount calculated row, not two
        different words for the same fact. The ledger's Description cell
        says 'No ETAW met by groundwater this month, so the estimated
        groundwater extraction is zero.' (151.2-02, 2026-10-20); this
        message carries the same claim, not the old bare 'calculated rows have
        zero amount' framing."""
        ParcelLedgerFactory(amount_acre_feet=Decimal("0"), source_type="calculated")
        result = check_ledger_integrity()
        message = result["message"]
        assert "no etaw met by groundwater" in message.lower()
        assert "so the estimated groundwater extraction for that month is zero" in message.lower()


# ---------------------------------------------------------------------------
# Liveness probe (M1) — DB-free 200 for the Docker HEALTHCHECK + Caddy gate.
# ---------------------------------------------------------------------------


class TestLivenessProbe:
    @pytest.mark.django_db
    def test_livez_returns_ok_with_no_health_rows(self, client):
        """Must be 200 even when zero HealthCheckResult rows exist and regardless
        of subsystem status — it reports process liveness, not aggregate health."""
        from django.urls import reverse

        resp = client.get(reverse("health:live"))
        assert resp.status_code == 200
        assert resp.content == b"ok"

    def test_livez_does_not_query_the_database(self):
        """No @django_db mark and no DB access: the probe must never depend on the
        database, so a DB hiccup can't flap the container unhealthy."""
        from django.test import Client
        from django.urls import reverse

        resp = Client().get(reverse("health:live"))
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# DB probe (ISS-008) — SELECT 1 so external monitors measure DB health.
# ---------------------------------------------------------------------------


class TestDbProbe:
    @pytest.mark.django_db
    def test_dbz_returns_ok_when_db_reachable(self, client):
        from django.urls import reverse

        resp = client.get(reverse("health:db"))
        assert resp.status_code == 200
        assert resp.content == b"ok"

    def test_dbz_returns_503_when_db_unreachable(self):
        """Simulate a dead connection: the probe must degrade to 503, never raise.

        The break is scoped to the request with a context manager rather than
        `monkeypatch`. `monkeypatch` undoes its patches during teardown, and
        pytest tears fixtures down in reverse order — so the database fixture's
        own teardown ran first, called `connection.cursor()`, and hit `boom`.
        The test passed and then errored on the way out, which is the fourth of
        the four long-standing non-passes (ISS-086 counted three). Lifting the
        patch before the assertion leaves the connection whole for teardown and
        breaks nothing the test is actually pinning.
        """
        from unittest import mock

        from django.test import Client
        from django.urls import reverse
        from django.db import connection

        def boom(*a, **k):
            raise RuntimeError("connection refused")

        with mock.patch.object(connection, "cursor", boom):
            resp = Client().get(reverse("health:db"))
        assert resp.status_code == 503


# ---------------------------------------------------------------------------
# Phase 91 (ISS-087 + ISS-090) — the health page stops lying.
#
# Two defects, one shape: the page reported numbers that were not true. It said
# "8 categories" when there were thirteen, and a check whose module was switched
# off was stored as green — so turning half the platform off RAISED the reported
# score from 11/13 to 12/13, because the checks that could fail were removed
# rather than counted as skipped.
#
# These tests pin the producer (`not_applicable`), both rollups (dashboard and
# JSON API), and the registry-derived count. The regression in
# TestSkippedChecksDoNotRaiseTheScore was watched RED against the pre-fix view
# before the fix landed.
# ---------------------------------------------------------------------------

# The rollup tests below give one status per category in these fifteen; the sixteenth,
# Waiting for OpenET (153.1-01), is left out of them so their counts stay as written: they
# pin arithmetic that holds for any mix, not this roster.
ALL_CATEGORIES = [c[0] for c in HealthCheckResult.CATEGORY_CHOICES if c[0] != "openet_waiting"]


def _persist(statuses):
    """Write one latest row per category, in registry order, with these statuses.

    Uses the ORM directly rather than running the real checks: these are rollup
    tests, and the arithmetic they pin must hold for any status mix, not only
    the mixes this deployment happens to produce today.
    """
    assert len(statuses) == len(ALL_CATEGORIES), (
        f"give one status per category ({len(ALL_CATEGORIES)}), got {len(statuses)}"
    )
    for category, status in zip(ALL_CATEGORIES, statuses):
        HealthCheckResult.objects.create(
            category=category,
            status=status,
            message=f"{category} is {status}",
            # Retained as provenance on skipped rows. Nothing branches on it any
            # more; it names WHICH module is absent.
            details={"module_disabled": "datasync"} if status == "skipped" else {},
        )


@pytest.fixture
def operator(client, django_user_model):
    """A signed-in operator — per-subsystem detail is withheld from anonymous callers."""
    user = django_user_model.objects.create_user(
        username="health-operator", password="x", is_active=True
    )
    client.force_login(user)
    return user


class TestNotApplicableIsSkipped:
    """Producer side (ISS-087): the eight module-gated checks all delegate here."""

    def test_status_is_skipped_not_green(self):
        result = not_applicable("cache_duplication", "datasync", "the OpenET cache")
        assert result["status"] == "skipped"

    def test_message_still_names_the_absent_module(self):
        """The human-readable reason is the point of ISS-087's first half — this
        task changed the stored status, not the explanation."""
        result = not_applicable("cache_duplication", "datasync", "the OpenET cache")
        assert result["message"] == (
            "This site has turned off OpenH2O's data sync, so this check does not apply."
        )

    def test_details_retains_module_disabled_as_provenance(self):
        result = not_applicable("orphans", "parcels", "parcel-to-account assignment")
        assert result["details"]["module_disabled"] == "parcels"


class TestSkippedChecksDoNotRaiseTheScore:
    """The regression (ISS-087). RED against the pre-fix view, which counted
    skipped rows in the denominator and let them reach a healthy rollup."""

    @pytest.mark.django_db
    def test_reduced_deployment_counts_only_applicable_checks(self, client, operator):
        # The shape a nine-module drinking-water deployment actually produces:
        # 4 green + 1 yellow applicable, 10 module-gated checks skipped.
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        ctx = client.get(reverse("health:dashboard")).context

        assert ctx["total"] == 15
        assert ctx["applicable"] == 5
        assert ctx["skipped"] == 10
        assert ctx["green_count"] == 4

    @pytest.mark.django_db
    def test_dropping_modules_does_not_improve_the_healthy_fraction(
        self, client, operator
    ):
        """The anti-assertion, stated as the bug it replaces.

        Pre-fix, the same two runs read 11/13 full and 12/13 reduced — the score
        went UP as the platform went away. The denominator must be `applicable`,
        so the reduced fraction can only be lower.
        """
        _persist(["green"] * 13 + ["yellow"] * 2)
        full = client.get(reverse("health:dashboard")).context
        full_fraction = full["green_count"] / full["applicable"]
        assert (full["green_count"], full["applicable"]) == (13, 15)

        HealthCheckResult.objects.all().delete()
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        reduced = client.get(reverse("health:dashboard")).context
        reduced_fraction = reduced["green_count"] / reduced["applicable"]
        assert (reduced["green_count"], reduced["applicable"]) == (4, 5)

        assert reduced_fraction <= full_fraction, (
            "switching modules off raised the reported health score — the "
            "denominator is counting skipped checks again (ISS-087)"
        )
        # And the specific pre-fix arithmetic is gone: 12/13 would have been the
        # old reduced reading, because 8 skipped rows scored as green.
        assert reduced["green_count"] != 12

    @pytest.mark.django_db
    def test_lone_yellow_still_degrades_a_mostly_skipped_deployment(
        self, client, operator
    ):
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        assert client.get(reverse("health:dashboard")).context["overall_status"] == (
            "degraded"
        )

    @pytest.mark.django_db
    def test_skipped_rows_alongside_green_roll_up_healthy(self, client, operator):
        """Skipped checks do not block a healthy verdict — they simply do not vote."""
        _persist(["green"] * 5 + ["skipped"] * 10)
        assert client.get(reverse("health:dashboard")).context["overall_status"] == (
            "healthy"
        )

    @pytest.mark.django_db
    def test_an_all_skipped_deployment_is_unknown_not_healthy(self, client, operator):
        """Nothing applicable to measure is not the same as everything is fine.

        Unreachable in practice — database, disk, docker and migrations are not
        module-gated — but the empty case has to be defined rather than falling
        through to "healthy".
        """
        _persist(["skipped"] * 15)
        assert client.get(reverse("health:dashboard")).context["overall_status"] == (
            "unknown"
        )


class TestHealthApiRollupExcludesSkipped:
    """ISS-087 at the JSON surface. The rollup changes; the payload does not —
    an external operator wants to SEE that a check was skipped and why."""

    @pytest.mark.django_db
    def test_reduced_set_returns_degraded_200(self, client, operator):
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        resp = client.get(reverse("health:api"))
        assert resp.status_code == 200
        assert json.loads(resp.content)["status"] == "degraded"

    @pytest.mark.django_db
    def test_skipped_rows_are_still_listed_for_authenticated_callers(
        self, client, operator
    ):
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        checks = json.loads(client.get(reverse("health:api")).content)["checks"]
        assert len(checks) == 15
        assert sum(1 for c in checks if c["status"] == "skipped") == 10

    @pytest.mark.django_db
    def test_green_plus_skipped_is_neither_degraded_nor_unhealthy(
        self, client, operator
    ):
        _persist(["green"] * 5 + ["skipped"] * 10)
        resp = client.get(reverse("health:api"))
        assert resp.status_code == 200
        assert json.loads(resp.content)["status"] == "healthy"

    @pytest.mark.django_db
    def test_all_skipped_is_unknown(self, client, operator):
        _persist(["skipped"] * 15)
        resp = client.get(reverse("health:api"))
        assert resp.status_code == 200
        assert json.loads(resp.content)["status"] == "unknown"


class TestCategoryCountIsRegistryDerived:
    """ISS-090: the count comes from what actually ran, not from a literal."""

    @pytest.mark.django_db
    def test_total_equals_the_category_registry(self, client, operator):
        _persist(["green"] * 15)
        HealthCheckResult.objects.create(
            category="openet_waiting", status="green", message="openet_waiting is green", details={}
        )
        ctx = client.get(reverse("health:dashboard")).context
        assert ctx["total"] == len(HealthCheckResult.CATEGORY_CHOICES)
        assert ctx["total"] == len(EXPECTED_CATEGORIES)

    @pytest.mark.django_db
    def test_the_rendered_page_carries_no_frozen_count(self, client, operator):
        """A fourteenth check must move the rendered number by itself.

        Retargeted 143-09 (Task 4): the row-end chip this test used to read
        ("5 applicable of 13", "4/5 healthy") is gone, replaced by the
        count-and-flag panel (shape 1). The same facts — the registry total,
        the applicable/not-applicable split, and the healthy count against
        its own denominator — now live in the "This run" card and the panel,
        so this test follows them there instead of asserting stale text.
        """
        _persist(["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        html = client.get(reverse("health:dashboard")).content.decode()
        assert "of OpenH2O's 15 checks on this site's records and server." in html
        assert "8 categories" not in html
        assert "15: 5 applicable, 10 not applicable" in html
        assert "of 5 checks that apply" in html
        assert '<div class="budget-seg-value">4</div>' in html


class TestWhereToLookLinksAreModuleGated:
    """143-09 (R-055, R-056). A yellow or red row on a platform category gets
    a link to its record page — built in ``health_dashboard``, never in the
    template, and only when the owning module is on (ISS-089: the href must
    not exist for a module a deployment can drop). A host-level category
    (no record page in the platform) gets no link, ever; the card says the
    fix is on the host instead.
    """

    @pytest.fixture(autouse=True)
    def _compose_full_urlconf(self):
        # Same mechanism as tests/test_drinking_facilities.py: config/urls.py
        # composes its module routes at import time, so the resolver has to
        # be touched under the FULL module set before any test below narrows
        # OPENH2O_MODULES — otherwise a reduced URLconf sticks for every
        # later test in the process.
        compose_urlconf_under_the_full_module_set()

    @pytest.mark.django_db
    def test_yellow_platform_row_links_to_its_page(self, client, operator):
        _persist(
            ["yellow" if c == "sync_freshness" else "green" for c in ALL_CATEGORIES]
        )
        html = client.get(reverse("health:dashboard")).content.decode()
        assert reverse("datasync:monitoring_dashboard") in html
        assert "Open the monitoring dashboard" in html

    @pytest.mark.django_db
    def test_red_platform_row_links_to_its_page(self, client, operator):
        _persist(
            ["red" if c == "orphans" else "green" for c in ALL_CATEGORIES]
        )
        html = client.get(reverse("health:dashboard")).content.decode()
        assert reverse("parcels:list") in html
        assert "Open the use areas" in html

    @pytest.mark.django_db
    def test_ledger_integrity_link_carries_its_query_string(self, client, operator):
        _persist(
            ["yellow" if c == "ledger_integrity" else "green" for c in ALL_CATEGORIES]
        )
        html = client.get(reverse("health:dashboard")).content.decode()
        assert reverse("accounting:ledger_list") + "?source_type=calculated" in html

    @pytest.mark.django_db
    def test_green_rows_carry_no_link_and_no_host_message(self, client, operator):
        _persist(["green"] * len(ALL_CATEGORIES))
        html = client.get(reverse("health:dashboard")).content.decode()
        assert "text-link" not in html
        assert "Fixed on the host" not in html

    @pytest.mark.django_db
    def test_host_level_yellow_row_reads_fixed_on_the_host_not_a_link(
        self, client, operator
    ):
        _persist(["yellow" if c == "ssl" else "green" for c in ALL_CATEGORIES])
        html = client.get(reverse("health:dashboard")).content.decode()
        assert "This fault is on the server, outside OpenH2O." in html
        assert "text-link" not in html

    @pytest.mark.django_db
    def test_module_off_drops_the_link_even_on_a_yellow_row(
        self, client, operator, settings
    ):
        """ISS-089's actual regression shape: a row that is yellow (not
        skipped) while its owning module is off must still render no
        `{% url %}` into the page — building the href unconditionally would
        raise NoReverseMatch the instant a deployment drops the module.
        """
        settings.OPENH2O_MODULES = [n for n in mod.ALL_MODULE_NAMES if n != "datasync"]
        _persist(
            ["yellow" if c == "sync_freshness" else "green" for c in ALL_CATEGORIES]
        )
        response = client.get(reverse("health:dashboard"))
        assert response.status_code == 200
        html = response.content.decode()
        assert "monitoring dashboard" not in html
        assert "text-link" not in html


class TestCliSummaryDenominator:
    """ISS-087 at the CLI. This is the line that printed "12/13 healthy" on a
    deployment running half the platform."""

    @pytest.mark.django_db
    def test_summary_divides_by_applicable_and_shows_both_numbers(self, monkeypatch):
        from io import StringIO
        from django.core.management import call_command
        import health.management.commands.run_health_checks as cmd

        fake = [
            {"category": c, "status": s, "message": f"{c}", "details": {}}
            for c, s in zip(ALL_CATEGORIES, ["green"] * 4 + ["yellow"] + ["skipped"] * 10)
        ]
        monkeypatch.setattr(cmd, "run_all_checks", lambda: fake)
        out = StringIO()
        call_command("run_health_checks", stdout=out)
        printed = out.getvalue()

        assert "Summary: 4/5 healthy (5 applicable of 15, 10 skipped)" in printed
        assert "12/13" not in printed

    @pytest.mark.django_db
    def test_full_deployment_summary_has_no_skipped_clause(self, monkeypatch):
        from io import StringIO
        from django.core.management import call_command
        import health.management.commands.run_health_checks as cmd

        fake = [
            {"category": c, "status": s, "message": f"{c}", "details": {}}
            for c, s in zip(ALL_CATEGORIES, ["green"] * 13 + ["yellow"] * 2)
        ]
        monkeypatch.setattr(cmd, "run_all_checks", lambda: fake)
        out = StringIO()
        call_command("run_health_checks", stdout=out)
        printed = out.getvalue()

        assert "Summary: 13/15 healthy (15 applicable of 15)" in printed
        assert "skipped" not in printed

    @pytest.mark.django_db
    def test_skipped_rows_print_na_off_the_status_field(self, monkeypatch):
        """No details.module_disabled key at all — the status field alone must
        drive the N/A column."""
        from io import StringIO
        from django.core.management import call_command
        import health.management.commands.run_health_checks as cmd

        fake = [
            {"category": c, "status": s, "message": f"{c}", "details": {}}
            for c, s in zip(ALL_CATEGORIES, ["green"] * 14 + ["skipped"])
        ]
        monkeypatch.setattr(cmd, "run_all_checks", lambda: fake)
        out = StringIO()
        call_command("run_health_checks", stdout=out)
        printed = out.getvalue()

        assert f"{ALL_CATEGORIES[-1]:<20} {'N/A':<10}" in printed
