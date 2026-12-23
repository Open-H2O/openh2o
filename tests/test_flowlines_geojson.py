# SPDX-License-Identifier: AGPL-3.0-or-later
"""
flowlines_geojson endpoint (Phase 50-01).

The hydrography rendering path: model -> endpoint -> map layer. This locks the
endpoint contract the map layer depends on:
  - it is login-gated like every other GeoJSON endpoint (ISS-039);
  - it returns a FeatureCollection of MultiLineString features carrying the
    name / feature_type / stream_order the river/canal layers filter and label on;
  - it serializes exactly the geometry-bearing flowlines.

Note on the "no geometry is excluded" case: Flowline.geometry is a non-nullable
MultiLineStringField, so a geometry-less row cannot be persisted. The endpoint
keeps the defensive `geometry__isnull=False` filter for parity with
boundaries_geojson / zones_geojson; this test locks the observable contract
(feature count == geometry-bearing queryset count) rather than constructing an
impossible row.
"""

import json

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.contrib.gis.geos import MultiLineString, LineString
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from tests.factories import FlowlineFactory


def _max_decimals(node):
    """Deepest number of decimal places among all coordinate floats."""
    worst = 0
    if isinstance(node, list):
        for c in node:
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                s = repr(float(c))
                if "." in s and "e" not in s:
                    worst = max(worst, len(s.split(".")[1]))
            else:
                worst = max(worst, _max_decimals(c))
    return worst


class _UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"flow{n}")
    email = factory.Sequence(lambda n: f"flow{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def client():
    return Client()


@pytest.fixture
def auth_client(db):
    c = Client()
    c.force_login(_UserFactory())
    return c


@pytest.mark.django_db
@override_settings(ACCESS_CONTROL_ENFORCED=True)
def test_flowlines_geojson_anonymous_redirects(client):
    """An AGENCY deployment gates this layer, and the setting says so here.

    `public_in_open_demo` (1758b84) serves the map's GeoJSON layers to
    anonymous visitors when ACCESS_CONTROL_ENFORCED is False — the documented
    open-demo posture, which is what the staging container runs. This test
    asserts the gated direction, so it has to state that posture rather than
    inherit whichever one the container happens to have; otherwise it passes in
    CI and fails on staging while both are behaving correctly.
    """
    FlowlineFactory()
    resp = client.get(reverse("geography:flowlines_geojson"))
    assert resp.status_code == 302
    assert "/accounts/login/" in resp.url


@pytest.mark.django_db
def test_flowlines_geojson_returns_multilinestring_features(auth_client):
    FlowlineFactory(name="Test Creek", feature_type="Stream/River", stream_order=4)
    resp = auth_client.get(reverse("geography:flowlines_geojson"))
    assert resp.status_code == 200

    data = json.loads(resp.content.decode())
    assert data["type"] == "FeatureCollection"
    assert len(data["features"]) == 1

    feature = data["features"][0]
    assert feature["geometry"]["type"] == "MultiLineString"
    props = feature["properties"]
    assert props["name"] == "Test Creek"
    assert props["feature_type"] == "Stream/River"
    assert props["stream_order"] == 4


@pytest.mark.django_db
def test_flowlines_geojson_renders_named_and_canals_skips_unnamed_capillaries(auth_client):
    """Scale guard (50-02): the map serves significant flowlines only —
    every canal + every named natural waterway — while unnamed first-order
    capillaries (the bulk of the real 3DHP upper-watershed data) are dropped
    so the 30 MB full payload doesn't sink the map."""
    FlowlineFactory(name="Merced River", feature_type="Channel Line")   # named river -> rendered
    FlowlineFactory(name="", feature_type="Canal")                       # unnamed canal -> rendered
    FlowlineFactory(name="", feature_type="Channel Line")                # unnamed capillary -> dropped
    resp = auth_client.get(reverse("geography:flowlines_geojson"))
    assert resp.status_code == 200

    data = json.loads(resp.content.decode())
    # 2 of the 3 are significant; the unnamed natural capillary is excluded.
    assert len(data["features"]) == 2
    types = sorted(f["properties"]["feature_type"] for f in data["features"])
    assert types == ["Canal", "Channel Line"]
    names = {f["properties"]["name"] for f in data["features"]}
    assert "Merced River" in names


@pytest.mark.django_db
def test_flowlines_geojson_trims_precision_and_preserves_geometry(auth_client):
    """Coordinates are rounded to <=6 decimals (sub-pixel, payload-halving) and the
    geometry is otherwise unchanged: every returned coordinate equals the source
    coordinate rounded to 6 places."""
    cache.clear()  # avoid a stale cached body from another test
    hi = MultiLineString(
        LineString((-120.12345678, 37.87654321), (-120.22222222, 37.33333333))
    )
    FlowlineFactory(name="Precise River", feature_type="Channel Line",
                    stream_order=3, geometry=hi)
    resp = auth_client.get(reverse("geography:flowlines_geojson"))
    assert resp.status_code == 200

    coords = json.loads(resp.content.decode())["features"][0]["geometry"]["coordinates"]
    assert _max_decimals(coords) <= 6
    # geometry preserved within rounding: returned == source rounded to 6
    returned = coords[0]  # first line of the MultiLineString
    expected = [[round(-120.12345678, 6), round(37.87654321, 6)],
                [round(-120.22222222, 6), round(37.33333333, 6)]]
    assert returned == expected


@pytest.mark.django_db
def test_flowlines_geojson_is_revalidated_and_an_unchanged_layer_costs_a_304(auth_client):
    """The browser keeps the layer but asks each time; an unchanged layer sends no body."""
    cache.clear()
    FlowlineFactory(name="Cached Creek", feature_type="Canal")
    resp = auth_client.get(reverse("geography:flowlines_geojson"))
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "public, no-cache"
    etag = resp.headers["ETag"]
    again = auth_client.get(reverse("geography:flowlines_geojson"), HTTP_IF_NONE_MATCH=etag)
    assert again.status_code == 304
