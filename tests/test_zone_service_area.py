# SPDX-License-Identifier: AGPL-3.0-or-later
"""A surface water service area is a zone type of its own.

The demonstration's surface districts are surface water service areas (geography
migration 0019); the Map page names each zone type in its own row; and a zone
edited in the app shows on the map at once (the layer's cache is keyed on the
last edit).
"""

import json

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from geography.models import Zone
from tests.factories import ZoneFactory
from tests.test_map_legend import UserFactory


@pytest.fixture
def client_in(db):
    client = Client()
    client.force_login(UserFactory())
    return client


def test_surface_water_service_area_is_a_zone_type():
    assert dict(Zone.ZONE_TYPE_CHOICES)["service_area"] == "Surface water service area"
    # The import default is the first choice and stays the management area.
    assert Zone.ZONE_TYPE_CHOICES[0][0] == "management_area"


def test_a_zone_retyped_in_the_app_shows_its_new_type_on_the_next_load(client_in):
    cache.clear()
    zone = ZoneFactory(name="Westside Ditch", zone_type="custom")
    url = reverse("geography:zones_geojson")
    first = json.loads(client_in.get(url).content)
    assert [f["properties"]["zone_type"] for f in first["features"]] == ["custom"]
    zone.zone_type = "service_area"
    zone.save()
    second = json.loads(client_in.get(url).content)
    assert [f["properties"]["zone_type"] for f in second["features"]] == ["service_area"]


def test_the_map_page_gives_each_zone_type_its_own_row(client_in):
    html = client_in.get(reverse("geography:map")).content.decode()
    for layer_id, zone_type in (
        ("service-areas-outline", "service_area"),
        ("subbasins-outline", "subbasin"),
    ):
        start = html.index(f"id: '{layer_id}'")
        element = html[start : html.index("swatch:", start)]
        assert f"filter: ['==', ['get', 'zone_type'], '{zone_type}']" in element
        assert f"countFilter: {{ prop: 'zone_type', val: '{zone_type}' }}" in element
        assert "hideWhenEmpty: true" in element
    other = html[html.index("id: 'other-zones-outline'") :]
    assert "notIn: ['management_area', 'service_area', 'subbasin']" in other[: other.index("swatch:")]
