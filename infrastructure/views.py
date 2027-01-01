# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Infrastructure views.

The operational setup surfaces for placing water infrastructure on the map:
the type-aware "add" flow that creates a well, surface point of diversion, or
recharge site from a drawn location, plus the CSV upload/import path. These are
the admin-facing screens an operator uses to stand up an agency's features
before any accounting runs.
"""
import json
import logging

from django.contrib.auth.decorators import login_required
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Point, Polygon
from django.db.models import Q
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseNotFound,
    JsonResponse,
)
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core import pending_imports
from core.import_screens import ANY_FILE, Column, Group, Screen, import_screen
from core.modules import is_enabled
from core.validation import FieldValidationError, coerce_decimal, coerce_int
from infrastructure import importer
from parcels.models import Parcel
from wells.models import (
    ACCURACY_BAND_CHOICES,
    DWR_DIRECT_OR_ESTIMATE_CHOICES,
    DWR_EXTRACTION_METHOD_CHOICES,
    PUMP_TYPE_CHOICES,
    Well,
    WellIrrigatedParcel,
)


# preselect type -> (list-view url name, breadcrumb/back label). The add and
# import pages light the sidebar entry of the list they return to.
ADD_TYPE_BACK = {
    "well": ("wells:list", "Wells"),
    "diversion": ("surface:pod_list", "Surface Diversions"),
    "storage": ("recharge:list", "Recharge Sites"),
    "recharge_site": ("recharge:list", "Recharge Sites"),
}
ADD_TYPE_LABEL = {
    "well": "Well",
    "diversion": "Diversion",
    # "Storage" alone made the breadcrumb read "Add Storage" beside a sentence
    # saying "a storage pond or tank" — a self-contradiction.
    "storage": "Storage Pond",
    "recharge_site": "Recharge Site",
}

#: What one imported record is called in the import page's sentences:
#: "This page imports well
#: records ...", "To enter one point of diversion record by hand ...".
IMPORT_RECORD_NOUN = {
    "well": "well",
    "diversion": "point of diversion",
    "storage": "storage pond",
    "recharge_site": "recharge site",
}

#: What the import page calls the records a file holds.
IMPORT_PLURAL = {
    "well": "wells",
    "diversion": "points of diversion",
    "storage": "storage ponds",
    "recharge_site": "recharge sites",
}

#: The full name of each type, as the operator reads it on the page. ADD_TYPE_LABEL
#: above is the terse breadcrumb/button form ("Add Well", "Create Well"); these are
#: what a sentence calls the thing.
ADD_TYPE_LONG_LABEL = {
    "well": "groundwater well",
    "diversion": "surface water diversion",
    "storage": "storage pond or tank",
    "recharge_site": "recharge site",
}

#: The module that owns each add/import type. Every ADD_TYPE_BACK value
#: is fed to `reverse()`, and `surface:pod_list` / `recharge:list` do not resolve
#: when their module is omitted — so an unfiltered `?type=diversion` was a
#: NoReverseMatch 500 on a page that is otherwise fine. This is not an import and
#: not a `{% url %}` in a template, so neither the import sweep nor the template
#: guard test can see it. `storage` maps to `recharge` because both storage and
#: recharge_site create a RechargeSite (see infrastructure_add below).
ADD_TYPE_MODULE = {
    "well": "wells",
    "diversion": "surface",
    "storage": "recharge",
    "recharge_site": "recharge",
}


#: Fallback order for an unrecognised or unavailable ``?type``. ``well`` first,
#: because it was the original hardcoded fallback and is still the right
#: default wherever it exists.
ADD_TYPE_ORDER = ("well", "diversion", "storage", "recharge_site")

logger = logging.getLogger(__name__)

#: The ``?type`` values that name use areas. The bulk import page does not
#: import them; the Import use areas page does, so the landing page sends the
#: person there and the preview and commit answer 404 with
#: ``UNSUPPORTED_IMPORT_TYPE_MESSAGE``.
USE_AREA_IMPORT_TYPES = ("parcel", "use_area", "usearea")

#: Shown, verbatim, on a 404 from the bulk importer: a type it does not import
#: would otherwise fall through `_supported_type`'s "unrecognised value"
#: fallback and silently serve the Well importer instead.
#: `supported_add_types()` is the list of
#: truth for what this screen actually takes; use areas are a different door.
UNSUPPORTED_IMPORT_TYPE_MESSAGE = "The bulk import page does not import this type."

#: The 404 sentence for a use-area type, which names the page that does.
USE_AREA_IMPORT_TYPE_MESSAGE = (
    "The bulk import page does not import use areas. "
    "Import them on the Import use areas page."
)


def _unsupported_import_type(raw):
    """The 404 for a ``?type`` / ``infra_type`` the bulk import page does not take."""
    message = (
        USE_AREA_IMPORT_TYPE_MESSAGE
        if (raw or "").strip() in USE_AREA_IMPORT_TYPES and is_enabled("parcels")
        else UNSUPPORTED_IMPORT_TYPE_MESSAGE
    )
    return HttpResponseNotFound(message, content_type="text/plain")


def supported_add_types() -> tuple:
    """The add/import types this deployment can actually serve, in fallback order."""
    return tuple(t for t in ADD_TYPE_ORDER if is_enabled(ADD_TYPE_MODULE[t]))


def _supported_type(raw):
    """Normalize a ?type / infra_type value to one this deployment can serve.

    A type whose owning module is dropped falls back to the first type that IS
    available, rather than reaching `reverse()` on a route that never
    registered. The matching cards in add.html are guarded on the same
    condition, so the type is not offered either.

    **The fallback must not be the literal ``"well"``, which is a
    bug rather than a safety net**: with `wells` demoted, an unrecognised type
    fell back to a type whose route no longer exists, so the guard handed the
    NoReverseMatch straight back. Returns ``None`` when no type is available at
    all — the caller turns that into a 404, because a page for adding
    infrastructure to a deployment that tracks none of it has no subject.
    """
    available = supported_add_types()
    raw = (raw or "").strip()
    if raw in available:
        return raw
    return available[0] if available else None


def _add_context(infra_type, **extra):
    """Build the type-aware context for add.html (GET and POST-error re-renders)."""
    infra_type = _supported_type(infra_type)
    if infra_type is None:
        raise Http404(
            "This deployment runs none of the modules that own an infrastructure "
            "type (wells, surface diversions, recharge sites), so there is "
            "nothing this page could add."
        )
    back_name, back_label = ADD_TYPE_BACK[infra_type]
    context = {
        "preselect_type": infra_type,
        "preselect_label": ADD_TYPE_LABEL[infra_type],
        "preselect_long_label": ADD_TYPE_LONG_LABEL[infra_type],
        # The OTHER types this deployment can serve, so the page can offer a way
        # out without asking the question it already has the answer to. Built
        # from supported_add_types() rather than the full list, for the same
        # reason the type cards are guarded: offering a type whose
        # module is dropped is a NoReverseMatch 500, not a dead link.
        "other_add_types": [
            {"value": t, "label": ADD_TYPE_LONG_LABEL[t]}
            for t in supported_add_types()
            if t != infra_type
        ],
        "back_url": reverse(back_name),
        "back_label": back_label,
        # `measurement_method` is deliberately not offered here:
        # a new well created with it AND
        # the three DWR fields below could start life with the two already
        # disagreeing. The model field stays for the seeds and the Merced
        # audit trail; a well made through this form simply starts blank on
        # it, same as any field this form does not ask for.
        "pump_type_choices": PUMP_TYPE_CHOICES,
        # DWR's own extraction-method row, offered blank by default.
        "dwr_extraction_method_choices": DWR_EXTRACTION_METHOD_CHOICES,
        "dwr_direct_or_estimate_choices": DWR_DIRECT_OR_ESTIMATE_CHOICES,
        "accuracy_band_choices": ACCURACY_BAND_CHOICES,
        # The diversion card's "Water right" select. Local import,
        # guarded, the same reason `infra_type == "diversion"` branches below
        # import `surface.models` locally -- `surface` is truly optional
        # and this context is built for every add-page render, not
        # only a diversion one.
        "water_rights": _water_rights_for_select(),
        "zones": _zones_for_select(),
    }
    context.update(extra)
    return context


def _light_list_of(request, infra_type):
    """Make the sidebar light the list this type's add and import pages return to.

    "Add well" lights Wells, "Add diversion" Surface Diversions, and the two
    recharge types Recharge Sites. The path is read by
    ``core.context_processors._lit_entry``.
    """
    request.nav_lights_path = reverse(ADD_TYPE_BACK[infra_type][0])


def _zones_for_select():
    """Every zone, by name, for the recharge site's Zone select."""
    from geography.models import Zone

    return list(Zone.objects.order_by("name").only("pk", "name"))


def _water_rights_for_select():
    """Every WaterRight, right_id order, or an empty list without `surface`."""
    if not is_enabled("surface"):
        return []
    from surface.models import WaterRight

    return WaterRight.objects.order_by("right_id")


def _typed_point_json(request: HttpRequest) -> str:
    """GeoJSON for the typed latitude/longitude boxes, or "" when they do not parse."""
    # A well operator with a WCR in hand types the point instead of
    # clicking the map. A click or a drag always fills geometry_json client
    # side, so this is strictly a fallback for the typed-coordinate path — and
    # it runs BEFORE the geometry path below, building the same Point a click
    # would have, so _parse_point/_parse_polygon downstream need no changes.
    # Silently ignored (not an error) when it does not parse: a stray value in
    # one box with the map still empty is the map's story to tell, not this
    # fallback's.
    lat_raw = request.POST.get("latitude", "").strip()
    lng_raw = request.POST.get("longitude", "").strip()
    if lat_raw and lng_raw:
        try:
            lat_val = float(lat_raw)
            lng_val = float(lng_raw)
        except ValueError:
            lat_val = lng_val = None
        if (
            lat_val is not None
            and -90 <= lat_val <= 90
            and -180 <= lng_val <= 180
        ):
            return json.dumps({"type": "Point", "coordinates": [lng_val, lat_val]})
    return ""


def _parcel_from_post(parcel_id: str) -> Parcel | None:
    """The parcel the form named, or None when blank or no longer there."""
    parcel = None
    if parcel_id:
        try:
            parcel = Parcel.objects.get(pk=parcel_id)
        except Parcel.DoesNotExist:
            parcel = None
    return parcel


def _add_error(request: HttpRequest, error_type: str, message: str) -> HttpResponse:
    """Re-render the Add form with a friendly error and the submitted values kept."""
    # Re-render the Add form with a friendly error AND the submitted values +
    # drawn geometry preserved, so a failed submit never loses the user's work.
    return render(
        request,
        "infrastructure/add.html",
        _add_context(error_type, error=message, submitted=request.POST),
    )


def _add_well(
    request: HttpRequest,
    name: str,
    status: str,
    notes: str,
    geometry_json: str,
    parcel: Parcel | None,
) -> HttpResponse:
    """Create a Well from the posted form, or re-render the form with the error."""
    location = _parse_point(geometry_json)
    if not location:
        return _add_error(request, "well", "Place the well on the map.")
    try:
        depth_ft = coerce_decimal(request.POST.get("depth_ft"), "Depth (ft)", min_value=0)
        capacity_gpm = coerce_decimal(request.POST.get("capacity_gpm"), "Capacity (gpm)", min_value=0)
        year_pumping_began = coerce_int(
            request.POST.get("year_pumping_began"), "Year Pumping Began",
            min_value=1850, max_value=timezone.now().year,
        )
        casing_diameter_in = coerce_decimal(request.POST.get("casing_diameter_in"), "Casing Diameter (in)", min_value=0)
        screen_top_ft = coerce_decimal(request.POST.get("screen_top_ft"), "Screen Top (ft)", min_value=0)
        screen_bottom_ft = coerce_decimal(request.POST.get("screen_bottom_ft"), "Screen Bottom (ft)", min_value=0)
        tested_yield_gpm = coerce_decimal(request.POST.get("tested_yield_gpm"), "Tested Yield (gpm)", min_value=0)
    except FieldValidationError as exc:
        return _add_error(request, "well", str(exc))
    well = Well.objects.create(
        name=name,
        location=location,
        depth_ft=depth_ft,
        capacity_gpm=capacity_gpm,
        status=status,
        owner_name=request.POST.get("owner_name", ""),
        year_pumping_began=year_pumping_began,
        dwr_extraction_method=request.POST.get("dwr_extraction_method", ""),
        dwr_direct_or_estimate=request.POST.get("dwr_direct_or_estimate", ""),
        accuracy_band=request.POST.get("accuracy_band", ""),
        wcr_number=request.POST.get("wcr_number", ""),
        state_well_number=request.POST.get("state_well_number", ""),
        casing_diameter_in=casing_diameter_in,
        casing_material=request.POST.get("casing_material", ""),
        screen_top_ft=screen_top_ft,
        screen_bottom_ft=screen_bottom_ft,
        tested_yield_gpm=tested_yield_gpm,
        pump_type=request.POST.get("pump_type", ""),
        notes=notes,
    )
    if parcel:
        WellIrrigatedParcel.objects.create(well=well, parcel=parcel)
    return redirect("wells:detail", pk=well.pk)


def _add_diversion(
    request: HttpRequest,
    name: str,
    status: str,
    notes: str,
    geometry_json: str,
    parcel: Parcel | None,
) -> HttpResponse:
    """Create a PointOfDiversion from the posted form, or re-render with the error."""
    # Local import: `surface` is an optional module, so this must
    # not run at module scope. This branch is only reachable when the add
    # form offered a diversion type, which it does not do without the module.
    from surface.models import PointOfDiversion, PointOfDiversionParcel, WaterRight

    location = _parse_point(geometry_json)
    if not location:
        return _add_error(request, "diversion", "Place the diversion on the map.")
    try:
        max_rate_cfs = coerce_decimal(request.POST.get("max_rate_cfs"), "Max Rate (cfs)", min_value=0)
    except FieldValidationError as exc:
        return _add_error(request, "diversion", str(exc))
    # Optional at creation, the same select the POD page's own
    # "Water right" panel offers -- a blank, stale or tampered value falls
    # back to unlinked rather than a 500, since this is a plain <select>
    # value, not a get_object_or_404'd URL segment.
    water_right_id = request.POST.get("water_right_id", "").strip()
    water_right = (
        WaterRight.objects.filter(pk=water_right_id).first()
        if water_right_id
        else None
    )
    pod_kwargs = dict(
        name=name,
        location=location,
        water_right=water_right,
        stream_name=request.POST.get("stream_name", ""),
        max_rate_cfs=max_rate_cfs,
        status=status,
        notes=notes,
        # The crosswalk layer, the point's
        # local name (contract unit and miner's inch removed 2026-10-13).
        local_name=request.POST.get("local_name", "").strip(),
    )
    pod = PointOfDiversion.objects.create(**pod_kwargs)
    if parcel:
        PointOfDiversionParcel.objects.create(point_of_diversion=pod, parcel=parcel)
    return redirect("surface:pod_list")


def _add_recharge_site(
    request: HttpRequest,
    infra_type: str,
    name: str,
    status: str,
    notes: str,
    geometry_json: str,
) -> HttpResponse:
    """Create a RechargeSite (storage or recharge) from the posted form, or re-render."""
    # Local import: `recharge` is an optional module, so this must not run at
    # module scope. This branch is only reachable when the add form
    # offered a recharge type, which it does not do without the module.
    from recharge.models import RechargeSite

    location = _parse_point(geometry_json)
    geometry = _parse_polygon(geometry_json)

    if not location and not geometry:
        if infra_type == "storage" and request.POST.get("storage_type") == "storage_tank":
            return _add_error(
                request, infra_type,
                "Place the tank on the map, or type a latitude and longitude.",
            )
        return _add_error(
            request, infra_type,
            "Draw the outline on the map, or type a latitude and longitude.",
        )

    if geometry and not location:
        location = geometry.centroid

    try:
        capacity_acre_feet = coerce_decimal(
            request.POST.get("capacity_acre_feet"), "Capacity (acre-feet)", min_value=0
        )
    except FieldValidationError as exc:
        return _add_error(request, infra_type, str(exc))

    site_type = request.POST.get("site_type", "spreading_basin")
    zone_field = "zone"
    if infra_type == "storage":
        site_type = request.POST.get("storage_type", "storage_pond")
        zone_field = "storage_zone"

    # The zone whose basin recharge pool records the site's events; blank
    # means none, and a value that is not a zone on this site is refused.
    from geography.models import Zone

    zone = None
    zone_raw = request.POST.get(zone_field, "").strip()
    if zone_raw:
        zone = Zone.objects.filter(pk=zone_raw).first() if zone_raw.isdigit() else None
        if zone is None:
            return _add_error(request, infra_type, "Choose a zone from the list.")

    site = RechargeSite.objects.create(
        name=name,
        location=location,
        geometry=geometry,
        site_type=site_type,
        capacity_acre_feet=capacity_acre_feet,
        zone=zone,
        status=status,
        operator=request.POST.get("operator", ""),
        notes=notes,
    )
    return redirect("recharge:detail", pk=site.pk)


@login_required
def infrastructure_add(request):
    if request.method == "GET":
        context = _add_context(request.GET.get("type", "").strip())
        _light_list_of(request, context["preselect_type"])
        return render(request, "infrastructure/add.html", context)

    # Normalised, not taken raw: a POST naming a demoted module's type would
    # otherwise write rows into a switched-off module and then redirect to a
    # route that does not exist.
    infra_type = _supported_type(request.POST.get("infra_type", ""))
    if infra_type is None:
        raise Http404("No infrastructure type is available in this configuration.")
    _light_list_of(request, infra_type)
    name = request.POST.get("name", "").strip()
    status = request.POST.get("status", "active")
    notes = request.POST.get("notes", "").strip()
    geometry_json = request.POST.get("geometry_json", "")
    parcel_id = request.POST.get("parcel_id", "")

    if not geometry_json:
        geometry_json = _typed_point_json(request)

    parcel = _parcel_from_post(parcel_id)

    if infra_type == "well":
        return _add_well(request, name, status, notes, geometry_json, parcel)

    if infra_type == "diversion":
        return _add_diversion(request, name, status, notes, geometry_json, parcel)

    # `_supported_type` returns only the four types handled here.
    return _add_recharge_site(request, infra_type, name, status, notes, geometry_json)


# ---------------------------------------------------------------------------
# Bulk import: page -> preview/map -> commit
# ---------------------------------------------------------------------------


def _import_type(raw):
    """Normalize a ?type / infra_type value to a supported import type.

    **Only partly `_supported_type(raw)`.** A BLANK type, nobody
    named one, e.g. the bare `/infrastructure/import/` the URLconf crawl and a
    stray internal link both reach, still falls back to the first available
    type exactly as `_supported_type` does; that half of the fallback was never
    the bug and a page landing there with no type at all reasonably shows
    something rather than a 404. What must NOT fall back is a type that IS a
    real value and simply is not one this deployment serves: `?type=parcel`
    (also `use_area`, `usearea`) named an actual, wrong door and
    `_supported_type`'s "anything I don't recognise" fallback silently served
    the Well importer instead.
    Returns the type unchanged when it is one this deployment actually serves,
    `None` for an unrecognised NON-BLANK value. The three callers below turn
    `None` into a 404 with `UNSUPPORTED_IMPORT_TYPE_MESSAGE`, never a fallback
    to a different importer than the one asked for. `supported_add_types()`
    stays the list of truth.
    """
    raw = (raw or "").strip()
    if not raw:
        return _supported_type(raw)
    return raw if raw in supported_add_types() else None


def _import_hint(infra_type, field):
    """A column's hint; a site type left out takes the kind of file's own."""
    hint = importer.FIELD_HOLDS.get(field, "")
    if field == "site_type":
        hint += f". Default: {'storage pond' if infra_type == 'storage' else 'spreading basin'}"
    return hint


@login_required
@require_GET
def infrastructure_import(request):
    """Bulk import landing page (the file dropzone)."""
    if (request.GET.get("type") or "").strip() in USE_AREA_IMPORT_TYPES and is_enabled(
        "parcels"
    ):
        return redirect("parcels:use_area_import")
    infra_type = _import_type(request.GET.get("type"))
    if infra_type is None:
        return _unsupported_import_type(request.GET.get("type"))
    back_name, back_label = ADD_TYPE_BACK[infra_type]
    _light_list_of(request, infra_type)
    plural = IMPORT_PLURAL[infra_type]
    return render(request, "core/import_page.html", import_screen(Screen(
        title=f"Import {plural}",
        back=back_name, back_label=back_label, preview="infrastructure:import_preview",
        file_label=f"{plural.capitalize()} file",
        formats=ANY_FILE, accept=".csv,.geojson,.json,.zip,.kml",
        hidden=(("infra_type", infra_type),),
        # The other types this deployment can serve, as the add page lists them.
        others=tuple(
            (IMPORT_PLURAL[t].capitalize(), f"?type={t}")
            for t in supported_add_types() if t != infra_type
        ),
        # One row per field the type's file can carry, from the list the matching step uses.
        groups=(Group(tuple(
            Column(label, _import_hint(infra_type, field), field == "name")
            for field, label, _required in importer.import_fields(infra_type)
        )),),
    )))


@login_required
@require_POST
def infrastructure_import_preview(request):
    """Parse the upload (or the stored file again, with changed matches) and show
    the matching step and what Create would do."""
    infra_type = _import_type(request.POST.get("infra_type"))
    if infra_type is None:
        return _unsupported_import_type(request.POST.get("infra_type"))
    uploaded = request.FILES.get("file")
    if uploaded:
        try:
            pending, parsed = pending_imports.receive(
                request,
                "infrastructure",
                uploaded,
                lambda file: importer.parse_upload(file, uploaded.name),
            )
        except ImportError as exc:
            return render(
                request,
                "infrastructure/partials/_import_result.html",
                {"error": str(exc)},
            )
        columns, rows = parsed["columns"], parsed["rows"]
        mapping = importer.auto_map_columns(columns, infra_type)
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "infrastructure")
        if pending is None:
            return pending_imports.refused(request, "infrastructure")
        try:
            columns, rows = parse_stored_infrastructure(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "infrastructure")
        mapping = _confirmed_mapping(request)
    else:
        return render(
            request,
            "infrastructure/partials/_import_result.html",
            {"error": importer.NO_FILE_MESSAGE},
        )

    return render(
        request,
        "infrastructure/partials/_import_mapping.html",
        _mapping_context(
            infra_type, columns, rows, mapping, pending,
            ticked=request.POST.get("accept_changes", "").strip(),
        ),
    )


def _diversion_water_right_preview_column(infra_type, rows, mapping, columns, sample_table):
    """Append "Water right (resolved)" to the sample preview, diversion only.

    The preview shows the resolved right per row, so an operator
    sees a typo'd APPL_ID before committing rather than after. Mutates
    `sample_table`'s rows in place (one cell each) and returns the header row
    to show above them -- `columns` itself must stay untouched, since the
    field-mapping step's <select>s also iterate it as the file's real source
    columns.
    """
    if infra_type != "diversion" or not mapping.get("water_right"):
        return columns

    existing_rights = {}
    if is_enabled("surface"):
        from surface.models import WaterRight

        existing_rights = dict(WaterRight.objects.values_list("right_id", "pk"))

    right_col = mapping["water_right"]
    for i, row in enumerate(rows[: len(sample_table)]):
        raw = (row.get(right_col) or "").strip()
        if not raw:
            resolved = ""
        elif raw in existing_rights:
            resolved = raw
        else:
            resolved = "Not on file"
        sample_table[i].append(resolved)

    return list(columns) + ["Water right on file"]


def _mapping_context(infra_type, columns, rows, mapping, pending, error=None, ticked=""):
    """The matching step: the column matches, what Create would do and a sample.

    `error` is the sentence `_import_mapping.html` prints above the table. With no
    column matched to the name or the location there is nothing to compare yet.
    """
    field_rows = [
        {"field": field, "label": label, "guess": mapping.get(field, "")}
        for field, label, _required in importer.import_fields(infra_type)
    ]
    sample_table = [
        [importer.sample_cell(col, row.get(col, "")) for col in columns]
        for row in rows[:5]
    ]
    # The sample table's OWN header, separate from `columns` (which
    # the field-mapping <select>s above also iterate as the file's real source
    # columns -- appending a synthetic entry there would offer it as a
    # selectable, non-existent column).
    sample_columns = _diversion_water_right_preview_column(
        infra_type, rows, mapping, columns, sample_table
    )
    context = {
        "infra_type": infra_type,
        "infra_label": ADD_TYPE_LABEL[infra_type],
        "columns": columns,
        "sample_columns": sample_columns,
        "field_rows": field_rows,
        "sample_table": sample_table,
        "sample_count": len(sample_table),
        "row_count": len(rows),
        "map_file": importer.is_map_rows(rows),
        "token": pending.token,
    }
    if error:
        context["error"] = error
    if not importer.mapping_refusal(mapping):
        results, _created, comparison = importer.import_infrastructure(
            rows, mapping, infra_type, dry_run=True, file_name=pending.original_name
        )
        compared = pending_imports.comparison_for_screen(comparison)
        skipped = [
            {"index": r["index"], "errors": r["errors"]} for r in results if r["errors"]
        ]
        shown, not_listed = pending_imports.cap_error_rows(skipped)
        context.update(
            {
                "compared": compared,
                "new_count": comparison.new,
                "unchanged_count": comparison.unchanged,
                "skipped": shown,
                "skipped_count": len(skipped),
                "skipped_not_listed": not_listed,
                "accept_changes": bool(ticked) and ticked == compared["token"],
            }
        )
    return context


def _confirmed_mapping(request: HttpRequest) -> dict[str, str]:
    """Rebuild the field -> column mapping from the confirmed <select> values."""
    return {
        key[len("map:"):]: val
        for key, val in request.POST.items()
        if key.startswith("map:") and val
    }


def _import_result_context(
    results: list, created: int, rows: list, infra_type: str
) -> dict:
    """Context for the import result partial: counts, skipped and noted rows, back link.

    The skipped and noted rows are cut down to what the partial reads (row
    number and sentences) and capped, with the full counts beside them.
    """
    skipped = [
        {"index": r["index"], "errors": r["errors"]} for r in results if r["errors"]
    ]
    noted = [
        {"index": r["index"], "warnings": r["warnings"]}
        for r in results
        if r["warnings"] and not r["errors"]
    ]
    shown_skipped, skipped_not_listed = pending_imports.cap_error_rows(skipped)
    shown_noted, noted_not_listed = pending_imports.cap_error_rows(noted)

    back_name, back_label = ADD_TYPE_BACK[infra_type]
    return {
        "created": created,
        "skipped": shown_skipped,
        "skipped_count": len(skipped),
        "skipped_not_listed": skipped_not_listed,
        "noted": shown_noted,
        "noted_count": len(noted),
        "noted_not_listed": noted_not_listed,
        "total": len(results),
        "map_file": importer.is_map_rows(rows),
        "infra_type": infra_type,
        "infra_label": ADD_TYPE_LABEL[infra_type],
        "record_noun": IMPORT_RECORD_NOUN[infra_type],
        "back_url": reverse(back_name),
        "back_label": back_label,
    }


def parse_stored_infrastructure(pending):
    """The stored infrastructure file, read again: (columns, rows)."""
    with pending_imports.stored_file(pending) as file:
        parsed = importer.parse_upload(file, pending.original_name)
    return parsed["columns"], parsed["rows"]


def commit_stored_infrastructure(pending):
    """Validate the confirmed mapping against the stored file and bulk-create.

    Runs in the import worker (core/pending_imports.py); returns the result
    block's context. `commit_rows`' per-row savepoint isolates a single bad
    row (see its own docstring); anything else that goes wrong is raised to
    the worker, which stores the unexpected-error sentence for the screen and
    logs the detail.
    """
    infra_type = pending.settings["infra_type"]
    mapping = pending.settings.get("mapping", {})
    _columns, rows = parse_stored_infrastructure(pending)

    results, created, comparison = importer.import_infrastructure(
        rows, mapping, infra_type, file_name=pending.original_name,
        accept_token=pending.settings.get("accept_changes") or None,
    )
    context = _import_result_context(results, created, rows, infra_type)
    context.update(
        {
            "unchanged": comparison.unchanged,
            "changes_saved": comparison.changes_saved,
            "tick_stale": comparison.tick_stale,
            "compared": pending_imports.comparison_for_screen(comparison),
        }
    )
    return context


@login_required
@require_POST
def infrastructure_import_commit(request):
    """Start writing the stored file with the confirmed column mapping."""
    infra_type = _import_type(request.POST.get("infra_type"))
    if infra_type is None:
        return _unsupported_import_type(request.POST.get("infra_type"))

    mapping = _confirmed_mapping(request)

    # No column matched to the name or the location keeps the matching step on
    # screen with one sentence, instead of failing every row the same way.
    refusal = importer.mapping_refusal(mapping)
    if refusal:
        pending = pending_imports.previewed(request, "infrastructure")
        if pending is None:
            return pending_imports.refused(request, "infrastructure")
        try:
            columns, rows = parse_stored_infrastructure(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "infrastructure")
        return render(
            request,
            "infrastructure/partials/_import_mapping.html",
            _mapping_context(infra_type, columns, rows, mapping, pending, error=refusal),
        )

    return pending_imports.start_import(
        request, "infrastructure",
        {
            "infra_type": infra_type,
            "mapping": mapping,
            "accept_changes": request.POST.get("accept_changes", "").strip(),
        },
    )


@login_required
@require_GET
def infrastructure_geojson(request):
    features = []

    for well in Well.objects.all():
        features.append({
            "type": "Feature",
            "geometry": json.loads(well.location.geojson),
            "properties": {"type": "well", "name": well.name, "id": well.pk},
        })

    if is_enabled("surface"):
        # Local import: `surface` is an optional module — see
        # `infrastructure_add`. Unlike the add-form branch, this loop is
        # unconditional, so it needs the module check as well as the local import.
        from surface.models import PointOfDiversion

        for pod in PointOfDiversion.objects.filter(water_right__isnull=True):
            features.append({
                "type": "Feature",
                "geometry": json.loads(pod.location.geojson),
                "properties": {"type": "diversion", "name": pod.name, "id": pod.pk},
            })

    if is_enabled("recharge"):
        # Local import: `recharge` is an optional module, so this must not run at
        # module scope. Unlike the add-form branch above, this loop is
        # unconditional, so it needs the module check as well as the local import.
        from recharge.models import RechargeSite

        for site in RechargeSite.objects.all():
            geom = site.geometry if site.geometry else site.location
            features.append({
                "type": "Feature",
                "geometry": json.loads(geom.geojson),
                "properties": {"type": "recharge", "name": site.name, "id": site.pk},
            })

    return JsonResponse({"type": "FeatureCollection", "features": features})


@login_required
@require_GET
def parcel_search(request):
    q = request.GET.get("q", "").strip()
    parcels = []
    if q:
        parcels = Parcel.objects.filter(
            Q(parcel_number__icontains=q) | Q(owner_name__icontains=q)
        )[:20]
    return render(request, "infrastructure/partials/_parcel_results.html", {"parcels": parcels})


@login_required
@require_POST
def parcel_create_inline(request):
    parcel_number = request.POST.get("parcel_number", "").strip()
    owner_name = request.POST.get("owner_name", "").strip()
    geometry_json = request.POST.get("geometry_json", "")

    if not parcel_number or not geometry_json:
        return JsonResponse(
            {"error": "Draw the use area on the map, then enter its parcel number."},
            status=400,
        )

    if Parcel.objects.filter(parcel_number=parcel_number).exists():
        # parcel_number is unique: this was an IntegrityError, a server error.
        return JsonResponse(
            {"error": (
                f"A use area with parcel number {parcel_number} is already on file. "
                "Choose it with Search use areas above, or enter a different parcel number."
            )},
            status=400,
        )

    try:
        geom = GEOSGeometry(geometry_json, srid=4326)
        if isinstance(geom, Polygon):
            geom = MultiPolygon(geom, srid=4326)
    except Exception:
        return JsonResponse(
            {"error": "OpenH2O cannot read the outline you drew. Draw the use area again."},
            status=400,
        )

    parcel = Parcel.objects.create(
        parcel_number=parcel_number,
        owner_name=owner_name,
        geometry=geom,
    )
    return render(request, "infrastructure/partials/_parcel_selected.html", {"parcel": parcel})


def _parse_point(geometry_json):
    if not geometry_json:
        return None
    try:
        data = json.loads(geometry_json)
        if data.get("type") == "Point":
            return Point(data["coordinates"][0], data["coordinates"][1], srid=4326)
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        pass
    return None


def _parse_polygon(geometry_json):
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
