# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Surface views.

The surface-water browsing and entry surfaces. pod_list and pod_detail are the
primary entry point for surface diversions — pod_detail renders the one-hop water
journey from a point of diversion through the parcels it serves. water_rights_list
and water_right_detail expose the underlying entitlements, diversion_record_create
records a diversion event, and pods_geojson feeds the diversion map.

Doors between the two: pod_link_right lets a
point of diversion name its right, water_right_assign_parcel /
water_right_remove_parcel / water_right_search_parcels are the right's places
of use (the account page's search-parcels / assign fragment shape,
accounting/views/accounts.py, reused as a shape rather than imported), and
pod_parcel_edit_share is the inline fraction editor on a POD's linked use
areas (the wells:edit_field GET/PATCH pattern, wells/views.py).
"""
from __future__ import annotations

import json
import logging
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.serializers import serialize
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from core import pending_imports
from core import corrections
from core.access import public_in_open_demo
from core.corrections_views import mark_actions
from core.history import change_note
from core.reasons import check_reason
from core.map_labels import map_label

from accounting.engine_run import recalculation_sentence, request_for_months
from accounting.locks import PeriodFinalized, refuse_if_period_finalized
from accounting.models import ReportingPeriod
from accounting.services import current_period_id as compute_current_period_id
from core.models import SiteConfig
from core.modules import is_enabled
from core.validation import FieldValidationError, coerce_decimal
from core.workspace import detail_response, list_response
from parcels.models import Parcel
from surface import importer
from surface import diversion_import as diversion_import_service
from surface.services import canal_water_by_month
from surface.face_value import years_against_face_value
from surface.forms import (
    DiversionRecordEditForm,
    DiversionRecordForm,
    MeasuringDeviceForm,
    PointOfDiversionForm,
    WaterRightForm,
)
from surface.models import (
    DiversionRecord,
    MeasuringDevice,
    PointOfDiversion,
    PointOfDiversionDevice,
    PointOfDiversionParcel,
    WaterRight,
    WaterRightParcel,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The water-year grouping shared by the diversion page, its add-record
# view, and the water right page. Table rule 7 (DESIGN.md): two kinds of row are
# said once, with a divider naming the condition (a reporting period covers
# these rows), never a note repeated on every one. The list handed in MUST
# already be ordered so a reporting period's rows are contiguous (``-month``
# alone for a POD, which carries one diversion_type per record per month;
# ``-month, point_of_diversion__name`` for a right's records, so ties
# in a month read in POD-name order) -- this function does not re-sort, it
# only partitions what it is given, so it never disagrees with the table it
# groups (the panel's figures are the SAME queryset the table prints, never
# a second derivation).
# ---------------------------------------------------------------------------
def _mark_finalized(records, finalized=None):
    """Give each record ``in_finalized_year``: its period, or its month, is in a finalized year.

    The database lock reads the month as well as the period link, so this does
    too; a row it marks is one a press on Edit would refuse. ``finalized`` is
    the page's one :func:`core.corrections.finalized_ranges`; without it this
    asks once itself. One query for all the rows.
    """
    if finalized is None:
        finalized = corrections.finalized_ranges()
    for record in records:
        period = record.reporting_period
        record.in_finalized_year = bool(
            (period is not None and period.is_finalized)
            or any(start <= record.month <= end for start, end in finalized)
        )
    return records


def _mark_fallow_notes(records, pod):
    """Give each record ``fallow_notes``: a line for each fallow field its month's water skipped.

    A month's lines sit under the first direct-use record of that month, so a
    month with two records does not repeat them. One query set per month, only
    for months that have a fallow field to name.
    """
    from surface.services import fallow_fields_left_out, fallow_left_out_sentence

    left_out = fallow_fields_left_out(pod, {r.month for r in records})
    placed = set()
    for record in sorted(records, key=lambda r: r.pk):
        record.fallow_notes = []
        month = record.month.replace(day=1)
        if record.diversion_type != "direct_use" or month in placed or month not in left_out:
            continue
        placed.add(month)
        record.fallow_notes = [
            fallow_left_out_sentence(parcel.parcel_number, month, pod) for parcel in left_out[month]
        ]
    return records


def _group_diversion_records(records):
    """Partition ordered ``DiversionRecord`` rows into water-year groups.

    Each group carries its own ``diverted`` / ``returned`` / ``retained``
    sums and ``count``, computed once in Python from the rows already
    fetched -- never a second query. A record with no reporting period
    (its FK is null) closes into its own "No water year assigned" group
    rather than being silently dropped or merged into a neighbour.
    """
    groups = []
    current = None
    for record in records:
        period = record.reporting_period
        period_key = period.pk if period else None
        if current is None or current["period_key"] != period_key:
            current = {
                "period_key": period_key,
                "period": period,
                "period_name": period.name if period else "No water year assigned",
                "finalized": bool(period and period.is_finalized),
                "rows": [],
                "diverted": Decimal("0"),
                "returned": Decimal("0"),
                "retained": Decimal("0"),
                "count": 0,
            }
            groups.append(current)
        current["rows"].append(record)
        if record.is_struck:
            # Shown struck in its place (voided, or replaced by a corrected one); it is in
            # no total and no count.
            continue
        current["diverted"] += abs(record.volume_acre_feet)
        current["returned"] += record.returned_af
        current["count"] += 1
    for group in groups:
        group["retained"] = group["diverted"] - group["returned"]
    return groups


# ---------------------------------------------------------------------------
# POD-centric views (primary entry point for Surface Diversions)
# ---------------------------------------------------------------------------


def pods_summary(pods, period):
    """The figures beside the Surface diversions map, for every point the filter selects.

    ``pods`` is the filtered queryset (all pages); ``period`` the water year
    the diversion figures are for, or None. Returns the panel's groups and,
    per point pk, the row figures the table adds (use areas, last record and
    the year's diverted acre-feet). Diverted, returned and retained are summed
    as the point's own page sums a water year: counted records only, the
    volume taken as its size. Net diversion (diverted less returned to
    stream) adds across points; Diverted counts a re-diversion's water at
    both points, so the part taken again downstream is shown on its own line.
    """
    rows = list(pods.values_list("pk", "status", "stream_name", "water_right_id"))
    rediverting = set(pods.filter(rediverted_from__isnull=False).values_list("pk", flat=True))
    ids = [pk for pk, *_ in rows]
    served = {}
    for pod_id, parcel_id in PointOfDiversionParcel.objects.filter(
        point_of_diversion_id__in=ids
    ).values_list("point_of_diversion_id", "parcel_id"):
        served.setdefault(pod_id, set()).add(parcel_id)
    last = {}
    for pod_id, month in DiversionRecord.objects.current().filter(
        point_of_diversion_id__in=ids
    ).values_list("point_of_diversion_id", "month"):
        if pod_id not in last or month > last[pod_id]:
            last[pod_id] = month
    diverted, returned, counts = {}, {}, {}
    if period is not None:
        for pod_id, volume, back in DiversionRecord.objects.current().filter(
            point_of_diversion_id__in=ids, reporting_period=period
        ).values_list("point_of_diversion_id", "volume_acre_feet", "returned_af"):
            diverted[pod_id] = diverted.get(pod_id, Decimal("0")) + abs(volume)
            returned[pod_id] = returned.get(pod_id, Decimal("0")) + (back or Decimal("0"))
            counts[pod_id] = counts.get(pod_id, 0) + 1

    status_words = dict(PointOfDiversion.STATUS_CHOICES)
    statuses = {}
    for _pk, status, _stream, _right in rows:
        word = status_words.get(status, status)
        statuses[word] = statuses.get(word, 0) + 1
    total_diverted = sum(diverted.values(), Decimal("0"))
    rediverted = sum((v for pk, v in diverted.items() if pk in rediverting), Decimal("0"))
    total_returned = sum(returned.values(), Decimal("0"))
    summary = {
        "count": len(ids),
        "statuses": sorted(statuses.items()),
        "streams": len({stream for _pk, _s, stream, _r in rows if stream}),
        "rights": len({right for *_x, right in rows if right}),
        "use_areas": len(set().union(*served.values())) if served else 0,
        "period": period,
        "diverted": total_diverted,
        "returned": total_returned,
        "rediverted": rediverted,
        "net": total_diverted - total_returned,
        "records": sum(counts.values()),
    }
    per_row = {
        pk: {
            "use_areas": len(served.get(pk, ())),
            "last": last.get(pk),
            "diverted": diverted.get(pk, Decimal("0")) if period is not None else None,
        }
        for pk in ids
    }
    return summary, per_row


def _pods_summary_label(q, status_label, count):
    """The panel's heading: "All points of diversion", or what the filter selected."""
    if not q and not status_label:
        return "All points of diversion"
    parts = [f"{count} point of diversion" if count == 1 else f"{count} points of diversion"]
    if status_label:
        parts.append(status_label.lower())
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


@login_required
def pod_list(request):
    """Surface Diversions OVERVIEW: a map of every diversion point + a list.

    Points of diversion are a Bucket-3 screen (few items, each heavy): a district
    has a handful, and each one's detail is rich (its location mapped on the
    stream/canal network, diversion records, linked use areas, compliance). So
    this screen is a finder, not a master-detail half-pane: the map up top shows
    every diversion point at once, the full-width list below is for finding one
    fast, and clicking a row (or a point on the map) opens that diversion's own
    full-width detail page. See ``DESIGN.md "Kinds of page"`` for why this is
    Bucket 3, not master-detail.

    Returns the ``_pod_list_results`` partial for an HTMX list refresh (search /
    filter / pagination, which target ``#results``), and the full page otherwise.
    """
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    queryset = (
        PointOfDiversion.objects
        .select_related("water_right")
        .annotate(diversion_count=Count("diversionrecord"))
        .order_by("name")
    )

    if q:
        queryset = queryset.filter(
            Q(name__icontains=q)
            | Q(stream_name__icontains=q)
            | Q(local_name__icontains=q)
        )
    if status:
        queryset = queryset.filter(status=status)

    # Diversion points are bounded and few, so show them all on one page; finding
    # one is a glance plus a type-to-filter. Pagination stays as a graceful
    # fallback for an unusually large district.
    paginator = Paginator(queryset, 100)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The map card's head and the map that follows the list. The
    # results partial emits the WHOLE filtered queryset's pks, never the
    # page's, and the head counts what the list counts against everything;
    # ``located_count`` is what the map can draw at all (a location is required
    # on this model, so it equals ``all_count`` here; the shared head partial
    # still branches on it because the other overview pages' geometries are
    # optional). ``filter_words`` is the status facet as the head says it.
    # The summary beside the map and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    from accounting.views.accounts import _accounts_list_period

    period = _accounts_list_period(
        ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
    )
    summary, per_row = pods_summary(queryset, period)
    for pod in page_obj:
        pod.list_figures = per_row.get(pod.pk, {})

    status_label = dict(PointOfDiversion.STATUS_CHOICES).get(status, "")
    context = {
        "summary": summary,
        "summary_label": _pods_summary_label(q, status_label, paginator.count),
        "page_obj": page_obj,
        "total_count": paginator.count,
        "all_count": PointOfDiversion.objects.count(),
        "located_count": PointOfDiversion.objects.filter(location__isnull=False).count(),
        "result_pks": list(queryset.values_list("pk", flat=True)),
        "result_located_count": queryset.filter(location__isnull=False).count(),
        "filter_words": f"with status “{status_label}”" if status_label else "",
        "hx_request": bool(request.headers.get("HX-Request")),
        "q": q,
        "status": status,
        "status_choices": PointOfDiversion.STATUS_CHOICES,
    }

    return list_response(
        request,
        page_template="surface/pod_list.html",
        results_template="surface/partials/_pod_list_results.html",
        context=context,
    )


def _device_panel_context(pod):
    """Build the "Measuring device" panel's context for ``pod``.

    Shared by ``_pod_detail_context`` (the full page) and
    ``device_mark_removed`` (the HTMX re-render of just this panel), so the
    two can never disagree about which link is current. ``needs_evidence``
    reads ``MeasuringDevice.needs_evidence()`` -- the model, not a second
    calculation here -- so the 934(d) five-year sentence is derived in one
    place only.
    """
    current_link = (
        PointOfDiversionDevice.objects
        .filter(point_of_diversion=pod, is_current=True)
        .select_related("device")
        .first()
    )
    device = current_link.device if current_link else None
    return {
        "pod": pod,
        "current_device_link": current_link,
        "device": device,
        "needs_evidence": device.needs_evidence() if device else False,
    }


def _pod_detail_context(pod):
    """Build the per-POD detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.
    """
    # Diversion records for this POD, oldest-year-last so a reporting period's
    # rows stay contiguous for _group_diversion_records.
    diversion_records = list(
        DiversionRecord.objects
        .filter(point_of_diversion=pod)
        .select_related("reporting_period")
        .order_by("-month", "-pk")
    )
    finalized = corrections.finalized_ranges()
    _mark_finalized(diversion_records, finalized)
    _mark_fallow_notes(diversion_records, pod)
    # The menu is drawn per row; `edit=True` because every row here has Edit, which a
    # finalized year takes away (`edit_closes`): an administrator's row there holds
    # Correct this record and Void this record, an operator's none.
    mark_actions(
        diversion_records, can_write=True, finalized=finalized, edit=True, edit_closes=True
    )

    # The table's own water-year groups, and the
    # CURRENT period's figures read off that SAME grouping -- no second
    # query, so the lead panel can never disagree with the table under it
    # (a guard asserts this). accounting.services.current_period_id is the
    # helper the diversion page, the zone page and the
    # ledger land on the same idea of "current" (surface `requires`
    # accounting, core/modules.py, so this import needs no module gate).
    record_groups = _group_diversion_records(diversion_records)
    current_period, current_totals = _current_period_and_totals(record_groups)

    pod_parcels = _pod_parcel_links(pod)
    basin_links = _pod_basin_links(pod)

    # One-hop water journey. rediverted_from is the upstream source
    # this POD re-diverts; rediversions is the reverse — downstream PODs that draw
    # on this POD's return flow. One hop only — no route-resolver graph.
    rediverted_from = pod.rediverted_from
    rediversions = pod.rediversions.order_by("name")

    # Water right info (may be None). all_water_rights feeds the "Water right"
    # panel's select -- ordered by right_id, same as the water
    # rights list, so a district with a handful of rights reads them in the
    # order it already knows them.
    water_right = pod.water_right
    all_water_rights = WaterRight.objects.order_by("right_id")

    # Inline form for adding diversion records
    form = DiversionRecordForm(pod=pod)

    return {
        "pod": pod,
        "diversion_records": diversion_records,
        "record_count": sum(group["count"] for group in record_groups),
        "record_groups": record_groups,
        "current_period": current_period,
        "current_totals": current_totals,
        "pod_parcels": pod_parcels,
        "basin_links": basin_links,
        "rediverted_from": rediverted_from,
        "rediversions": rediversions,
        "water_right": water_right,
        "all_water_rights": all_water_rights,
        "form": form,
        "geojson": _pod_geojson(pod),
        "canal_water": canal_water_by_month(pod),
        **_device_panel_context(pod),
    }


def _current_period_and_totals(
    record_groups: list[dict[str, Any]],
) -> tuple[ReportingPeriod | None, dict[str, Any] | None]:
    """The current reporting period and its group in ``record_groups`` (each None when absent)."""
    current_period_pk = compute_current_period_id()
    current_period = (
        ReportingPeriod.objects.filter(pk=current_period_pk).first()
        if current_period_pk is not None
        else None
    )
    current_totals = next(
        (
            g for g in record_groups
            if g["period_key"] == (current_period.pk if current_period else None)
        ),
        None,
    )
    return current_period, current_totals


def _pod_parcel_links(pod: PointOfDiversion) -> list[PointOfDiversionParcel]:
    """The POD's linked use areas, by parcel number."""
    # Linked use areas (parcel connections). The share is shown
    # and edited as the raw fraction (four decimals, "share 1.0000"), not a
    # rounded whole percent -- see _pod_parcel_share_value.html.
    return list(
        PointOfDiversionParcel.objects
        .filter(point_of_diversion=pod)
        .select_related("parcel")
        .order_by("parcel__parcel_number")
    )


def _pod_basin_links(pod: PointOfDiversion) -> Any:
    """The recharge areas this POD fills, by name; an empty list when the recharge module is off."""
    # Recharge areas this diversion fills. For a dual-purpose Merced
    # River diversion this lists the Flood-MAR areas it floods, right next to the
    # cropland it irrigates above.
    #
    # `basin_links` is a REVERSE ACCESSOR created by recharge.models.RechargeSitePOD,
    # not an import -- which is why grepping for `from recharge` never found this
    # coupling. Drop the module and the attribute simply does not exist, so this
    # page raises AttributeError.
    #
    # Gated on is_enabled, deliberately NOT on getattr(pod, "basin_links", None):
    # a silent getattr fallback would also swallow a genuine future rename of the
    # relation, turning a loud bug into a quietly empty table.
    basin_links = []
    if is_enabled("recharge"):
        basin_links = (
            pod.basin_links
            .select_related("recharge_site")
            .order_by("recharge_site__name")
        )
    return basin_links


def _pod_geojson(pod: PointOfDiversion) -> dict[str, Any] | None:
    """The POD as a one-feature collection for the detail map, or None without a location."""
    # GeoJSON for the persistent detail map. A FeatureCollection (not a bare
    # Feature) because OH2O.detailPaneMap frames the map off geojson.features.
    # Python object (not a json.dumps string): the template escapes it via
    # json_script so pod.name / stream_name can't break out of <script>.
    geojson = None
    if pod.location:
        geojson = json.loads(
            serialize(
                "geojson",
                [pod],
                geometry_field="location",
                fields=["name", "stream_name"],
            )
        )
    return geojson


@login_required
def pod_detail(request, pk):
    """A single point of diversion's detail.

    On an HTMX request it returns just the ``_detail_pane`` fragment (the
    workspace swaps this into ``#detail-body``); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    pod = get_object_or_404(
        PointOfDiversion.objects.select_related("water_right"), pk=pk
    )
    context = _pod_detail_context(pod)
    return detail_response(
        request,
        pane_template="surface/partials/_detail_pane.html",
        page_template="surface/pod_detail.html",
        context=context,
    )


@login_required
def pod_edit(request, pk):
    """Edit a point of diversion's own fields: its identity,
    the canal-loss fractions and bands, and the crosswalk layer's local
    name. Mirrors ``water_right_edit``'s shape.
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    if request.method == "POST":
        form = PointOfDiversionForm(request.POST, instance=pod)
        if form.is_valid():
            form.save()
            return redirect("surface:pod_detail", pk=pod.pk)
    else:
        form = PointOfDiversionForm(instance=pod)

    return render(request, "surface/pod_form.html", {"form": form, "pod": pod})


@login_required
@require_POST
def pod_link_right(request, pk):
    """HTMX POST: link or unlink a point of diversion's water right.

    The POD page's "Water right" panel is a select of every WaterRight,
    ordered by right_id, with a blank "No right linked" option. A blank
    submit clears the FK (an operator un-linking a mistaken match); any other
    value must resolve to a real right -- ``get_object_or_404`` rather than a
    silent no-op if the pk is stale.
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    raw = request.POST.get("water_right_id", "").strip()
    if raw:
        pod.water_right = get_object_or_404(WaterRight, pk=raw)
    else:
        pod.water_right = None
    pod.save(update_fields=["water_right"])

    return render(request, "surface/partials/_pod_water_right_panel.html", {
        "pod": pod,
        "water_right": pod.water_right,
        "all_water_rights": WaterRight.objects.order_by("right_id"),
        "basin_links": pod.basin_links.exists() if is_enabled("recharge") else False,
    })


# ---------------------------------------------------------------------------
# Measuring device registry: a point of diversion's
# 23 CCR 934(b)(3) device, entered and edited through full-page forms on the
# `period_create` pattern, and "Mark removed" as an HTMX POST that re-renders
# just the panel (the pod_link_right shape above).
# ---------------------------------------------------------------------------


@login_required
def device_add(request, pk):
    """Add a measuring device to a point of diversion and make it current.

    Only reachable from the panel when the point has no current device (the
    template hides "Add device" otherwise); the defensive close-out below
    still guards the one-current-device-per-point invariant against a stale
    tab or a direct POST.
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    if request.method == "POST":
        form = MeasuringDeviceForm(request.POST, pod=pod)
        if form.is_valid():
            device = form.save()
            PointOfDiversionDevice.objects.filter(
                point_of_diversion=pod, is_current=True,
            ).update(is_current=False, removed_on=date.today())
            PointOfDiversionDevice.objects.create(
                point_of_diversion=pod,
                device=device,
                installed_on=device.installed_on,
                is_current=True,
            )
            return redirect("surface:pod_detail", pk=pod.pk)
    else:
        form = MeasuringDeviceForm(pod=pod)

    return render(
        request, "surface/device_form.html", {"form": form, "pod": pod, "device": None},
    )


@login_required
def device_edit(request, pk):
    """Edit a measuring device in place.

    The device is not itself scoped to a point (a ``MeasuringDevice`` row has
    no FK to one -- ``PointOfDiversionDevice`` is the link), so the point to
    redirect back to, and to scope the rights-served field against, is read
    off the most relevant link: the current one, or else the most recently
    installed.
    """
    device = get_object_or_404(MeasuringDevice, pk=pk)
    link = (
        PointOfDiversionDevice.objects
        .filter(device=device)
        .select_related("point_of_diversion")
        .order_by("-is_current", "-installed_on")
        .first()
    )
    pod = link.point_of_diversion if link else None

    if request.method == "POST":
        form = MeasuringDeviceForm(request.POST, instance=device, pod=pod)
        if form.is_valid():
            form.save()
            if pod:
                return redirect("surface:pod_detail", pk=pod.pk)
            return redirect("surface:pod_list")
    else:
        form = MeasuringDeviceForm(instance=device, pod=pod)

    return render(
        request, "surface/device_form.html", {"form": form, "pod": pod, "device": device},
    )


@login_required
@require_POST
def device_mark_removed(request, pk):
    """HTMX POST: close out a point's current device link.

    Sets ``removed_on`` to today and ``is_current`` to False on the current
    link only -- the ``MeasuringDevice`` row itself is untouched, since the
    same physical device could be re-installed, or moved to another point,
    later. Re-renders the device panel, which then reads "no current device".
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    link = PointOfDiversionDevice.objects.filter(
        point_of_diversion=pod, is_current=True,
    ).first()
    if link:
        link.is_current = False
        link.removed_on = date.today()
        link.save(update_fields=["is_current", "removed_on"])

    return render(
        request, "surface/partials/_device_panel.html", _device_panel_context(pod),
    )


def _recalculate_months(request, trigger, months):
    """Start the calculation of ``months`` after a record saved; return the line to show."""
    return _recalculate_months_for(request.user, trigger, months)


def _recalculate_months_for(user, trigger, months):
    """Start the calculation of ``months`` for ``user``; return the line to show.

    The one behind ``_recalculate_months`` and the import worker. A saved diversion record moves the fields its point of diversion
    serves, so the month is recalculated by itself. Months in a finalized
    water year are left alone (the save is refused there anyway). Returns ""
    when the surface module is off or nothing was left to calculate.
    """
    if not is_enabled("surface"):
        return ""
    started = request_for_months(trigger, months, requested_by=user)
    covered = sorted({m for r in started for m in r.months})
    return recalculation_sentence(covered) if covered else ""


def _render_diversion_records_section(
    request, pod, *, form=None, edit_record=None, edit_form=None, period_warning=None,
    recalculation_line="", void_key=None, void_reason="", void_error="",
):
    """Render ``_diversion_records.html`` for ``pod``.

    The one shared builder behind create, edit (GET and POST) and void, so
    the table's grouping, current-period figures and lead-panel totals are
    computed identically for all of them -- never re-derived per view. ``form``
    is the "Add diversion record" form (bound, on an invalid create submit,
    or fresh otherwise); ``edit_record``/``edit_form`` swap that form out for
    an "Edit diversion record" one when a row's Edit action is in play.
    ``void_key`` (a row's ``record-diversion_record-<pk>`` anchor) opens the
    reason row under that record, with what was typed and the sentence for a
    reason outside the rule.
    """
    diversion_records = list(
        DiversionRecord.objects
        .filter(point_of_diversion=pod)
        .select_related("reporting_period")
        .order_by("-month", "-pk")
    )
    finalized = corrections.finalized_ranges()
    _mark_finalized(diversion_records, finalized)
    _mark_fallow_notes(diversion_records, pod)
    mark_actions(
        diversion_records, can_write=True, finalized=finalized, void_key=void_key, edit=True,
        edit_closes=True,
    )
    edit_can_void = bool(
        edit_record is not None and corrections.can_void(edit_record, finalized)
    )

    # The same grouping _pod_detail_context uses, so a POST that
    # swaps this partial back in renders the identical shape (row-group
    # dividers, subtotal rows) the full page load does.
    record_groups = _group_diversion_records(diversion_records)
    current_period_pk = compute_current_period_id()
    current_period = (
        ReportingPeriod.objects.filter(pk=current_period_pk).first()
        if current_period_pk is not None
        else None
    )
    current_totals = next(
        (
            g for g in record_groups
            if g["period_key"] == (current_period.pk if current_period else None)
        ),
        None,
    )

    return render(request, "surface/partials/_diversion_records.html", {
        "pod": pod,
        "diversion_records": diversion_records,
        "record_count": sum(group["count"] for group in record_groups),
        "record_groups": record_groups,
        "current_period": current_period,
        "current_totals": current_totals,
        "form": form if form is not None else DiversionRecordForm(pod=pod),
        "period_warning": period_warning,
        "recalculation_line": recalculation_line,
        "edit_record": edit_record,
        "edit_form": edit_form,
        "edit_can_void": edit_can_void,
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
    })


def render_diversion_records(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The records table for the point ``row`` belongs to (core.corrections_views.TABLES).

    The notice takes the slot a saved record's recalculation line uses; a refusal
    takes the slot a finalized-year refusal uses.
    """
    return _render_diversion_records_section(
        request, row.point_of_diversion,
        recalculation_line=notice, period_warning=warning or None,
        void_key=void_key, void_reason=void_reason, void_error=void_error,
    )


#: The message a unique-constraint violation on (point_of_diversion, month,
#: diversion_type) shows instead of the raw IntegrityError a bare .save()
#: would otherwise raise as a 500.
_DUPLICATE_RECORD_ERROR = "A record for this month and diversion type is already on file. Edit that record instead."


@login_required
@require_POST
def diversion_record_create(request, pk):
    """HTMX POST endpoint: create a DiversionRecord for a POD."""
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    form = DiversionRecordForm(request.POST, pod=pod)
    period_warning = None
    recalculation_line = ""

    if form.is_valid():
        record = form.save(commit=False)
        record.point_of_diversion = pod

        # Auto-assign reporting_period from the record's month
        month = record.month
        period = ReportingPeriod.objects.filter(
            start_date__lte=month,
            end_date__gte=month,
        ).first()
        record.reporting_period = period

        # point_of_diversion is not a form field, so Django's own ModelForm
        # uniqueness check (which excludes fields absent from the form)
        # never runs it -- without this, a duplicate (POD, month, type) hit
        # the database's own constraint as a raw IntegrityError, a 500.
        # validate_constraints, not validate_unique: the rule is a conditional
        # UniqueConstraint (records that count), which validate_unique skips.
        try:
            refuse_if_period_finalized(period)
            with transaction.atomic():
                record.validate_constraints()
                record.save()
        except PeriodFinalized as exc:
            form.add_error(None, str(exc))
        except ValidationError:
            form.add_error(None, _DUPLICATE_RECORD_ERROR)
        else:
            recalculation_line = _recalculate_months(request, "diversion_saved", [month])
            if period is None:
                # The record saved, but with no reporting period it is invisible to
                # every period-scoped filing — say so now, not at filing time.
                period_warning = (
                    f"Saved. No water year covers {month:%B %Y} yet. OpenH2O "
                    "will add this record to the water year covering "
                    f"{month:%B %Y} when that water year is created."
                )
            # Saved cleanly — hand back a blank form for the next entry.
            form = DiversionRecordForm(pod=pod)

    # On an invalid submit, `form` is still the BOUND form: re-rendering it
    # preserves the user's typed values and surfaces the field errors, so a
    # failed save reads as a visible error rather than a silent reset.
    return _render_diversion_records_section(
        request, pod, form=form, period_warning=period_warning,
        recalculation_line=recalculation_line,
    )


@login_required
@require_http_methods(["GET", "POST"])
def diversion_record_edit(request, pk, rpk):
    """Edit one diversion record.

    GET shows an "Edit diversion record" form in place of the "Add" one, at
    the bottom of the section (never inline in the table row: the add and
    edit forms share the same field ids, and this codebase renders exactly
    one of the two at a time rather than giving the edit form a second
    auto_id namespace for no reader-visible benefit). POST re-runs the
    period lookup for the (possibly changed) month -- an edit can move a
    record into a different water year, so this always re-renders the whole
    section rather than just the one row, keeping the table's totals and the
    lead panel's figures in agreement with the row that changed.
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    record = get_object_or_404(DiversionRecord, pk=rpk, point_of_diversion=pod)
    # Before the form's values land on the instance.
    stored_month = record.month

    if request.method == "GET":
        return _render_diversion_records_section(
            request, pod, edit_record=record,
            edit_form=DiversionRecordEditForm(instance=record, pod=pod),
        )

    form = DiversionRecordEditForm(request.POST, instance=record, pod=pod)
    if form.is_valid():
        # The record as stored, before the form's values land on it: a record
        # inside a finalized year can be neither changed nor moved out of it.
        stored_period = ReportingPeriod.objects.filter(
            start_date__lte=record.month, end_date__gte=record.month,
        ).first()
        updated = form.save(commit=False)
        month = updated.month
        updated.reporting_period = ReportingPeriod.objects.filter(
            start_date__lte=month,
            end_date__gte=month,
        ).first()
        try:
            refuse_if_period_finalized(stored_period)
            refuse_if_period_finalized(updated.reporting_period)
            with transaction.atomic(), change_note(form.cleaned_data["reason"]):
                updated.validate_constraints()
                updated.save()
        except PeriodFinalized as exc:
            form.add_error(None, str(exc))
        except ValidationError:
            form.add_error(None, _DUPLICATE_RECORD_ERROR)
        else:
            line = _recalculate_months(
                request, "diversion_saved", [stored_month, updated.month]
            )
            return _render_diversion_records_section(
                request, pod, recalculation_line=line
            )

    # Invalid, or a duplicate caught above: keep the row in edit mode so the
    # error and the user's typed values are visible, not silently discarded.
    return _render_diversion_records_section(
        request, pod, edit_record=record, edit_form=form,
    )


@login_required
@require_http_methods(["GET", "PATCH"])
def pod_parcel_edit_share(request, pk, pp_pk):
    """Inline fraction editor for a POD's linked use area.

    The wells:edit_field GET/PATCH pattern (wells/views.py), scoped to one
    PointOfDiversionParcel row rather than a field on the parent model. GET
    returns the edit form (or, with ``?cancel=1``, the plain value); PATCH
    validates and saves. 0 < fraction <= 1 -- a share of exactly 0 means
    nothing is served and belongs to removing the link, not a fraction, and a
    share over 1 would claim more than the whole point delivers.
    """
    pod = get_object_or_404(PointOfDiversion, pk=pk)
    pp = get_object_or_404(PointOfDiversionParcel, pk=pp_pk, point_of_diversion=pod)

    if request.method == "GET":
        context = {"pod": pod, "pp": pp}
        if request.GET.get("cancel"):
            return render(request, "surface/partials/_pod_parcel_share_value.html", context)
        return render(request, "surface/partials/_pod_parcel_share_edit.html", context)

    body_params = parse_qs(request.body.decode("utf-8"))
    raw_value = body_params.get("value", [""])[0].strip()
    # The engine reads the share, so the change asks why (core.reasons).
    typed = body_params.get("reason", [""])[0]
    reason, reason_error = check_reason(typed)
    try:
        fraction = coerce_decimal(
            raw_value, "Share", min_value=0, min_exclusive=True, allow_blank=False
        )
    except FieldValidationError as exc:
        return render(request, "surface/partials/_pod_parcel_share_edit.html", {
            "pod": pod, "pp": pp, "value": raw_value, "reason": typed, "error": str(exc),
        })
    if fraction > Decimal("1"):
        return render(request, "surface/partials/_pod_parcel_share_edit.html", {
            "pod": pod, "pp": pp, "value": raw_value, "reason": typed,
            "error": "Share must be greater than 0 and no more than 1.",
        })
    if reason_error:
        return render(request, "surface/partials/_pod_parcel_share_edit.html", {
            "pod": pod, "pp": pp, "value": raw_value, "reason": typed, "error": reason_error,
        })

    pp.fraction = fraction
    with change_note(reason):
        pp.save(update_fields=["fraction"])
    return render(request, "surface/partials/_pod_parcel_share_value.html", {"pod": pod, "pp": pp})


# ---------------------------------------------------------------------------
# Water Rights views (kept for compliance-focused navigation)
# ---------------------------------------------------------------------------


def rights_summary(rights, period):
    """The figures above the Water rights list, for every right the filter selects.

    ``rights`` is the filtered queryset (all pages); ``period`` the water year
    the diversion figures are for, or None. Returns the panel's groups and,
    per right pk, the row figures the table adds (its points of diversion and
    the year's diverted acre-feet, summed as the right's own page sums them:
    counted records only, the volume taken as its size). The list sets the
    diverted figure beside the face value and draws no conclusion from the
    two; the right's own page carries the year-by-year comparison.
    """
    rows = list(rights.values_list("pk", "status", "right_type__name"))
    ids = [pk for pk, *_ in rows]
    pods = {}
    for right_id, pod_id in PointOfDiversion.objects.filter(water_right_id__in=ids).values_list(
        "water_right_id", "pk"
    ):
        pods.setdefault(right_id, set()).add(pod_id)
    diverted, counts = {}, {}
    if period is not None:
        for right_id, volume in DiversionRecord.objects.current().filter(
            point_of_diversion__water_right_id__in=ids, reporting_period=period
        ).values_list("point_of_diversion__water_right_id", "volume_acre_feet"):
            diverted[right_id] = diverted.get(right_id, Decimal("0")) + abs(volume)
            counts[right_id] = counts.get(right_id, 0) + 1
    status_words = dict(WaterRight.STATUS_CHOICES)
    statuses, types = {}, {}
    for _pk, status, type_name in rows:
        word = status_words.get(status, status)
        statuses[word] = statuses.get(word, 0) + 1
        types[type_name] = types.get(type_name, 0) + 1
    summary = {
        "count": len(ids),
        "statuses": sorted(statuses.items()),
        "types": sorted(types.items()),
        "pods": sum(len(v) for v in pods.values()),
        "period": period,
        "diverted": sum(diverted.values(), Decimal("0")),
        "records": sum(counts.values()),
        "with_records": len(counts),
    }
    per_row = {
        pk: {
            "pods": len(pods.get(pk, ())),
            "diverted": diverted.get(pk, Decimal("0")) if period is not None else None,
        }
        for pk in ids
    }
    return summary, per_row


def _rights_summary_label(q, status_label, count):
    """The panel's heading: "All water rights", or what the filter selected."""
    if not q and not status_label:
        return "All water rights"
    parts = [f"{count} water right" if count == 1 else f"{count} water rights"]
    if status_label:
        parts.append(status_label.lower())
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


@login_required
def water_rights_list(request):
    """Water Rights OVERVIEW: a searchable full-width list of every right.

    Water rights are a Bucket-3 screen (few items, each heavy): a district has a
    handful, and each right's detail is rich (its points of diversion mapped,
    diversion records, place of use). So this screen is a
    finder, not a master-detail half-pane: the full-width list is for finding one
    fast, and clicking a row opens that right's own full detail page. Unlike the
    other Bucket-3 screens there is NO overview map — a water right is a legal
    entitlement with no geometry of its own; its spatial footprint (the diversion
    points it authorizes) is shown on its detail page where it has meaning. See
    ``DESIGN.md "Kinds of page"``.

    Returns the ``_list_results`` partial for an HTMX list refresh (search /
    filter / pagination, which target ``#results``), and the full page otherwise.
    """
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    queryset = WaterRight.objects.select_related("right_type").order_by("right_id")

    if q:
        queryset = queryset.filter(
            Q(right_id__icontains=q) | Q(holder_name__icontains=q)
        )
    if status:
        queryset = queryset.filter(status=status)

    # Water rights are bounded and few, so show them all on one page; finding one
    # is a glance plus a type-to-filter. Pagination stays as a graceful fallback.
    paginator = Paginator(queryset, 100)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The summary above the list and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    from accounting.views.accounts import _accounts_list_period

    period = _accounts_list_period(
        ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
    )
    summary, per_row = rights_summary(queryset, period)
    for right in page_obj:
        right.list_figures = per_row.get(right.pk, {})

    status_label = dict(WaterRight.STATUS_CHOICES).get(status, "")
    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        "q": q,
        "status": status,
        "status_choices": WaterRight.STATUS_CHOICES,
        "hx_request": bool(request.headers.get("HX-Request")),
        "summary": summary,
        "summary_label": _rights_summary_label(q, status_label, paginator.count),
    }

    return list_response(
        request,
        page_template="surface/water_rights_list.html",
        results_template="surface/partials/_list_results.html",
        context=context,
    )


@login_required
def water_right_create(request):
    """Create a water right, the `period_create` full-page pattern."""
    if request.method == "POST":
        form = WaterRightForm(request.POST)
        if form.is_valid():
            water_right = form.save()
            return redirect("surface:detail", pk=water_right.pk)
    else:
        form = WaterRightForm()

    return render(request, "surface/right_form.html", {"form": form, "water_right": None})


@login_required
def water_right_edit(request, pk):
    """Edit a water right."""
    water_right = get_object_or_404(WaterRight, pk=pk)
    if request.method == "POST":
        form = WaterRightForm(request.POST, instance=water_right)
        if form.is_valid():
            form.save()
            return redirect("surface:detail", pk=water_right.pk)
    else:
        form = WaterRightForm(instance=water_right)

    return render(
        request, "surface/right_form.html", {"form": form, "water_right": water_right}
    )


# ---------------------------------------------------------------------------
# Water rights bulk import: page -> preview/mapping -> commit (door D1)
# ---------------------------------------------------------------------------


@login_required
@require_GET
def water_right_import(request):
    """Bulk import landing page for the state's own rights LIST export."""
    return render(request, "surface/right_import.html", {})


def _rights_mapping_context(pending, columns, rows, mapping, ticked=""):
    """The matching step: the column matches, what Create would do and a sample."""
    field_rows = [
        {"field": field, "label": label, "guess": mapping.get(field, "")}
        for field, label in importer.import_fields()
    ]
    sample_table = [[row.get(col, "") for col in columns] for row in rows[:5]]
    outcome = importer.import_rights(
        rows, mapping, dry_run=True, file_name=pending.original_name
    )
    compared = pending_imports.comparison_for_screen(outcome["comparison"])
    shown_skipped, skipped_not_listed = pending_imports.cap_error_rows(outcome["skipped"])
    return {
        "columns": columns,
        "field_rows": field_rows,
        "sample_table": sample_table,
        "sample_count": len(sample_table),
        "row_count": len(rows),
        "token": pending.token,
        "new_count": outcome["comparison"].new,
        "unchanged_count": outcome["comparison"].unchanged,
        "skipped": shown_skipped,
        "skipped_count": len(outcome["skipped"]),
        "skipped_not_listed": skipped_not_listed,
        "compared": compared,
        "accept_changes": bool(ticked) and ticked == compared["token"],
    }


def _posted_map(data):
    """The column matches a form posted."""
    return {
        key[len("map:"):]: val for key, val in data.items() if key.startswith("map:") and val
    }


@login_required
@require_POST
def water_right_import_preview(request):
    """Parse the upload (or the stored file again, with changed matches) and show
    the matching step and what Create would do."""
    uploaded = request.FILES.get("file")
    if uploaded:
        try:
            pending, parsed = pending_imports.receive(
                request,
                "water_rights",
                uploaded,
                lambda file: importer.parse_upload(file, uploaded.name),
            )
        except ImportError as exc:
            return render(
                request, "surface/partials/_right_import_result.html", {"error": str(exc)},
            )
        columns, rows = parsed["columns"], parsed["rows"]
        mapping = importer.auto_map_columns(columns)
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "water_rights")
        if pending is None:
            return pending_imports.refused(request, "water_rights")
        try:
            columns, rows = parse_stored_rights(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "water_rights")
        mapping = _posted_map(request.POST)
    else:
        return render(
            request,
            "surface/partials/_right_import_result.html",
            {"error": importer.NO_FILE_MESSAGE},
        )

    return render(
        request,
        "surface/partials/_right_import_mapping.html",
        _rights_mapping_context(
            pending, columns, rows, mapping, request.POST.get("accept_changes", "").strip()
        ),
    )


def parse_stored_rights(pending):
    """The stored rights file, read again: (columns, rows)."""
    with pending_imports.stored_file(pending) as file:
        parsed = importer.parse_upload(file, pending.original_name)
    return parsed["columns"], parsed["rows"]


def commit_stored_rights(pending):
    """Validate the confirmed mapping against the stored file and bulk-create.

    Runs in the import worker (core/pending_imports.py); returns the result
    block's context.
    """
    _columns, rows = parse_stored_rights(pending)
    mapping = pending.settings.get("mapping", {})

    outcome = importer.import_rights(
        rows, mapping, file_name=pending.original_name,
        accept_token=pending.settings.get("accept_changes") or None,
    )
    comparison = outcome["comparison"]
    created = outcome["created"]
    skipped = outcome["skipped"]
    noted = outcome["noted"]
    shown_skipped, skipped_not_listed = pending_imports.cap_error_rows(skipped)
    shown_noted, noted_not_listed = pending_imports.cap_error_rows(noted)
    return {
        "created": created,
        "skipped": shown_skipped,
        "skipped_count": len(skipped),
        "skipped_not_listed": skipped_not_listed,
        "noted": shown_noted,
        "noted_count": len(noted),
        "noted_not_listed": noted_not_listed,
        "total": outcome["total"],
        "unchanged": comparison.unchanged,
        "changes_saved": comparison.changes_saved,
        "tick_stale": comparison.tick_stale,
        "compared": pending_imports.comparison_for_screen(comparison),
    }


@login_required
@require_POST
def water_right_import_commit(request):
    """Start writing the stored file with the confirmed column mapping."""
    return pending_imports.start_import(request, "water_rights", {
        "mapping": _posted_map(request.POST),
        "accept_changes": request.POST.get("accept_changes", "").strip(),
    })


# ---------------------------------------------------------------------------
# Diversion volumes in bulk against a point of diversion.
# ---------------------------------------------------------------------------


def _diversion_import_settings_context(points, *, selected_point=None, method="",
                                        data_state="provisional"):
    return {
        "points": points,
        "selected_point": selected_point,
        "method": method,
        "data_state": data_state,
        "method_choices": DiversionRecord.METHOD_CHOICES,
        "data_state_choices": DiversionRecord.DATA_STATE_CHOICES,
        "use_rule_choices": diversion_import_service.USE_RULE_CHOICES,
    }


def _use_rule_from(data):
    """The import screen's own USE-row question, or ``None``

    to fall back to the deployment's remembered default. A blank value means
    "not chosen yet", exactly like an un-checked radio group.
    """
    value = (data.get("use_rule") or "").strip()
    return value or None


#: Said under the unrecognised-columns refusal on the import page only (the
#: command line has no tables below it).
LAYOUT_TABLES_SENTENCE = "The tables below list the columns OpenH2O imports."


#: How many row numbers one grouped row error names before " ...".
ROW_ERROR_FIRST_ROWS = 3


def _group_row_errors(errors):
    """The preview's row errors, one entry per distinct message.

    Twelve months refused for one finalized year are one cause, not twelve
    lines. Each entry is ``{"message", "count", "first_rows", "more"}``: the
    count is the number of file rows behind the message (an error on months
    combined from several rows names each of them, "3, 4"), ``first_rows``
    the lowest row numbers, ``more`` whether any were left out. Messages keep
    the order they were first met. ``errors`` itself is not changed.
    """
    groups = {}
    for err in errors:
        rows = groups.setdefault(err["message"], [])
        for part in str(err["line"]).split(","):
            part = part.strip()
            if part:
                rows.append(int(part) if part.isdigit() else part)
    grouped = []
    for message, rows in groups.items():
        rows = sorted(r for r in rows if isinstance(r, int)) + [
            r for r in rows if not isinstance(r, int)
        ]
        grouped.append({
            "message": message,
            "count": len(rows),
            "first_rows": rows[:ROW_ERROR_FIRST_ROWS],
            "more": len(rows) > ROW_ERROR_FIRST_ROWS,
        })
    return grouped


@login_required
@require_GET
def diversion_import(request):
    """Bulk import landing page for diversion volumes (D4): the state's

    Water Use Reported export, or a book of deliveries.
    """
    points = PointOfDiversion.objects.filter(status="active").order_by("name")
    return render(
        request, "surface/diversion_import.html",
        _diversion_import_settings_context(points),
    )


def _posted_diversion_settings(data):
    """The page's settings as posted, as the stored upload remembers them."""
    return {
        "point": (data.get("point") or "").strip(),
        "method": data.get("method", ""),
        "data_state": data.get("data_state", "") or "provisional",
        "use_rule": (data.get("use_rule") or "").strip(),
        "accept_changes": (data.get("accept_changes") or "").strip(),
    }


def _method_is_offered(method):
    return method == "" or method in {code for code, _label in DiversionRecord.METHOD_CHOICES}


def _diversion_whole_file_point(page_settings):
    point_pk = page_settings.get("point", "")
    return PointOfDiversion.objects.filter(pk=point_pk).first() if point_pk.isdigit() else None


def parse_stored_diversions(pending):
    """The stored diversion file, read again: (columns, rows)."""
    with pending_imports.stored_file(pending) as file:
        return diversion_import_service.parse_csv(file, pending.original_name)


@login_required
@require_POST
def diversion_import_preview(request):
    """Parse the upload (or re-run with changed settings) and show the

    mapping step: the whole-file point, method and data state, the
    conversions, combined months, unresolved rows and errors (long lists
    capped, with a count of the rest), before anything is written (dry_run=True throughout). The first call
    saves the upload; a settings change posts the same token and re-reads the
    stored file.
    """
    points = PointOfDiversion.objects.filter(status="active").order_by("name")
    uploaded = request.FILES.get("file")
    new_upload = bool(uploaded)

    if uploaded:
        try:
            pending, (columns, rows) = pending_imports.receive(
                request,
                "diversions",
                uploaded,
                lambda file: diversion_import_service.parse_csv(file, uploaded.name),
            )
        except ImportError as exc:
            return render(
                request, "surface/partials/_diversion_import_result.html",
                {"error": str(exc)},
            )
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "diversions")
        if pending is None:
            return pending_imports.refused(request, "diversions")
        try:
            columns, rows = parse_stored_diversions(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "diversions")
        except ImportError as exc:
            return render(
                request, "surface/partials/_diversion_import_result.html",
                {"error": str(exc)},
            )
    else:
        return render(
            request, "surface/partials/_diversion_import_result.html",
            {"error": importer.NO_FILE_MESSAGE},
        )

    try:
        layout = diversion_import_service.recognise_layout(columns)
    except ImportError as exc:
        if new_upload:
            pending_imports.discard(pending)
        return render(
            request, "surface/partials/_diversion_import_result.html",
            {"error": f"{exc} {LAYOUT_TABLES_SENTENCE}"},
        )

    page_settings = _posted_diversion_settings(request.POST)
    if not _method_is_offered(page_settings["method"]):
        return HttpResponseBadRequest()
    pending.settings = page_settings
    pending.save(update_fields=["settings"])
    whole_file_point = _diversion_whole_file_point(page_settings)
    method = page_settings["method"]
    data_state = page_settings["data_state"]

    result = diversion_import_service.import_diversion_rows(
        columns, rows, layout=layout, whole_file_point=whole_file_point,
        method=method, data_state=data_state, dry_run=True,
        use_rule=_use_rule_from(page_settings),
    )

    context = _diversion_import_settings_context(
        points, selected_point=whole_file_point, method=method, data_state=data_state,
    )
    context.update(result)
    # The radio group reflects the rule actually applied (the posted choice,
    # or the deployment's remembered default on first preview) -- never the
    # raw POST, which is blank until the operator picks one.
    context["use_rule"] = result["settings"]["diversion_use_type_rule"]
    context["error_groups"] = _group_row_errors(result["errors"])
    context["error_count"] = len(result["errors"])
    context["unresolved_count"] = len(result["unresolved_rows"])
    context["unresolved_rows"], context["unresolved_not_listed"] = (
        pending_imports.cap_error_rows(result["unresolved_rows"])
    )
    # Rows that are not errors are listed up to the preview's row limit.
    limit = pending_imports.PREVIEW_ROW_LIMIT
    context["combined_not_listed"] = max(len(result["combined_rows"]) - limit, 0)
    context["combined_rows"] = result["combined_rows"][:limit]
    context["conversions_not_listed"] = max(len(result["conversions"]) - limit, 0)
    context["conversions"] = result["conversions"][:limit]
    context["token"] = pending.token
    context["row_count"] = len(rows)
    context["compared"] = pending_imports.comparison_for_screen(context.pop("comparison"))
    # The tick stays only while the list it was made on is the list.
    context["accept_changes"] = page_settings["accept_changes"] == context["compared"]["token"]
    return render(request, "surface/partials/_diversion_import_preview.html", context)


def commit_stored_diversions(pending):
    """Write the stored diversion file with the confirmed settings.

    Runs in the import worker (core/pending_imports.py). When the file had USE
    rows and the confirmed ``use_rule`` differs from the deployment's
    remembered default, the chosen rule is written back onto ``SiteConfig``
    here (commit only, never preview) so the same file, imported again next
    year, defaults to the same answer. Returns the result block's context.
    """
    columns, rows = parse_stored_diversions(pending)
    try:
        layout = diversion_import_service.recognise_layout(columns)
    except ImportError as exc:
        return {"error": f"{exc} {LAYOUT_TABLES_SENTENCE}"}

    whole_file_point = _diversion_whole_file_point(pending.settings)
    use_rule = _use_rule_from(pending.settings)
    site_config, _ = SiteConfig.objects.get_or_create(defaults={"agency_name": "OpenH2O"})

    result = diversion_import_service.import_diversion_rows(
        columns, rows, layout=layout, whole_file_point=whole_file_point,
        method=pending.settings.get("method", ""),
        data_state=pending.settings.get("data_state") or "provisional",
        dry_run=False, site_config=site_config, use_rule=use_rule,
        accept_token=pending.settings.get("accept_changes") or None,
        file_name=pending.original_name, user=pending.user,
    )
    comparison = result["comparison"]

    use_rule_saved = bool(
        result["use_rows_present"]
        and use_rule is not None
        and use_rule != site_config.diversion_use_type_rule
    )
    if use_rule_saved:
        site_config.diversion_use_type_rule = use_rule
        site_config.save(update_fields=["diversion_use_type_rule"])
    # The months of the new records and the corrections together, asked for once.
    recalculation_line = (
        _recalculate_months_for(
            pending.user,
            "diversion_saved" if result["months_created"] else "record_corrected",
            sorted(comparison.months),
        )
        if comparison.months
        else ""
    )

    errors, errors_not_listed = pending_imports.cap_error_rows(result["errors"])
    unresolved, unresolved_not_listed = pending_imports.cap_error_rows(
        result["unresolved_rows"]
    )
    combined, combined_not_listed = pending_imports.cap_error_rows(result["combined_rows"])
    return {
        "created": result["created"],
        "changes_saved": comparison.changes_saved,
        "tick_stale": comparison.tick_stale,
        "compared": pending_imports.comparison_for_screen(comparison),
        "total_af": result["total_af"],
        "skipped_duplicates": result["skipped_duplicates"],
        "periods_attached": result["periods_attached"],
        "use_rule_saved": use_rule_saved,
        "recalculation_line": recalculation_line,
        "errors": errors,
        "error_count": len(result["errors"]),
        "errors_not_listed": errors_not_listed,
        "unresolved_rows": unresolved,
        "unresolved_count": len(result["unresolved_rows"]),
        "unresolved_not_listed": unresolved_not_listed,
        "combined_rows": combined,
        "combined_not_listed": combined_not_listed,
    }


@login_required
@require_POST
def diversion_import_commit(request):
    """Start writing the stored file with the confirmed settings."""
    page_settings = _posted_diversion_settings(request.POST)
    if not _method_is_offered(page_settings["method"]):
        return HttpResponseBadRequest()
    return pending_imports.start_import(request, "diversions", page_settings)


def _water_right_detail_context(water_right):
    """Build the per-right detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.
    """
    pods = PointOfDiversion.objects.filter(water_right=water_right).order_by("name")

    # Every record, not the last 12 -- a
    # right's records are monthly per point, a few dozen a year, so the
    # count belongs in the card head rather than a silent truncation.
    # Ordered by month, then by POD name: "-month" alone lets ties between
    # two PODs recording in the same month swap order from
    # render to render, because the database gives no guarantee for equal
    # keys with no secondary sort.
    all_records = list(
        DiversionRecord.objects.filter(point_of_diversion__water_right=water_right)
        .select_related("point_of_diversion", "reporting_period")
        .order_by("-month", "point_of_diversion__name")
    )
    record_groups = _group_diversion_records(all_records)
    current_period, current_totals = _current_period_and_totals(record_groups)

    # Remaining = face value less the current period's recorded volume,
    # across every point of diversion under this right -- never re-derived
    # from anything but the SAME rows the table under the panel prints.
    remaining = None
    if water_right.face_value_acre_feet is not None:
        diverted_so_far = current_totals["diverted"] if current_totals else Decimal("0")
        remaining = water_right.face_value_acre_feet - diverted_so_far

    # Every water year on record against the face value, one
    # row per group above (surface/face_value.py reads the SAME groups, so
    # the "By water year" table can never disagree with the records table).
    # Each group carries its row.
    face_value_years = years_against_face_value(water_right, record_groups)
    for group, year in zip(record_groups, face_value_years):
        group["against_face_value"] = year

    return {
        "water_right": water_right,
        "pods": pods,
        "record_groups": record_groups,
        "record_count": len(all_records),
        "current_period": current_period,
        "current_totals": current_totals,
        "remaining": remaining,
        "face_value_years": face_value_years,
        "pod_breakdown": _pod_breakdown(current_totals),
        "pods_geojson": _right_pods_geojson(pods),
        # This right's places of use. Gated on `parcels` for the
        # same reason `basin_links` above is gated on `recharge` -- surface
        # requires parcels (core/modules.py), so this is always True in a
        # valid deployment; the guard is defensive documentation, not a
        # reachable branch.
        "places_of_use": _water_right_places_of_use(water_right) if is_enabled("parcels") else [],
    }


def _pod_breakdown(current_totals: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The current period's recorded volume per point of diversion, grouped by point."""
    # "By point of diversion": the current period's rows broken down by the
    # POD that recorded them, so the panel's Recorded segment can show where
    # the sum came from without a second query against the database. Grouped
    # by the point itself (its pk), not its name, so two different points that
    # share a name stay separate rows and each can link to its own page.
    pod_breakdown = []
    if current_totals:
        totals_by_pod: dict[int, dict[str, Any]] = {}
        for record in current_totals["rows"]:
            pod_id = record.point_of_diversion_id
            entry = totals_by_pod.setdefault(
                pod_id,
                {"pk": pod_id, "name": record.point_of_diversion.name, "total": Decimal("0")},
            )
            entry["total"] += abs(record.volume_acre_feet)
        pod_breakdown = sorted(totals_by_pod.values(), key=lambda r: (r["name"], r["pk"]))
    return pod_breakdown


def _right_pods_geojson(pods: Any) -> dict[str, Any] | None:
    """The right's located PODs as a feature collection for the detail map, or None when none has a location."""
    # GeoJSON for the PODs this right serves — a FeatureCollection (the right maps
    # multiple diversion points, so OH2O.detailPaneMap frames the map across all of
    # them via geojson.features). Python object (not a dumped string): the template
    # escapes it via json_script so POD names can't break out of <script>.
    pods_with_location = [p for p in pods if p.location]
    pods_geojson = None
    if pods_with_location:
        pods_geojson = json.loads(
            serialize(
                "geojson",
                pods_with_location,
                geometry_field="location",
                fields=["name", "stream_name", "max_rate_cfs", "status"],
            )
        )
        # The serializer puts pk at the feature's top level, not in
        # properties, the same reason the general `pods_geojson` endpoint
        # injects it below — this map's popup needs it to link out.
        for f in pods_geojson["features"]:
            f["properties"]["pk"] = f.get("id")
    return pods_geojson


def _water_right_places_of_use(water_right):
    """This right's WaterRightParcel rows, parcel-number order.

    Shared by the detail context and by assign/remove, which re-render just
    the `_places_of_use_list.html` fragment (the account page's
    search-parcels / assign fragment shape -- accounting/views/accounts.py -- reused as
    a shape, never its views).
    """
    return list(
        WaterRightParcel.objects.filter(water_right=water_right)
        .select_related("parcel")
        .order_by("parcel__parcel_number")
    )


@login_required
def water_right_detail(request, pk):
    """A single water right's detail.

    On an HTMX request it returns just the ``_water_right_detail_pane`` fragment
    (the workspace swaps this into ``#detail-body``); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    water_right = get_object_or_404(
        WaterRight.objects.select_related("right_type"), pk=pk
    )
    context = _water_right_detail_context(water_right)
    return detail_response(
        request,
        pane_template="surface/partials/_water_right_detail_pane.html",
        page_template="surface/water_right_detail.html",
        context=context,
    )


# ---------------------------------------------------------------------------
# Places of use: the account page's search-parcels / assign
# fragment shape (accounting/views/accounts.py::assign_parcel / remove_parcel /
# parcel_search_for_assignment), reused as a shape only -- WaterRightParcel
# has no soft-delete columns (no added_date/removed_date), so "remove" here
# is a real delete, not a tombstone.
# ---------------------------------------------------------------------------


@login_required
@require_POST
def water_right_assign_parcel(request, pk):
    """Assign a parcel as a place of use for a water right."""
    water_right = get_object_or_404(WaterRight, pk=pk)
    parcel = get_object_or_404(Parcel, pk=request.POST.get("parcel_id"))
    WaterRightParcel.objects.get_or_create(water_right=water_right, parcel=parcel)

    return render(request, "surface/partials/_places_of_use_list.html", {
        "water_right": water_right,
        "places_of_use": _water_right_places_of_use(water_right),
    })


@login_required
@require_POST
def water_right_remove_parcel(request, pk, wrp_pk):
    """Remove a place of use from a water right (a real delete: no soft-delete column)."""
    water_right = get_object_or_404(WaterRight, pk=pk)
    wrp = get_object_or_404(WaterRightParcel, pk=wrp_pk, water_right=water_right)
    wrp.delete()

    return render(request, "surface/partials/_places_of_use_list.html", {
        "water_right": water_right,
        "places_of_use": _water_right_places_of_use(water_right),
    })


@login_required
@require_GET
def water_right_search_parcels(request, pk):
    """HTMX endpoint: search for parcels to add as a place of use."""
    water_right = get_object_or_404(WaterRight, pk=pk)
    q = request.GET.get("q", "").strip()

    results = []
    if q:
        already = WaterRightParcel.objects.filter(
            water_right=water_right
        ).values_list("parcel_id", flat=True)
        results = (
            Parcel.objects.filter(
                Q(parcel_number__icontains=q) | Q(owner_name__icontains=q)
            )
            .exclude(pk__in=already)
            .order_by("parcel_number")[:10]
        )

    return render(request, "surface/partials/_places_of_use_search_results.html", {
        "water_right": water_right, "results": results, "q": q,
    })


@public_in_open_demo
def pods_geojson(request):
    """Return all points of diversion as a GeoJSON FeatureCollection."""
    raw = serialize(
        "geojson",
        PointOfDiversion.objects.all(),
        geometry_field="location",
        fields=["name", "stream_name", "max_rate_cfs", "status"],
    )
    data = json.loads(raw)
    for f in data["features"]:
        # Inject pk so the full-map popup can link to the POD detail page.
        f["properties"]["pk"] = f.get("id")
        # The map label, code prefix stripped. labelField reads
        # this first and falls back to the existing expression, so an older
        # cached response still labels the way it always has.
        f["properties"]["label"] = map_label(f["properties"].get("name") or "")
    return HttpResponse(json.dumps(data), content_type="application/json")
