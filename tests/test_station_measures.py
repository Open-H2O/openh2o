# SPDX-License-Identifier: AGPL-3.0-or-later
"""A monitoring station is drawn by what it measures (datasync/measures.py).

The parameter sets below are the ones the Merced demonstration's stations carry,
read from the local database on 2026-12-23, one row per distinct set.
"""

import json

import pytest
from django.contrib.gis.geos import Point
from django.test import Client
from django.urls import reverse

from datasync.measures import GROUNDWATER, SURFACE, WEATHER, station_measures
from tests.factories import MonitoredStationFactory
from tests.test_map_legend import UserFactory


@pytest.mark.parametrize(
    "source,parameters,expected",
    [
        ("cdec", ["1"], SURFACE),                           # river stage
        ("cdec", ["1", "20"], SURFACE),                     # stage and flow
        ("cdec", ["1", "2", "20"], SURFACE),                # a river gage that also records rain
        ("cdec", ["15", "2", "23", "6", "76"], SURFACE),    # a reservoir
        ("cdec", ["2"], WEATHER),                           # rain only
        ("dwr_sgma", ["gw_level"], GROUNDWATER),
        ("dwr_wdl", ["gw_level"], GROUNDWATER),
        ("usgs", ["62610", "72019", "72020"], GROUNDWATER),
        ("usgs", ["00010", "00060", "00065"], SURFACE),     # temperature, discharge, gage height
        ("noaa", ["PRCP", "SNOW", "TMAX", "TMIN"], WEATHER),
        ("cimis", ["day-asce-eto", "day-precip"], WEATHER),
        ("manual", [], SURFACE),                            # unknown: the plain triangle
        ("manual", None, SURFACE),
    ],
)
def test_station_measures(source, parameters, expected):
    assert station_measures(source, parameters) == expected


@pytest.mark.django_db
def test_the_stations_geojson_says_what_each_station_measures():
    MonitoredStationFactory(
        external_station_id="GW-1",
        location=Point(-120.4, 37.3, srid=4326),
        parameters=["gw_level"],
    )
    client = Client()
    client.force_login(UserFactory())
    data = json.loads(client.get(reverse("datasync:stations_geojson")).content)
    measures = {f["properties"]["external_station_id"]: f["properties"]["measures"] for f in data["features"]}
    assert measures["GW-1"] == GROUNDWATER


@pytest.mark.django_db
def test_the_freshness_geojson_says_what_each_station_measures():
    """The Monitoring Stations map colours by freshness and keeps each station's shape."""
    MonitoredStationFactory(
        external_station_id="WX-1",
        location=Point(-120.4, 37.3, srid=4326),
        parameters=["2"],
    )
    client = Client()
    client.force_login(UserFactory())
    data = json.loads(client.get(reverse("datasync:stations_freshness_geojson")).content)
    measures = {f["properties"]["external_station_id"]: f["properties"]["measures"] for f in data["features"]}
    assert measures["WX-1"] == WEATHER
