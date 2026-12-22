# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Recharge site and event surfaces.

Renders the recharge-site list and detail pages (showing a site's RechargeEvents,
the PODs that fill it, and recent RechargeMeasurements) and the sites GeoJSON
endpoint. Creating, editing or deleting a RechargeEvent here hands off to the
accounting service, which records the water in the GSA basin pool for the site's
zone and credits the water account named on the site.
"""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.core.serializers import serialize
from django.db.models import Q
from django.http import HttpResponse
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from core import corrections
from core.access import public_in_open_demo
from core.corrections_views import mark_actions
from core.history import change_note
from core.map_labels import map_label

from accounting.models import ReportingPeriod
from accounting.services import current_period_id as compute_current_period_id
from core.workspace import detail_response, list_response
from recharge.forms import RechargeEventEditForm, RechargeEventForm, RechargeSiteAccountForm, RechargeSiteZoneForm
from recharge.models import RechargeMeasurement, RechargeEvent, RechargeSite, RechargeSitePOD


# ---------------------------------------------------------------------------
# The water-year grouping for a site's recharge events, shared by the
# detail page and recharge_event_create's POST response -- one helper, so the
# lead panel and the table under it can never disagree (the panel's figures are the SAME queryset the table
# prints).
#
# RechargeEvent carries no reporting_period FK (unlike surface.DiversionRecord),
# so a group is found by date range against the periods the caller fetched
# ONCE, never re-queried per event. An event whose start_date falls in no
# period's range closes into a single trailing "Outside any water year on
# record" group, appended last regardless of where its date falls among the
# others -- never split into more than one such group, unlike a plain
# contiguous-run grouping of pre-sorted rows (surface's
# _group_diversion_records, which relies on an FK already ordering the nulls
# together).
# ---------------------------------------------------------------------------
def _group_recharge_events(events, periods):
    """Partition ``events`` (any order) into per-period groups by date range.

    ``periods`` is fetched once by the caller (``ReportingPeriod.objects.all()``,
    the model's default ordering is ``-start_date``) and reused for every
    event, so this never issues a query. Each group carries its own
    ``volume`` / ``count`` sums and a ``by_type`` breakdown, computed once in
    Python from the rows already fetched.
    """
    period_list = list(periods)
    groups_by_pk = {}
    order = []
    for period in period_list:
        groups_by_pk[period.pk] = {
            "period_key": period.pk,
            "period": period,
            "period_name": period.name,
            "finalized": period.is_finalized,
            "rows": [],
            "volume": Decimal("0"),
            "count": 0,
            "by_type": {},
        }
        order.append(period.pk)
    outside = {
        "period_key": None,
        "period": None,
        "period_name": "Outside any water year on record",
        "finalized": False,
        "rows": [],
        "volume": Decimal("0"),
        "count": 0,
        "by_type": {},
    }
    for event in events:
        period = next(
            (p for p in period_list if p.start_date <= event.start_date <= p.end_date),
            None,
        )
        group = groups_by_pk[period.pk] if period else outside
        group["rows"].append(event)
        if event.is_struck:
            # Shown struck in its place (voided, or replaced by a corrected one); it is in
            # no total and no count.
            continue
        group["volume"] += event.volume_acre_feet
        group["count"] += 1
        type_name = event.water_type.name if event.water_type else "Not recorded"
        group["by_type"][type_name] = (
            group["by_type"].get(type_name, Decimal("0")) + event.volume_acre_feet
        )
    groups = [groups_by_pk[pk] for pk in order if groups_by_pk[pk]["rows"]]
    if outside["rows"]:
        groups.append(outside)
    return groups


def recharge_summary(sites, period):
    """The figures beside the Recharge sites map, for every site the filter selects.

    ``sites`` is the filtered queryset (all pages); ``period`` the water year
    the event figures are for, or None. Returns the panel's groups and, per
    site pk, the row figures the table adds (the points of diversion that
    supply it, the year's events and recharged acre-feet, and its last event).
    An event counts in the water year its start date falls in; struck events
    count nowhere, as on the site's own page.
    """
    rows = list(sites.values_list("pk", "status", "site_type", "geometry"))
    ids = [pk for pk, *_ in rows]
    pods = {}
    for site_id, pod_id in RechargeSitePOD.objects.filter(recharge_site_id__in=ids).values_list(
        "recharge_site_id", "point_of_diversion_id"
    ):
        pods.setdefault(site_id, set()).add(pod_id)
    last, volumes, counts = {}, {}, {}
    for site_id, start, volume in RechargeEvent.objects.current().filter(
        recharge_site_id__in=ids
    ).values_list("recharge_site_id", "start_date", "volume_acre_feet"):
        if site_id not in last or start > last[site_id]:
            last[site_id] = start
        if period is not None and period.start_date <= start <= period.end_date:
            volumes[site_id] = volumes.get(site_id, Decimal("0")) + volume
            counts[site_id] = counts.get(site_id, 0) + 1
    status_words = dict(RechargeSite.STATUS_CHOICES)
    type_words = dict(RechargeSite.SITE_TYPE_CHOICES)
    statuses, types = {}, {}
    for _pk, status, site_type, _geom in rows:
        statuses[status_words.get(status, status)] = statuses.get(status_words.get(status, status), 0) + 1
        types[type_words.get(site_type, site_type)] = types.get(type_words.get(site_type, site_type), 0) + 1
    summary = {
        "count": len(ids),
        "statuses": sorted(statuses.items()),
        "types": sorted(types.items()),
        "period": period,
        "recharged": sum(volumes.values(), Decimal("0")),
        "events": sum(counts.values()),
        "with_events": len(counts),
        "no_events": sum(1 for pk in ids if not counts.get(pk)) if period is not None else None,
        "no_pod": sum(1 for pk in ids if not pods.get(pk)),
        "no_outline": sum(1 for *_x, geom in rows if geom is None),
    }
    per_row = {
        pk: {
            "pods": len(pods.get(pk, ())),
            "last": last.get(pk),
            "events": counts.get(pk, 0),
            "recharged": volumes.get(pk, Decimal("0")) if period is not None else None,
        }
        for pk in ids
    }
    return summary, per_row


def _recharge_summary_label(q, type_label, count):
    """The panel's heading: "All recharge sites", or what the filter selected."""
    if not q and not type_label:
        return "All recharge sites"
    parts = [f"{count} recharge site" if count == 1 else f"{count} recharge sites"]
    if type_label:
        parts.append(f"of type {type_label.lower()}")
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


@login_required
def recharge_sites_list(request):
    """Recharge Areas OVERVIEW: a map of every recharge site + a list.

    Recharge sites are a Bucket-3 screen (few items, each heavy): a district has a
    handful, and each one's detail is rich (its basin or point mapped, its
    recharge-event history, the diversions that fill it, recent measurements). So
    this screen is a finder, not a master-detail half-pane: the map up top shows
    every recharge site at once — polygons as basins, single points as markers —
    the full-width list below is for finding one fast, and clicking a row (or a
    feature on the map) opens that site's own full-width detail page. See
    ``DESIGN.md "Kinds of page"`` for why this is Bucket 3, not master-detail.

    Returns the ``_list_results`` partial for an HTMX list refresh (search /
    filter / pagination, which target ``#results``), and the full page otherwise.
    """
    q = request.GET.get("q", "").strip()
    site_type = request.GET.get("site_type", "").strip()

    queryset = RechargeSite.objects.select_related("zone").order_by("name")

    if q:
        queryset = queryset.filter(Q(name__icontains=q))
    if site_type:
        queryset = queryset.filter(site_type=site_type)

    # Recharge sites are bounded and few, so show them all on one page; finding one
    # is a glance at the map plus a type-to-filter. Pagination stays as a graceful
    # fallback for an unusually large district.
    paginator = Paginator(queryset, 100)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The map card's head and the map that follows the list. Every
    # RechargeSite carries a required ``location`` (see the model), so
    # ``located_count`` always equals ``all_count`` here — the shared head
    # partial still branches on it because the other overview pages' geometries
    # are optional. ``result_pks`` is the WHOLE filtered queryset's pks, never
    # the page's, because OH2O.followResults filters the map to them.
    # The summary beside the map and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    from accounting.views.accounts import _accounts_list_period

    period = _accounts_list_period(
        ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
    )
    summary, per_row = recharge_summary(queryset, period)
    for site in page_obj:
        site.list_figures = per_row.get(site.pk, {})

    site_type_label = dict(RechargeSite.SITE_TYPE_CHOICES).get(site_type, "")
    context = {
        "summary": summary,
        "summary_label": _recharge_summary_label(q, site_type_label, paginator.count),
        "page_obj": page_obj,
        "total_count": paginator.count,
        "all_count": RechargeSite.objects.count(),
        "located_count": RechargeSite.objects.count(),
        "result_pks": list(queryset.values_list("pk", flat=True)),
        "result_located_count": queryset.count(),
        "filter_words": f"of type “{site_type_label}”" if site_type_label else "",
        "hx_request": bool(request.headers.get("HX-Request")),
        "q": q,
        "site_type": site_type,
        "site_type_choices": RechargeSite.SITE_TYPE_CHOICES,
        "status_choices": RechargeSite.STATUS_CHOICES,
    }

    return list_response(
        request,
        page_template="recharge/list.html",
        results_template="recharge/partials/_list_results.html",
        context=context,
    )


def _site_events(site, *, void_key=None):
    """The site's events, newest first, each marked for its menu (``menu_ok``, ``void_ok``, ``void_open``).

    Every row has Edit, which a finalized year takes away: an administrator's row there
    holds Correct this record and Void this record, an operator's has no menu. A struck
    event stays in its place in date order.
    """
    events = list(
        RechargeEvent.objects.filter(recharge_site=site)
        .select_related("water_type")
        .order_by("-start_date", "-pk")
    )
    mark_actions(
        events, can_write=True, finalized=corrections.finalized_ranges(),
        void_key=void_key, edit=True, edit_closes=True,
    )
    return events


def _recharge_site_detail_context(site):
    """Build the per-site detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.
    """
    events = _site_events(site)

    # The table's own water-year groups, and the
    # CURRENT period's figures read off that SAME grouping -- no second
    # query, so the lead panel can never disagree with the table under it.
    # accounting.services.current_period_id is the helper this page reads, so it lands
    # on the same idea of "current" as the diversion page, the right page, the zone page and the ledger (recharge
    # `requires` accounting, core/modules.py, so this import needs no module
    # gate).
    periods = ReportingPeriod.objects.all()
    event_groups = _group_recharge_events(events, periods)
    current_period, current_totals, previous_totals = _current_and_previous_totals(
        event_groups
    )

    # The diversion(s) that fill this basin: each link names the POD
    # and, through it, the real waterway it sits on. A data field on this page,
    # not a flow line on the map.
    pod_links = (
        site.pod_links.select_related(
            "point_of_diversion", "point_of_diversion__source_flowline"
        ).order_by("point_of_diversion__name")
    )

    measurement_groups, total_measurement_count = _measurement_groups(site)

    return {
        "site": site,
        "events": events,
        "event_count": sum(group["count"] for group in event_groups),
        "event_groups": event_groups,
        "current_period": current_period,
        "current_totals": current_totals,
        "previous_totals": previous_totals,
        "pod_links": pod_links,
        "measurement_groups": measurement_groups,
        "total_measurement_count": total_measurement_count,
        "event_form": RechargeEventForm(),
        "account_form": RechargeSiteAccountForm(instance=site),
        "zone_form": RechargeSiteZoneForm(instance=site),
        "geojson": _site_geojson(site),
    }


def _current_and_previous_totals(
    event_groups: list[dict[str, Any]],
) -> tuple[ReportingPeriod | None, dict[str, Any] | None, dict[str, Any] | None]:
    """The current period, its event group, and the water year before it that holds events."""
    current_period_pk = compute_current_period_id()
    current_period = (
        ReportingPeriod.objects.filter(pk=current_period_pk).first()
        if current_period_pk is not None
        else None
    )
    current_totals = next(
        (
            g for g in event_groups
            if g["period_key"] == (current_period.pk if current_period else None)
        ),
        None,
    )
    # The water year before the current one that holds events, shown beside
    # the current year's figure as a peer (never added to it): the
    # groups are in the periods' own order, newest first, the "outside any
    # water year" group last and never a peer.
    previous_totals = None
    if current_totals is not None and current_totals["period_key"] is not None:
        later = [g for g in event_groups if g["period_key"] is not None]
        index = later.index(current_totals)
        previous_totals = later[index + 1] if index + 1 < len(later) else None
    return current_period, current_totals, previous_totals


def _measurement_groups(site: RechargeSite) -> tuple[list[dict[str, Any]], int]:
    """The site's recent readings grouped by measurement type, and the total reading count."""
    # Recent readings grouped by what they measure, most
    # recent SIX of each, the unit read off the first row (never assumed --
    # the same column carries mg/L, ft, cfs and in/hr depending on the
    # reading), and the count on record for that type. MEASUREMENT_TYPE_CHOICES
    # order, not alphabetical or by volume; a type with no readings on this
    # site adds no group (rule: a divider says a condition is true).
    measurement_groups = []
    total_measurement_count = 0
    for type_key, type_label in RechargeMeasurement.MEASUREMENT_TYPE_CHOICES:
        type_rows = list(
            RechargeMeasurement.objects.filter(
                recharge_site=site, measurement_type=type_key
            ).order_by("-measurement_date")
        )
        if not type_rows:
            continue
        total_measurement_count += len(type_rows)
        measurement_groups.append({
            "type_key": type_key,
            "display_name": type_label.capitalize(),
            "unit": type_rows[0].unit,
            "rows": type_rows[:6],
            "total_count": len(type_rows),
        })
    return measurement_groups, total_measurement_count


def _site_geojson(site: RechargeSite) -> dict[str, Any] | None:
    """The site's basin polygon (else its point location) as a feature collection, or None."""
    # GeoJSON for the persistent detail map. Prefer the polygon basin geometry;
    # fall back to a point location. OH2O.detailPaneMap auto-detects polygon
    # (fill + outline) vs point (glow + marker) from the geometry type, so the
    # same call serves both. Python object (or None): the template escapes it via
    # json_script so the site name / type can't break out of <script>.
    geojson = None
    geo_field = "geometry" if site.geometry else "location"
    if geo_field == "location" and not site.location:
        geo_field = None
    if geo_field:
        geojson = json.loads(
            serialize(
                "geojson",
                [site],
                geometry_field=geo_field,
                fields=["name", "site_type", "status"],
            )
        )
    return geojson


@login_required
def recharge_site_detail(request, pk):
    """A single recharge site's detail.

    On an HTMX request it returns just the ``_detail_pane`` fragment (the
    workspace swaps this into ``#detail-body``); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    site = get_object_or_404(RechargeSite, pk=pk)
    context = _recharge_site_detail_context(site)
    return detail_response(
        request,
        pane_template="recharge/partials/_detail_pane.html",
        page_template="recharge/site_detail.html",
        context=context,
    )


@login_required
def recharge_event_create(request, pk):
    """Create a RechargeEvent for a site and auto-distribute it to the ledger.

    Answers into the Log recharge event card (#log-event): a refused event comes
    back as the form with its errors; a saved one as an empty form, with the event
    history and the Water recharged panel out of band.
    """
    site = get_object_or_404(RechargeSite, pk=pk)

    # Forms live inline on the detail page; a bare GET has nothing to do here.
    if request.method != "POST":
        return redirect("recharge:detail", pk=pk)

    form = RechargeEventForm(request.POST)
    if not form.is_valid():
        return render(
            request, "recharge/partials/_log_event_form.html", {"site": site, "event_form": form}
        )

    event = form.save(commit=False)
    event.recharge_site = site
    # The event's recharge lands in the ledger or the basin pool of the water
    # year it starts in; a finalized year refuses it, so say so
    # beside the form before anything is saved.
    from accounting.locks import PeriodFinalized, refuse_if_finalized

    try:
        refuse_if_finalized(event.start_date)
    except PeriodFinalized as exc:
        form.add_error("start_date", str(exc))
        return render(
            request, "recharge/partials/_log_event_form.html", {"site": site, "event_form": form}
        )
    event.save()
    ledger_msg = _credit_event(event, "Event saved.")
    context = _history_context(site, ledger_msg=ledger_msg, zone_missing=site.zone_id is None)
    context["saved"] = True
    return render(request, "recharge/partials/_log_event_form.html", context)


def _history_response(
    request, site, *, event_form=None, ledger_msg=None, zone_missing=False,
    void_key=None, void_reason="", void_error="",
):
    """The event-history partial for a site, with a sentence about what just happened."""
    context = _history_context(
        site, event_form=event_form, ledger_msg=ledger_msg, zone_missing=zone_missing,
        void_key=void_key, void_reason=void_reason, void_error=void_error,
    )
    return render(request, "recharge/partials/_event_history.html", context)


def _history_context(
    site, *, event_form=None, ledger_msg=None, zone_missing=False,
    void_key=None, void_reason="", void_error="",
):
    """What the event-history partial needs, with a sentence about what just happened.

    The "Water recharged" panel rides along out of band, built from the same
    event groups as the table, so the two agree as soon as the response lands.
    ``void_key`` (an event's ``record-recharge_event-<pk>`` anchor) opens the
    reason row under that event.
    """
    events = _site_events(site, void_key=void_key)
    event_groups = _group_recharge_events(events, ReportingPeriod.objects.all())
    current_period, current_totals, previous_totals = _current_and_previous_totals(
        event_groups
    )
    context = {
        "site": site,
        "events": events,
        "event_count": sum(group["count"] for group in event_groups),
        "event_groups": event_groups,
        "event_form": event_form or RechargeEventForm(),
        "current_period": current_period,
        "current_totals": current_totals,
        "previous_totals": previous_totals,
        "panel_oob": True,
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
    }
    if ledger_msg:
        context["ledger_msg"] = ledger_msg
        context["zone_missing"] = zone_missing
    return context


def render_event_history(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The event history for the site ``row`` belongs to (core.corrections_views.TABLES)."""
    return _history_response(
        request, row.recharge_site, ledger_msg=notice or warning or None,
        void_key=void_key, void_reason=void_reason, void_error=void_error,
    )


def _credit_event(event, lead):
    """Hand a saved event to the accounting service and say what it recorded."""
    # The service is the single source of truth for the zone rule; let it decide.
    from accounting.services import create_recharge_ledger_entries, leave_behind_share

    site = event.recharge_site
    try:
        create_recharge_ledger_entries(event)
    except ValueError:
        # A message that names a requirement names the place: the history
        # partial adds the link to the site page's Zone control after this
        # sentence (``zone_missing``).
        return (
            f"{lead} This site has no zone, so OpenH2O did not deposit the "
            "recharge to a basin recharge pool."
        )
    if site.water_account_id:
        credited = event.volume_acre_feet * (1 - leave_behind_share())
        return (
            f"{lead} OpenH2O added the water to the zone's basin recharge pool "
            f"and credited {credited:,.2f} AF to {site.water_account.name}."
        )
    return (
        f"{lead} OpenH2O added the water to the zone's basin recharge pool. "
        "This site does not name a water account to credit."
    )


@login_required
@require_POST
def recharge_site_zone(request, pk):
    """Set (or clear) the zone whose basin recharge pool records this site's events.

    The recharge already recorded here moves to the new zone's pool with it,
    except in a finalized water year (``move_site_recharge``).
    """
    from accounting.services import move_site_recharge

    site = get_object_or_404(RechargeSite, pk=pk)
    form = RechargeSiteZoneForm(request.POST, instance=site)
    if form.is_valid():
        with transaction.atomic():
            move_site_recharge(form.save())
    return redirect("recharge:detail", pk=pk)


@login_required
@require_POST
def recharge_site_account(request, pk):
    """Name (or clear) the water account credited with this site's recharge."""
    site = get_object_or_404(RechargeSite, pk=pk)
    form = RechargeSiteAccountForm(request.POST, instance=site)
    if form.is_valid():
        form.save()
    return redirect("recharge:detail", pk=pk)


def _refuse_finalized_event(form, *dates):
    """Add the finalized-year refusal beside the date field, True when one was added."""
    from accounting.locks import PeriodFinalized, refuse_if_finalized

    for day in dates:
        try:
            refuse_if_finalized(day)
        except PeriodFinalized as exc:
            form.add_error("start_date" if "start_date" in form.fields else None, str(exc))
            return True
    return False


@login_required
def recharge_event_edit(request, pk, event_pk):
    """Change a recharge event; its credit and its basin pool entry move with it."""
    from accounting.services import remove_recharge_ledger_entries

    site = get_object_or_404(RechargeSite, pk=pk)
    event = get_object_or_404(RechargeEvent, pk=event_pk, recharge_site=site)
    if request.method == "POST":
        before = RechargeEvent.objects.select_related("recharge_site", "water_type").get(pk=event.pk)
        form = RechargeEventEditForm(request.POST, instance=event)
        if form.is_valid() and not _refuse_finalized_event(
            form, before.start_date, form.cleaned_data["start_date"]
        ):
            with transaction.atomic(), change_note(form.cleaned_data["reason"]):
                remove_recharge_ledger_entries(before)
                saved = form.save()
                _credit_event(saved, "Event saved.")
            return redirect("recharge:detail", pk=pk)
    else:
        form = RechargeEventEditForm(instance=event)
    return render(
        request, "recharge/event_edit.html",
        {
            "site": site, "event": event, "form": form,
            "can_void": corrections.can_void(event, corrections.finalized_ranges()),
        },
    )


@public_in_open_demo
def recharge_sites_geojson(request):
    """Return all recharge sites as GeoJSON, preferring polygon geometry."""
    features = []
    for site in RechargeSite.objects.all():
        geom = site.geometry or site.location
        if not geom:
            continue
        features.append({
            "type": "Feature",
            "geometry": json.loads(geom.geojson),
            "properties": {
                "pk": site.pk,
                "name": site.name,
                # The map label, code prefix stripped.
                "label": map_label(site.name or ""),
                "site_type": site.site_type,
                "capacity_acre_feet": str(site.capacity_acre_feet) if site.capacity_acre_feet else None,
                "status": site.status,
            },
        })
    collection = {"type": "FeatureCollection", "features": features}
    return HttpResponse(json.dumps(collection), content_type="application/json")
