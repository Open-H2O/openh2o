# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Wells views.

The well list and detail surfaces. The list offers HTMX search and status
filtering across the agency's extraction wells; the detail page presents a
single well's construction, registry identity, and measurement method, with
inline editing of its editable fields.
"""
import json
from decimal import Decimal
from urllib.parse import parse_qs

from django.contrib import messages
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.serializers import serialize
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from core import corrections, pending_imports
from core.access import public_in_open_demo
from core.corrections_views import mark_actions
from core.history import change_note
from core.import_screens import import_screen
from core.reasons import check_reason

from core.validation import FieldValidationError, coerce_decimal, coerce_int
from core.workspace import detail_response, list_response, redirect_to_selected
from core.modules import is_enabled
from wells import measurement_history
from measurements import readings
from measurements.models import Meter
from wells import meter_reading_import as meter_reading_file
from wells import water_level_import as water_level_file
from wells.forms import MeterReadingForm, MeterReadingRowForm, WaterLevelForm
from wells.models import (
    ACCURACY_BAND_CHOICES,
    DWR_DIRECT_OR_ESTIMATE_CHOICES,
    DWR_EXTRACTION_METHOD_CHOICES,
    MEASUREMENT_METHOD_CHOICES,
    PUMP_TYPE_CHOICES,
    Well,
    WellIrrigatedParcel,
    WellMeter,
    WellType,
)


EDITABLE_FIELDS = {
    "name": {"label": "Name", "type": "text", "max_length": 200},
    "owner_name": {"label": "Owner name", "type": "text", "max_length": 200},
    "wcr_number": {"label": "WCR number (DWR)", "type": "text", "max_length": 50},
    "state_well_number": {"label": "State well number (DWR)", "type": "text", "max_length": 50},
    "status": {"label": "Status", "type": "select", "choices": Well.STATUS_CHOICES},
    "capacity_gpm": {"label": "Capacity (gpm)", "type": "number", "step": "0.01", "min_value": 0},
    "year_pumping_began": {
        "label": "Year pumping began", "type": "number", "step": "1", "integer": True,
        "min_value": 1850, "max_is_current_year": True,
    },
    # `measurement_method` is deliberately NOT here: the well page used to carry it with its
    # own pencil beside the three DWR fields below, derived from it once by
    # migration 0005 and independent of it ever since, so the two could
    # disagree on the same card. It is now read-only -- rendered directly in
    # `_detail_pane.html` from `measurement_method_display` below, with no
    # editor -- and the PATCH/GET handlers refuse it exactly as they refuse
    # any other unknown field, since it is absent from this dict. The model
    # field itself stays: the seeds, seven test files and the Merced audit
    # trail still read it.
    #
    # DWR's own annual-report row (23 CCR 356.2(b)(2)), derived
    # once from measurement_method above and editable independently after
    # that. Each carries a blank option so the row can be cleared, unlike
    # measurement_method's old editor, which was never given one.
    "dwr_extraction_method": {
        "label": "Extraction method (DWR)", "type": "select",
        "choices": [("", "Not stated")] + DWR_EXTRACTION_METHOD_CHOICES,
    },
    "dwr_direct_or_estimate": {
        "label": "Direct or estimate", "type": "select",
        "choices": [("", "Not stated")] + DWR_DIRECT_OR_ESTIMATE_CHOICES,
    },
    "accuracy_band": {
        "label": "Accuracy band", "type": "select",
        "choices": [("", "Not stated")] + ACCURACY_BAND_CHOICES,
    },
    "depth_ft": {"label": "Depth (ft)", "type": "number", "step": "0.01", "min_value": 0},
    "casing_diameter_in": {"label": "Casing diameter (in)", "type": "number", "step": "0.01", "min_value": 0},
    "casing_material": {"label": "Casing material", "type": "text", "max_length": 50},
    "screen_top_ft": {"label": "Screen top (ft)", "type": "number", "step": "0.01", "min_value": 0},
    "screen_bottom_ft": {"label": "Screen bottom (ft)", "type": "number", "step": "0.01", "min_value": 0},
    "tested_yield_gpm": {"label": "Tested yield (gpm)", "type": "number", "step": "0.01", "min_value": 0},
    "pump_type": {"label": "Pump type", "type": "select", "choices": PUMP_TYPE_CHOICES},
    "notes": {"label": "Notes", "type": "textarea"},
}


def _editable_fields():
    """EDITABLE_FIELDS, plus `well_type` (without it, "Well type" would print with
    no editor, because `well_type` is not in EDITABLE_FIELDS).

    Its choices are read per call, the same reason `parcels._editable_fields`
    reads `IrrigationMethod` per call: `WellType` is seeded reference data an
    agency can add rows to. Marked `fk` so the PATCH handler assigns the id
    rather than treating the submitted string as the field's own value.
    """
    fields = dict(EDITABLE_FIELDS)
    fields["well_type"] = {
        "label": "Well type", "type": "select", "fk": True,
        "choices": [("", "Not set")]
        + [(str(wt.pk), wt.name) for wt in WellType.objects.order_by("name")],
    }
    return fields


def _field_value(well, field):
    """The raw value an editable field's template comparisons need.

    Every field but `well_type` is a plain attribute. `well_type` is a
    ForeignKey, and the select's option-matching (`_editable_field.html`,
    `_field_edit.html`) compares against a stringified id, not the WellType
    instance itself.
    """
    if field == "well_type":
        return well.well_type_id
    return getattr(well, field)


def _measurement_method_display(well):
    """`measurement_method`'s own label, read-only.

    Kept for provenance -- the seeds, seven test files and the Merced audit
    trail still read the raw field -- but no longer independently editable,
    so it cannot say something the three DWR fields it was derived from (once,
    by migration 0005) now disagree with.
    """
    return dict(MEASUREMENT_METHOD_CHOICES).get(well.measurement_method, "Not recorded")


def wells_summary(wells, period):
    """The figures beside the Wells map, for every well the list's filter selects.

    ``wells`` is the filtered queryset (all pages); ``period`` the water year
    the metered figures are for, or None. Returns the panel's groups and, per
    well pk, the row figures the table adds (its current meter, the use areas
    it serves, and the volume its meters recorded in the water year).
    Pumping the calculation works out is kept by use area, not by well, so
    the volume here is metered only: the read-to-read volumes in the year of
    every meter that was on the well, each counted when the meter was on the
    well that day (``WellMeter.counts_on``), in acre-feet, corrected reads only.
    A rate meter states no volume.
    """
    from measurements.models import MeterReading

    from wells.measurement_history import UNIT_SHORT

    rows = list(wells.values_list("pk", "status", "well_type__name", "depth_ft"))
    ids = [pk for pk, *_ in rows]
    meters, links_of_meter = {}, {}
    for link in (
        WellMeter.objects.filter(well_id__in=ids)
        .select_related("meter")
        .order_by("meter__serial_number")
    ):
        links_of_meter.setdefault(link.meter_id, []).append(link)
        if link.is_current:
            meters.setdefault(link.well_id, []).append((link.meter.serial_number, link.meter.unit))
    served = {}
    for well_id, parcel_id in WellIrrigatedParcel.objects.filter(well_id__in=ids).values_list(
        "well_id", "parcel_id"
    ):
        served.setdefault(well_id, set()).add(parcel_id)

    volumes, read_count = {}, 0
    if period is not None:
        for meter_id, when, volume in MeterReading.objects.current().filter(
            meter_id__in=links_of_meter,
            reading_date__date__gte=period.start_date,
            reading_date__date__lte=period.end_date,
        ).values_list("meter_id", "reading_date", "calculated_volume"):
            links = links_of_meter[meter_id]
            unit = links[0].meter.unit
            day = timezone.localtime(when).date()
            on = {link.well_id for link in links if link.counts_on(day)}
            if unit == "cfs" or not on:
                continue
            water = readings.acre_feet(unit, volume) or Decimal("0")
            for well_id in on:
                volumes[well_id] = volumes.get(well_id, Decimal("0")) + water
            read_count += 1

    status_words = dict(Well.STATUS_CHOICES)
    # Every type on record is listed, so one no well has shows as 0.
    statuses, types = {}, dict.fromkeys(WellType.objects.values_list("name", flat=True), 0)
    for _pk, status, type_name, _depth in rows:
        word = status_words.get(status, status)
        statuses[word] = statuses.get(word, 0) + 1
        types[type_name or "No type"] = types.get(type_name or "No type", 0) + 1
    metered = {pk for pk in ids if meters.get(pk)}
    summary = {
        "count": len(ids),
        "statuses": sorted(statuses.items()),
        "types": sorted(types.items()),
        "metered": len(metered),
        "unmetered": len(ids) - len(metered),
        "use_areas": len(set().union(*served.values())) if served else 0,
        "period": period,
        "metered_af": sum(volumes.values(), Decimal("0")),
        "read_count": read_count,
        "parcels_on": is_enabled("parcels"),
    }
    per_row = {
        pk: {
            "meters": [(serial, UNIT_SHORT.get(unit, unit)) for serial, unit in meters.get(pk, [])],
            "use_areas": len(served.get(pk, ())),
            "metered_af": volumes.get(pk),
        }
        for pk in ids
    }
    return summary, per_row


def _wells_summary_label(q, status_label, count):
    """The panel's heading: "All wells", or what the filter selected."""
    if not q and not status_label:
        return "All wells"
    parts = [f"{count} well" if count == 1 else f"{count} wells"]
    if status_label:
        parts.append(status_label.lower())
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


@login_required
def wells_list(request):
    """Wells overview: the list is the page.

    A Bucket-3 finder, the shape every other list on the platform now uses:
    the overview map card (count line + key, following the list) above
    a one-row toolbar above the table, a row opening the well's own detail
    page. This list replaces the earlier master-detail workspace
    (`workspace.html`), which had a narrow rail and an empty resting pane.

    A `?selected=<pk>` query param (the old workspace's deep-link shape)
    redirects to the well's own detail page so a bookmarked link still lands
    somewhere real.

    Returns the ``_list_results`` partial for an HTMX list refresh (search /
    filter / pagination, which target ``#results``), and the full page
    otherwise.
    """
    selected_raw = request.GET.get("selected", "").strip()
    if selected_raw:
        return redirect_to_selected(request, "wells:detail", selected_raw)

    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    queryset = Well.objects.select_related("well_type").order_by("name")

    if q:
        queryset = queryset.filter(
            Q(name__icontains=q)
            | Q(well_registration_id__icontains=q)
            | Q(owner_name__icontains=q)
        )
    if status:
        queryset = queryset.filter(status=status)

    paginator = Paginator(queryset, 25)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The overview map card's counts (see `_map_card_head.html`):
    # `located_count` is what the map can draw AT ALL (unfiltered), which is
    # what decides whether the page builds a map host at all; `result_pks` /
    # `result_located_count` are the CURRENT filter's, which is what the map
    # follows on every swap (OH2O.followResults, rule 19).
    # The summary beside the map and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    period = None
    if is_enabled("accounting"):
        from accounting.models import ReportingPeriod
        from accounting.views.accounts import _accounts_list_period

        period = _accounts_list_period(
            ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
        )
    summary, per_row = wells_summary(queryset, period)
    for well in page_obj:
        well.list_figures = per_row.get(well.pk, {})

    status_label = dict(Well.STATUS_CHOICES).get(status, "")
    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        "all_count": Well.objects.count(),
        "located_count": Well.objects.filter(location__isnull=False).count(),
        "result_pks": list(queryset.values_list("pk", flat=True)),
        "result_located_count": queryset.filter(location__isnull=False).count(),
        "filter_words": f"with status “{status_label}”" if status_label else "",
        "hx_request": bool(request.headers.get("HX-Request")),
        "q": q,
        "status": status,
        "status_choices": Well.STATUS_CHOICES,
        "summary": summary,
        "summary_label": _wells_summary_label(q, status_label, paginator.count),
    }

    return list_response(
        request,
        page_template="wells/list.html",
        results_template="wells/partials/_list_results.html",
        context=context,
    )


def published_source_publisher(well):
    """The publisher of this well's identity, or ``None`` if nobody published it.

    A well loaded from a published record says so itself, in ``record_source``.
    The rest of this is about the other published wells, the city's.

    A well that a drinking-water system lists as one of its facilities is a
    MUNICIPAL SUPPLY SOURCE with a published record behind it: in the Merced
    demonstration those 21 rows carry the state's own name for the source (from
    the DDW lab file), the system's name from EPA Envirofacts, and a real GAMA
    coordinate. Nothing about them is invented, so an unconditional "sample data" pill on
    their Identification header would be the inverse of the truth, on the
    public demo.

    **The signal is the foreign key, never the ``MER-PWS-`` prefix.** That prefix
    is a demonstration seed constant
    (``drinking/management/commands/seed_merced_drinking.py``); hardcoding it here
    would make a real agency's behaviour depend on our demo's naming. The FK is
    the general fact.

    **Guarded on the module, because ``drinking`` is truly optional** — not
    schema-resident. Dropped, its app leaves ``INSTALLED_APPS`` entirely, so
    ``well.drinking_facilities`` is not merely empty, it does not exist.
    ``drinking.requires`` is ``("standards",)``, so wells-without-drinking
    is a real deployment and it must render exactly as it did before this
    function existed.

    One ``EXISTS`` query per rendered pane, and the pane renders one well at a
    time (``well_detail`` and the workspace's pre-loaded ``?selected=``), so
    there is no N+1 here to prefetch away.
    """
    from core.modules import is_enabled

    if well.record_source:
        return well.record_source
    if not is_enabled("drinking"):
        return None
    if not well.drinking_facilities.exists():
        return None

    from drinking.provenance import PUBLISHED_SUPPLY_SOURCE

    return PUBLISHED_SUPPLY_SOURCE


def _history_context(well, *, void_key=None, void_reason="", void_error="", notice="", warning=""):
    """What the Measurement history card shows, each record marked for its menu.

    Marks every meter read and every hand-entered visit (``menu_ok``, ``void_ok``,
    ``void_open``) from ONE ``finalized_ranges()`` for the whole card. ``void_key``
    (a record's ``record-<kind>-<pk>`` anchor) opens the reason row under it.
    """
    meter_history = measurement_history.meter_history(well)
    water_levels = measurement_history.water_level_history(well)
    visits = measurement_history.visit_history(well)
    finalized = corrections.finalized_ranges()
    for group in meter_history:
        for year in group["years"]:
            mark_actions(year["reads"], can_write=True, finalized=finalized, void_key=void_key)
    for year in visits:
        mark_actions(
            [visit["row"] for visit in year["visits"]],
            can_write=True, finalized=finalized, void_key=void_key,
        )
    return {
        "meter_history": meter_history,
        "water_levels": water_levels,
        "visits": visits,
        "history_rows": measurement_history.history_rows(
            bool(meter_history), bool(visits), bool(water_levels)
        ),
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
        "notice": notice,
        "warning": warning,
    }


def render_measurement_history(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The Measurement history card for the well ``row`` belongs to (core.corrections_views.TABLES)."""
    if hasattr(row, "meter_id"):
        links = list(row.meter.wellmeter_set.order_by("-is_current", "-pk"))
        day = timezone.localtime(row.reading_date).date()
        # The well the reading counts under, else the meter's latest.
        link = next((found for found in links if found.counts_on(day)), links[0] if links else None)
        well = link.well if link else None
    else:
        well = row.well
    if well is None:
        raise Http404("This record is not on a well.")
    context = _history_context(
        well, void_key=void_key, void_reason=void_reason, void_error=void_error,
        notice=notice, warning=warning,
    )
    context["well"] = well
    return render(request, "wells/partials/_measurement_history.html", context)


def _well_detail_context(well, reading_form=None, level_form=None):
    """Build the per-well detail context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded ``?selected=`` pane so all three are identical.
    """
    current_meters = well.wellmeter_set.filter(is_current=True).select_related("meter")
    # The raw fraction (four decimals, "share 1.0000") is shown
    # and edited directly -- see _irrigated_parcel_share_value.html -- rather
    # than a rounded whole percent computed here.
    irrigated_parcels = list(well.wellirrigatedparcel_set.select_related("parcel").all())
    monitoring = getattr(well, "monitoringwell", None)
    # The page's own description promises "measurement
    # history"; these two are it. Both are built in wells/measurement_history.py,
    # grouped by water year and newest first, never assembled in the template.
    history = _history_context(well)
    meter_history = history["meter_history"]
    visits = history["visits"]
    water_levels = history["water_levels"]
    if reading_form is None:
        reading_form = MeterReadingForm(well=well)
    if level_form is None:
        level_form = WaterLevelForm()

    geojson = None
    if well.location:
        geojson = json.loads(
            serialize(
                "geojson",
                [well],
                geometry_field="location",
                fields=["name", "well_registration_id"],
            )
        )

    # Build editable fields keyed by name so the template can place each one
    # under the right section heading (Identification / State Reporting / Construction).
    editable_fields_map = {
        fname: {
            "name": fname,
            "label": fmeta["label"],
            "type": fmeta["type"],
            "choices": fmeta.get("choices", []),
            "integer": fmeta.get("integer", False),
            "value": _field_value(well, fname),
        }
        for fname, fmeta in _editable_fields().items()
    }

    return {
        "well": well,
        "current_meters": current_meters,
        "irrigated_parcels": irrigated_parcels,
        "monitoring": monitoring,
        "meter_history": meter_history,
        "reading_form": reading_form,
        "water_levels": water_levels,
        "visits": visits,
        # The history card's tables, two to a row, by name (see
        # measurement_history.history_rows).
        "history_rows": history["history_rows"],
        "level_form": level_form,
        "ef": editable_fields_map,
        # DWR's three-part identity line, computed once here so
        # the template states it rather than re-deriving it (rule 12).
        # The legacy field's own label, read-only,
        # computed once here for the same reason.
        "measurement_method_display": _measurement_method_display(well),
        # Pass the Python object (or None); the template escapes it via
        # json_script so a malicious place-name can't break out of <script>.
        "geojson": geojson,
        # Both None for an ordinary well, which is what keeps the pre-Phase-101
        # rendering byte-identical there. Resolved in Python rather than in the
        # template because a `wells` template must not `{% load drinking_display %}`
        # — loading a dropped app's tag library is a TemplateSyntaxError, not a
        # missing label. The second one rides on the first: the composed
        # registration ID only needs a label where the section above it has just
        # claimed a publisher.
        **_identity_provenance(well),
    }


def _identity_provenance(well):
    """Who published the well's identity, for the Identification section, or None."""
    return {"published_source": published_source_publisher(well)}


@login_required
def well_detail(request, pk):
    """A single well's detail.

    On an HTMX request it returns just the ``_detail_pane`` fragment (the
    workspace swaps this into ``#detail-body``); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    well = get_object_or_404(Well.objects.select_related("well_type"), pk=pk)
    context = _well_detail_context(well)
    return detail_response(
        request,
        pane_template="wells/partials/_detail_pane.html",
        page_template="wells/detail.html",
        context=context,
    )


@login_required
@require_POST
def meter_reading_add(request, pk):
    """Save one reading of the well's meter, then recalculate the month it falls in."""
    well = get_object_or_404(Well.objects.select_related("well_type"), pk=pk)
    form = MeterReadingForm(request.POST, well=well)
    # One transaction, so the meter stays locked from the check to the save.
    with transaction.atomic():
        reading = form.save(user=request.user) if form.is_valid() else None
    if reading is None:
        return render(
            request, "wells/detail.html", _well_detail_context(well, reading_form=form),
            status=200,
        )
    volume = readings.acre_feet(reading.meter.unit, reading.calculated_volume)
    messages.success(
        request,
        "Meter reading saved." if volume is None else f"Meter reading saved. Volume: {volume:,.1f} AF.",
    )
    if is_enabled("accounting"):
        from accounting.engine_run import recalculation_sentence, request_for_months

        # The later reading's month moves too, when this one was entered late.
        months = sorted({
            timezone.localtime(r.reading_date).date().replace(day=1)
            for r in (reading, form.following) if r is not None
        })
        started = request_for_months("ledger_saved", months, requested_by=request.user)
        covered = sorted({m for r in started for m in r.months})
        if covered:
            messages.success(request, recalculation_sentence(covered))
    return redirect("wells:detail", pk=well.pk)


@login_required
@require_POST
def water_level_add(request, pk):
    """Save one depth to water typed on the well's page, or a visit with no depth and its reason."""
    well = get_object_or_404(Well.objects.select_related("well_type"), pk=pk)
    form = WaterLevelForm(request.POST)
    if not form.is_valid():
        return render(
            request, "wells/detail.html", _well_detail_context(well, level_form=form),
            status=200,
        )
    form.save(well, user=request.user)
    messages.success(request, "Water level saved.")
    return redirect("wells:detail", pk=well.pk)


# ---------------------------------------------------------------------------
# Import water levels: page -> preview/match -> import
# ---------------------------------------------------------------------------

WATER_LEVEL_RESULT_TEMPLATE = "wells/partials/_water_level_import_result.html"


@login_required
@require_GET
def water_level_import(request):
    """The page that takes a CSV file of water levels."""
    return render(request, "core/import_page.html", import_screen("water_levels"))


def _stored_water_levels(pending):
    """The stored file, read again: ``(columns, rows)``."""
    with pending_imports.stored_file(pending) as file:
        return water_level_file.parse_csv(file, pending.original_name)


def _water_level_preview_context(pending, columns, rows, mapping, error="", accepted=""):
    """What the matching step shows for a stored file and a set of column matches.

    The counts come from the same ``plan_rows`` Import runs. A match that
    cannot make a level (``error``) shows the step with one sentence and no counts.
    """
    context = {
        "token": pending.token,
        "columns": columns,
        "field_rows": [
            {"field": field, "label": label, "guess": mapping.get(field, "")}
            for field, label in water_level_file.FIELDS
        ],
        "row_count": len(rows),
        "sample_table": [[row.get(col, "") for col in columns] for row in rows[:5]],
        "sample_count": min(len(rows), 5),
        "error": error,
        "planned": False,
    }
    if not error:
        plan = water_level_file.plan_rows(rows, mapping)
        groups, not_listed = pending_imports.cap_error_rows(
            water_level_file.group_errors(plan["errors"])
        )
        context.update(
            planned=True,
            new_count=len(plan["new"]),
            duplicate_count=plan["duplicates"],
            error_count=len(plan["errors"]),
            error_groups=groups,
            error_groups_not_listed=not_listed,
            compared=pending_imports.comparison_for_screen(plan["comparison"]),
        )
        # The tick stays only while the list it was made on is the list.
        context["accept_changes"] = accepted == context["compared"]["token"]
    return context


@login_required
@require_POST
def water_level_import_preview(request):
    """Read the upload (or the stored file again, with changed matches) and show what Import would do."""
    uploaded = request.FILES.get("file")
    if uploaded:
        try:
            pending, (columns, rows) = pending_imports.receive(
                request, "water_levels", uploaded,
                lambda file: water_level_file.parse_csv(file, uploaded.name),
            )
        except ImportError as exc:
            return render(request, WATER_LEVEL_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = water_level_file.auto_map(columns)
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "water_levels")
        if pending is None:
            return pending_imports.refused(request, "water_levels")
        try:
            columns, rows = _stored_water_levels(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "water_levels")
        except ImportError as exc:
            return render(request, WATER_LEVEL_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = water_level_file.posted_mapping(request.POST)
    else:
        return render(
            request, WATER_LEVEL_RESULT_TEMPLATE,
            {"error": water_level_file.NO_FILE_MESSAGE},
        )

    context = _water_level_preview_context(
        pending, columns, rows, mapping, error=water_level_file.mapping_refusal(mapping),
        accepted=(request.POST.get("accept_changes") or "").strip(),
    )
    return render(request, "wells/partials/_water_level_import_preview.html", context)


@login_required
@require_POST
def water_level_import_commit(request):
    """Start writing the stored file with the confirmed column matches."""
    mapping = water_level_file.posted_mapping(request.POST)
    refusal = water_level_file.mapping_refusal(mapping)
    if refusal:
        pending = pending_imports.previewed(request, "water_levels")
        if pending is None:
            return pending_imports.refused(request, "water_levels")
        try:
            columns, rows = _stored_water_levels(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "water_levels")
        context = _water_level_preview_context(pending, columns, rows, mapping, error=refusal)
        return render(request, "wells/partials/_water_level_import_preview.html", context)
    return pending_imports.start_import(
        request, "water_levels",
        {"mapping": mapping, "accept_changes": (request.POST.get("accept_changes") or "").strip()},
    )


# ---------------------------------------------------------------------------
# Meter readings: every current meter, saved at once
# ---------------------------------------------------------------------------

NO_DATE_SENTENCE = "Give the date this was read."


def _typed_reading(link, form, all_date):
    """``(Reading or None, reason)`` for one row; both empty for a row left blank."""
    if not form.is_valid():
        return None, " ".join(e for errors in form.errors.values() for e in errors)
    value = form.cleaned_data["current_value"]
    if value is None:
        return None, ""
    day = form.cleaned_data["reading_date"] or all_date
    if day is None:
        return None, NO_DATE_SENTENCE
    return meter_reading_file.Reading(
        line=link.pk, well_id=link.well_id, day=day, value=value.quantize(Decimal("0.0001")),
        serial=link.meter.serial_number, meter=link.meter,
        label=f"{link.well.name}, {link.meter.serial_number}",
    ), ""


@login_required
@require_http_methods(["GET", "POST"])
def meter_readings(request):
    """One row for each current meter, and the month's readings in one save.

    ``meter_reading_import.save_typed`` places each reading as a file import
    does, so this page has no rule of its own. A row that is not saved stays
    with what was typed and why; a saved row is blank again.
    """
    from measurements.models import MeterReading

    links = list(
        WellMeter.objects.filter(is_current=True)
        .select_related("well", "meter")
        .order_by("well__name", "meter__serial_number", "pk")
    )
    saved, reasons, keys, sentence = [], {}, {}, ""
    all_date_text = request.POST.get("all_date", "")
    if request.method == "GET":
        # Safari draws an empty date in gray as today's, which reads as filled in.
        all_date_text = timezone.localdate().isoformat()
    nothing_typed = False
    if request.method == "POST":
        try:
            all_date = forms.DateField(required=False).clean(all_date_text)
        except ValidationError:
            all_date = None
        typed, accepted = [], {}
        for link in links:
            form = MeterReadingRowForm(request.POST, prefix=str(link.pk))
            row, reason = _typed_reading(link, form, all_date)
            if reason:
                reasons[link.pk] = reason
            elif row is not None:
                typed.append(row)
                accepted[link.pk] = form.cleaned_data["accept_odd"]
        nothing_typed = not typed and not reasons
        if typed:
            pairs, waiting, sentence = meter_reading_file.save_typed(
                typed, accepted, user=request.user
            )
            saved = [
                (row, readings.acre_feet(row.meter.unit, record.calculated_volume))
                for row, record in sorted(pairs, key=lambda pair: (pair[0].label, pair[0].line))
            ]
            for pk, (reason, key) in waiting.items():
                reasons[pk], keys[pk] = reason, key

    last = {
        record.meter_id: record
        for record in MeterReading.objects.current()
        .filter(meter_id__in=[link.meter_id for link in links])
        .order_by("meter_id", "-reading_date")
        .distinct("meter_id")
    }
    rows = []
    for link in links:
        reason = reasons.get(link.pk, "")
        typed_values = {
            name: request.POST.get(f"{link.pk}-{name}", "") if reason else ""
            for name in ("current_value", "reading_date")
        }
        rows.append({
            "link": link, "last": last.get(link.meter_id), "reason": reason,
            "odd_key": keys.get(link.pk, ""), **typed_values,
        })
    high_count = sum(1 for key in keys.values() if key)
    return render(request, "wells/meter_readings.html", {
        "rows": rows, "saved": saved, "all_date": all_date_text,
        "refused_count": len(reasons) - high_count, "high_count": high_count,
        "nothing_typed": nothing_typed,
        "recalculation_line": sentence,
    })


# ---------------------------------------------------------------------------
# Import meter readings: page -> preview/match -> import
# ---------------------------------------------------------------------------

METER_READING_RESULT_TEMPLATE = "wells/partials/_meter_reading_import_result.html"
METER_UNIT_CHOICES = [
    (value, label) for value, label in Meter.UNIT_CHOICES if value in meter_reading_file.UNITS
]


@login_required
@require_GET
def meter_reading_import(request):
    """The Import meter readings page: the columns it reads and the upload form."""
    return render(request, "core/import_page.html", import_screen("meter_readings"))


def _meter_unit(request):
    unit = request.POST.get("unit", "")
    return unit if unit in meter_reading_file.UNITS else ""


def _stored_meter_readings(pending):
    """The stored file's columns and rows."""
    with pending_imports.stored_file(pending) as file:
        return meter_reading_file.parse_csv(file, pending.original_name)


def _meter_reading_preview_context(pending, columns, rows, mapping, unit, error="", accepted=""):
    """What the matching step shows for a stored file and a set of column matches.

    The counts come from the same ``import_readings`` Import runs. A match that
    cannot make a reading (``error``) shows the step with one sentence and no counts.
    """
    context = {
        "token": pending.token,
        "columns": columns,
        "field_rows": [
            {"field": field, "label": label, "guess": mapping.get(field, "")}
            for field, label in meter_reading_file.FIELDS
        ],
        "unit": unit,
        "unit_choices": METER_UNIT_CHOICES,
        "row_count": len(rows),
        "sample_table": [[row.get(col, "") for col in columns] for row in rows[:5]],
        "sample_count": min(len(rows), 5),
        "error": error,
        "planned": False,
    }
    if not error:
        comparison, errors, _sentence = meter_reading_file.import_readings(rows, mapping, unit=unit)
        groups, not_listed = pending_imports.cap_error_rows(meter_reading_file.group_errors(errors))
        context.update(
            planned=True,
            new_count=comparison.new,
            duplicate_count=comparison.unchanged + comparison.repeated,
            error_count=len(errors),
            error_groups=groups,
            error_groups_not_listed=not_listed,
            compared=pending_imports.comparison_for_screen(comparison),
        )
        # The tick stays only while the list it was made on is the list.
        context["accept_changes"] = accepted == context["compared"]["token"]
    return context


@login_required
@require_POST
def meter_reading_import_preview(request):
    """Read the upload (or the stored file again, with changed matches) and show what Import would do."""
    uploaded = request.FILES.get("file")
    if uploaded:
        try:
            pending, (columns, rows) = pending_imports.receive(
                request, "meter_readings", uploaded,
                lambda file: meter_reading_file.parse_csv(file, uploaded.name),
            )
        except ImportError as exc:
            return render(request, METER_READING_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = meter_reading_file.auto_map(columns)
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "meter_readings")
        if pending is None:
            return pending_imports.refused(request, "meter_readings")
        try:
            columns, rows = _stored_meter_readings(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "meter_readings")
        except ImportError as exc:
            return render(request, METER_READING_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = meter_reading_file.posted_mapping(request.POST)
    else:
        return render(
            request, METER_READING_RESULT_TEMPLATE, {"error": water_level_file.NO_FILE_MESSAGE},
        )

    context = _meter_reading_preview_context(
        pending, columns, rows, mapping, _meter_unit(request),
        error=meter_reading_file.mapping_refusal(mapping),
        accepted=(request.POST.get("accept_changes") or "").strip(),
    )
    return render(request, "wells/partials/_meter_reading_import_preview.html", context)


@login_required
@require_POST
def meter_reading_import_commit(request):
    """Start writing the stored file with the confirmed column matches."""
    mapping = meter_reading_file.posted_mapping(request.POST)
    unit = _meter_unit(request)
    refusal = meter_reading_file.mapping_refusal(mapping)
    if refusal:
        pending = pending_imports.previewed(request, "meter_readings")
        if pending is None:
            return pending_imports.refused(request, "meter_readings")
        try:
            columns, rows = _stored_meter_readings(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "meter_readings")
        context = _meter_reading_preview_context(pending, columns, rows, mapping, unit, error=refusal)
        return render(request, "wells/partials/_meter_reading_import_preview.html", context)
    return pending_imports.start_import(
        request, "meter_readings",
        {"mapping": mapping, "unit": unit,
         "accept_changes": (request.POST.get("accept_changes") or "").strip()},
    )


@login_required
@require_http_methods(["GET", "PATCH"])
def well_edit_field(request, pk):
    """Inline field editor: GET returns form, PATCH saves and returns updated value."""
    well = get_object_or_404(Well, pk=pk)
    editable_fields = _editable_fields()

    if request.method == "GET":
        field = request.GET.get("field", "")
        if field not in editable_fields:
            return HttpResponseBadRequest("Invalid field.")

        context = {
            "well": well,
            "field": field,
            "field_meta": editable_fields[field],
            "value": _field_value(well, field),
        }
        # Cancel action: return the value display
        if request.GET.get("cancel"):
            return render(request, "wells/partials/_field_value.html", context)
        return render(request, "wells/partials/_field_edit.html", context)

    # PATCH: parse URL-encoded body manually
    body_params = parse_qs(request.body.decode("utf-8"))
    field = body_params.get("field", [""])[0]
    new_value = body_params.get("value", [""])[0].strip()

    if field not in editable_fields:
        return HttpResponseBadRequest("Invalid field.")

    field_meta = editable_fields[field]
    if field_meta["type"] == "select":
        valid_choices = [c[0] for c in field_meta["choices"]]
        if new_value not in valid_choices:
            return HttpResponseBadRequest("Invalid choice.")

    if field_meta["type"] == "number":
        try:
            if field_meta.get("integer"):
                max_value = field_meta.get("max_value")
                if field_meta.get("max_is_current_year"):
                    max_value = timezone.now().year
                save_value = coerce_int(
                    new_value, field_meta["label"],
                    min_value=field_meta.get("min_value"),
                    max_value=max_value,
                )
            else:
                save_value = coerce_decimal(
                    new_value, field_meta["label"],
                    min_value=field_meta.get("min_value"),
                    min_exclusive=field_meta.get("min_exclusive", False),
                )
        except FieldValidationError as exc:
            # Re-render the edit form (HTMX swaps it back into #field-X) with the
            # entered value preserved and a friendly error — never a 500.
            context = {
                "well": well,
                "field": field,
                "field_meta": field_meta,
                "value": new_value,
                "error": str(exc),
            }
            return render(request, "wells/partials/_field_edit.html", context)
    else:
        save_value = new_value

    if field_meta.get("fk"):
        # well_type: the submitted value is a WellType id, not the
        # field's own value -- assign the `_id` attribute so Django does not
        # try to interpret a raw string as a model instance.
        setattr(well, f"{field}_id", int(save_value) if save_value else None)
        update_field_name = f"{field}_id"
    else:
        setattr(well, field, save_value)
        update_field_name = field
    well.save(update_fields=[update_field_name, "updated_at"])

    context = {
        "well": well,
        "field": field,
        "field_meta": field_meta,
        "value": _field_value(well, field),
    }
    return render(request, "wells/partials/_field_value.html", context)


@login_required
@require_http_methods(["GET", "PATCH"])
def well_irrigated_parcel_edit_share(request, pk, wip_pk):
    """Inline fraction editor for a well's linked use area.

    Same GET/PATCH pattern as well_edit_field above, scoped to one
    WellIrrigatedParcel row rather than a field on the well itself.
    0 < fraction <= 1, four decimals -- the surface app's identical
    pod_parcel_edit_share (surface/views.py) is the other half of this door.
    """
    well = get_object_or_404(Well, pk=pk)
    wip = get_object_or_404(WellIrrigatedParcel, pk=wip_pk, well=well)

    if request.method == "GET":
        context = {"well": well, "wip": wip}
        if request.GET.get("cancel"):
            return render(request, "wells/partials/_irrigated_parcel_share_value.html", context)
        return render(request, "wells/partials/_irrigated_parcel_share_edit.html", context)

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
        return render(request, "wells/partials/_irrigated_parcel_share_edit.html", {
            "well": well, "wip": wip, "value": raw_value, "reason": typed, "error": str(exc),
        })
    if fraction > 1:
        return render(request, "wells/partials/_irrigated_parcel_share_edit.html", {
            "well": well, "wip": wip, "value": raw_value, "reason": typed,
            "error": "Share must be greater than 0 and no more than 1.",
        })
    if reason_error:
        return render(request, "wells/partials/_irrigated_parcel_share_edit.html", {
            "well": well, "wip": wip, "value": raw_value, "reason": typed, "error": reason_error,
        })

    wip.fraction = fraction
    with change_note(reason):
        wip.save(update_fields=["fraction"])
    return render(request, "wells/partials/_irrigated_parcel_share_value.html", {"well": well, "wip": wip})


@public_in_open_demo
def wells_geojson(request):
    """Return all wells as a GeoJSON FeatureCollection."""
    raw = serialize(
        "geojson",
        Well.objects.all(),
        geometry_field="location",
        fields=["name", "well_registration_id", "status", "depth_ft", "capacity_gpm"],
    )
    data = json.loads(raw)
    for f in data["features"]:
        f["properties"]["pk"] = f.get("id")
    return HttpResponse(json.dumps(data), content_type="application/json")
