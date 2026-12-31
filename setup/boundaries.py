# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared GeoJSON-boundary parsing.

Without this module, the wizard's private upload logic would be the ONLY code in
the whole codebase that could turn an operator's own GeoJSON file into a ``Boundary``
row. ``geography.management.commands.auto_populate`` only ever RESOLVES an
existing ``Boundary`` by name or pk — it never creates one — so a headless
operator (no browser, SSH only) following ``docs/AI-OPERATOR-GUIDE.md``'s own
"Only a basin boundary" row had no way to load one at all. This module is the
one implementation the wizard (``setup/views.py``) and the new
``import_boundary`` management command both call, so a file behaves
identically no matter which path loads it.

The wizard reads a file through ``boundary_from_upload``,
which takes a zipped shapefile or a KML as well as GeoJSON (the readers live in
``core/geofiles.py``); a GeoJSON file still goes through
``boundary_from_geojson_text``, which ``import_boundary`` keeps calling.
"""

import json
import logging
import math

from django.contrib.gis.gdal import GDALException
from django.contrib.gis.geos import (
    GeometryCollection,
    GEOSException,
    GEOSGeometry,
    LinearRing,
    MultiPolygon,
    Polygon,
)
from django.db import connection

from core.import_compare import as_stored, cell, plain
from core.geofiles import (
    GEOJSON_EXTENSIONS,
    NO_FEATURES_MESSAGE,
    NOT_GEOJSON_MESSAGE,
    NOT_LONGITUDE_LATITUDE_MESSAGE,
    check_upload_size,
    extension,
    features_from_upload,
    two_dimensional as _two_dimensional,
)
from geography.models import Boundary

logger = logging.getLogger(__name__)

# Property keys that real exports use for the same figure, in priority order.
# The USGS Watershed Boundary Dataset writes them lowercase, ArcGIS exports
# frequently write them uppercase, and hand-built files use underscores — so
# every key is reduced to its letters and digits before it is looked up.
_AREA_SQ_MI_KEYS = ("areasqmi", "areasqmiles", "sqmi")
_AREA_SQ_KM_KEYS = ("areasqkm", "areasqkilometers", "sqkm")
_HUC_KEYS = ("huc8", "huc", "huc12", "huccode")
_BASIN_CODE_KEYS = ("basincode", "basin")

SQ_KM_TO_SQ_MI = 0.386102158542

# Boundary.huc and Boundary.basin_code are both CharField(max_length=20).
_CODE_MAX_LENGTH = 20


def _normalise_property_keys(properties: dict) -> dict:
    """Re-key ``properties`` by lowercase letters-and-digits, first key wins."""
    normalised = {}
    for key, value in properties.items():
        if not isinstance(key, str):
            continue
        slug = "".join(char for char in key.lower() if char.isalnum())
        if slug and slug not in normalised:
            normalised[slug] = value
    return normalised


def _positive_number(value):
    """
    ``value`` as a positive finite float, or None if it is anything else.

    The file is operator-supplied and unvalidated, so a property may be a dict,
    a list, "N/A", or a boolean. ``bool`` is rejected explicitly because
    ``isinstance(True, int)`` is True in Python and True must never become an
    area of 1.0.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _short_code(value):
    """
    ``value`` as a stripped code string, or None if it is unusable.

    An integer is accepted because a HUC read as a number is still a HUC (it
    has merely lost any leading zero, which is not this function's to restore).
    The result is truncated to the column width so an absurd value leaves the
    field short rather than raising on save.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        return None
    code = value.strip()
    return code[:_CODE_MAX_LENGTH] if code else None


def boundary_attrs_from_properties(properties: dict) -> dict:
    """
    Boundary field values the uploaded file's own properties can supply.

    Returns only the keys it could actually resolve, so an unreadable file
    yields ``{}`` and ``Boundary.objects.create`` behaves exactly as it would
    with no properties at all.

    The square-kilometre fallback is in scope and the geometry is not:
    converting the file's own km² figure still displays the district's number,
    whereas an area computed from the polygon would be a number OpenH2O
    invented (decided 2026-08-05).
    """
    if not isinstance(properties, dict):
        return {}

    values = _normalise_property_keys(properties)
    attrs = {}

    area = None
    for key in _AREA_SQ_MI_KEYS:
        area = _positive_number(values.get(key))
        if area is not None:
            break
    if area is None:
        for key in _AREA_SQ_KM_KEYS:
            square_km = _positive_number(values.get(key))
            if square_km is not None:
                area = square_km * SQ_KM_TO_SQ_MI
                break
    if area is not None:
        attrs["area_sq_miles"] = area

    for field, keys in (("huc", _HUC_KEYS), ("basin_code", _BASIN_CODE_KEYS)):
        for key in keys:
            code = _short_code(values.get(key))
            if code is not None:
                attrs[field] = code
                break

    return attrs


def parse_geojson_boundary(geojson: dict):
    """A MultiPolygon GEOSGeometry (srid 4326) from a GeoJSON dict.

    Accepts a FeatureCollection, a Feature or a raw geometry. Every polygon in the
    document is combined, exactly as a shapefile's or a KML's are. Raises ``ValueError`` with the sentence the page
    shows. Invalid polygons are repaired with ``buffer(0)``, the
    same GEOS repair the Merced seeder uses.
    """
    return _boundary_from_features(_geojson_features(geojson), fallback_name="")[1]


def _geojson_features(geojson):
    """The features of a GeoJSON document, in the readers' {geometry, properties} form."""
    if not isinstance(geojson, dict):
        raise ValueError(NOT_GEOJSON_MESSAGE)
    gtype = geojson.get("type")
    if gtype == "FeatureCollection":
        raw = geojson.get("features") or []
    elif gtype == "Feature":
        raw = [geojson]
    else:
        raw = [{"geometry": geojson, "properties": {}}]
    if not isinstance(raw, list) or not all(isinstance(f, dict) for f in raw):
        raise ValueError(NOT_GEOJSON_MESSAGE)
    return [
        {"geometry": f.get("geometry"), "properties": f.get("properties") or {}}
        for f in raw
    ]


def boundary_from_geojson_text(raw_text, *, fallback_name):
    """Parse uploaded GeoJSON text into (name, geometry, attrs).

    Shared by the setup wizard's upload branch (``setup/views.py``) and the
    ``import_boundary`` management command. Without this module, the
    wizard would hold the only code able to build a ``Boundary`` from an operator's
    own file, and a headless deployment would have no equivalent. Both callers go
    through this one implementation, so an upload behaves identically whether
    it came in through a browser or `import_boundary --file`.

    ``raw_text`` is the file's raw bytes, exactly as read from disk or from
    the upload — decoding it to text and then parsing it as JSON are both
    done here, in that order, matching what the wizard's upload view used to
    do inline before this function existed. ``UnicodeDecodeError``,
    ``json.JSONDecodeError`` and ``ValueError`` (raised by
    ``parse_geojson_boundary`` for a structurally bad GeoJSON document) all
    propagate uncaught — each caller carries its own operator-facing wording
    for these, so this function deliberately raises the bare exceptions
    rather than choosing text for either audience.

    The name follows the same precedence the wizard has always used: the
    GeoJSON document's own top-level ``name``, then the first feature's
    ``name`` property, then the caller's ``fallback_name`` (the wizard passes
    the uploaded filename; the command passes ``--name`` or the file's stem).
    """
    decoded = raw_text.decode("utf-8")
    geojson = json.loads(decoded)
    name, geom, attrs, _count = _boundary_from_features(
        _geojson_features(geojson), fallback_name=fallback_name
    )
    top_name = geojson.get("name") if isinstance(geojson.get("name"), str) else ""
    return top_name or name, geom, attrs


#: Each fact a file can carry: the name a person knows it by and its unit.
WORDS = {
    "geometry": ("outline", ""),
    "area_sq_miles": ("area", "sq mi"),
    "huc": ("HUC", ""),
    "basin_code": ("basin code", ""),
}

#: The description of a boundary whose outline was typed as four corners.
EXTENT_DESCRIPTION = "Extent entered on the Setup Wizard"

#: Outlines whose corners lie within this many degrees are one outline; the
#: margin past 1e-7 allows for the rounding in :func:`_one_way`.
_SAME_PLACE_DEGREES = 1e-7 + 1e-12

#: The fixed key of the advisory lock that lets one lookup and save by name run
#: at a time (the eight bytes "OH:BOUND").
_NAME_LOCK_KEY = int.from_bytes(b"OH:BOUND", "big")

#: Said when a name means more than one saved boundary, by the wizard and the command.
SEVERAL_NAMED = (
    "Two or more boundaries named {name} are already saved, so OpenH2O cannot tell which one "
    "to replace. Nothing was saved. Give the new boundary another name."
)


def boundaries_named(name):
    """The saved boundaries ``name`` means.

    Capitals and spaces at either end are ignored; a name written exactly as
    given wins over one in other capitals.
    """
    wanted = name.strip()
    found = [
        b for b in Boundary.objects.all() if b.name.strip().casefold() == wanted.casefold()
    ]
    return [b for b in found if b.name.strip() == wanted] or found


def lock_boundary_names():
    """Wait for any other save by name to end. Call it inside a transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_NAME_LOCK_KEY])


def stored_facts(name, attrs):
    """A file's ``attrs`` as a saved boundary would hold them.

    A blank word is no fact about the basin. Raises ``ValueError`` with the
    sentence when saving would refuse a value or ``name``.
    """
    found = {
        key: as_stored(Boundary, key, value, WORDS.get(key, (key,))[0])
        for key, value in attrs.items()
        if not (isinstance(value, str) and not cell(value))
    }
    as_stored(Boundary, "name", name, "name")
    return found


def _one_way(geom):
    """A copy to seven decimal places, its rings and polygons written in one order."""
    polygons = [geom] if isinstance(geom, Polygon) else geom
    copy = MultiPolygon(
        [
            Polygon(*[
                LinearRing([(round(point[0], 7), round(point[1], 7)) for point in ring.coords])
                for ring in polygon
            ])
            for polygon in polygons
        ],
        srid=geom.srid,
    )
    copy.normalize()
    return copy


def boundary_differences(existing, geom, attrs, *, description=""):
    """``(old, new, values)``: what a file or typed corners hold differently from ``existing``.

    ``old`` and ``new`` list the differences, and ``values`` is what a replace
    sets. A new outline with no area leaves none, because the old area was the
    old outline's. ``description`` is what typed corners give and a file leaves
    blank; it replaces only a blank or the wizard's own, never a person's.
    """
    old, new, values = {}, {}, {}
    if existing.geometry is None or not _one_way(existing.geometry).equals_exact(
        _one_way(geom), _SAME_PLACE_DEGREES
    ):
        old["geometry"], new["geometry"] = "on file", "from the file"
        values["geometry"] = geom
        if "area_sq_miles" not in attrs and existing.area_sq_miles is not None:
            old["area_sq_miles"], new["area_sq_miles"] = plain(existing.area_sq_miles), ""
            values["area_sq_miles"] = None
    for key, value in attrs.items():
        if getattr(existing, key) != value:
            old[key], new[key] = plain(getattr(existing, key)), plain(value)
            values[key] = value
    if new and existing.description in ("", EXTENT_DESCRIPTION):
        values["description"] = description
    return old, new, values


NO_POLYGON_SENTENCE = "This file has only points or lines. The boundary must be a polygon."
_CHECK_IN_GIS = "Check that the file opens in a GIS program, then upload it again."


def _feature_name(properties) -> str:
    """The feature's own name, whatever the case of its key (KML writes ``Name``)."""
    if not isinstance(properties, dict):
        return ""
    value = _normalise_property_keys(properties).get("name")
    return value.strip() if isinstance(value, str) else ""


def _polygons_of(geom_dict):
    """The Polygon parts of one feature geometry, 2D, each repaired if invalid."""
    flat = dict(geom_dict, coordinates=_two_dimensional(geom_dict.get("coordinates") or []))
    try:
        geos = GEOSGeometry(json.dumps(flat), srid=4326)
    except (GDALException, GEOSException, ValueError, TypeError):
        logger.exception("GEOSGeometry parse failed")
        raise ValueError(f"OpenH2O cannot read a polygon in this file. {_CHECK_IN_GIS}")
    parts = [geos] if isinstance(geos, Polygon) else list(geos)
    repaired = []
    for part in parts:
        if not part.valid:
            part = part.buffer(0)
        repaired.append(part)
    return parts, repaired


def _within_longitude_latitude(geom) -> bool:
    xmin, ymin, xmax, ymax = geom.extent
    return -180 <= xmin <= xmax <= 180 and -90 <= ymin <= ymax <= 90


def boundary_from_upload(uploaded_file, *, fallback_name):
    """Build a boundary from an uploaded map file: (name, geometry, attrs, polygon_count).

    The Setup Wizard's one door for a file. A GeoJSON file
    (``.geojson`` / ``.json``) goes through ``boundary_from_geojson_text``
    exactly as it always has, so its name, geometry, attrs and error sentences
    are unchanged; its ``polygon_count`` is the number of polygons in the
    boundary it gives.

    A zipped shapefile or a KML is read by ``core.geofiles.features_from_upload``
    (the bulk importer's own readers, with their size and archive guards).
    Every Polygon and MultiPolygon is kept and every point and line dropped;
    the reader has already reprojected a layer whose .prj names another
    projection to EPSG:4326. The boundary is the dissolved union of every
    polygon, one MultiPolygon in srid 4326, repaired with ``buffer(0)`` as
    ``parse_geojson_boundary`` repairs; ``polygon_count`` is the number of
    polygons combined. The name is the first polygon feature's name, else
    ``fallback_name``; attrs come from that feature's properties.

    Raises ``ValueError`` (plain words) or ``ImportError`` (the archive
    guards' own sentence); the GeoJSON path also lets ``UnicodeDecodeError``
    and ``json.JSONDecodeError`` through for the caller to word.
    """
    if extension(getattr(uploaded_file, "name", "")) in GEOJSON_EXTENSIONS:
        check_upload_size(uploaded_file)
        geojson = json.loads(uploaded_file.read().decode("utf-8"))
        name, geom, attrs, count = _boundary_from_features(
            _geojson_features(geojson), fallback_name=fallback_name
        )
        top_name = geojson.get("name") if isinstance(geojson.get("name"), str) else ""
        return top_name or name, geom, attrs, count

    return _boundary_from_features(
        features_from_upload(uploaded_file), fallback_name=fallback_name
    )


def _boundary_from_features(features, *, fallback_name):
    """(name, geometry, attrs, polygon_count) from map-file features.

    Every Polygon and MultiPolygon is kept and every point and line dropped;
    the boundary is the dissolved union, one MultiPolygon in srid 4326. The
    name is the first polygon feature's name, else ``fallback_name``; attrs
    come from that feature's properties.
    """
    if not any(isinstance(f.get("geometry"), dict) for f in features):
        raise ValueError(NO_FEATURES_MESSAGE)

    first_properties = None
    polygon_count = 0
    parts = []
    for feature in features:
        geom_dict = feature.get("geometry")
        if not isinstance(geom_dict, dict):
            continue
        if geom_dict.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        originals, repaired = _polygons_of(geom_dict)
        polygon_count += len(originals)
        parts.extend(repaired)
        if first_properties is None:
            first_properties = feature.get("properties") or {}

    if not parts:
        raise ValueError(NO_POLYGON_SENTENCE)

    try:
        union = GeometryCollection(*parts, srid=4326).unary_union
    except GEOSException:
        logger.exception("Polygon union failed")
        raise ValueError(
            f"OpenH2O cannot combine the polygons in this file into one boundary. {_CHECK_IN_GIS}"
        )

    if union.empty or union.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError(NO_POLYGON_SENTENCE)
    if union.geom_type == "Polygon":
        union = MultiPolygon(union, srid=4326)
    if not union.valid:
        union = union.buffer(0)
        if union.geom_type == "Polygon":
            union = MultiPolygon(union)
    union.srid = 4326

    if not _within_longitude_latitude(union):
        raise ValueError(NOT_LONGITUDE_LATITUDE_MESSAGE)

    name = _feature_name(first_properties) or fallback_name
    attrs = boundary_attrs_from_properties(first_properties)
    return name or "Uploaded Boundary", union, attrs, polygon_count


def parse_extent_bounds(north, south, east, west):
    """Parse and range-check four typed extent corners.

    Returns ``(north, south, east, west)`` as floats, or raises ``ValueError``
    with a plain-language reason, the same contract ``parse_geojson_boundary``
    gives the upload card, so the wizard's typed-extent form can render a form
    error instead of a 500 on a bad or out-of-range value.
    """
    try:
        north = float(north)
        south = float(south)
        east = float(east)
        west = float(west)
    except (TypeError, ValueError):
        raise ValueError(
            "North, south, east and west must all be numbers, in decimal degrees."
        )

    for label, value in (("North", north), ("South", south)):
        if not math.isfinite(value) or not -90 <= value <= 90:
            raise ValueError(f"{label} must be a latitude between -90 and 90 degrees.")
    for label, value in (("East", east), ("West", west)):
        if not math.isfinite(value) or not -180 <= value <= 180:
            raise ValueError(f"{label} must be a longitude between -180 and 180 degrees.")
    if north <= south:
        raise ValueError("North must be greater than south.")
    if east <= west:
        raise ValueError("East must be greater than west.")

    return north, south, east, west


def boundary_from_extent(*, north, south, east, west, name):
    """Build a rectangle ``Boundary`` geometry from four typed corners.

    Goes through ``parse_geojson_boundary``, the same validity-repair and
    SRID-4326 path ``boundary_from_geojson_text`` (the upload card) uses, so
    a typed extent and an uploaded file give a ``Boundary.geometry`` with
    identical guarantees. The caller is expected to have already validated
    the four corners with ``parse_extent_bounds``; this function does not
    re-check their ranges.
    """
    polygon = Polygon.from_bbox((west, south, east, north))
    geom = parse_geojson_boundary(json.loads(polygon.geojson))
    return name or "Typed extent", geom, {}
