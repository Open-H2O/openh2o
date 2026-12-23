# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Geography views.

The map and zone surfaces: the interactive MapLibre map (map_view), zone
management (list/detail/create, parcel assignment), and the per-district
year-end recovery-horizon override. Also serves the spatial layers as GeoJSON
endpoints — boundaries, zones, flowlines, zone labels, and the tie lines that
draw wells and points of diversion to the parcel centroids they serve.
"""
import hashlib
import json
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Polygon
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.serializers import serialize
from django.db.models import Count, Max, Q, QuerySet, Sum
from django.http import HttpResponse, HttpResponseNotModified
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounting.models import AllocationPlan
from accounting.services import (
    current_period_id as compute_current_period_id,
    supply_kind_lines,
    zone_credit_sources,
    zone_parcel_ids as parcels_in_zone,
    zone_pool_sources,
)
from core.access import admin_required, public_in_open_demo
from core.constants import RECOVERY_HORIZON_CHOICES
from core.map_labels import map_label
from core.models import SiteConfig
from core.modules import is_enabled
from core.workspace import detail_response, list_response
from geography.forms import ZoneForm
from geography.models import Boundary, Flowline, ParcelZone, Zone
from parcels.models import Parcel, ParcelLedger
from wells.models import WellIrrigatedParcel


# ---------------------------------------------------------------------------
# Map
# ---------------------------------------------------------------------------


@public_in_open_demo
def map_view(request):
    """Interactive map with all spatial layers. Uses map-engine.js."""
    center_lng = -119.5
    center_lat = 37.5
    zoom = 6

    # Default the map to the Merced Subbasin (the v1.9 demonstration area).
    # Fall back to any boundary so a fresh / non-Merced install still frames.
    boundary = (
        Boundary.objects.filter(name="Merced Subbasin").first()
        or Boundary.objects.first()
    )
    if boundary and boundary.geometry:
        centroid = boundary.geometry.centroid
        center_lng = centroid.x
        center_lat = centroid.y
        extent = boundary.geometry.extent
        bounds = json.dumps([
            [extent[0], extent[1]],
            [extent[2], extent[3]],
        ])
    else:
        bounds = "null"

    crop_et_choices, crop_et_count = _crop_et_layer()
    return render(request, "geography/map.html", {
        "crop_et_choices": crop_et_choices,
        "crop_et_count": crop_et_count,
        "center_lng": center_lng,
        "center_lat": center_lat,
        "zoom": zoom,
        "bounds": bounds,
    })


def _crop_et_layer():
    """The crop ET layer's chooser: each water year to date, then each month, newest first.
    Each choice carries its kind ("wy" or "month"), which picks its fixed class breaks
    (OH2O.cropET.BREAKS). Empty when the datasync module is off or no OpenET field has a figure."""
    from core.modules import is_enabled

    if not is_enabled("datasync"):
        return [], 0
    from datasync import whole_area

    choices = []
    for name, start, end, last in whole_area.water_years():
        choices.append({
            "group": "Water years",
            "kind": "wy",
            # A whole year is its name; a year in progress says its months with figures so far.
            "label": name if (last.year, last.month) == (end.year, end.month) else (
                f"{name}, {start:%b}" if (last.year, last.month) == (start.year, start.month)
                else f"{name}, {start:%b} to {last:%b}"
            ),
            "query": f"from={start:%Y-%m}&to={last:%Y-%m}",
        })
    for month in whole_area.months_with_figures():
        choices.append({
            "group": "Months", "kind": "month", "label": f"{month:%B %Y}", "query": f"month={month:%Y-%m}",
        })
    return choices, (whole_area.fields_in_area().count() if choices else 0)


# ---------------------------------------------------------------------------
# Zone management
# ---------------------------------------------------------------------------


def _zone_summary_label(q, type_label, count):
    """The panel's heading: "All zones", or what the filter selected."""
    if not q and not type_label:
        return "All zones"
    parts = [f"{count} zone" if count == 1 else f"{count} zones"]
    if type_label:
        parts.append(f"of type {type_label.lower()}")
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


def zone_summary(zones, period):
    """The figures beside the Zones map, for every zone the list's filter selects.

    ``zones`` is the filtered queryset (all pages); ``period`` the water year
    the allocation figures are for, or None. Returns the panel's groups and,
    per zone pk, the row figures the table adds (acres and each allocation's
    available, used and remaining). Allocations are grouped by kind of water
    and never added across kinds; remaining is never totalled across zones,
    because one zone's water left over does not cover another zone's use.
    """
    zones = list(zones)
    ids = [z.pk for z in zones]
    parcels_on = is_enabled("parcels")
    acres, members = {}, {}
    if parcels_on:
        for zid, pid, area in ParcelZone.objects.filter(
            zone_id__in=ids, end_date__isnull=True
        ).values_list("zone_id", "parcel_id", "parcel__area_acres"):
            members.setdefault(zid, {})[pid] = area
        for zid, parcels in members.items():
            acres[zid] = sum((a or Decimal("0")) for a in parcels.values())
    distinct = {}
    for parcels in members.values():
        distinct.update(parcels)

    type_words = dict(Zone.ZONE_TYPE_CHOICES)
    type_counts = {}
    for z in zones:
        word = type_words.get(z.zone_type, "No type")
        type_counts[word] = type_counts.get(word, 0) + 1

    per_row = {z.pk: {"acres": acres.get(z.pk), "budgets": []} for z in zones}
    kinds = {}
    no_allocation = 0
    if period is not None and is_enabled("accounting"):
        for z in zones:
            allocs = _zone_allocations(z).filter(reporting_period=period)
            rows = _zone_budgets(z, allocs, ParcelZone.objects.none())
            per_row[z.pk]["budgets"] = rows
            if not rows:
                no_allocation += 1
            for r in rows:
                name = r["water_type"].name.lower().capitalize()
                k = kinds.setdefault(name, {
                    "name": name, "is_groundwater": r.get("is_groundwater", False),
                    "available": Decimal("0"), "used": Decimal("0"),
                    "short": 0, "short_af": Decimal("0"), "left": 0,
                })
                k["available"] += r["available"]
                k["used"] += r["used"]
                # By the two decimals the rows print, so the total is the
                # sum of the figures a reader adds up from the table.
                remaining = r["remaining"].quantize(Decimal("0.01"))
                if remaining < 0:
                    k["short"] += 1
                    k["short_af"] -= remaining
                else:
                    k["left"] += 1
    summary = {
        "count": len(zones),
        "types": sorted(type_counts.items()),
        "parcels_on": parcels_on,
        "use_areas": len(distinct),
        "acres": sum((a or Decimal("0")) for a in distinct.values()),
        "kinds": sorted(kinds.values(), key=lambda k: (not k["is_groundwater"], k["name"])),
        "period": period,
        "no_allocation": no_allocation,
        "no_use_areas": sum(1 for z in zones if not members.get(z.pk)),
        "no_acres": sum(1 for a in distinct.values() if a is None),
    }
    return summary, per_row


@login_required
def zone_list(request):
    """Zones OVERVIEW: a boundary map of every zone + a searchable list.

    Zones are a Bucket-3 screen (few items, each heavy): an instance has a
    handful of bounded management areas, and each zone's detail is rich (its
    boundary mapped, assigned use areas, the allocation-vs-use table, and the
    per-district year-end-water control). So this screen is a finder, not a
    master-detail half-pane: the map up top shows all zone boundaries at once,
    the full-width list below is for finding one fast, and clicking a row (or a
    zone on the map) opens that zone's own full-width detail page. See
    ``DESIGN.md "Kinds of page"`` for why this is Bucket 3, not master-detail.

    Returns the ``_zone_list_results`` partial for an HTMX list refresh (search /
    filter / pagination, which target ``#results``), and the full page otherwise.
    """
    q = request.GET.get("q", "").strip()
    zone_type = request.GET.get("zone_type", "").strip()

    # The "N use areas" column is a claim about `parcels`. Annotating
    # unconditionally would report a truthful 0 on every row of a deployment
    # that does not track use areas at all — the same false "0 Wells" the
    # dashboard would show with wells switched off. Absent, so the column is
    # not rendered.
    queryset = Zone.objects.order_by("name")
    if is_enabled("parcels"):
        queryset = queryset.annotate(
            parcel_count=Count("parcel_zones", filter=Q(parcel_zones__end_date__isnull=True))
        )

    if q:
        queryset = queryset.filter(Q(name__icontains=q))
    if zone_type:
        queryset = queryset.filter(zone_type=zone_type)

    # Zones are bounded and few, so show them all on one page — finding one is a
    # glance plus a type-to-filter, not a paging exercise. Pagination stays as a
    # graceful fallback for an unusually large district.
    paginator = Paginator(queryset, 100)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The summary beside the map and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    from accounting.models import ReportingPeriod
    from accounting.views.accounts import _accounts_list_period

    period = None
    if is_enabled("accounting"):
        period = _accounts_list_period(
            ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
        )
    summary, per_row = zone_summary(queryset, period)
    for zone in page_obj:
        zone.list_figures = per_row.get(zone.pk, {})

    # The map card's head and the map that follows the list. Every
    # Zone carries a required ``geometry`` (see the model), so
    # ``located_count`` always equals ``all_count`` here — the shared head
    # partial still branches on it because the other overview pages'
    # geometries are optional. ``result_pks`` is the WHOLE filtered queryset's
    # pks, never the page's, because OH2O.followResults filters the map to
    # them.
    zone_type_label = dict(Zone.ZONE_TYPE_CHOICES).get(zone_type, "")
    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        "all_count": Zone.objects.count(),
        "located_count": Zone.objects.count(),
        "result_pks": list(queryset.values_list("pk", flat=True)),
        "result_located_count": queryset.count(),
        "filter_words": f"of type “{zone_type_label}”" if zone_type_label else "",
        "hx_request": bool(request.headers.get("HX-Request")),
        "q": q,
        "zone_type": zone_type,
        "zone_type_choices": Zone.ZONE_TYPE_CHOICES,
        "summary": summary,
        "summary_label": _zone_summary_label(q, zone_type_label, paginator.count),
        # The map card keys each kind of zone line the site has: a management area is always
        # keyed; a service area and the grey line (a subbasin or other area) only when one exists.
        "zone_key_service": (
            "Surface water service area" if Zone.objects.filter(zone_type="service_area").exists() else ""
        ),
        "zone_key_other": (
            "Subbasin or other area"
            if Zone.objects.exclude(zone_type__in=("management_area", "service_area")).exists() else ""
        ),
    }

    return list_response(
        request,
        page_template="geography/zone_list.html",
        results_template="geography/partials/_zone_list_results.html",
        context=context,
    )


def _zone_budget_captions(is_groundwater, period_name):
    """The three lead-panel captions for one budget row.

    Each says where the platform got the figure, in the row's own words
    (copy rule 11): a groundwater row is spent by pumping and carries a
    carry-over; a surface row is spent by delivery and never does. The period
    name is the reporting period's own ("WY 2025-2026"), so the caption reads
    as one sentence rather than a figure followed by a stamped-on date.
    """
    if is_groundwater:
        return {
            "available": f"allocation plus carry-over, {period_name}",
            "used": f"pumped, {period_name}",
            "remaining": f"available less pumped, {period_name}",
        }
    return {
        "available": f"allocation, {period_name}",
        "used": f"delivered, {period_name}",
        "remaining": f"allocation less delivered, {period_name}",
    }


def _zone_parcels_context(zone):
    """Assigned use areas for a zone, with the count and acreage the footer needs.

    Shared by the zone detail context and the assign/remove HTMX endpoints
    (``zone_parcel_assign``, ``zone_parcel_remove``) so ``_zone_parcels.html``'s
    footer reads the same computation wherever it is re-rendered. The acreage
    total is a ``Sum`` over the SAME queryset the table prints, computed here
    rather than in the template: ``Sum`` already
    excludes NULL areas, so a use area with no area on record is left out of
    the total rather than treated as zero, and the count of use areas that DO
    carry an area is tracked separately so the footer can say "N of M" when
    one is missing.
    """
    parcel_zones = ParcelZone.objects.none()
    use_area_count = 0
    use_area_with_area_count = 0
    use_area_acreage_total = Decimal("0")
    if is_enabled("parcels"):
        parcel_zones = (
            ParcelZone.objects
            .filter(zone=zone, end_date__isnull=True)
            .select_related("parcel")
            .order_by("parcel__parcel_number")
        )
        use_area_count = parcel_zones.count()
        use_area_with_area_count = parcel_zones.filter(
            parcel__area_acres__isnull=False
        ).count()
        use_area_acreage_total = parcel_zones.aggregate(
            total=Sum("parcel__area_acres")
        )["total"] or Decimal("0")
    return {
        "parcel_zones": parcel_zones,
        "use_area_count": use_area_count,
        "use_area_with_area_count": use_area_with_area_count,
        "use_area_acreage_total": use_area_acreage_total,
    }


def _zone_allocations(zone: Zone) -> QuerySet:
    """The zone's allocation plans, newest period first (none without accounting)."""
    # Allocations for this zone (any period)
    allocations = AllocationPlan.objects.none()
    if is_enabled("accounting"):
        allocations = (
            AllocationPlan.objects
            .filter(zone=zone)
            .select_related("reporting_period", "water_type")
            .order_by("-reporting_period__start_date")
        )
    return allocations


def _zone_budget_row(alloc: AllocationPlan, zone: Zone, zone_parcel_ids: list[int], reading=None) -> dict:
    """One allocation-versus-use row for the zone's budget table.

    The fields counted are the ones in the zone during the allocation's own
    period, read from their membership dates. ``zone_parcel_ids`` (the fields
    in the zone now) is accepted so callers need not change, and is not read.
    ``reading`` is a ``YearReading`` of the allocation's period; without one, the
    row reads the zone's use areas itself.
    """
    from accounting.year_reading import YearReading

    if reading is None:
        reading = YearReading(alloc.reporting_period, parcels_in_zone(zone, alloc.reporting_period))
    zone_parcel_ids = reading.zone_parcel_ids(zone)
    if (alloc.water_type.code or "").upper() == "GW":
        gw = reading.zone_groundwater_budget(zone)
        captions = _zone_budget_captions(True, alloc.reporting_period.name)
        return {
            "period": alloc.reporting_period,
            "water_type": alloc.water_type,
            # The plan row's own allocation, so a zone carrying two GW plans
            # in one period still lists two rows; `remaining` is the zone's
            # position, which is what the dashboard states as well.
            "budget": alloc.allocation_acre_feet or Decimal("0"),
            "carryover": gw["carryover"],
            # The lead panel's Available segment is the same "available"
            # `zone_groundwater_budget` already returns for `remaining` to
            # be computed from -- allocation adjusted by carry-over. Never
            # re-derived here, so it cannot drift from `remaining`.
            "available": gw["available"],
            "used": gw["used"],
            # The Used figure by kind of water, one line each with its pill,
            # on the same rows and basis as `used` (services.supply_kinds).
            "used_lines": supply_kind_lines(reading.groundwater_kind_terms(zone_parcel_ids)),
            "used_label": "pumped",
            "is_groundwater": True,
            # What the carry-over sum is made of, by kind.
            "credit_sources": zone_credit_sources(zone, alloc.reporting_period),
            # The pools stand outside Available, each on its own line.
            "pool_sources": zone_pool_sources(zone, alloc.reporting_period),
            "remaining": gw["remaining"],
            "available_caption": captions["available"],
            "used_caption": captions["used"],
            "remaining_caption": captions["remaining"],
        }
    else:
        # surface_diversion is stored NEGATIVE (production convention); the
        # delivered magnitude is its absolute value, so remaining =
        # budget − delivered reads correctly.
        used = reading.surface_delivered(zone_parcel_ids)
        used_label = "delivered"
    budget = alloc.allocation_acre_feet or Decimal("0")
    captions = _zone_budget_captions(False, alloc.reporting_period.name)
    return {
        "period": alloc.reporting_period,
        "water_type": alloc.water_type,
        "budget": budget,
        # A surface allocation has no groundwater carry-over. Absent, not
        # zero: the template dashes it rather than printing 0.00, which
        # would read as "nothing left over" instead of "not a cell here".
        "carryover": None,
        # A surface allocation has nothing to add before it is spent.
        "available": budget,
        "used": used,
        "used_lines": supply_kind_lines(reading.surface_kind_terms(zone_parcel_ids)),
        "used_label": used_label,
        "remaining": budget - used,
        "available_caption": captions["available"],
        "used_caption": captions["used"],
        "remaining_caption": captions["remaining"],
    }


def _zone_budgets(zone: Zone, allocations: QuerySet, parcel_zones: QuerySet) -> list[dict]:
    """Allocation versus use for each of the zone's allocations."""
    # Allocation vs. use: an allocation number alone doesn't tell the story —
    # an evaluator needs "of X allocated, Y was used". For each allocation, compute the
    # matching draw against the zone's parcels in that period: groundwater allocations
    # show PUMPING ONLY, metered or calculated, plus last year's carry-over; surface
    # allocations show DELIVERED canal water (the surface-delivery rows only —
    # allocations are excluded so we don't count the grant as a use).
    #
    # The groundwater branch calls `zone_groundwater_budget`, not a sum of every
    # negative billable row for the period: canal deliveries are stored negative by
    # the platform's own convention, so such a sum would put surface water inside a
    # column headed *pumped* and misstate how far under or over its groundwater
    # allocation the zone is. The dashboard's zone row calls the same function, so
    # the two screens cannot print two different remainings for one zone-period.
    from accounting.year_reading import YearReading

    zone_parcel_ids = list(parcel_zones.values_list("parcel_id", flat=True))
    readings = {}
    rows = []
    for alloc in allocations:
        period = alloc.reporting_period
        if period.pk not in readings:
            readings[period.pk] = YearReading(period, parcels_in_zone(zone, period))
        rows.append(_zone_budget_row(alloc, zone, zone_parcel_ids, reading=readings[period.pk]))
    return rows


def _current_zone_budgets(zone: Zone, budgets: list[dict]) -> list[dict]:
    """The current period's budget rows, each with its use-ledger entry count."""
    # The lead panel shows the CURRENT period's result(s) only -- the
    # same `current_period_id` helper in `accounting.services` is used by
    # the zone page, the allocations list and the ledger cannot land on
    # three different ideas of "current". A zone with two water types in one
    # period (never seen in the demonstration data, but not ruled out) gets two
    # results, side by side, each named, and they are never summed. Each current result also needs its own
    # "Recorded in: Use ledger, N entries" count, which is the SAME filter
    # `/accounting/ledger/?period=<pk>&zone=<pk>` applies (`ledger_list`,
    # `accounting/views/ledger.py`), not the billable-suppressed `period_rows` above,
    # so the count on the panel matches the count a reader finds by following
    # the link.
    current_period_pk = compute_current_period_id()
    current_budgets = [
        b for b in budgets
        if current_period_pk is not None and b["period"].pk == current_period_pk
    ]
    for b in current_budgets:
        b["ledger_count"] = (
            ParcelLedger.objects.current()
            .filter(
                reporting_period_id=b["period"].pk,
                parcel__parcel_zones__zone_id=zone.pk,
            )
            .distinct()
            .count()
        )
    return current_budgets


def _used_label_uniform(budgets: list[dict]) -> str | None:
    """The one "used" word every budget row shares, or None when they differ."""
    # Rule 9: a two-word column header that wraps stacks its second word under
    # the first, but only when every row shares the SAME word -- a zone with a
    # groundwater row ("pumped") and a surface row ("delivered") keeps the
    # plain "Used" header and the per-cell suffix it has today, because
    # stacking one word over a column of mixed words would say something false
    # about the rows that do not share it.
    used_labels = {b["used_label"] for b in budgets}
    used_label_uniform = next(iter(used_labels)) if len(used_labels) == 1 else None
    return used_label_uniform


def _zone_geojson(zone: Zone) -> dict | None:
    """GeoJSON for the zone's own boundary, or None when it has no geometry."""
    # GeoJSON for the persistent detail map. A FeatureCollection (via serialize)
    # so OH2O.detailPaneMap reads it exactly as it does for every other screen;
    # it auto-detects the zone's polygon boundary (fill + outline). A Python
    # object (or None): the template escapes it via json_script so the zone name
    # can't break out of <script>.
    geojson = None
    if zone.geometry:
        geojson = json.loads(
            serialize(
                "geojson",
                [zone],
                geometry_field="geometry",
                fields=["name", "zone_type"],
            )
        )
        # The zone's boundary is a MultiPolygon with many disjoint
        # parts (a GSA union of scattered parcels), so a symbol layer placed
        # ON this polygon source stamps the name once PER PART. `label_point`
        # ([lng, lat], the same `point_on_surface` `zone_labels_geojson` uses
        # for the full map) lets the detail map's toolkit label a single
        # point instead — one label for the whole zone.
        geojson["features"][0]["properties"]["label_point"] = [
            zone.geometry.point_on_surface.x,
            zone.geometry.point_on_surface.y,
        ]
    return geojson


def _zone_parcels_geojson(parcel_zones: QuerySet) -> dict | None:
    """GeoJSON for the zone's assigned use areas, or None when there are none to draw."""
    # The zone's assigned use areas, so the persistent map can draw
    # them beneath the boundary — the list beneath this map already names
    # them; the map drew none. None when there are none to draw, or when
    # `parcels` is off (the existing parcels_ctx gate above), so the pane's
    # `{% if parcels_geojson %}` skips the source/layers cleanly.
    parcels_geojson = None
    if is_enabled("parcels"):
        # Through the one current-records rule: a voided use area is not drawn.
        parcels_with_geometry = list(
            Parcel.objects.current()
            .filter(pk__in=parcel_zones.values("parcel_id"), geometry__isnull=False)
            .order_by("parcel_number")
        )
        if parcels_with_geometry:
            parcels_geojson = json.loads(
                serialize(
                    "geojson",
                    parcels_with_geometry,
                    geometry_field="geometry",
                    fields=["parcel_number", "area_acres"],
                )
            )
            for f in parcels_geojson["features"]:
                f["properties"]["pk"] = f.get("id")
    return parcels_geojson


def _zone_detail_context(zone):
    """Build the per-zone detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.
    """
    # Assigned parcels via ParcelZone, and the footer's count + acreage total
    # Both this and the allocations query below are queries
    # into switched-off modules under demotion. The tables are schema-resident,
    # so they answer rather than raise — an empty answer that the page then
    # presents as fact ("No parcels assigned to this zone", "No allocations for
    # this zone"), which is a statement about data rather than about
    # configuration. Empty here, and the cards that read them are guarded on
    # the same conditions.
    parcels_ctx = _zone_parcels_context(zone)
    parcel_zones = parcels_ctx["parcel_zones"]

    allocations = _zone_allocations(zone)
    budgets = _zone_budgets(zone, allocations, parcel_zones)
    current_budgets = _current_zone_budgets(zone, budgets)
    used_label_uniform = _used_label_uniform(budgets)
    geojson = _zone_geojson(zone)
    parcels_geojson = _zone_parcels_geojson(parcel_zones)

    context = {
        "zone": zone,
        "allocations": allocations,
        "budgets": budgets,
        "current_budgets": current_budgets,
        "used_label_uniform": used_label_uniform,
        "geojson": geojson,
        "parcels_geojson": parcels_geojson,
    }
    context.update(parcels_ctx)
    context.update(_recovery_horizon_context(zone))
    return context


@login_required
def zone_detail(request, pk):
    """A single zone's detail.

    On an HTMX request it returns just the ``_zone_detail_pane`` fragment (the
    workspace swaps this into ``#detail-body``); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    zone = get_object_or_404(Zone, pk=pk)
    context = _zone_detail_context(zone)
    return detail_response(
        request,
        pane_template="geography/partials/_zone_detail_pane.html",
        page_template="geography/zone_detail.html",
        context=context,
    )


# ---------------------------------------------------------------------------
# Per-district year-end-unused-water override
# ---------------------------------------------------------------------------
#
# A surface district IS its own Zone, so the per-district override of the
# agency-wide year-end policy lives on Zone.recovery_horizon. "Dense, not
# hidden": the resolved policy is always shown as one quiet line; the control to
# change it for this one district sits right beside it. Clearing the override
# sets the field back to NULL — never the literal default — so a later change to
# the agency default still flows through to this district.

# Plain-language phrasings (no internal jargon). The short phrase appears inside
# the "Using agency default (...)" line; the action label is on the buttons.
_HORIZON_PHRASE = {
    "carry_forward": "carry forward",
    "same_water_year": "expire at year-end",
}


def _recovery_horizon_context(zone):
    """Context for the per-district year-end-unused-water control.

    Resolves the effective policy (override else agency default), and reports
    whether THIS district is on the default or carries its own override, so the
    template can render the "Using agency default (...)" line vs. an explicit
    override and highlight the active choice.
    """
    from accounting.services import resolve_recovery_horizon

    agency_default = SiteConfig.objects.first()
    agency_value = (
        agency_default.default_recovery_horizon if agency_default else "carry_forward"
    )
    override = zone.recovery_horizon or None
    effective = resolve_recovery_horizon(zone)
    return {
        "zone": zone,
        "rh_override": override,  # None => using the agency default
        "rh_effective": effective,
        "rh_effective_phrase": _HORIZON_PHRASE.get(effective, effective),
        "rh_agency_phrase": _HORIZON_PHRASE.get(agency_value, agency_value),
    }


@login_required
@admin_required
@require_POST
def zone_recovery_horizon(request, pk):
    """Set or clear this district's year-end-unused-water override, HTMX-inline.

    The posted ``recovery_horizon`` is either one of the two choice strings (set
    an override) or empty / ``"default"`` (clear it). CLEARING stores NULL, not
    the agency default literal — that null is what lets a later agency-default
    change flow through to this district. Re-renders the one-line control in place
    (mirrors methodology_step_toggle's partial-swap pattern).
    """
    zone = get_object_or_404(Zone, pk=pk)
    choice = (request.POST.get("recovery_horizon") or "").strip()
    valid = {c[0] for c in RECOVERY_HORIZON_CHOICES}
    if choice in valid:
        zone.recovery_horizon = choice
    else:
        # "default" / blank / anything else => inherit the agency default (NULL).
        zone.recovery_horizon = None
    zone.save(update_fields=["recovery_horizon"])
    return render(
        request,
        "geography/partials/_zone_recovery_horizon.html",
        _recovery_horizon_context(zone),
    )


@login_required
def zone_edit(request, pk):
    """Edit a zone's name, type, description and the Delta jurisdiction rule.

    Unlike ``zone_create``, no map: geometry is drawn once at creation and is
    not reopened here. This is the general edit form: the only other zone edit,
    ``zone_recovery_horizon``, is a single-field HTMX control.
    """
    zone = get_object_or_404(Zone, pk=pk)
    if request.method == "POST":
        form = ZoneForm(request.POST, instance=zone)
        if form.is_valid():
            form.save()
            return redirect("geography:zone_detail", pk=zone.pk)
    else:
        form = ZoneForm(instance=zone)

    return render(request, "geography/zone_edit.html", {"form": form, "zone": zone})


@login_required
def zone_create(request):
    """Create a new zone with map polygon drawing."""
    if request.method == "POST":
        form = ZoneForm(request.POST)
        if form.is_valid():
            zone = form.save(commit=False)

            # Parse geometry from hidden input
            geometry_json = request.POST.get("geometry_json", "")
            geometry = _parse_polygon(geometry_json)
            if not geometry:
                return render(request, "geography/zone_create.html", {
                    "form": form,
                    "error": "This zone has no boundary yet. Click the map to draw it, then press Finish.",
                })

            zone.geometry = geometry

            # Auto-assign boundary to first Boundary object
            boundary = Boundary.objects.first()
            if not boundary:
                return render(request, "geography/zone_create.html", {
                    "form": form,
                    "error": "No boundary is on file yet. An administrator adds one with the Setup Wizard.",
                })
            zone.boundary = boundary
            zone.save()
            return redirect("geography:zone_detail", pk=zone.pk)
    else:
        form = ZoneForm()

    return render(request, "geography/zone_create.html", {"form": form})


@login_required
@require_POST
def zone_parcel_assign(request, pk):
    """Assign a parcel to a zone. Creates a ParcelZone that starts today."""
    zone = get_object_or_404(Zone, pk=pk)
    parcel_id = request.POST.get("parcel_id")
    parcel = get_object_or_404(Parcel, pk=parcel_id)

    error = None
    if not ParcelZone.objects.filter(zone=zone, parcel=parcel, end_date__isnull=True).exists():
        membership = ParcelZone(zone=zone, parcel=parcel, start_date=timezone.localdate())
        try:
            membership.full_clean()
        except ValidationError as exc:
            error = " ".join(exc.messages)
        else:
            membership.save()

    return render(request, "geography/partials/_zone_parcels.html", {
        "zone": zone,
        "membership_error": error,
        **_zone_parcels_context(zone),
    })


@login_required
@require_POST
def zone_parcel_remove(request, pk, pz_pk):
    """Take a parcel out of a zone. Ends the ParcelZone today and keeps the row,
    so the years the field was in the zone still count it."""
    zone = get_object_or_404(Zone, pk=pk)
    pz = get_object_or_404(ParcelZone, pk=pz_pk, zone=zone)
    if pz.end_date is None:
        pz.end_date = timezone.localdate()
        pz.save(update_fields=["end_date"])

    return render(request, "geography/partials/_zone_parcels.html", {
        "zone": zone,
        **_zone_parcels_context(zone),
    })


@login_required
def zone_parcel_search(request, pk):
    """HTMX GET endpoint: search parcels not already in this zone."""
    zone = get_object_or_404(Zone, pk=pk)
    q = request.GET.get("q", "").strip()

    results = []
    if q:
        already_assigned = ParcelZone.objects.filter(
            zone=zone, end_date__isnull=True
        ).values_list("parcel_id", flat=True)

        results = (
            Parcel.objects.filter(
                Q(parcel_number__icontains=q) | Q(owner_name__icontains=q)
            )
            .exclude(pk__in=already_assigned)
            .order_by("parcel_number")[:10]
        )

    return render(request, "geography/partials/_zone_parcel_search_results.html", {
        "zone": zone,
        "results": results,
        "q": q,
    })


@login_required
def zone_geojson_single(request, pk):
    """Return GeoJSON for a single zone."""
    zone = get_object_or_404(Zone, pk=pk)
    if not zone.geometry:
        return HttpResponse(
            json.dumps({"type": "FeatureCollection", "features": []}),
            content_type="application/json",
        )
    data = serialize(
        "geojson",
        Zone.objects.filter(pk=pk),
        geometry_field="geometry",
        fields=["name", "zone_type"],
    )
    return HttpResponse(data, content_type="application/json")


# ---------------------------------------------------------------------------
# GeoJSON endpoints
# ---------------------------------------------------------------------------


@public_in_open_demo
def tie_lines_geojson(request):
    """GeoJSON lines from each well and point of diversion to the use areas it serves.

    Each line ends at ``point_on_surface``, a point inside the use area, not at
    its centroid: a U-shaped or scattered use area's centroid can fall on a
    neighbour, and the Map page prints the share beside the line's end. The Map
    page draws these only for a picked well or point (``OH2O.mountSourceShares``).
    """
    features = []

    # Groundwater tie lines: well -> parcel centroid
    for wip in WellIrrigatedParcel.objects.select_related("well", "parcel").all():
        parcel = wip.parcel
        if not parcel.geometry:
            continue
        well = wip.well
        end = parcel.geometry.point_on_surface
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [well.location.x, well.location.y],
                    [end.x, end.y],
                ],
            },
            "properties": {
                "source_type": "gw",
                "source_name": str(well),
                "parcel_number": parcel.parcel_number,
                "fraction": float(wip.fraction),
                "source_id": well.pk,
                "parcel_id": parcel.pk,
            },
        })

    # Surface water tie lines: POD -> parcel centroid. Guarded as well as
    # locally imported: this loop is unconditional and the map layer
    # that draws these features is guarded on the same condition.
    if is_enabled("surface"):
        from surface.models import PointOfDiversionParcel

        for podp in PointOfDiversionParcel.objects.select_related("point_of_diversion", "parcel").all():
            parcel = podp.parcel
            if not parcel.geometry:
                continue
            pod = podp.point_of_diversion
            end = parcel.geometry.point_on_surface
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [pod.location.x, pod.location.y],
                        [end.x, end.y],
                    ],
                },
                "properties": {
                    "source_type": "sw",
                    "source_name": str(pod),
                    "parcel_number": parcel.parcel_number,
                    "fraction": float(podp.fraction),
                    "source_id": pod.pk,
                    "parcel_id": parcel.pk,
                },
            })

    data = json.dumps({"type": "FeatureCollection", "features": features})
    return HttpResponse(data, content_type="application/json")


def _round_coords(node, ndigits=6):
    """Recursively round the coordinate floats in a GeoJSON coordinates array.

    A leaf is a flat list of numbers (one position, possibly with a Z value);
    anything deeper is a nested ring/part, so recurse. Non-floats (ints) pass
    through untouched.
    """
    if isinstance(node, list):
        if node and all(isinstance(n, (int, float)) for n in node):
            return [round(n, ndigits) if isinstance(n, float) else n for n in node]
        return [_round_coords(c, ndigits) for c in node]
    return node


def _layer_signature(qs):
    """A cheap (count, max-pk, last-edit) cache signature for a layer queryset.

    One aggregate query. A reseed (delete+recreate) raises max-pk even if the
    count is unchanged, and two different layers that happen to share a count
    never collide. A model that records its last edit (``updated_at``: a zone,
    a boundary) adds the latest one, so a zone renamed, retyped or redrawn is
    served fresh at once: the cache is the database cache, which outlives a
    restart and a deploy, and without the edit time an edited zone kept its old
    name and type on the map for up to an hour.
    """
    fields = {f.name for f in qs.model._meta.get_fields()}
    aggregates = {"c": Count("pk"), "m": Max("pk")}
    if "updated_at" in fields:
        aggregates["u"] = Max("updated_at")
    agg = qs.aggregate(**aggregates)
    edited = agg["u"].isoformat() if agg.get("u") else ""
    return f"{agg['c']}:{agg['m']}:{edited}"


def _geojson_response(cache_key, build, *, max_age=3600, mutate=None, request=None):
    """Serialize a layer once, trim coordinate precision, cache the bytes, return.

    Map layers render at zoom <= 18, where 6-decimal degrees (~0.1 m) is already
    sub-pixel, so trimming Django's full float precision is visually lossless while
    roughly halving the payload (the flowlines layer alone is ~2.8 MB raw). The
    rounded, whitespace-stripped body is cached so the serialize+parse+round cost
    runs once per period instead of on every request; ``cache_key`` carries the
    layer's signature (``_layer_signature``), so a reseed or an edit busts it.
    The browser keeps its copy but asks each time whether it is still current
    (``no-cache`` with an ``ETag`` made from the same key): an unchanged layer
    costs a 304 and no body, and an edited zone shows on the next page load.

    ``build`` is a callable returning the raw ``serialize("geojson", ...)`` string;
    ``mutate`` optionally post-processes the parsed dict before rounding.
    """
    body = cache.get(cache_key)
    if body is None:
        data = json.loads(build())
        if mutate is not None:
            mutate(data)
        for feature in data.get("features", []):
            geom = feature.get("geometry")
            if geom and geom.get("coordinates") is not None:
                geom["coordinates"] = _round_coords(geom["coordinates"])
        body = json.dumps(data, separators=(",", ":"))
        cache.set(cache_key, body, max_age)
    etag = '"' + hashlib.sha1(cache_key.encode()).hexdigest()[:20] + '"'
    # Caddy compresses the body and marks the tag it passes on ("...-gzip"), and the
    # browser sends that marked tag back, so the check looks for this tag's hash inside it.
    if request is not None and etag.strip('"') in request.headers.get("If-None-Match", ""):
        response = HttpResponseNotModified()
    else:
        response = HttpResponse(body, content_type="application/json")
    response["ETag"] = etag
    response["Cache-Control"] = "public, no-cache"
    return response


@public_in_open_demo
def boundaries_geojson(request):
    """Return all boundaries as a GeoJSON FeatureCollection."""
    qs = Boundary.objects.filter(geometry__isnull=False)
    return _geojson_response(
        f"geojson:boundaries:{_layer_signature(qs)}",
        lambda: serialize(
            "geojson", qs, geometry_field="geometry",
            fields=["name", "description", "area_sq_miles"],
        ),
        request=request,
    )


@public_in_open_demo
def boundary_labels_geojson(request):
    """One label point per boundary, inside it (``point_on_surface``).

    A symbol layer on the boundary polygons repeats the name in every map tile
    the polygon crosses; the Map page printed "Merced Subbasin" several times on
    one screen. One interior point per boundary labels it once.
    """
    qs = Boundary.objects.filter(geometry__isnull=False).only("pk", "name", "geometry")
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [pt.x, pt.y]},
            "properties": {"pk": b.pk, "name": b.name},
        }
        for b in qs
        for pt in [b.geometry.point_on_surface]
    ]
    return HttpResponse(
        json.dumps({"type": "FeatureCollection", "features": features}),
        content_type="application/json",
    )


@public_in_open_demo
def flowlines_geojson(request):
    """Return the significant flowlines (named waterways + all canals) as GeoJSON.

    The hydrography renderer: the map's "Surface Water" layers filter on
    feature_type (canals vs natural channels) and label on name.

    **Scale guard:** the USGS 3DHP source is exhaustive — the real
    Merced data is ~48,700 flowlines (30 MB serialized), most of them tiny
    unnamed first-order capillaries in the Sierra headwaters of the upper
    watershed. Serving all of them makes the map payload unusable and buries
    the canal network in noise. We render the *significant* set: every canal
    (man-made infrastructure is always relevant) plus every named natural
    waterway (a GNIS name marks a flowline worth showing). That keeps the full
    Merced Irrigation District canal mesh and the named Merced River system
    while dropping the unnamed capillaries. Coordinate precision is trimmed to
    6 decimals (sub-pixel) which roughly halves the payload — the single biggest
    map asset.

    The `geometry__isnull=False` filter mirrors the peer endpoints;
    Flowline.geometry is non-nullable so it is defensive parity.
    """
    significant = Q(feature_type__icontains="Canal") | ~Q(name="")
    qs = Flowline.objects.filter(significant, geometry__isnull=False)
    return _geojson_response(
        f"geojson:flowlines:{_layer_signature(qs)}",
        lambda: serialize(
            "geojson", qs, geometry_field="geometry",
            fields=["name", "feature_type", "stream_order"],
        ),
        request=request,
    )


@public_in_open_demo
def zones_geojson(request):
    """Return all zones as a GeoJSON FeatureCollection."""
    qs = Zone.objects.filter(geometry__isnull=False)
    return _geojson_response(
        f"geojson:zones:{_layer_signature(qs)}",
        lambda: serialize(
            "geojson", qs, geometry_field="geometry",
            fields=["name", "zone_type"],
        ),
        request=request,
    )


@login_required
def zone_overview_geojson(request):
    """Zone boundaries for the Zones overview map, with ``pk`` in properties.

    The shared ``zones_geojson`` above is built by Django's serializer, which
    puts the primary key at the GeoJSON feature's top level, not in
    ``properties`` — so a MapLibre click handler can't read it to build the
    detail URL. This endpoint hand-builds the FeatureCollection (the same way
    ``datasync.stations_geojson`` does) so the overview map can navigate to a
    zone's full detail page on click. Counts are cheap (a district has a handful
    of zones), so this is not on a hot path.
    """
    # `parcel_count` is omitted rather than zeroed when `parcels` is
    # off — the popup's JS already tests `p.parcel_count != null` and drops the
    # phrase, so absence is the shape it was built to handle.
    zones = Zone.objects.filter(geometry__isnull=False)
    if is_enabled("parcels"):
        zones = zones.annotate(
            parcel_count=Count("parcel_zones", filter=Q(parcel_zones__end_date__isnull=True))
        )
    features = [
        {
            "type": "Feature",
            "geometry": json.loads(zone.geometry.geojson),
            "properties": {
                "pk": zone.pk,
                "name": zone.name,
                "zone_type": zone.zone_type,
                "zone_type_label": zone.get_zone_type_display(),
                "parcel_count": getattr(zone, "parcel_count", None),
            },
        }
        for zone in zones
    ]
    return HttpResponse(
        json.dumps({"type": "FeatureCollection", "features": features}),
        content_type="application/json",
    )


@public_in_open_demo
def zone_labels_geojson(request):
    """One label point per zone (point_on_surface).

    Zone geometries are MultiPolygons with many disjoint parts (a GSA is a
    union of scattered parcels). A symbol layer placed on the polygon source
    stamps the zone name once *per part* — a multi-part GSA appeared a dozen-plus
    times across the map. Labeling a single interior point per zone gives
    exactly one clean, well-placed label.

    ``pk`` and ``zone_type`` let the Zones overview map's
    follow helper filter this second source by the same pks the fill/outline
    layers filter by, and let the district map's legend split by
    type. ``label`` is the code-prefix-stripped name; every symbol
    layer that draws it reads ``['coalesce', ['get','label'], ...]`` so an
    older cached response still labels the way it always has.

    ``short_label`` is ``label`` with everything up to and
    including the LAST `` — `` (em dash) dropped. The demonstration's surface
    service-area names carry a composed prefix ``map_label`` deliberately
    leaves alone (``test_map_labels.py``'s
    ``test_an_em_dash_name_keeps_a_plain_leading_word``: ``MER`` alone is not
    a leading-code token, so stripping it there would risk cutting the first
    word off a real deployment's name too) — "MER Surface Service Area —
    Halvern Irrigation District" is still 47 characters, long enough on its
    own to pile against the wells cluster east of Merced. A name with no em
    dash (every GSA zone; a real deployment's plain names) has nothing to
    drop, so ``short_label`` equals ``label`` there. The district map's
    service-area label layer reads ``short_label``; the GSA label layer and
    the Zones overview map both keep reading ``label``, unchanged.

    The seed composes those names with a colon
    ("MER Surface Service Area: Halvern Irrigation District"), and geography
    migration 0009 renamed the rows already stored, so ``short_label`` drops
    everything up to and including the last colon-and-space as well. An
    em dash name (a row that predates the migration) still shortens the same way.
    """
    def _short_label(label):
        for separator in (" \u2014 ", ": "):
            if separator in label:
                return label.rsplit(separator, 1)[-1]
        return label

    features = [
        {
            "type": "Feature",
            "geometry": json.loads(zone.geometry.point_on_surface.geojson),
            "properties": {
                "pk": zone.pk,
                "name": zone.name,
                "label": map_label(zone.name or ""),
                "short_label": _short_label(map_label(zone.name or "")),
                "zone_type": zone.zone_type,
            },
        }
        for zone in Zone.objects.filter(geometry__isnull=False)
    ]
    return HttpResponse(
        json.dumps({"type": "FeatureCollection", "features": features}),
        content_type="application/json",
    )


# ---------------------------------------------------------------------------
# Helpers (duplicated from infrastructure/views.py — polygon parsing)
# ---------------------------------------------------------------------------


def _parse_polygon(geometry_json):
    """Parse a GeoJSON Polygon or MultiPolygon string into a MultiPolygon GEOS object."""
    if not geometry_json:
        return None
    try:
        data = json.loads(geometry_json)
        if data.get("type") == "Polygon":
            poly = Polygon(data["coordinates"][0], srid=4326)
            return MultiPolygon(poly, srid=4326)
        elif data.get("type") == "MultiPolygon":
            return MultiPolygon(GEOSGeometry(json.dumps(data), srid=4326))
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        pass
    return None
