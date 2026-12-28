# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Monitoring surfaces for synced station data.

Renders the station list and detail pages, the monitoring dashboard with
per-source health and sparklines, the freshness map (stations colored by how
recently each reported), and the chart-data/GeoJSON endpoints those views feed.
All readings are served from published DataRecordStaging rows the scheduled sync
writes; these views never call the external APIs directly.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth.decorators import login_required
from django.contrib.gis.geos import Point
from django.core.paginator import Paginator
from django.db.models import Count, F, Q, QuerySet, Window
from django.db.models.functions import RowNumber
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from core import corrections
from core.access import public_in_open_demo, read_only_response
from core.corrections_views import mark_actions
from core.map_labels import map_label

from core.workspace import list_response
from datasync import fetch_now, freshness, typed_readings
from datasync.adapters.registry import (
    get_parameter_label,
    manual_parameter_choices,
    statistic_words,
)
from datasync.measures import MARKS, station_measures
from datasync.models import (
    MANUAL_SOURCE_CODE,
    DataRecordStaging,
    DataSource,
    DataSyncLog,
    MonitoredStation,
    OpenETCache,
    TypedReading,
)
from datasync.revisions import source_date
from geography.models import Boundary


def _freshness_clause(n):
    """A count as prose: zero reads 'none' rather than '0' (rule 6's words,
    shared by the dashboard's map-card head line and every per-source count
    line)."""
    return "none" if n == 0 else f"{n:,}"


def _dashboard_freshness_line(total_active, fresh_count, stale_count, dead_count):
    """The monitoring map card's head line: 'N active
    stations: F up to date, S slightly behind, D dormant', in the station
    list's own words (rule 6: Up to date / Slightly behind / Dormant, never
    'On schedule' / 'Behind schedule'). The noun is singular when exactly one
    station is active."""
    station_word = "station" if total_active == 1 else "stations"
    return (
        f"{total_active:,} active {station_word}: {_freshness_clause(fresh_count)} up to date, "
        f"{_freshness_clause(stale_count)} slightly behind, {_freshness_clause(dead_count)} dormant"
    )


def _source_count_line(active, total, fresh, stale, dead):
    """A source card's count line, one shape for every card:
    only the states some station is in are named; a source with no active
    stations stops after saying so."""
    if active == 0:
        return f"{total:,} station{'s' if total != 1 else ''}, none active"
    states = ((fresh, "up to date"), (stale, "slightly behind"), (dead, "dormant"))
    named = ", ".join(f"{count:,} {words}" for count, words in states if count)
    return f"{active:,} active of {total:,} stations: {named}"


def _build_source_status(boundary, now):
    """
    Per-source status for the dashboard cards: station counts, the most recent
    sync log, a source-aware fresh/stale/dead split (one pass over the active
    stations, never a query per state), and an honest status code/label that
    distinguishes "needs key" / "no stations" / "no recent data" from "failed".
    """
    # The source whose readings are typed by hand is not fetched from anywhere,
    # so it has no card: a card would read "Not yet synced" for good.
    sources = (
        DataSource.objects.filter(is_active=True)
        .exclude(code=MANUAL_SOURCE_CODE)
        .order_by("code")
    )
    result = []
    for src in sources:
        src_stations = MonitoredStation.objects.filter(data_source=src)
        if boundary:
            src_stations = src_stations.filter(location__within=boundary.geometry)
        total = src_stations.count()
        active_qs = list(src_stations.filter(is_active=True))
        active = len(active_qs)
        fresh = stale = dead = 0
        for s in active_qs:
            cls = freshness.classify_freshness(src.code, s.last_data_at, now)
            if cls == "fresh":
                fresh += 1
            elif cls == "stale":
                stale += 1
            else:
                dead += 1
        # The source's own runs: a one-station fetch is not the source syncing.
        log = (
            DataSyncLog.objects.filter(data_source=src, station__isnull=True)
            .order_by("-started_at")
            .first()
        )
        status_code = freshness.classify_source_status(
            src.code, active, log, fresh, total_stations=total, stale_count=stale
        )
        result.append({
            "source": src,
            "display": freshness.source_display(src.code),
            "log": log,
            # The count of readings the last run saved, with thousands separators.
            "readings_saved": f"{log.records_published:,}" if log else "",
            "credential_env": freshness.CREDENTIAL_ENV.get(src.code, ""),
            "total": total,
            "active": active,
            "fresh": fresh,
            "stale": stale,
            "dead": dead,
            "count_line": _source_count_line(active, total, fresh, stale, dead),
            "blurb": freshness.source_blurb(src.code),
            "status_code": status_code,
            "status_label": freshness.status_label(status_code),
            "status_tone": freshness.status_tone(status_code),
        })
    return result


def _station_list_head_line(*, total_count, q, source, active, reporting):
    """The Monitoring Stations card head's count line.

    This page filters on FOUR axes at once (search, source, syncing,
    reporting) with its own established wording ("42 stations, syncing" / "2
    stations matching “BEAR”, syncing" / "293 stations, not syncing") —
    already the results partial's own words before this plan, just moved to
    the card head above the map instead of a `.result-count-bar` inside
    #results. A shape `partials/_map_card_head.html`'s generic branches were
    never asked to say, hence a page-owned line instead of that shared
    partial.
    """
    noun = f"{total_count:,} station{'s' if total_count != 1 else ''}"
    clauses = []
    if q:
        clauses.append(f"matching “{q}”")
    if source:
        clauses.append(f"from {source}")  # the source's phrase, never its code
    if clauses:
        noun += " " + " ".join(clauses)

    parts = [noun]
    if active == "0":
        parts.append("not syncing")
    elif active != "all":
        parts.append("syncing")
    if reporting == "fresh":
        parts.append("up to date")
    elif reporting == "stale":
        parts.append("slightly behind")
    elif reporting == "dead":
        parts.append("dormant")

    return ", ".join(parts)


def stations_summary(stations, station_health, period, active):
    """The figures beside the Monitoring stations map, for every station the filter selects.

    ``stations`` is the filtered, health-ordered list (all pages);
    ``station_health`` each station's freshness class; ``period`` the water
    year the reading figures are for, or None; ``active`` the Syncing filter,
    so the syncing split shows only when the list holds both. Stations measure
    different things in different units, so readings are counted, never added.
    """
    ids = [s.pk for s in stations]
    sources, reporting = {}, {"fresh": 0, "stale": 0, "dead": 0}
    hand = 0
    for s in stations:
        sources[s.data_source.name] = sources.get(s.data_source.name, 0) + 1
        if s.data_source.is_manual:
            hand += 1
        else:
            reporting[station_health.get(s.pk, "dead")] += 1
    readings = with_readings = 0
    if period is not None and ids:
        rows = (
            DataRecordStaging.objects.current()
            .filter(
                station_id__in=ids,
                observation_date__date__gte=period.start_date,
                observation_date__date__lte=period.end_date,
            )
            .values("station_id")
            .annotate(n=Count("id"))
        )
        for row in rows:
            readings += row["n"]
            with_readings += 1
    dates = [s.last_data_at for s in stations if s.last_data_at]
    latest = max(dates) if dates else None
    return {
        "count": len(ids),
        "sources": sorted(sources.items()),
        "show_syncing": active == "all",
        "syncing": sum(1 for s in stations if s.is_active),
        "not_syncing": sum(1 for s in stations if not s.is_active),
        "fresh": reporting["fresh"],
        "stale": reporting["stale"],
        "dead": reporting["dead"],
        "hand": hand,
        "period": period,
        "readings": readings,
        "with_readings": with_readings,
        "latest": latest,
    }


def _stations_summary_label(*, line, q, source, active, reporting):
    """The panel's heading: what the filter selected, in the map head's words."""
    if not q and not source and not reporting:
        if active == "all":
            return "All stations"
        if active == "0":
            return "Stations not syncing"
        return "Stations syncing"
    return line[:1].upper() + line[1:]


def _filtered_stations(q: str, source: str, active: str) -> QuerySet[MonitoredStation]:
    """The stations matching the search, the source and the active/inactive choice."""
    queryset = MonitoredStation.objects.select_related("data_source").order_by(
        "data_source__code", "station_name"
    )

    if q:
        queryset = queryset.filter(
            Q(station_name__icontains=q) | Q(external_station_id__icontains=q)
        )
    if source:
        queryset = queryset.filter(data_source__code=source)
    # Default to active-only so the list doesn't surface dead/inactive stations.
    # Explicit opt-ins: "0" = inactive only, "all" = everything.
    if active == "0":
        queryset = queryset.filter(is_active=False)
    elif active != "all":
        queryset = queryset.filter(is_active=True)
    return queryset


def _station_source_phrase(source: str) -> str:
    """The chosen source in words for the head line, or "" when no source is chosen."""
    source_name = (
        DataSource.objects.filter(code=source).values_list("name", flat=True).first()
        if source else None
    )
    return freshness.source_phrase(source_name or source) if source else ""


def _health_ordered_stations(
    queryset: QuerySet[MonitoredStation], now: datetime, reporting: str
) -> tuple[list[MonitoredStation], dict]:
    """The stations ordered by health, narrowed by the reporting filter, with each one's class."""
    # Order by health, not just the alphabet. Up-to-date stations come first,
    # then slightly-behind, then dormant ones pushed to the very end — so a
    # handful of quiet stations never lead the page and make a mostly-healthy
    # network look broken. Freshness is source-aware and computed in Python, so
    # we materialise the (already source/name-ordered) queryset and stable-sort
    # it by a health rank; the alphabetical order is preserved within each band.
    HEALTH_RANK = {"fresh": 0, "stale": 1, "dead": 2}
    station_health = {
        s.pk: freshness.classify_freshness(s.data_source.code, s.last_data_at, now)
        for s in queryset
    }
    stations_ordered = sorted(
        queryset,
        key=lambda s: HEALTH_RANK[station_health[s.pk]],
    )

    # Freshness is source-aware and computed in Python, so it filters here
    # rather than in SQL — after the ordering, before pagination, so the page
    # count reflects what the operator asked for.
    if reporting in ("fresh", "stale", "dead"):
        # A hand station has no cadence to be behind on, so it is in none of the
        # three groups.
        stations_ordered = [
            s for s in stations_ordered
            if station_health.get(s.pk) == reporting and not s.data_source.is_manual
        ]
    return stations_ordered, station_health


#: The order that picks a station's latest reading: newest, then the lowest statistic (the
#: daily high, 00001, where a station holds several), then the lowest parameter code. The
#: map's popup and the trend lines on the dashboard and the stations list all take it from
#: here, so they name the same measurement for a station.
LATEST_READING_ORDER = ("-observation_date", "statistic", "parameter_code")
#: The readings a trend line draws.
TREND_READINGS = 10


def _first_in_latest_order(rows: list[dict]) -> dict:
    """The row ``LATEST_READING_ORDER`` puts first (stable sorts, last key first)."""
    ordered = list(rows)
    for field in reversed(LATEST_READING_ORDER):
        name = field.lstrip("-")
        ordered.sort(key=lambda row, name=name: row[name], reverse=field.startswith("-"))
    return ordered[0]


def _trend_readings(station_ids: list[int]) -> tuple[dict, dict, dict]:
    """Each station's trend line: the newest ten readings of one measurement, and its latest value and unit.

    A measurement is a parameter code with its statistic. The database numbers each
    station's published readings within a measurement, newest first, and returns the first
    ten of each, so the rows read do not grow with the readings stored. The measurement
    drawn is the one whose newest reading comes first in ``LATEST_READING_ORDER``, the one
    the map's popup shows. Rejected, staged and duplicate readings are not drawn.

    Filtered by station ids, never by a station queryset (``stations_freshness_geojson``
    says why). Returns ``(values, latest_value, latest_unit)``, each keyed by station id;
    ``values`` is newest first.
    """
    rows = (
        DataRecordStaging.objects.current()
        .filter(station_id__in=station_ids, status="published")
        .annotate(
            nth=Window(
                RowNumber(),
                partition_by=[F("station_id"), F("parameter_code"), F("statistic")],
                order_by=[F("observation_date").desc(), F("pk").desc()],
            )
        )
        .filter(nth__lte=TREND_READINGS)
        .order_by("station_id", "parameter_code", "statistic", "nth")
        .values("station_id", "parameter_code", "statistic", "observation_date", "value", "unit")
    )
    by_measurement: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        by_measurement[(row["station_id"], row["parameter_code"], row["statistic"])].append(row)
    newest_of_each: dict[int, list[dict]] = defaultdict(list)
    for readings in by_measurement.values():
        newest_of_each[readings[0]["station_id"]].append(readings[0])

    values: dict = {}
    latest_value: dict = {}
    latest_unit: dict = {}
    for sid, candidates in newest_of_each.items():
        chosen = _first_in_latest_order(candidates)
        readings = by_measurement[(sid, chosen["parameter_code"], chosen["statistic"])]
        values[sid] = [row["value"] for row in readings]
        latest_value[sid] = chosen["value"]
        latest_unit[sid] = chosen["unit"] or ""
    return values, latest_value, latest_unit


def _latest_reading_tooltip(value: Decimal | float | None, unit: str) -> str | None:
    """The "Latest: 12.30 cfs" tooltip for a row, or None when there is no readable value."""
    if value is None:
        return None
    try:
        return f"Latest: {float(value):,.2f} {unit}".strip()
    except (ValueError, TypeError):
        return None


def _list_sparklines(raw_records: dict) -> tuple[dict, dict]:
    """The sparkline point strings and the per-station reading counts behind them."""
    sparklines: dict = {}
    # The count a sparkline was built from, per station: 0 or 1 when
    # there's no sparkline (2 is the floor to draw one), so the Trend cell can
    # tell "no reading yet" apart from "one reading, not enough to trend".
    reading_counts: dict = {}
    for sid, values in raw_records.items():
        numeric = [float(v) for v in reversed(values) if v is not None]
        reading_counts[sid] = len(numeric)
        if len(numeric) < 2:
            continue
        min_v, max_v = min(numeric), max(numeric)
        span = max_v - min_v if max_v != min_v else 1.0
        sparklines[sid] = " ".join(
            f"{round(i * 119 / (len(numeric) - 1), 2)},"
            f"{round(40 - ((v - min_v) / span) * 34 - 2, 2)}"
            for i, v in enumerate(numeric)
        )
    return sparklines, reading_counts


def _enriched_station_rows(
    page_obj: Iterable[MonitoredStation],
    station_health: dict,
    latest_value: dict,
    latest_unit: dict,
    sparklines: dict,
    reading_counts: dict,
) -> list[dict]:
    """One row per listed station: its freshness, limits, sparkline, tooltip and count."""
    station_freshness = {s.pk: station_health.get(s.pk, "dead") for s in page_obj}
    enriched_stations = []
    for s in page_obj:
        tooltip = _latest_reading_tooltip(
            latest_value.get(s.pk), latest_unit.get(s.pk, "")
        )
        enriched_stations.append({
            "station": s,
            "is_manual": s.data_source.is_manual,
            "freshness": station_freshness.get(s.pk, "dead"),
            # The Reporting cell's tooltip states this source's limits.
            "freshness_thresholds": freshness.freshness_thresholds(
                s.data_source.code, s.data_source.name
            ),
            "sparkline_points": sparklines.get(s.pk),
            "latest_tooltip": tooltip,
            "reading_count": reading_counts.get(s.pk, 0),
        })
    return enriched_stations


@login_required
def station_list(request):
    """Monitoring stations OVERVIEW: a network freshness map + a searchable list.

    Stations are the overview→detail outlier among the Water-Data screens. An
    instance rarely has more than ~50 of them, and each one's detail is heavy
    (live map, multi-parameter telemetry chart, sync logs, records) and is the
    thing people actually come here to study. So this screen is a finder, not the
    master-detail half-pane the lighter screens use: the freshness map up top is
    the network-health glance, the list below is for finding a station fast, and
    clicking a row (or a point on the map) opens that station's own full-width
    page.

    Returns the ``_station_list_results`` partial for an HTMX list refresh
    (search / filter / pagination, which target ``#results``), and the full page
    otherwise.
    """
    now = timezone.now()

    q = request.GET.get("q", "").strip()
    source = request.GET.get("source", "").strip()
    active = request.GET.get("active", "").strip()
    # The SECOND axis, and it is second on purpose. `active` asks
    # "do we pull from this station"; `reporting` asks "has it published
    # recently, judged against its own source's cadence". A station is routinely
    # both wired and dormant, which read as a contradiction only because the two
    # controls used to share vocabulary and there was only one of them. Adding
    # this filter is what finally answers the question an operator actually
    # arrives with — "what isn't reporting?" — which no control on this page
    # could answer before.
    reporting = request.GET.get("reporting", "").strip()

    queryset = _filtered_stations(q, source, active)
    source_phrase = _station_source_phrase(source)
    stations_ordered, station_health = _health_ordered_stations(
        queryset, now, reporting
    )

    # An instance rarely exceeds ~50 stations, so show them all on one page —
    # finding one is a glance plus a type-to-filter, not a paging exercise. The
    # high page size keeps pagination as a graceful fallback for a rare large
    # network rather than a routine control.
    paginator = Paginator(stations_ordered, 100)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # Per-row freshness + a 10-point sparkline + latest value, so each row tells
    # its at-a-glance story (health, trend, current reading) without opening it.
    page_ids = [s.pk for s in page_obj]
    raw_records, latest_value, latest_unit = _trend_readings(page_ids)
    sparklines, reading_counts = _list_sparklines(raw_records)
    enriched_stations = _enriched_station_rows(
        page_obj, station_health, latest_value, latest_unit, sparklines, reading_counts
    )

    # The map card's head. `result_pks` is the WHOLE filtered
    # (and ordered) list, before pagination — the station list's four filters
    # (q, source, active, reporting) all land in `stations_ordered` above, so
    # this is exactly what the map is told to draw. `located_count` gates
    # whether the card builds a map at all (every MonitoredStation requires a
    # location, so this is always the station count, the same reason
    # Recharge and Zones always equal their own `all_count`).
    from accounting.models import ReportingPeriod
    from accounting.views.accounts import _accounts_list_period

    period = _accounts_list_period(
        ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
    )
    line = _station_list_head_line(
        total_count=paginator.count, q=q, source=source_phrase,
        active=active, reporting=reporting,
    )
    context = {
        "summary": stations_summary(stations_ordered, station_health, period, active),
        "summary_label": _stations_summary_label(
            line=line, q=q, source=source, active=active, reporting=reporting
        ),
        "page_obj": page_obj,
        "enriched_stations": enriched_stations,
        "total_count": paginator.count,
        "q": q,
        "source": source,
        "source_phrase": source_phrase,
        "active": active,
        "active_choices": [("1", "Syncing"), ("0", "Not syncing"), ("all", "All")],
        "reporting": reporting,
        "data_sources": DataSource.objects.filter(is_active=True).order_by("code"),
        "located_count": MonitoredStation.objects.filter(
            location__isnull=False
        ).count(),
        "result_pks": [s.pk for s in stations_ordered],
        # The map keys the hand station's plain mark only when it draws one.
        "hand_key": any(
            s.data_source.is_manual and s.location is not None for s in stations_ordered
        ),
        "line": line,
        "hx_request": bool(request.headers.get("HX-Request")),
    }
    return list_response(
        request,
        page_template="datasync/station_list.html",
        results_template="datasync/partials/_station_list_results.html",
        context=context,
    )


def _station_point_geojson(station: MonitoredStation) -> dict | None:
    """Point GeoJSON for the persistent detail map, or None for a station with no location."""
    # Point GeoJSON for the PERSISTENT detail map. OH2O.detailPaneMap reads this
    # FeatureCollection, detects the point geometry, and draws the shared station
    # symbology (red glow + marker + label) — the same call Wells/PODs use. A
    # Python object (not a json.dumps string): the template escapes it via
    # json_script so station_name / external_station_id can't break out of
    # <script>.
    geojson = None
    if station.location:
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [station.location.x, station.location.y],
                    },
                    "properties": {
                        "station_name": station.station_name,
                        "external_station_id": station.external_station_id,
                    },
                }
            ],
        }
    return geojson


def _published_statistics(station: MonitoredStation) -> dict[str, list[str]]:
    """The statistics this station has published for each parameter code, sorted."""
    # Only parameters this station has ACTUALLY published, not the declared sensor
    # list, so it never offers an empty option for a sensor the site doesn't
    # measure (matches station_chart_data). A source with no statistic holds one
    # blank entry per parameter.
    rows = (
        DataRecordStaging.objects.current()
        .filter(station=station, status="published")
        .order_by()  # clear Meta.ordering (-observation_date) so DISTINCT keys on code+statistic alone
        .values_list("parameter_code", "statistic")
        .distinct()
    )
    held: dict[str, list[str]] = {}
    for code, statistic in rows:
        held.setdefault(code, []).append(statistic)
    for statistics in held.values():
        statistics.sort()
    return held


def _named_statistic(
    statistics_by_code: dict[str, list[str]], code: str, statistic: str
) -> str:
    """The statistic to put in a label: only where the station holds more than one."""
    return statistic if len(statistics_by_code.get(code, ())) > 1 else ""


def _multi_statistic_pairs(station_ids: list[int]) -> set[tuple[int, str]]:
    """The (station id, parameter code) pairs that hold more than one published statistic.

    Takes ids, not a station queryset: see ``stations_freshness_geojson`` for what the join costs.
    """
    rows = (
        DataRecordStaging.objects.current()
        .filter(station_id__in=station_ids, status="published")
        .order_by()
        .values("station_id", "parameter_code")
        .annotate(n=Count("statistic", distinct=True))
        .filter(n__gt=1)
    )
    return {(r["station_id"], r["parameter_code"]) for r in rows}


def _latest_parameter_readings(
    station: MonitoredStation, source_code: str, statistics_by_code: dict[str, list[str]]
) -> list[dict]:
    """The newest published value for each measured parameter and statistic."""
    # At-a-glance current readings: the newest published value per parameter (and
    # per statistic, where a source publishes several). Read straight from
    # published DataRecordStaging; the scheduled sync writes
    # these; the view never calls the external API (a slow provider would hang the page).
    latest_readings = []
    for code in sorted(statistics_by_code):
        for statistic in statistics_by_code[code]:
            rec = (
                DataRecordStaging.objects.current()
                .filter(
                    station=station, status="published",
                    parameter_code=code, statistic=statistic,
                )
                .order_by("-observation_date")
                .first()
            )
            if rec is not None:
                # The shared label is "Name (unit)"; strip only the trailing unit
                # parenthetical (keeps qualifiers like "(ASCE)") since the card shows
                # the unit beside the value, which avoids "Air Temperature (F) … 82.3 F".
                label = get_parameter_label(
                    source_code, code,
                    _named_statistic(statistics_by_code, code, statistic),
                )
                label = re.sub(r"\s*\([^)]*\)\s*$", "", label) or label
                latest_readings.append({
                    "label": label,
                    "value": rec.value,
                    "unit": rec.unit,
                    "observation_date": rec.observation_date,
                })
    return latest_readings


def _reading_key(rec):
    return (rec.parameter_code, rec.statistic, rec.observation_date)


def _first_values(station, records):
    """``{key: first row}`` for the readings among ``records`` that a source revised.

    One query finds the replaced rows of the shown readings; the first of a
    chain (the lowest id, written first) is the one the card strikes.
    """
    keyed = [rec for rec in records if rec.replaces_id is not None]
    if not keyed:
        return {}
    found = {}
    replaced = (
        DataRecordStaging.objects.filter(
            station=station,
            replaced_at__isnull=False,
            observation_date__in={rec.observation_date for rec in keyed},
            parameter_code__in={rec.parameter_code for rec in keyed},
        )
        .order_by("pk")
        .only("parameter_code", "statistic", "observation_date", "value", "unit")
    )
    wanted = {_reading_key(rec) for rec in keyed}
    for row in replaced:
        key = _reading_key(row)
        if key in wanted:
            found.setdefault(key, row)
    return found


def _readings_card_context(
    station, statistics_by_code=None, *, void_key=None, void_reason="", void_error="",
    notice="", warning="",
):
    """What the "Readings, newest first" card shows.

    ``recent_records`` is the station's ten newest published readings, as ever.
    ``card_records`` is what the card prints: those, plus (at a station entered by
    hand) the readings a person typed and later voided. A published reading a person
    typed carries ``typed`` (its ``TypedReading``), and that is the row that takes the
    "..." menu; a voided one has no published copy any more (it left the chart when it
    was voided, and a replaced one's copy moved to the corrected reading) and is listed struck
    with its line. Readings a provider sent never get
    a menu.
    """
    source_code = station.data_source.code
    is_manual = station.data_source.is_manual
    if statistics_by_code is None:
        statistics_by_code = _published_statistics(station)

    recent_records = list(
        DataRecordStaging.objects.current().filter(station=station)
        .select_related("typed_record")
        .order_by("-observation_date")[:10]
    )
    earlier = _first_values(station, recent_records)
    for rec in recent_records:
        # What the source sent first, for a reading it later revised.
        rec.earlier = earlier.get(_reading_key(rec))
        rec.param_display = get_parameter_label(
            source_code, rec.parameter_code,
            _named_statistic(statistics_by_code, rec.parameter_code, rec.statistic),
        )
        # The note a person typed with the reading, drawn under its parameter.
        rec.note = (rec.raw_data or {}).get("notes", "") if is_manual else ""
        rec.typed = getattr(rec, "typed_record", None)

    card_records = list(recent_records)
    typed = [rec.typed for rec in recent_records if rec.typed is not None]
    if is_manual:
        voided = list(
            TypedReading.objects.filter(station=station)
            .filter(Q(voided_at__isnull=False) | Q(replaced_at__isnull=False))
            .select_related("voided_by")
            .order_by("-observation_date", "-pk")[:10]
        )
        for reading in voided:
            card_records.append(SimpleNamespace(
                observation_date=reading.observation_date,
                param_display=get_parameter_label(
                    source_code, reading.parameter_code,
                    _named_statistic(statistics_by_code, reading.parameter_code, ""),
                ),
                note=reading.notes, value=reading.value, unit="",
                status="voided" if reading.voided_at is not None else "replaced",
                typed=reading,
            ))
        # Newest day first, then newest pk. A published reading's time becomes the
        # site's local date so it sorts beside the typed readings, which have a date.
        def _card_sort_key(rec):
            when = rec.observation_date
            if isinstance(rec, SimpleNamespace):
                return (when, rec.typed.pk)
            if isinstance(when, datetime):
                when = timezone.localdate(when) if timezone.is_aware(when) else when.date()
            return (when, rec.pk)

        card_records.sort(key=_card_sort_key, reverse=True)
        typed += voided
    mark_actions(
        typed, can_write=True, finalized=corrections.finalized_ranges(), void_key=void_key,
    )
    revised_count = DataRecordStaging.objects.current().filter(
        station=station, replaces__isnull=False
    ).count()
    return {
        "recent_records": recent_records,
        "card_records": card_records,
        "station": station,
        "revised_count": revised_count,
        "revised_source": freshness.source_display(source_code),
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
        "notice": notice,
        "warning": warning,
    }


def render_station_readings(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The readings card for the station ``row`` belongs to (core.corrections_views.TABLES)."""
    context = _readings_card_context(
        row.station, void_key=void_key, void_reason=void_reason, void_error=void_error,
        notice=notice, warning=warning,
    )
    return render(request, "datasync/partials/_station_readings_card.html", context)


def _station_detail_context(station, *, reading_errors=None, reading_values=None):
    """Build the per-station detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.

    ``reading_errors`` and ``reading_values`` are what a refused Add a reading
    form hands back: the sentences, and what was typed.
    """
    source_code = station.data_source.code
    is_manual = station.data_source.is_manual

    statistics_by_code = _published_statistics(station)

    card = _readings_card_context(station, statistics_by_code)
    recent_records = card["recent_records"]

    recent_logs = [] if is_manual else DataSyncLog.objects.filter(
        data_source=station.data_source
    ).order_by("-started_at")[:10]

    geojson = _station_point_geojson(station)

    # Freshness drives the telemetry chart's line colour (source-aware).
    station_freshness = freshness.classify_freshness(
        source_code, station.last_data_at, timezone.now()
    )

    # The chart's dropdowns list each parameter once; the Parameters pills list
    # each (parameter, statistic) the station holds.
    enriched_parameters = [
        {"code": code, "label": get_parameter_label(source_code, code)}
        for code in sorted(statistics_by_code)
    ]
    parameter_pills = [
        get_parameter_label(
            source_code, code, _named_statistic(statistics_by_code, code, statistic)
        )
        for code in sorted(statistics_by_code)
        for statistic in statistics_by_code[code]
    ]

    latest_readings = _latest_parameter_readings(station, source_code, statistics_by_code)

    context = {
        "station": station,
        "is_manual": is_manual,
        "recent_records": recent_records,
        "card_records": card["card_records"],
        "revised_count": card["revised_count"],
        "revised_source": card["revised_source"],
        "latest_readings": latest_readings,
        "recent_logs": recent_logs,
        "geojson": geojson,
        # The detail map draws the station in the mark for what it measures.
        "station_mark": MARKS[station_measures(source_code, station.parameters)],
        "station_freshness": station_freshness,
        # The badge's tooltip states the limits for this station's
        # source, read from datasync/freshness.py, never typed in the template.
        "freshness_thresholds": freshness.freshness_thresholds(
            source_code, station.data_source.name
        ),
        "chart_data_url": f"/datasync/stations/{station.pk}/chart-data/",
        "enriched_parameters": enriched_parameters,
        "parameter_pills": parameter_pills,
        # When the schedule next fetches this station's readings, read from
        # crontab.txt; None when that file cannot be read.
        **fetch_now.block_context(station),
        "reading_parameters": manual_parameter_choices() if is_manual else [],
        "reading_errors": reading_errors or [],
        "reading_values": reading_values or {
            "observation_date": typed_readings.today().isoformat(),
            "parameter": "00065",
            "value": "",
            "notes": "",
        },
    }
    return context


@login_required
def station_detail(request, pk):
    """A single monitoring station's full-width detail page.

    Stations are the overview→detail outlier among the Water-Data screens: the
    detail is the destination people come for (live map, telemetry chart, sync
    logs, records), so it gets its own full-width page rather than a master-detail
    half-pane. Reached from a row or a map point on the stations overview.
    """
    station = get_object_or_404(
        MonitoredStation.objects.select_related("data_source"), pk=pk
    )
    return render(
        request, "datasync/station_detail.html", _station_detail_context(station)
    )


#: Readings on one page of the revised-readings list.
REVISED_PAGE_SIZE = 100


def _day_words(moment):
    """A date or moment as the revised list prints it, in the site's zone: Nov 3, 2026."""
    if moment is None:
        return None
    day = timezone.localtime(moment).date() if isinstance(moment, datetime) else moment
    return f"{day:%b} {day.day}, {day.year}"


def _paging_words(page, per_page):
    """The words at the head of the list and the foot links: ``(head, has_next, has_back)``."""
    total = page.paginator.count
    if total <= per_page:
        return f"Showing all {total}", False, False
    if page.number == 1:
        return f"Showing the {per_page} newest of {total}", page.has_next(), False
    return (
        f"Showing {page.start_index()} to {page.end_index()} of {total}",
        page.has_next(),
        True,
    )


@login_required
@require_http_methods(["GET"])
def station_revised(request, pk):
    """The readings the station's source revised after OpenH2O first fetched them.

    One row per replaced reading, newest observation first: the figure the source
    sent first, the figure that stands now, the date the source puts on the new
    value (a source that dates nothing has no Revised column) and the day OpenH2O
    fetched it. A page is 100 rows; the queries do not grow with the rows.
    """
    station = get_object_or_404(
        MonitoredStation.objects.select_related("data_source"), pk=pk
    )
    source_code = station.data_source.code
    replaced = (
        DataRecordStaging.objects.filter(station=station, replaced_at__isnull=False)
        .select_related("replaced_by")
        .order_by("-observation_date", "parameter_code", "statistic", "pk")
    )
    paginator = Paginator(replaced, REVISED_PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page", 1))
    rows = list(page)

    dated = DataRecordStaging.objects.filter(
        station=station, replaces__isnull=False, raw_data__has_key="last_modified"
    ).exists()
    standing = {}
    if rows:
        found = DataRecordStaging.objects.current().filter(
            station=station,
            observation_date__in={r.observation_date for r in rows},
            parameter_code__in={r.parameter_code for r in rows},
        )
        standing = {_reading_key(r): r for r in found}
    statistics_by_code = _published_statistics(station) if rows else {}

    listed = []
    for row in rows:
        now = standing.get(_reading_key(row))
        replacing = row.replaced_by
        said = None
        if dated:
            said = _day_words(source_date(replacing.raw_data)) or "Not stated"
        listed.append({
            "date": _day_words(row.observation_date),
            "parameter": get_parameter_label(
                source_code, row.parameter_code,
                _named_statistic(statistics_by_code, row.parameter_code, row.statistic),
            ),
            "value": now.value if now is not None else None,
            "unit": now.unit if now is not None else "",
            "earlier": row.value,
            "revised": said,
            "received": _day_words(replacing.created_at),
        })

    head, has_next, has_back = _paging_words(page, REVISED_PAGE_SIZE)
    context = {
        "station": station,
        "source_word": freshness.source_display(source_code),
        "rows": listed,
        "has_revised_dates": dated,
        "total": paginator.count,
        "paging_head": head,
        "next_page": page.next_page_number() if has_next else None,
        "show_back": has_back,
    }
    return render(request, "datasync/station_revised.html", context)


@login_required
@require_http_methods(["POST"])
def station_toggle(request, pk):
    """Toggle is_active for a monitoring station. Returns updated toggle partial."""
    station = get_object_or_404(MonitoredStation, pk=pk)
    station.is_active = not station.is_active
    station.save(update_fields=["is_active", "updated_at"])
    return render(request, "datasync/partials/_station_toggle.html", {"station": station})


@login_required
@require_http_methods(["POST"])
def station_fetch_now(request, pk):
    """Update this station's readings now: start the run and return the polling block.

    The run is a detached ``manage.py sync_source`` (datasync/fetch_now.py). A
    press while a run for this station is going starts nothing and says so. A
    Viewer never gets here: ReadOnlyMiddleware refuses the POST first.
    """
    station = get_object_or_404(
        MonitoredStation.objects.select_related("data_source"), pk=pk
    )
    if not request.user.can_write:
        return read_only_response(request)
    if not fetch_now.can_fetch(station):
        return HttpResponseForbidden()
    log, started = fetch_now.start_fetch(station)
    context = fetch_now.block_context(
        station, log=log, notice=None if started else "An update is already running."
    )
    return render(request, "datasync/partials/_fetch_now.html", context)


@login_required
def station_fetch_status(request, pk, log_pk):
    """The fetch block as one run stands: still fetching, or what it got."""
    station = get_object_or_404(
        MonitoredStation.objects.select_related("data_source"), pk=pk
    )
    log = get_object_or_404(DataSyncLog, pk=log_pk, station=station)
    return render(
        request, "datasync/partials/_fetch_now.html",
        fetch_now.block_context(station, log=log),
    )


@login_required
@require_http_methods(["POST"])
def station_reading_add(request, pk):
    """Save one reading a person typed at a station entered by hand.

    A writer only (a Viewer is refused by ReadOnlyMiddleware, and again here).
    At any other source's station nothing is saved: the public service is the
    record there. A bad form comes back with its sentences and what was typed.
    """
    station = get_object_or_404(
        MonitoredStation.objects.select_related("data_source"), pk=pk
    )
    if not request.user.can_write:
        return read_only_response(request)
    if not station.data_source.is_manual:
        return render(
            request, "datasync/station_detail.html",
            _station_detail_context(station, reading_errors=[typed_readings.ONLY_BY_HAND]),
            status=403,
        )
    clean, errors = typed_readings.validate(request.POST)
    if clean is not None:
        try:
            typed_readings.save_reading(station, request.user, clean)
        except typed_readings.DuplicateReading:
            errors = [typed_readings.DUPLICATE]
    if not errors:
        return redirect("datasync:station_detail", pk=station.pk)
    return render(
        request, "datasync/station_detail.html",
        _station_detail_context(
            station,
            reading_errors=errors,
            reading_values={
                "observation_date": request.POST.get("observation_date", ""),
                "value": request.POST.get("value", ""),
                "parameter": request.POST.get("parameter", ""),
                "notes": request.POST.get("notes", ""),
            },
        ),
    )


@login_required
def station_add(request):
    """Form to add a custom monitoring station."""
    if request.method == "POST":
        source_id = request.POST.get("data_source")
        external_id = request.POST.get("external_station_id", "").strip()
        name = request.POST.get("station_name", "").strip()
        lat_raw = request.POST.get("lat", "").strip()
        lng_raw = request.POST.get("lng", "").strip()

        errors = []
        data_source = None
        if source_id:
            try:
                data_source = DataSource.objects.get(pk=int(source_id))
            except (ValueError, DataSource.DoesNotExist):
                data_source = None
        if data_source is None:
            errors.append("Choose a data source.")
        if not external_id:
            errors.append("Enter the station ID.")
        if not name:
            errors.append("Enter the station name.")
        try:
            lat = float(lat_raw)
            lng = float(lng_raw)
        except (ValueError, TypeError):
            errors.append("Enter the latitude and longitude in decimal degrees.")
            lat = lng = None

        # A source and ID already on file (unique_together) was a server error.
        if data_source is not None and external_id and MonitoredStation.objects.filter(
            data_source=data_source, external_station_id=external_id
        ).exists():
            errors.append(f"{data_source.name} station {external_id} is already on file.")

        if not errors:
            station = MonitoredStation.objects.create(
                data_source=data_source,
                external_station_id=external_id,
                station_name=name,
                location=Point(lng, lat, srid=4326),
                is_active=True,
            )
            return redirect("datasync:station_detail", pk=station.pk)

        context = {
            "data_sources": DataSource.objects.filter(is_active=True).order_by("code"),
            "errors": errors,
            "form_data": request.POST,
        }
        return render(request, "datasync/station_add.html", context)

    context = {
        "data_sources": DataSource.objects.filter(is_active=True).order_by("code"),
    }
    return render(request, "datasync/station_add.html", context)


def _classify_active_stations(
    active_stations: QuerySet[MonitoredStation], now: datetime
) -> tuple[dict, int, int, int]:
    """Each active station's freshness class, plus the fresh, stale and dead counts."""
    # One pass over every active station, source-aware (never a query per
    # state). The per-station result is kept so the
    # station_list build below classifies each station exactly once.
    station_freshness_by_pk = {}
    fresh_count = stale_count = dead_count = 0
    for s in active_stations:
        cls = freshness.classify_freshness(s.data_source.code, s.last_data_at, now)
        station_freshness_by_pk[s.pk] = cls
        if cls == "fresh":
            fresh_count += 1
        elif cls == "stale":
            stale_count += 1
        else:
            dead_count += 1
    return station_freshness_by_pk, fresh_count, stale_count, dead_count


def _dashboard_sparklines(raw_records: dict) -> dict:
    """Build sparkline SVG path strings per station (None when fewer than two readings)."""
    station_sparklines: dict[int, str | None] = {}
    for sid, values in raw_records.items():
        # Reverse so oldest is on left
        vals = list(reversed(values))
        numeric = [float(v) for v in vals if v is not None]
        if len(numeric) < 2:
            station_sparklines[sid] = None
            continue
        min_v = min(numeric)
        max_v = max(numeric)
        span = max_v - min_v if max_v != min_v else 1.0
        width = 120
        height = 40
        n = len(numeric)
        points = []
        for i, v in enumerate(numeric):
            x = round(i * (width - 1) / (n - 1), 2)
            y = round(height - ((v - min_v) / span) * (height - 6) - 2, 2)
            points.append(f"{x},{y}")
        station_sparklines[sid] = " ".join(points)
    return station_sparklines


def _dashboard_station_rows(
    active_stations: QuerySet[MonitoredStation],
    station_freshness_by_pk: dict,
    latest_value: dict,
    latest_unit: dict,
    station_sparklines: dict,
) -> list[dict]:
    """One row per active station for the dashboard's map and list."""
    # Determine freshness class for each active station (source-aware)
    station_list = []
    for s in active_stations:
        fresh_class = station_freshness_by_pk[s.pk]
        latest_tooltip = _latest_reading_tooltip(
            latest_value.get(s.pk), latest_unit.get(s.pk, "")
        )
        station_list.append({
            # The source's name, not its code.
            "source_display": freshness.source_display(s.data_source.code),
            "station": s,
            "freshness": fresh_class,
            "sparkline_points": station_sparklines.get(s.pk),
            "latest_tooltip": latest_tooltip,
        })
    return station_list


def _openet_allowance_context() -> dict:
    """The OpenET allowance figures the dashboard card shows, with their source and tier."""
    # OpenET allowance. Two numbers with two different meanings, and the screen
    # has to say which one it is showing.
    #
    # When OpenET answers, its own figures win: it counts requests across the
    # whole account, including any spent outside this deployment, and it is the
    # only thing that can answer the allowance question at all. When it does
    # not answer, we fall back to the local count of rows this platform charged
    # itself for, against the configured allowance — an honest estimate, and
    # labelled as one rather than dressed up as the provider's word.
    #
    # No outbound call happens here: account_status() is served from the
    # day-long cache on every render but the first.
    from datasync.adapters.openet import OpenETAdapter

    openet_status = OpenETAdapter().account_status()
    _, local_used, local_limit = OpenETCache.check_budget()
    if openet_status["source"] == "provider":
        openet_used = openet_status["used"]
        openet_limit = openet_status["limit"]
    else:
        openet_used = local_used
        openet_limit = local_limit
    return {
        "openet_used": openet_used,
        # The requests this site's own record holds for the month, in every case.
        "openet_site_used": OpenETCache.monthly_query_count(),
        "openet_limit": openet_limit,
        "openet_source": openet_status["source"],
        "openet_tier": openet_status["tier"],
        "openet_fallback_reason": openet_status["reason"],
        "openet_remaining": max(openet_limit - openet_used, 0),
        # Burnt orange at four-fifths spent, because the allowance does not
        # refill until the 1st and there is nothing to do about it afterwards.
        # Never alarm red: running low is a budget state, not a hard error.
        "openet_low": bool(openet_limit) and openet_used >= 0.8 * openet_limit,
    }


@login_required
def monitoring_dashboard(request):
    """Monitoring dashboard with station health stats, sparklines, and freshness map."""
    now = timezone.now()

    boundary = Boundary.objects.first()

    # Show ALL active monitored stations, not only those inside the GSA polygon.
    # Agencies legitimately track reservoirs and upstream river gauges that sit
    # outside their own boundary (e.g. the dam that feeds them), so geo-filtering
    # the monitoring view just hides relevant stations.
    active_stations = MonitoredStation.objects.filter(
        is_active=True
    ).exclude(
        data_source__code=MANUAL_SOURCE_CODE
    ).select_related("data_source").order_by("data_source__code", "station_name")

    station_freshness_by_pk, fresh_count, stale_count, dead_count = (
        _classify_active_stations(active_stations, now)
    )
    total_active = fresh_count + stale_count + dead_count
    shown = fresh_count + stale_count
    freshness_line = _dashboard_freshness_line(
        total_active, fresh_count, stale_count, dead_count
    )

    # The boundary line counts the
    # active stations outside the boundary instead of assuming some are.
    outside_count = (
        active_stations.exclude(location__within=boundary.geometry).count()
        if boundary and boundary.geometry else 0
    )

    # Per-source status, source-aware freshness (not boundary-scoped — see above)
    source_status_list = _build_source_status(None, now)
    n_sources = len(source_status_list)

    # Each active station's trend line: ten readings of one measurement.
    station_ids = list(active_stations.values_list("pk", flat=True))
    raw_records, latest_value_dash, latest_unit_dash = _trend_readings(station_ids)
    station_sparklines = _dashboard_sparklines(raw_records)
    station_list = _dashboard_station_rows(
        active_stations,
        station_freshness_by_pk,
        latest_value_dash,
        latest_unit_dash,
        station_sparklines,
    )

    context = {
        "source_status_list": source_status_list,
        "n_sources": n_sources,
        "stale_count": stale_count,
        "fresh_count": fresh_count,
        "dead_count": dead_count,
        "total_active": total_active,
        "shown": shown,
        "freshness_line": freshness_line,
        # The dashboard's map draws every located station, a hand one in its plain mark.
        "hand_key": MonitoredStation.objects.filter(
            location__isnull=False, data_source__code=MANUAL_SOURCE_CODE
        ).exists(),
        "station_list": station_list,
        **_openet_allowance_context(),
        "boundary_name": boundary.name if boundary else None,
        "outside_count": outside_count,
    }

    if request.headers.get("HX-Request"):
        return render(request, "datasync/partials/_monitoring_content.html", context)

    return render(request, "datasync/monitoring_dashboard.html", context)


def _chart_window_days(days_raw: str) -> int:
    """The requested window in days: 0 means all time, anything positive is at least 7."""
    try:
        days = int(days_raw)
    except (ValueError, TypeError):
        days = 0
    if days > 0:
        days = max(7, days)
    return days


def _published_parameter_units(station: MonitoredStation) -> dict[str, str]:
    """Every parameter code the station has published, mapped to its unit."""
    # STABLE parameter universe: every parameter this station has ACTUALLY
    # published. Window-independent on purpose (no date filter here), so the
    # dropdown never empties or desyncs when you change the time range. We do NOT
    # union the station's *declared* parameters — a site configured for a sensor
    # it doesn't actually report (e.g. a reservoir gauge that has Inflow declared
    # but never measures it) should not offer that empty option.
    published_param_rows = (
        DataRecordStaging.objects.current()
        .filter(station=station, status="published")
        .order_by()  # clear Meta.ordering (-observation_date) so DISTINCT keys on code+unit alone
        .values("parameter_code", "unit")
        .distinct()
    )
    return {r["parameter_code"]: r["unit"] for r in published_param_rows}


def _bare_name(label: str, unit: str) -> str:
    """A parameter label without its trailing " (unit)"."""
    if unit and label.endswith(f" ({unit})"):
        return label[: -(len(unit) + 3)]
    return label


def _chart_parameters_meta(
    source_code: str, param_codes: list[str], units_by_code: dict[str, str]
) -> list[dict]:
    """The dropdown entries: code, bare name, unit and full label for each parameter."""
    parameters_meta = []
    for code in param_codes:
        unit = units_by_code.get(code, "")
        label = get_parameter_label(source_code, code)
        parameters_meta.append(
            {"code": code, "name": _bare_name(label, unit), "unit": unit, "label": label}
        )
    return parameters_meta


def _chart_series(
    station: MonitoredStation, param: str, date_filter: dict
) -> dict[str, dict[str, float | None]]:
    """Return {statistic: {date: value}} for one parameter inside the window."""
    rows = (
        DataRecordStaging.objects.current()
        .filter(station=station, status="published", parameter_code=param, **date_filter)
        .order_by("observation_date")
        .values("observation_date", "value", "statistic")
    )
    out: dict[str, dict[str, float | None]] = {}
    for r in rows:
        key = r["observation_date"].strftime("%Y-%m-%d")
        out.setdefault(r["statistic"], {})[key] = (
            float(r["value"]) if r["value"] is not None else None
        )
    return out


def _line_label(
    source_code: str, code: str, statistic: str, lines: int, unit: str, compare: bool
) -> str:
    """A chart line's name: today's label for a lone line, the statistic for several."""
    if lines == 1:
        return get_parameter_label(source_code, code)
    if compare:
        name = _bare_name(get_parameter_label(source_code, code), unit)
        return f"{name}, {statistic_words(statistic) or 'statistic not recorded'}"
    words = statistic_words(statistic) or "statistic not recorded"
    return words[0].upper() + words[1:]


def _chart_datasets(
    station: MonitoredStation,
    source_code: str,
    parameter: str | None,
    parameter2: str,
    units_by_code: dict[str, str],
    statistics_by_code: dict[str, list[str]],
    date_filter: dict,
) -> tuple[list[str], list[dict]]:
    """The shared date axis and one dataset per statistic of each selected parameter."""
    datasets = []
    labels: list[str] = []
    if parameter:
        primary = _chart_series(station, parameter, date_filter)
        secondary = _chart_series(station, parameter2, date_filter) if parameter2 else {}
        # Shared, sorted date axis across every line.
        days: set[str] = set()
        for series in (*primary.values(), *secondary.values()):
            days |= set(series)
        labels = sorted(days)
        for code, series_by_stat, axis, compare in (
            (parameter, primary, "y", False),
            (parameter2, secondary, "y1", True),
        ):
            if not code:
                continue
            # Every statistic the station holds draws a line, window or not, so
            # the names and the legend do not change with the range.
            statistics = statistics_by_code.get(code) or [""]
            for statistic in statistics:
                datasets.append({
                    "label": _line_label(
                        source_code, code, statistic, len(statistics),
                        units_by_code.get(code, ""), compare,
                    ),
                    "data": [series_by_stat.get(statistic, {}).get(d) for d in labels],
                    "parameter_code": code,
                    "statistic": statistic,
                    "unit": units_by_code.get(code, ""),
                    "axis": axis,
                })
    return labels, datasets


@login_required
def station_chart_data(request, pk):
    """
    Return JSON chart data for a station's telemetry.

    Robustness contract that fixes the "graph goes blank on range change" bug:
      * The list of available parameters is STABLE — derived from all published
        records for the station (plus the station's declared parameters), NOT
        from whatever happens to fall inside the selected time window. So the
        dropdown never empties and never desyncs when you switch ranges.
      * A selected parameter that has no data in the chosen window returns empty
        series + the full parameter list, so the page shows a clean "no data for
        this period" message instead of a blank canvas with a broken dropdown.
      * An optional second parameter (``parameter2``) is returned as a separate
        series so two variables (e.g. flow + stage) can be compared.
      * A parameter appears once in the list however many daily statistics the
        station holds for it; each statistic is its own dataset.
    """
    station = get_object_or_404(MonitoredStation, pk=pk)
    source_code = station.data_source.code

    parameter = request.GET.get("parameter", "").strip()
    parameter2 = request.GET.get("parameter2", "").strip()
    days = _chart_window_days(request.GET.get("days", "0"))

    date_filter = {}
    if days > 0:
        date_filter["observation_date__gte"] = timezone.now() - timedelta(days=days)

    units_by_code = _published_parameter_units(station)
    statistics_by_code = _published_statistics(station)
    param_codes = sorted(units_by_code.keys())

    # Resolve the selected parameter(s) against the stable universe.
    if not parameter or parameter not in param_codes:
        parameter = param_codes[0] if param_codes else None
    if parameter2 and (parameter2 not in param_codes or parameter2 == parameter):
        parameter2 = ""

    parameters_meta = _chart_parameters_meta(source_code, param_codes, units_by_code)
    labels, datasets = _chart_datasets(
        station, source_code, parameter, parameter2, units_by_code,
        statistics_by_code, date_filter,
    )

    result = {
        "labels": labels,
        "datasets": datasets,
        "parameters": parameters_meta,
        "selected_parameter": parameter,
        "selected_parameter2": parameter2 or None,
        "days": days,
    }
    return JsonResponse(result)


@login_required
def stations_freshness_geojson(request):
    """Return every LOCATED station as GeoJSON with freshness metadata.

    Filtering on ``is_active=True`` here, as the list's default does, would make
    the two agree only by coincidence: filtering "Not syncing" on the list
    would leave the map drawing only the active stations, with nothing on screen
    for the ones the list was showing. So every located station draws here, active
    or not, and ``is_active`` rides along in properties so the follow helper
    (which filters by the list's own pks, honouring all four of its filters)
    is what actually decides what's on screen — never this endpoint.
    """
    now = timezone.now()

    stations = list(
        MonitoredStation.objects.filter(location__isnull=False).select_related("data_source")
    )
    # The readings are filtered by these ids, never by a station queryset. PostgreSQL expects
    # one row from the "not replaced" half of current(), so given a join it compared every
    # reading with every station: 6.7 seconds for 98,874 readings and 335 stations.
    station_ids = [s.pk for s in stations]

    # Latest published reading (value/unit/parameter) per station, so the map
    # popup shows the actual measurement, not just a freshness colour. The database
    # keeps the first row of each station, newest first, so only those are read.
    reading_rows = (
        DataRecordStaging.objects.current()
        .filter(station_id__in=station_ids, status="published")
        # LATEST_READING_ORDER: newest, then the lowest statistic (the daily high,
        # 00001, where a station holds several), then the lowest parameter code. The
        # trend lines on the dashboard and the stations list take the same order.
        .order_by("station_id", *LATEST_READING_ORDER)
        .distinct("station_id")
        .values("station_id", "value", "unit", "parameter_code", "statistic")
    )
    latest_reading = {row["station_id"]: row for row in reading_rows}
    multi_statistic = _multi_statistic_pairs(station_ids)

    features = []
    for s in stations:
        # A hand station has no cadence to be behind on (the list, the station
        # page and the dashboard give it no freshness), so the map draws it in
        # the station's plain mark under its source's name.
        fresh_class = (
            "manual" if s.data_source.is_manual
            else freshness.classify_freshness(s.data_source.code, s.last_data_at, now)
        )
        hours_since = (
            (now - s.last_data_at).total_seconds() / 3600
            if s.last_data_at else None
        )

        reading = latest_reading.get(s.pk)
        latest_value = None
        latest_unit = ""
        latest_param = ""
        if reading and reading["value"] is not None:
            try:
                latest_value = round(float(reading["value"]), 2)
            except (ValueError, TypeError):
                latest_value = None
            latest_unit = reading["unit"] or ""
            latest_param = get_parameter_label(
                s.data_source.code, reading["parameter_code"],
                reading["statistic"]
                if (s.pk, reading["parameter_code"]) in multi_statistic else "",
            )

        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [s.location.x, s.location.y],
            },
            "properties": {
                "pk": s.pk,
                "station_name": s.station_name,
                # The map label, code prefix stripped.
                "label": map_label(s.station_name or ""),
                "external_station_id": s.external_station_id,
                "data_source_code": s.data_source.code,
                "is_active": s.is_active,
                "freshness": fresh_class,
                # The map draws a station by what it measures (datasync/measures.py).
                "measures": station_measures(s.data_source.code, s.parameters),
                "hours_since_data": round(hours_since, 1) if hours_since is not None else None,
                "last_data_at": s.last_data_at.isoformat() if s.last_data_at else None,
                "latest_value": latest_value,
                "latest_unit": latest_unit,
                "latest_parameter": latest_param,
            },
        })

    data = {"type": "FeatureCollection", "features": features}
    return HttpResponse(json.dumps(data), content_type="application/json")


@public_in_open_demo
def stations_geojson(request):
    """Return all active monitored stations as a GeoJSON FeatureCollection."""
    stations = MonitoredStation.objects.filter(
        is_active=True, location__isnull=False
    ).select_related("data_source")

    features = []
    for s in stations:
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [s.location.x, s.location.y],
                },
                "properties": {
                    "pk": s.pk,
                    "station_name": s.station_name,
                    "external_station_id": s.external_station_id,
                    "data_source_code": s.data_source.code,
                    "is_active": s.is_active,
                    "last_data_at": s.last_data_at.isoformat() if s.last_data_at else None,
                    # The map draws a station by what it measures (datasync/measures.py).
                    "measures": station_measures(s.data_source.code, s.parameters),
                },
            }
        )

    data = {"type": "FeatureCollection", "features": features}
    return HttpResponse(json.dumps(data), content_type="application/json")
