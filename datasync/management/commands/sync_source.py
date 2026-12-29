# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Sync all active stations for a single data source.

**The default pull window is sized to the SOURCE's own publishing cadence, not
a flat week**, and that is a correctness fix rather than a tuning knob. Until
2026-08-01 every source got a 7-day window. `dwr_sgma` and `dwr_wdl` publish
roughly QUARTERLY — `freshness.EXPECTED_DATA_INTERVAL_HOURS` records their
expected interval as 120 days — so a 7-day pull returned **zero rows every
night, forever**, for 19 of the demonstration's 42 active stations. Measured on
staging 2026-08-01: `sync_source dwr_sgma` fetched 0 for its 17 stations and
`sync_source dwr_wdl` fetched 0 for its 2, while cdec/usgs/noaa fetched
13,173/47/9. Nobody noticed because the freshness classifier is ALSO
cadence-aware, so those stations kept a green dot from a reading fetched months
earlier — right up until something cleared `last_data_at` (the stations fixture
did exactly that, which is how this was found).

The window is `max(7 days, expected interval x WINDOW_INTERVAL_MULTIPLIER)`. The
7-day floor is deliberate: it means no source's window ever became NARROWER than
it was before this change, so a daily source that missed a few nights still
catches up exactly as it always did. `--start` overrides it entirely.

**A backfill longer than 60 days is downsampled to one reading per sensor per
day.** This affects CDEC alone, because CDEC alone publishes every 15 minutes:
two water years of its 15 active stations at native resolution is ~2.3 million
staging rows and a ten-hour run, and the demonstration fixture keeps one row per
day regardless. Pass `--full-resolution` to keep everything. The nightly window
is 7 days, so routine operation is never touched.

Usage:
    python manage.py sync_source cdec
    python manage.py sync_source cdec --start 2024-01-01 --end 2024-01-31
    python manage.py sync_source cdec --start 2024-10-01 --full-resolution
    python manage.py sync_source cdec --mock
    python manage.py sync_source usgs --station 12 --log 345

A USGS run with no ``--start`` and no ``--end`` asks USGS for what changed in the
default window instead of a date range (``changed_within_days``); an explicit date
stays a date range.

``--station`` syncs that one station over the same default window, and ``--log``
writes into an existing ``DataSyncLog`` row instead of creating one and closes
it when the run ends. The station page's Update readings now button starts the
command this way (datasync/fetch_now.py).
"""

from __future__ import annotations

from datetime import date, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q, QuerySet
from django.utils import timezone

from datasync import freshness
from datasync.adapters import get_adapter
from datasync.fetch_now import RUNNING_LIMIT
from datasync.models import DataSource, DataSyncLog, MonitoredStation

#: Printed for the source whose stations never sync; sync_all skips the source.
MANUAL_SOURCE_SENTENCE = (
    "Readings at a station entered by hand are typed on the station's page. "
    "OpenH2O fetches nothing for them."
)

# Pull twice the source's expected publishing interval, so a single missed
# publication still lands inside the next window rather than falling through it.
WINDOW_INTERVAL_MULTIPLIER = 2

# Never pull a narrower window than the flat 7 days every source used before
# 2026-08-01. This makes the change strictly widening: nothing that worked
# before can fetch less now.
MINIMUM_WINDOW_DAYS = 7

# How many back-to-back all-stations-failed runs before this command exits
# non-zero and lets `run-sync.sh` raise a high-priority alert.
#
# Three, from measurement. Simultaneous probes from a home-network server and an off-LAN VPS on
# 2026-08-02 caught a USGS outage lasting ~40 seconds, identical on both
# networks — far shorter than the hourly cadence, and the 7-day pull window
# means the following run recovers everything the failed one missed. One failed
# run is therefore normal weather. Three in a row is not: for an hourly source
# that is three hours of silence, and for the daily ones three days.
CONSECUTIVE_FAILURES_BEFORE_ALERT = 3


def default_window_days(source_code):
    """How many days back to pull for a source that was given no --start.

    Sized from `freshness.expected_interval_hours`, which is the same table the
    UI uses to decide whether a station counts as reporting. Deriving both from
    one place is the point: a source the dashboard judges on a 120-day cadence
    must not be fetched on a 7-day one.
    """
    interval_days = freshness.expected_interval_hours(source_code) / 24
    return max(MINIMUM_WINDOW_DAYS, int(interval_days * WINDOW_INTERVAL_MULTIPLIER))


def _pull_window(code: str, start: str | None, end: str | None) -> tuple[date, date]:
    """The (start, end) dates to pull: --end or today, then --start or a cadence-sized window back."""
    # Resolve the END first, then measure the window back from it.
    #
    # The order is the whole point. This used to compute start_date from
    # date.today() and only afterwards let --end move the far edge, so
    # `--end 2026-08-01` on 2026-08-02 asked for 2025-12-05 → 2026-08-01:
    # a window one day short of the one the source needs, silently, and
    # drifting further the older the requested --end. The window must be
    # measured from the end the caller actually asked for.
    #
    # It hid because it is invisible on the day you run it — start and end
    # agree when --end IS today — and cron never passes --end at all.
    # tests/test_sync_window.py caught it by failing overnight on 2026-08-02
    # having passed on 2026-08-01, which is exactly the shape of a
    # date-dependent bug: green until the calendar turns over.
    end_date = date.fromisoformat(end) if end else date.today()
    if start:
        start_date = date.fromisoformat(start)
    else:
        start_date = end_date - timedelta(days=default_window_days(code))
    return start_date, end_date


def _finalize_sync_log(
    sync_log: DataSyncLog, failures: int, stations: QuerySet[MonitoredStation]
) -> None:
    """Stamp the shared log's completion time, duration and final status, then save it."""
    sync_log.completed_at = timezone.now()
    sync_log.duration_seconds = (
        sync_log.completed_at - sync_log.started_at
    ).total_seconds()

    if failures == stations.count():
        sync_log.status = "failed"
    elif failures > 0:
        sync_log.status = "partial"
    elif sync_log.records_fetched > 0 and sync_log.records_staged == 0:
        # Every station returned data but none of it staged (an upstream
        # format change silently dropping records). Not a clean success.
        sync_log.status = "partial"
        if not sync_log.error_message:
            sync_log.error_message = (
                f"{sync_log.records_fetched} records fetched but 0 staged "
                "across all stations (all dropped in validate/stage)."
            )
    else:
        sync_log.status = "success"

    sync_log.save()


class Command(BaseCommand):
    help = "Sync all active stations for a single data source"

    def add_arguments(self, parser):
        parser.add_argument("code", type=str, help="Data source code (e.g. cdec, usgs)")
        parser.add_argument(
            "--start", type=str, default=None,
            help=(
                "Start date (YYYY-MM-DD). Defaults to a window sized from the "
                "source's own publishing cadence (7 days minimum)."
            ),
        )
        parser.add_argument(
            "--end", type=str, default=None,
            help="End date (YYYY-MM-DD). Defaults to today.",
        )
        parser.add_argument(
            "--station", type=int, default=None,
            help=(
                "Sync only the station with this primary key, over the same "
                "default window. The station need not have syncing turned on."
            ),
        )
        parser.add_argument(
            "--log", type=int, default=None,
            help=(
                "Number of an existing sync log record. The run writes into that record and "
                "closes it when the run ends. The station page's Update readings now button "
                "passes this option with --station."
            ),
        )
        parser.add_argument(
            "--mock", action="store_true",
            help=(
                "Read the readings in datasync/fixtures/<source code>.json, a file in the code, "
                "without asking the source's own service. Runs even for a source that is "
                "switched off."
            ),
        )
        parser.add_argument(
            "--full-resolution", action="store_true",
            help=(
                "Keep every sub-daily reading on a long backfill. By default a "
                "range longer than 60 days is downsampled to one reading per "
                "sensor per day (CDEC only; it is the one source publishing "
                "every 15 minutes). Expect ~2.3 million rows and a multi-hour "
                "run for two water years of CDEC at full resolution."
            ),
        )

    def handle(self, *args, **options):
        code = options["code"]
        self.no_measurement_visits = 0

        try:
            data_source = DataSource.objects.get(code=code)
        except DataSource.DoesNotExist:
            raise CommandError(f"Data source '{code}' not found. Run seed_data_sources first.")

        # A station entered by hand has nothing to fetch. Say so and stop, with
        # no adapter lookup (there is none) and no log row.
        if data_source.is_manual:
            self.stdout.write(MANUAL_SOURCE_SENTENCE)
            return

        adapter = get_adapter(code)
        if adapter is None:
            raise CommandError(f"No adapter registered for source code '{code}'.")

        one_station, existing_log = self._one_station_and_log(data_source, options)

        # Only CDEC publishes finer than daily, so only CDEC has a resolution to
        # give up. setattr rather than a constructor argument keeps every other
        # adapter's signature untouched.
        if options.get("full_resolution"):
            adapter.full_resolution = True

        # An inactive source is OFF, not a mock: skip it entirely rather than
        # syncing (previously an inactive source silently served canned fixtures
        # and stamped a fresh last_data_at, making a dead source look healthy).
        if not data_source.is_active and not options["mock"]:
            self.stdout.write(
                self.style.WARNING(
                    f"{data_source.name} is inactive: skipping (no fetch, no "
                    "publish). Reactivate the source to sync it."
                )
            )
            self._close_unrun_log(
                existing_log, f"{data_source.name} is switched off in OpenH2O."
            )
            return

        # A source whose key is not set is skipped in one line, not tried: the
        # attempt could only fail every station and count toward an alert.
        if not options["mock"] and not getattr(settings, "DATASYNC_MOCK_MODE", False):
            missing = adapter.missing_required_credential()
            if missing:
                self.stdout.write(
                    self.style.WARNING(
                        f"{data_source.name} is skipped because its key is "
                        f"not set: {missing}."
                    )
                )
                self._close_unrun_log(
                    existing_log, f"{data_source.name} is missing its key."
                )
                return

        start_date, end_date = _pull_window(code, options["start"], options["end"])

        # A run with no dates at all asks a source that can say what changed (USGS)
        # for exactly that, over the source's own default window. A named --start or
        # --end stays a date range, which is how a site catches up after a long gap.
        if (
            adapter.asks_what_changed
            and not options["start"]
            and not options["end"]
        ):
            adapter.changed_within_days = default_window_days(code)

        if one_station is not None:
            # One station, whether or not syncing is on for it: the person asked.
            stations = MonitoredStation.objects.filter(pk=one_station.pk)
        else:
            stations = MonitoredStation.objects.filter(
                data_source=data_source, is_active=True
            )

        if not stations.exists():
            switched_off = MonitoredStation.objects.filter(
                data_source=data_source
            ).count()
            if switched_off:
                noun = "station" if switched_off == 1 else "stations"
                verb = "is" if switched_off == 1 else "are"
                self.stdout.write(
                    self.style.WARNING(
                        f"{switched_off} {noun} for {data_source.name} {verb} "
                        f"switched off. Run activate_stations --source {code}, "
                        "or choose Enable all in the Setup Wizard."
                    )
                )
            else:
                self.stdout.write(
                    self.style.WARNING(
                        f"No stations for {data_source.name}. "
                        f"Run discover_stations {code} first."
                    )
                )
            self._close_unrun_log(existing_log, f"No station to fetch for {data_source.name}.")
            return

        self.stdout.write(
            f"Syncing {stations.count()} station(s) for {data_source.name} "
            f"({start_date} to {end_date})"
        )

        if existing_log is None:
            self._reap_orphaned_logs(data_source, code)
            # Create a shared sync log for all stations in this run
            sync_log = DataSyncLog.objects.create(
                data_source=data_source, status="running"
            )
        else:
            sync_log = existing_log

        failures = self._sync_stations(
            adapter, stations, start_date, end_date, sync_log, options["mock"],
            one_station=one_station is not None,
        )

        _finalize_sync_log(sync_log, failures, stations)

        # Update source timestamp. A one-station run is not the source's own
        # sync: the other stations were not pulled, so the source's last sync
        # does not move.
        if one_station is None:
            data_source.last_sync_at = timezone.now()
            data_source.save()

        self._report_outcome(sync_log)
        if one_station is None:
            self._alert_on_persistent_failure(data_source, sync_log)

    def _one_station_and_log(self, data_source, options):
        """The station and the existing log named on the command line, each or None."""
        station = None
        if options.get("station") is not None:
            station = MonitoredStation.objects.filter(
                pk=options["station"], data_source=data_source
            ).first()
            if station is None:
                raise CommandError(
                    f"Station {options['station']} is not a {data_source.name} station."
                )
        log = None
        if options.get("log") is not None:
            log = DataSyncLog.objects.filter(
                pk=options["log"], data_source=data_source
            ).first()
            if log is None:
                raise CommandError(
                    f"Sync log {options['log']} is not a {data_source.name} log."
                )
        return station, log

    @staticmethod
    def _close_unrun_log(log, message):
        """Close the log a caller handed in when the run was skipped, so it never sits "running"."""
        if log is None:
            return
        log.status = "failed"
        log.error_message = message
        log.completed_at = timezone.now()
        log.duration_seconds = (log.completed_at - log.started_at).total_seconds()
        log.save()

    def _reap_orphaned_logs(self, data_source: DataSource, code: str) -> None:
        """Close out "running" logs left by a prior run that died mid-flight."""
        # Reap orphaned "running" logs first. Syncs for a single source run
        # serially (one cron entry per source, no overlap), so any log still
        # marked "running" when a new run begins is a prior run that died
        # mid-flight — a SIGKILLed worker or a container restart between the
        # create and the finalize below. Left alone it latches "running" forever
        # and the monitoring panel shows a permanent "Syncing…". Close them out
        # as failed so the source reflects reality.
        #
        # A one-station fetch from a station page runs beside the schedule, so a
        # station's log is spared until it is older than the limit after which
        # the page itself stops counting it as running (datasync/fetch_now.py).
        reaped = DataSyncLog.objects.filter(
            data_source=data_source, status="running"
        ).filter(
            Q(station__isnull=True)
            | Q(started_at__lt=timezone.now() - RUNNING_LIMIT)
        ).update(
            status="failed",
            completed_at=timezone.now(),
            error_message="Orphaned: a prior run did not finish (process died mid-sync).",
        )
        if reaped:
            self.stdout.write(
                self.style.WARNING(
                    f"Reaped {reaped} orphaned 'running' log(s) for {code}."
                )
            )

    def _sync_stations(
        self,
        adapter,
        stations: QuerySet[MonitoredStation],
        start_date: date,
        end_date: date,
        sync_log: DataSyncLog,
        mock: bool,
        one_station: bool = False,
    ) -> int:
        """Sync each station into the shared log; returns how many errored."""
        failures = 0
        for station in stations:
            self.stdout.write(f"  {station.external_station_id}: {station.station_name}")
            result = adapter.sync(
                station, start_date, end_date, sync_log=sync_log, mock=mock
            )
            # A field visit with no reading (DWR's "No measurement") is not a
            # record and is not counted as fetched; name it so the night's log
            # still says the well was visited and why nothing was read.
            for visit in getattr(adapter, "no_measurement_visits", []):
                self.no_measurement_visits += 1
                note = f" ({visit['comment']})" if visit["comment"] else ""
                self.stdout.write(
                    f"    No measurement on {visit['observation_date'][:10]}: "
                    f"{visit['reason'] or 'no reason given'}{note}"
                )
            if result.error_message:
                failures += 1
                if one_station and getattr(result, "source_did_not_answer", False):
                    # The station page shows the log's own message, and for a
                    # connection error or a timeout that is the source not
                    # answering. The exception text is in the server log. A
                    # whole-source run keeps the exception text in its log.
                    short = freshness.SOURCE_DISPLAY.get(
                        station.data_source.code, station.data_source.name
                    )
                    result.error_message = f"{short} did not answer."
                self.stdout.write(self.style.ERROR(f"    Error: {result.error_message}"))
        return failures

    def _report_outcome(self, sync_log: DataSyncLog) -> None:
        """Print the run's summary line in the colour its status deserves."""
        summary = (
            f"Done: {sync_log.records_fetched} fetched, "
            f"{sync_log.records_staged} staged, "
            f"{sync_log.records_published} published, "
            f"{sync_log.records_revised} revised "
            f"({sync_log.duration_seconds:.1f}s)"
        )
        visits = getattr(self, "no_measurement_visits", 0)
        if visits:
            summary += f"; {visits} visit{'' if visits == 1 else 's'} with no measurement"

        # Say what happened, in the colour it actually deserves. Until
        # 2026-08-02 this line printed in SUCCESS green whatever the outcome,
        # so a run where every station errored still signed off "Done:" — and
        # `run-sync.sh` keys off the EXIT STATUS, which was always 0, so cron
        # logged "all sources OK" on top of it. USGS failed 5 of 5 stations
        # repeatedly across 2026-08-01/02 and nothing said a word.
        if sync_log.status == "failed":
            self.stdout.write(self.style.ERROR(f"{summary}: SOURCE FAILED"))
        elif sync_log.status == "partial":
            self.stdout.write(self.style.WARNING(f"{summary}: PARTIAL"))
        else:
            self.stdout.write(self.style.SUCCESS(summary))

    def _alert_on_persistent_failure(
        self, data_source: DataSource, sync_log: DataSyncLog
    ) -> None:
        """Raise CommandError once a source has failed enough runs in a row."""
        # Exit non-zero only when the failure has PERSISTED, and the threshold
        # is set from measurement rather than taste.
        #
        # `run-sync.sh` alerts at ntfy Priority: high on any non-zero exit, and
        # a high alert means "broken now", not "broken briefly". Measured
        # 2026-08-02 with simultaneous probes from a home-network server and an off-LAN VPS:
        # USGS's outages are ~40 SECONDS long, hit both networks in the same
        # wall-clock window, and are gone by the next hourly run. Because the
        # pull window is 7 days, the next run refetches everything the failed
        # one missed — no data is lost, and nobody needs waking.
        #
        # So a single failed run is reported and tolerated; a source that has
        # failed CONSECUTIVE_FAILURES_BEFORE_ALERT runs in a row is not having
        # an episode, it is down, and that is worth an alarm.
        if sync_log.status == "failed":
            consecutive = self._consecutive_failures(data_source)
            if consecutive >= CONSECUTIVE_FAILURES_BEFORE_ALERT:
                raise CommandError(
                    f"{data_source.name} has failed {consecutive} consecutive "
                    f"syncs; every station errored on each. This is past a "
                    f"transient upstream outage; check the adapter, the "
                    f"credential and the provider's status page."
                )
            self.stdout.write(
                self.style.WARNING(
                    f"  Failure {consecutive} of "
                    f"{CONSECUTIVE_FAILURES_BEFORE_ALERT} before this alerts. "
                    "A short upstream outage is expected to clear on the next "
                    "run, which refetches the whole window."
                )
            )

    @staticmethod
    def _consecutive_failures(data_source):
        """How many of this source's most recent runs failed, back to back.

        Counts backwards from the newest log and stops at the first run that
        was not a failure, so a single success resets the streak. Only "failed"
        breaks the streak — "partial" means some stations DID return data,
        which is not a source being down.
        """
        recent = (
            DataSyncLog.objects
            # A failed one-station fetch is a person's press, not the source
            # being down, so only whole-source runs make a streak.
            .filter(data_source=data_source, station__isnull=True)
            .exclude(status="running")
            .order_by("-started_at")
            .values_list("status", flat=True)[:CONSECUTIVE_FAILURES_BEFORE_ALERT]
        )
        streak = 0
        for status in recent:
            if status != "failed":
                break
            streak += 1
        return streak
