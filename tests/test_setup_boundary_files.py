# SPDX-License-Identifier: AGPL-3.0-or-later
"""ISS-200: the Setup Wizard's boundary drop reads a zipped shapefile and a KML,
not only GeoJSON.

Before this, step 1 refused the format most district GIS staff hand out. Measured
2026-10-08 (READER-TASKS-150-03.md, "The wizard's boundary drop, today"): a
shapefile zip got "That file couldn't be read as text ... not a shapefile or a
zip archive", a KML got "The file isn't valid JSON ...", while the bulk importer
at /infrastructure/import/ already read both.

The design these tests are written to (150-03 Task 4):

  * ``core/geofiles.py`` holds the zip and KML readers moved out of
    ``infrastructure/importer.py`` (with ``MAX_UPLOAD_BYTES`` and
    ``MAX_EXTRACTED_BYTES``), plus ``features_from_upload(uploaded_file)``,
    which dispatches on the extension and refuses any other one in words that
    name the three formats. ``core`` is a module every deployment gets, so
    ``setup`` reading it adds no edge to an optional module.
  * ``setup.boundaries.boundary_from_upload(uploaded_file, *, fallback_name)``
    returns ``(name, geometry, attrs, polygon_count)``: every polygon kept,
    points and lines dropped, reprojected to EPSG:4326, dissolved into one
    MultiPolygon, ``polygon_count`` the number of polygons combined.
  * the wizard stores ``polygon_count`` in the session under
    ``setup_wizard_polygon_count`` and the confirm step says "N polygons
    combined" when N > 1.

The fixtures under ``tests/fixtures/boundaries/`` are one square near Merced,
-120.6,37.2 to -120.5,37.3, written by ``ogr2ogr`` (GDAL 3.10) in the web
container; the KMLs are hand-written. ``two-squares.zip`` adds a second,
disjoint square at -120.4,37.2 to -120.3,37.3.

Every expected sentence below is pasted as a literal. A sentence the view
renders goes through ``{{ error }}``, which escapes an apostrophe, so the
assertions read ``response.context["errors"]`` (the raw strings) and the new
sentences carry no apostrophe at all.
"""
import io
import json
import re
import threading
import zipfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connections
from django.test import Client
from django.urls import reverse

from geography.models import Boundary
from setup import views as setup_views
from setup.management.commands import import_boundary

User = get_user_model()

FIXTURES = Path(__file__).parent / "fixtures" / "boundaries"

WIZARD_URL = reverse("setup:wizard")
CONFIRM_URL = reverse("setup:confirm")

# The upload form's file input name (templates/setup/wizard.html). Kept as
# geojson_file; TestTheDropZone checks the template still uses it.
FILE_FIELD = "geojson_file"

SESSION_KEY_BOUNDARY = "setup_wizard_boundary_id"
SESSION_KEY_POLYGON_COUNT = "setup_wizard_polygon_count"

# The square every single-polygon fixture holds, as (xmin, ymin, xmax, ymax).
SQUARE_EXTENT = (-120.6, 37.2, -120.5, 37.3)

# --- Sentences the new code must say, verbatim ------------------------------

DROP_ZONE_SENTENCE = (
    "Drag and drop a zipped shapefile (.zip), a KML (.kml) or a GeoJSON "
    "(.geojson or .json) file here, or click to browse."
)
# 150.1-02: the Setup Wizard's wrong-type sentence; the not-text,
# not-JSON and empty sentences reuse the bulk import's.
UNSUPPORTED_SENTENCE = "This page imports .zip, .kml, .geojson and .json files only."
NO_POLYGON_SENTENCE = "This file has only points or lines. The boundary must be a polygon."
NO_FILE_SENTENCE = "Choose a boundary file to upload."
NOT_TEXT_SENTENCE = (
    "OpenH2O cannot read this file as GeoJSON. Check that the file opens in a "
    "GIS program, then upload it again."
)
NOT_JSON_SENTENCE = NOT_TEXT_SENTENCE
NO_FEATURES_SENTENCE = "This file has no map features."

# --- The zip sentences, shared with the bulk import (message Z) --------------

NO_SHP_SENTENCE = "This zip file does not contain a shapefile (.shp)."
UNSAFE_PATH_SENTENCE = (
    "This zip file contains the path '../evil.shp', which points outside the zip "
    "file. Remove '../evil.shp' from the zip file, then upload the zip file again."
)
# The cap figure is MAX_UPLOAD_BYTES in whole MB, so a test that shrinks the
# cap to bytes reads "0 MB"; the phrase before the figure is what is pinned.
UPLOAD_CAP_PHRASE = "OpenH2O imports files of up to"
ZIP_BOMB_PHRASE = "and OpenH2O opens zip files of up to"

# Today's GeoJSON-only advice, which must be gone from every refusal.
OLD_EXPORT_GEOJSON_ADVICE = ("make sure you exported GeoJSON", "check you exported GeoJSON")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _admin_client():
    user = User.objects.create_user(
        username="wizard-admin-200", email="wizard-admin-200@example.com",
        password="x", is_active=True, is_staff=True, is_superuser=True,
    )
    client = Client()
    client.force_login(user)
    return client


def _fixture_bytes(filename):
    return (FIXTURES / filename).read_bytes()


def _upload_file(filename, data=None):
    if data is None:
        data = _fixture_bytes(filename)
    return SimpleUploadedFile(filename, data)


def _post(client, filename, data=None):
    return client.post(
        WIZARD_URL, {"action": "upload", FILE_FIELD: _upload_file(filename, data)},
    )


def _errors(resp):
    """The wizard re-rendered with its errors: the raw error strings."""
    assert resp.status_code == 200, (
        f"expected the wizard to re-render with an error, got {resp.status_code}"
    )
    return list(resp.context["errors"])


def _assert_lands_on_confirm(resp):
    assert resp.status_code == 302, (
        f"upload did not redirect; errors: {resp.context and resp.context.get('errors')}"
    )
    assert resp["Location"] == CONFIRM_URL


def _assert_extent(geom, expected, tolerance):
    for got, want in zip(geom.extent, expected):
        assert got == pytest.approx(want, abs=tolerance), (geom.extent, expected)


def _zip_slip_bytes():
    """The in-memory zip test_upload_hardening.py uses for the zip-slip guard."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.shp", b"pwned")
    return buf.getvalue()


def _kml(*placemarks):
    """A KML document holding the given <Placemark> bodies."""
    body = "".join(f"<Placemark>{p}</Placemark>" for p in placemarks)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"{body}"
        "</Document></kml>"
    ).encode()


def _kml_square(name, west, south, east, north):
    ring = (
        f"{west},{south},0 {east},{south},0 {east},{north},0 "
        f"{west},{north},0 {west},{south},0"
    )
    return (
        f"<name>{name}</name><Polygon><outerBoundaryIs><LinearRing>"
        f"<coordinates>{ring}</coordinates>"
        "</LinearRing></outerBoundaryIs></Polygon>"
    )


# --------------------------------------------------------------------------
# One test per format, through the wizard view
# --------------------------------------------------------------------------

@pytest.mark.django_db
class TestEachFormatThroughTheWizard:

    def test_zipped_shapefile_becomes_a_boundary(self):
        client = _admin_client()
        resp = _post(client, "square.zip")
        _assert_lands_on_confirm(resp)

        boundary = Boundary.objects.get()
        assert boundary.name == "Merced Test Square"
        assert boundary.geometry.geom_type == "MultiPolygon"
        assert boundary.geometry.srid == 4326
        assert boundary.geometry.num_geom == 1
        assert boundary.geometry.valid
        _assert_extent(boundary.geometry, SQUARE_EXTENT, 1e-6)
        assert client.session[SESSION_KEY_BOUNDARY] == boundary.pk
        assert client.session[SESSION_KEY_POLYGON_COUNT] == 1

    def test_kml_becomes_a_boundary(self):
        """KML coordinates carry an altitude (GDAL reads them as 3D); the
        Boundary column is a 2D MultiPolygon, so the Z must not reach it. The
        KML driver names the property ``Name``, capitalised."""
        client = _admin_client()
        resp = _post(client, "square.kml")
        _assert_lands_on_confirm(resp)

        boundary = Boundary.objects.get()
        assert boundary.name == "Merced Test Square"
        assert boundary.geometry.geom_type == "MultiPolygon"
        assert boundary.geometry.srid == 4326
        assert boundary.geometry.num_geom == 1
        assert not boundary.geometry.hasz
        assert boundary.geometry.valid
        _assert_extent(boundary.geometry, SQUARE_EXTENT, 1e-6)
        assert client.session[SESSION_KEY_POLYGON_COUNT] == 1

    @pytest.mark.parametrize("filename", ["square.geojson", "square.json"])
    def test_geojson_still_becomes_a_boundary(self, filename):
        client = _admin_client()
        resp = _post(client, filename, _fixture_bytes("square.geojson"))
        _assert_lands_on_confirm(resp)

        boundary = Boundary.objects.get()
        assert boundary.name == "Merced Test Square"
        assert boundary.geometry.geom_type == "MultiPolygon"
        assert boundary.geometry.srid == 4326
        assert boundary.geometry.num_geom == 1
        _assert_extent(boundary.geometry, SQUARE_EXTENT, 1e-6)

    def test_epsg3310_zip_lands_where_the_4326_zip_does(self):
        """The same square written in California Albers (EPSG:3310, with its
        .prj) is reprojected to 4326 and lands on the 4326 square. NAD83 to
        WGS84 differ by about a metre here, far inside 1e-4 degrees."""
        client = _admin_client()
        _assert_lands_on_confirm(_post(client, "square.zip"))
        from_4326 = Boundary.objects.get()
        # Both squares carry one name, and a name keeps one boundary.
        Boundary.objects.all().delete()

        _assert_lands_on_confirm(_post(client, "square3310.zip"))
        from_3310 = Boundary.objects.get()

        assert from_3310.geometry.srid == 4326
        assert from_3310.geometry.geom_type == "MultiPolygon"
        _assert_extent(from_3310.geometry, from_4326.geometry.extent, 1e-4)
        _assert_extent(from_3310.geometry, SQUARE_EXTENT, 1e-4)


# --------------------------------------------------------------------------
# Several polygons: dissolved into one boundary, and the count said
# --------------------------------------------------------------------------

@pytest.mark.django_db
class TestSeveralPolygonsAreCombined:

    def test_two_squares_zip_is_one_multipolygon_of_two(self):
        client = _admin_client()
        resp = _post(client, "two-squares.zip")
        _assert_lands_on_confirm(resp)

        boundary = Boundary.objects.get()
        assert boundary.name == "Merced Two Squares"
        assert boundary.geometry.geom_type == "MultiPolygon"
        assert boundary.geometry.srid == 4326
        assert boundary.geometry.num_geom == 2
        assert boundary.geometry.valid
        _assert_extent(boundary.geometry, (-120.6, 37.2, -120.3, 37.3), 1e-6)
        assert client.session[SESSION_KEY_POLYGON_COUNT] == 2

        confirm = client.get(CONFIRM_URL)
        assert confirm.status_code == 200
        assert "2 polygons combined" in confirm.content.decode()

    def test_one_polygon_confirm_does_not_say_combined(self):
        client = _admin_client()
        _assert_lands_on_confirm(_post(client, "square.zip"))
        confirm = client.get(CONFIRM_URL)
        assert confirm.status_code == 200
        assert "polygons combined" not in confirm.content.decode()

    def test_boundary_from_upload_unions_the_two_squares(self):
        from setup.boundaries import boundary_from_upload

        name, geom, attrs, polygon_count = boundary_from_upload(
            _upload_file("two-squares.zip"), fallback_name="two-squares",
        )
        assert name == "Merced Two Squares"
        assert geom.geom_type == "MultiPolygon"
        assert geom.srid == 4326
        assert geom.num_geom == 2
        assert geom.valid
        assert polygon_count == 2
        assert attrs == {}

    def test_overlapping_polygons_dissolve_into_one(self):
        """Dissolve, not collect: two overlapping squares become one outline,
        and the count still says two polygons went into it."""
        from setup.boundaries import boundary_from_upload

        kml = _kml(
            _kml_square("West", -120.6, 37.2, -120.5, 37.3),
            _kml_square("East", -120.55, 37.2, -120.45, 37.3),
        )
        name, geom, _attrs, polygon_count = boundary_from_upload(
            _upload_file("overlap.kml", kml), fallback_name="overlap",
        )
        assert name == "West"
        assert geom.geom_type == "MultiPolygon"
        assert geom.srid == 4326
        assert geom.num_geom == 1
        assert geom.valid
        assert not geom.hasz
        assert polygon_count == 2
        _assert_extent(geom, (-120.6, 37.2, -120.45, 37.3), 1e-6)

    def test_points_and_lines_beside_a_polygon_are_dropped(self):
        from setup.boundaries import boundary_from_upload

        kml = _kml(
            _kml_square("Outline", -120.6, 37.2, -120.5, 37.3),
            "<name>A well</name><Point><coordinates>-120.55,37.25,0</coordinates></Point>",
            "<name>A canal</name><LineString><coordinates>"
            "-120.7,37.1,0 -120.4,37.4,0</coordinates></LineString>",
        )
        _name, geom, _attrs, polygon_count = boundary_from_upload(
            _upload_file("mixed.kml", kml), fallback_name="mixed",
        )
        assert geom.geom_type == "MultiPolygon"
        assert geom.num_geom == 1
        assert polygon_count == 1
        _assert_extent(geom, SQUARE_EXTENT, 1e-6)

    def test_name_falls_back_when_no_feature_has_one(self):
        from setup.boundaries import boundary_from_upload

        kml = _kml(
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
            "-120.6,37.2,0 -120.5,37.2,0 -120.5,37.3,0 -120.6,37.3,0 -120.6,37.2,0"
            "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
        )
        name, _geom, _attrs, _count = boundary_from_upload(
            _upload_file("unnamed.kml", kml), fallback_name="My District",
        )
        assert name == "My District"


# --------------------------------------------------------------------------
# Refusals: each says what was wrong, and nothing is created
# --------------------------------------------------------------------------

@pytest.mark.django_db
class TestRefusals:

    def test_zip_without_a_shp_says_so(self):
        client = _admin_client()
        errors = _errors(_post(client, "no-shp.zip"))
        assert any(NO_SHP_SENTENCE in e for e in errors), errors
        assert not Boundary.objects.exists()

    def test_kml_with_only_points_says_it_holds_no_polygon(self):
        client = _admin_client()
        errors = _errors(_post(client, "points-only.kml"))
        assert errors == [NO_POLYGON_SENTENCE]
        assert not Boundary.objects.exists()

    def test_boundary_from_upload_refuses_a_file_with_no_polygon(self):
        from setup.boundaries import boundary_from_upload

        with pytest.raises(ValueError) as exc:
            boundary_from_upload(_upload_file("points-only.kml"), fallback_name="x")
        assert str(exc.value) == NO_POLYGON_SENTENCE

    def test_unsupported_extension_names_the_three_formats(self):
        client = _admin_client()
        errors = _errors(_post(client, "notes.txt", b"just some notes"))
        assert errors == [UNSUPPORTED_SENTENCE]
        assert not Boundary.objects.exists()

    def test_features_from_upload_refuses_an_unsupported_extension(self):
        from core.geofiles import features_from_upload

        with pytest.raises(ValueError) as exc:
            features_from_upload(_upload_file("notes.txt", b"just some notes"))
        assert str(exc.value) == UNSUPPORTED_SENTENCE

    def test_no_file_chosen_names_the_three_formats(self):
        client = _admin_client()
        errors = _errors(client.post(WIZARD_URL, {"action": "upload"}))
        assert errors == [NO_FILE_SENTENCE]

    @pytest.mark.parametrize("filename", ["square.zip", "square.kml", "square.geojson"])
    def test_an_upload_over_the_cap_is_refused(self, monkeypatch, filename):
        """The importer's upload cap applies to every format the wizard takes.
        The cap is read from ``core.geofiles`` when the upload is handled (not
        copied at import time), which is what lets this test shrink it."""
        monkeypatch.setattr("core.geofiles.MAX_UPLOAD_BYTES", 100)
        assert len(_fixture_bytes(filename)) > 100

        client = _admin_client()
        errors = _errors(_post(client, filename))
        assert any(UPLOAD_CAP_PHRASE in e for e in errors), errors
        assert not Boundary.objects.exists()

    def test_a_zip_over_the_extraction_cap_is_refused(self, monkeypatch):
        monkeypatch.setattr("core.geofiles.MAX_EXTRACTED_BYTES", 10)

        client = _admin_client()
        errors = _errors(_post(client, "square.zip"))
        assert any(ZIP_BOMB_PHRASE in e for e in errors), errors
        assert not Boundary.objects.exists()

    def test_a_zip_slip_entry_is_refused(self):
        client = _admin_client()
        errors = _errors(_post(client, "slip.zip", _zip_slip_bytes()))
        assert any(UNSAFE_PATH_SENTENCE in e for e in errors), errors
        assert not Boundary.objects.exists()


# --------------------------------------------------------------------------
# A bad GeoJSON: text-level failures name the three formats, GeoJSON-shaped
# failures keep today's wording
# --------------------------------------------------------------------------

@pytest.mark.django_db
class TestBadGeoJSON:

    def test_not_json(self):
        client = _admin_client()
        errors = _errors(_post(client, "boundary.geojson", b"this is not json at all"))
        assert errors == [NOT_JSON_SENTENCE]
        for old in OLD_EXPORT_GEOJSON_ADVICE:
            assert old not in errors[0]
        assert not Boundary.objects.exists()

    def test_not_text(self):
        client = _admin_client()
        errors = _errors(_post(client, "boundary.geojson", b"\xff\xfe\x00\x81binary"))
        assert errors == [NOT_TEXT_SENTENCE]
        for old in OLD_EXPORT_GEOJSON_ADVICE:
            assert old not in errors[0]
        assert not Boundary.objects.exists()

    def test_empty_featurecollection(self):
        client = _admin_client()
        payload = b'{"type": "FeatureCollection", "features": []}'
        errors = _errors(_post(client, "boundary.geojson", payload))
        assert errors == [NO_FEATURES_SENTENCE]
        assert not Boundary.objects.exists()

    def test_point_geometry(self):
        client = _admin_client()
        payload = (
            b'{"type": "Feature", "properties": {}, '
            b'"geometry": {"type": "Point", "coordinates": [-120.55, 37.25]}}'
        )
        errors = _errors(_post(client, "boundary.geojson", payload))
        assert errors == [NO_POLYGON_SENTENCE]
        assert not Boundary.objects.exists()

    def test_missing_geometry(self):
        client = _admin_client()
        payload = b'{"type": "Feature", "properties": {}, "geometry": null}'
        errors = _errors(_post(client, "boundary.geojson", payload))
        assert errors == [NO_FEATURES_SENTENCE]
        assert not Boundary.objects.exists()

    def test_unreadable_polygon(self):
        """A GeoJSON polygon with text coordinates: the polygon sentence, not a
        RecursionError (seen on staging building message Z)."""
        client = _admin_client()
        payload = b'{"type": "Polygon", "coordinates": [[["a", "b"]]]}'
        errors = _errors(_post(client, "boundary.geojson", payload))
        assert errors == [
            "OpenH2O cannot read a polygon in this file. Check that the file opens "
            "in a GIS program, then upload it again."
        ]

    def test_not_a_geojson_object(self):
        client = _admin_client()
        errors = _errors(_post(client, "boundary.geojson", b"[1, 2]"))
        assert errors == [NOT_TEXT_SENTENCE]
        assert not Boundary.objects.exists()

    def test_several_polygons_are_combined_and_a_leading_point_is_dropped(self):
        """Code change (message Z): a GeoJSON was read from its first feature
        only, and refused when that feature was a point, while the page says
        several polygons are combined."""
        import json as _json

        def square(x):
            return {"type": "Polygon", "coordinates": [[[x, 37.0], [x + 0.1, 37.0],
                    [x + 0.1, 37.1], [x, 37.1], [x, 37.0]]]}

        payload = _json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"name": "Gauge"},
             "geometry": {"type": "Point", "coordinates": [-120.55, 37.25]}},
            {"type": "Feature", "properties": {"name": "West"}, "geometry": square(-120.5)},
            {"type": "Feature", "properties": {}, "geometry": square(-120.2)},
        ]}).encode()
        client = _admin_client()
        resp = _post(client, "two.geojson", payload)
        assert resp.status_code == 302, _errors(resp)
        boundary = Boundary.objects.get()
        assert boundary.geometry.num_geom == 2
        assert boundary.name == "West"


# --------------------------------------------------------------------------
# The drop zone names the three formats
# --------------------------------------------------------------------------

@pytest.mark.django_db
class TestTheDropZone:

    def _page(self):
        resp = _admin_client().get(WIZARD_URL + "?start=own")  # past the first question
        assert resp.status_code == 200
        return resp.content.decode()

    def test_file_input_keeps_its_name(self):
        body = self._page()
        assert re.search(rf'<input[^>]*\bname="{FILE_FIELD}"', body), (
            "the upload input's name changed; update FILE_FIELD"
        )

    def test_label_drops_geojson_only(self):
        body = self._page()
        match = re.search(rf'<label[^>]*for="{FILE_FIELD}"[^>]*>(.*?)</label>', body, re.S)
        assert match, "no label for the upload input"
        assert " ".join(match.group(1).split()) == "Boundary map file"

    def test_accept_list_takes_the_three_formats(self):
        body = self._page()
        match = re.search(rf'<input[^>]*\bname="{FILE_FIELD}"[^>]*>', body, re.S)
        assert match
        accept = re.search(r'accept="([^"]*)"', match.group(0))
        assert accept, "the upload input has no accept list"
        assert set(accept.group(1).split(",")) == {".geojson", ".json", ".zip", ".kml"}

    def test_drop_zone_sentence_names_the_three_formats(self):
        body = self._page()
        match = re.search(r'<p id="zone-label"[^>]*>(.*?)</p>', body, re.S)
        assert match, "no drop-zone sentence"
        text = re.sub(r"<[^>]+>", "", match.group(1))
        assert " ".join(text.split()) == DROP_ZONE_SENTENCE


# --------------------------------------------------------------------------
# 151.6-06: a zip holding several shapefiles is refused, naming them
# --------------------------------------------------------------------------

def _zip_of(*names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, b"x")
    return buf.getvalue()


@pytest.mark.django_db
class TestAZipOfSeveralShapefiles:
    """The reader used to take the first .shp by sorted path and ignore the
    rest, so a zip of thirteen shapefiles whose first was empty said "This file
    has no map features." It now refuses, on every page that reads a zip."""

    def test_the_wizard_names_the_shapefiles_and_makes_no_boundary(self):
        data = _zip_of("Shape/b.shp", "Shape/a.shp", "Shape/a.dbf")
        resp = _post(_admin_client(), "two.zip", data)
        assert _errors(resp) == [
            "This zip holds 2 shapefiles: a.shp, b.shp. Upload a zip with only the shapefile you want."
        ]
        assert Boundary.objects.count() == 0

    def test_names_are_listed_without_their_folders_and_in_path_order(self):
        data = _zip_of("z/one.shp", "a/two.shp")
        errors = _errors(_post(_admin_client(), "two.zip", data))
        assert errors == [
            "This zip holds 2 shapefiles: two.shp, one.shp. Upload a zip with only the shapefile you want."
        ]

    def test_ten_are_listed_and_the_rest_are_counted(self):
        data = _zip_of(*[f"layer{n:02d}.shp" for n in range(15)])
        errors = _errors(_post(_admin_client(), "many.zip", data))
        listed = ", ".join(f"layer{n:02d}.shp" for n in range(10))
        assert errors == [
            f"This zip holds 15 shapefiles: {listed}, and 5 more. "
            "Upload a zip with only the shapefile you want."
        ]

    def test_exactly_ten_are_listed_with_no_more_clause(self):
        data = _zip_of(*[f"layer{n:02d}.shp" for n in range(10)])
        (error,) = _errors(_post(_admin_client(), "ten.zip", data))
        assert error.startswith("This zip holds 10 shapefiles: layer00.shp")
        assert error.endswith("layer09.shp. Upload a zip with only the shapefile you want.")
        assert "more" not in error

    def test_one_shapefile_still_reads_as_before(self):
        _assert_lands_on_confirm(_post(_admin_client(), "square.zip"))


# --------------------------------------------------------------------------
# One name keeps one boundary
# --------------------------------------------------------------------------

#: Two outlines a file may give under one name, as (west, south, east, north).
OLD_SQUARE = (-120.6, 37.2, -120.5, 37.3)
NEW_SQUARE = (-120.6, 37.2, -120.4, 37.3)


def _district(client, square=OLD_SQUARE, name="Feather District", **extra):
    upload = _upload_file("district.kml", _kml(_kml_square(name, *square)))
    return client.post(WIZARD_URL, {"action": "upload", FILE_FIELD: upload, **extra})


def _corners(client, square=OLD_SQUARE, name="", **extra):
    west, south, east, north = square
    return client.post(WIZARD_URL, {
        "action": "extent", "name": name, "north": str(north), "south": str(south),
        "east": str(east), "west": str(west), **extra,
    })


def _said(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


@pytest.mark.django_db
class TestOneNameKeepsOneBoundary:

    @pytest.mark.parametrize("send", [_district, _corners])
    def test_the_same_boundary_twice_is_saved_once(self, send):
        client = _admin_client()
        _assert_lands_on_confirm(send(client))
        saved = Boundary.objects.get()

        again = send(client)

        _assert_lands_on_confirm(again)
        assert Boundary.objects.count() == 1
        assert client.session[SESSION_KEY_BOUNDARY] == saved.pk
        assert any(saved.name in said for said in _said(again))

    @pytest.mark.parametrize("send, name", [(_district, "Feather District"), (_corners, "Typed extent")])
    def test_a_changed_outline_waits_for_the_box(self, send, name):
        client = _admin_client()
        send(client)
        saved = Boundary.objects.get()

        response = send(client, NEW_SQUARE)

        assert name in " ".join(_errors(response))
        assert Boundary.objects.count() == 1
        _assert_extent(Boundary.objects.get().geometry, OLD_SQUARE, 1e-6)
        page = response.content.decode()
        assert f'name="replace" value="{saved.pk}"' in page and page.count('name="replace"') == 1

        _assert_lands_on_confirm(send(client, NEW_SQUARE, replace=saved.pk))

        boundary = Boundary.objects.get()
        assert (boundary.pk, boundary.name) == (saved.pk, name)
        _assert_extent(boundary.geometry, NEW_SQUARE, 1e-6)
        assert client.session[SESSION_KEY_BOUNDARY] == saved.pk

    def test_typed_corners_keep_what_was_typed(self):
        client = _admin_client()
        _corners(client, name="Feather District")

        page = _corners(client, NEW_SQUARE, name="Feather District").content.decode()

        for typed in ("Feather District", "37.3", "37.2", "-120.4", "-120.6"):
            assert f'value="{typed}"' in page

    def test_capitals_and_end_spaces_do_not_make_a_second_name(self):
        client = _admin_client()
        _district(client)
        saved = Boundary.objects.get()

        response = _district(client, NEW_SQUARE, name="  feather district ", replace=saved.pk)

        _assert_lands_on_confirm(response)
        assert Boundary.objects.count() == 1
        assert Boundary.objects.get().name == "Feather District"
        _assert_extent(Boundary.objects.get().geometry, NEW_SQUARE, 1e-6)

    def test_a_box_shown_for_one_boundary_does_not_replace_another(self):
        client = _admin_client()
        _district(client, name="North")
        _district(client, name="South")
        north, south = (Boundary.objects.get(name=name) for name in ("North", "South"))

        response = _district(client, NEW_SQUARE, name="South", replace=north.pk)

        assert "South" in " ".join(_errors(response))
        for boundary in Boundary.objects.all():
            _assert_extent(boundary.geometry, OLD_SQUARE, 1e-6)
        assert f'name="replace" value="{south.pk}"' in response.content.decode()

    def test_a_ticked_box_with_a_name_not_saved_adds_the_boundary(self):
        client = _admin_client()
        _district(client, name="North")
        north = Boundary.objects.get()

        _assert_lands_on_confirm(_district(client, NEW_SQUARE, name="South", replace=north.pk))

        assert sorted(Boundary.objects.values_list("name", flat=True)) == ["North", "South"]

    def test_two_saved_boundaries_of_one_name_are_both_left(self):
        client = _admin_client()
        _district(client)
        first = Boundary.objects.get()
        Boundary.objects.create(name="Feather District", geometry=first.geometry)

        response = _district(client, NEW_SQUARE, replace=first.pk)

        assert "Feather District" in " ".join(_errors(response))
        assert Boundary.objects.count() == 2
        for boundary in Boundary.objects.all():
            _assert_extent(boundary.geometry, OLD_SQUARE, 1e-6)
        assert 'name="replace"' not in response.content.decode()


# --------------------------------------------------------------------------
# A replace and the figures beside the outline
# --------------------------------------------------------------------------


def _ring(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def _geojson(client, *rings, name="Feather District", properties=None, **extra):
    """Upload a GeoJSON boundary holding one polygon for each ring."""
    features = [
        {"type": "Feature", "properties": {"name": name, **(properties or {})},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}
        for ring in rings
    ]
    data = json.dumps({"type": "FeatureCollection", "features": features}).encode()
    upload = _upload_file("district.geojson", data)
    return client.post(WIZARD_URL, {"action": "upload", FILE_FIELD: upload, **extra})


@pytest.mark.django_db
class TestAReplaceAndTheFiguresBesideTheOutline:

    def test_a_new_outline_with_no_area_drops_the_old_area(self):
        client = _admin_client()
        _geojson(client, _ring(*OLD_SQUARE), properties={"areasqmi": 10, "huc8": "18020123"})
        saved = Boundary.objects.get()

        _geojson(client, _ring(*NEW_SQUARE), replace=saved.pk)

        boundary = Boundary.objects.get()
        assert (boundary.area_sq_miles, boundary.huc) == (None, "18020123")

    def test_new_details_on_the_same_outline_keep_the_area(self):
        client = _admin_client()
        _geojson(client, _ring(*OLD_SQUARE), properties={"areasqmi": 10})
        saved = Boundary.objects.get()

        _geojson(client, _ring(*OLD_SQUARE), properties={"huc8": "18020123"}, replace=saved.pk)

        boundary = Boundary.objects.get()
        assert (boundary.area_sq_miles, boundary.huc) == (10, "18020123")

    def test_the_description_follows_how_the_outline_was_given(self):
        client = _admin_client()
        _corners(client, name="Feather District")
        saved = Boundary.objects.get()
        typed = saved.description
        assert typed

        _geojson(client, _ring(*NEW_SQUARE), replace=saved.pk)
        assert Boundary.objects.get().description == ""

        _corners(client, name="Feather District", replace=saved.pk)
        assert Boundary.objects.get().description == typed


# --------------------------------------------------------------------------
# One outline written another way is the same outline
# --------------------------------------------------------------------------

WEST_SQUARE = _ring(-120.6, 37.2, -120.5, 37.3)
EAST_SQUARE = _ring(-120.4, 37.2, -120.3, 37.3)
#: The first square again: another starting corner, the other way round, and each corner off
#: by two billionths of a degree, as a conversion from another projection leaves it.
WEST_AGAIN = [
    [-120.499999998, 37.3], [-120.5, 37.199999998], [-120.599999998, 37.2],
    [-120.6, 37.300000002], [-120.499999998, 37.3],
]


@pytest.mark.django_db
class TestOneOutlineWrittenAnotherWay:

    def test_it_adds_nothing_and_asks_nothing(self):
        client = _admin_client()
        _geojson(client, WEST_SQUARE, EAST_SQUARE)

        response = _geojson(client, EAST_SQUARE, WEST_AGAIN)

        _assert_lands_on_confirm(response)
        assert Boundary.objects.count() == 1

    def test_a_corner_moved_a_metre_still_asks(self):
        client = _admin_client()
        _geojson(client, WEST_SQUARE)
        moved = [list(point) for point in WEST_SQUARE]
        moved[1][0] += 0.00001

        response = _geojson(client, moved)

        assert "Feather District" in " ".join(_errors(response))
        assert Boundary.objects.count() == 1


# --------------------------------------------------------------------------
# The wizard and the command read a file one way, and one at a time
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_blank_word_is_no_detail_in_the_wizard_either():
    _geojson(_admin_client(), _ring(*OLD_SQUARE), properties={"huc8": "N/A"})

    assert Boundary.objects.get().huc == ""


@pytest.mark.django_db
def test_a_name_longer_than_the_column_is_refused_on_the_page():
    response = _corners(_admin_client(), name="N" * 201)

    assert "200" in " ".join(_errors(response))
    assert not Boundary.objects.exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_wizard_and_the_command_at_once_make_one_boundary(tmp_path, monkeypatch):
    client = _admin_client()
    path = tmp_path / "district.geojson"
    path.write_text(json.dumps({"type": "Polygon", "coordinates": [_ring(*OLD_SQUARE)]}))
    #: Both lookups wait here for each other; only one can arrive when they take turns.
    meet = threading.Barrier(2)

    def together(lookup):
        def looked(name):
            found = lookup(name)
            try:
                meet.wait(timeout=3)
            except threading.BrokenBarrierError:
                pass
            return found

        return looked

    for module in (setup_views, import_boundary):
        monkeypatch.setattr(module, "boundaries_named", together(module.boundaries_named))
    failures = []

    def run(action):
        try:
            action()
        except Exception as exc:  # pragma: no cover - reported below
            failures.append(exc)
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=run, args=(action,))
        for action in (
            lambda: _geojson(client, _ring(*OLD_SQUARE)),
            lambda: call_command("import_boundary", file_path=str(path), name="Feather District",
                                 stdout=io.StringIO()),
        )
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert failures == []
    assert Boundary.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("send", [_district, _corners])
def test_a_replace_leaves_a_description_a_person_wrote(send):
    client = _admin_client()
    _district(client)
    saved = Boundary.objects.get()
    Boundary.objects.update(description="Adopted by the district board, 2019")

    extra = {"name": "Feather District"} if send is _corners else {}
    _assert_lands_on_confirm(send(client, NEW_SQUARE, replace=saved.pk, **extra))

    assert Boundary.objects.count() == 1
    assert Boundary.objects.get().description == "Adopted by the district board, 2019"
