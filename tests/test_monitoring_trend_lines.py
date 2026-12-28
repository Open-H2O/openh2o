# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each trend line on the Monitoring pages draws ten readings of one measurement.

The Monitoring dashboard and the stations list draw a small line for each station from its
newest readings, and a tooltip names the latest value. A station can record several
measurements (stage in feet, flow in CFS, rain in inches); a line that joins them shows
nothing real. Each line takes one measurement: the one the map's popup shows for the
station (newest, then lowest statistic, then lowest parameter code). The database returns
at most ten readings of each measurement, so the rows read do not grow with the readings
stored. Rejected readings are not drawn.

Expected lines are worked by hand from the pages' own drawing (120 by 40, points from
x = 0 to 119, y = 38 for the lowest value and 4 for the highest). Three readings 1, 2, 3,
oldest first: "0.0,38.0 59.5,21.0 119.0,4.0".
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.gis.geos import Point
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.models import User
from datasync.models import DataRecordStaging, DataSource, MonitoredStation

pytestmark = pytest.mark.django_db

NOW = timezone.now().replace(minute=0, second=0, microsecond=0)
ONE_TWO_THREE = "0.0,38.0 59.5,21.0 119.0,4.0"
PAGES = ("datasync:monitoring_dashboard", "datasync:station_list")


@pytest.fixture
def usgs():
    return DataSource.objects.create(code="usgs", name="USGS", is_active=True)


def _station(source, number):
    return MonitoredStation.objects.create(
        data_source=source, external_station_id=f"TREND-{number}",
        station_name=f"Trend {number}", location=Point(-120.5, 37.3), is_active=True,
        last_data_at=NOW,
    )


def _reading(station, code, value, hours_ago, *, unit, statistic="", status="published"):
    return DataRecordStaging.objects.create(
        data_source=station.data_source, station=station, raw_data={},
        observation_date=NOW - timedelta(hours=hours_ago), parameter_code=code,
        statistic=statistic, value=Decimal(value), unit=unit, status=status, published_at=NOW,
    )


def _client():
    user = User.objects.create(username="trend", email="trend@example.com", is_active=True)
    client = Client()
    client.force_login(user)
    return client


def _rows(page, client):
    """The page's row for each station, by external id, and the reading queries it ran."""
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse(page))
    assert response.status_code == 200
    key = "station_list" if page == "datasync:monitoring_dashboard" else "enriched_stations"
    rows = {row["station"].external_station_id: row for row in response.context[key]}
    readings = [q["sql"] for q in queries if 'FROM "datasync_datarecordstaging"' in q["sql"]]
    return rows, readings


def _map_reading(client):
    features = client.get(reverse("datasync:stations_freshness_geojson")).json()["features"]
    return {
        f["properties"]["external_station_id"]: (f["properties"]["latest_value"],
                                                 f["properties"]["latest_unit"])
        for f in features
    }


@pytest.mark.parametrize("page", PAGES)
def test_a_station_with_200_readings_reads_at_most_ten_of_each_measurement(usgs, page):
    """200 stage readings and 30 flow readings: the query returns 10 of each, 20 rows."""
    station = _station(usgs, 1)
    for hour in range(200):
        _reading(station, "00065", "3", hour, unit="ft")
    for hour in range(30):
        _reading(station, "00060", "100", hour, unit="cfs")

    _rows_by_id, readings = _rows(page, _client())

    trend = [sql for sql in readings if "COUNT(" not in sql.upper()]
    assert len(trend) == 1
    with connection.cursor() as cursor:
        cursor.execute(trend[0])
        assert len(cursor.fetchall()) == 20


@pytest.mark.parametrize("page", PAGES)
def test_stage_and_flow_at_the_same_times_draw_one_line(usgs, page):
    """Flow 00060 and stage 00065 recorded at the same three times. The lower parameter code,
    flow, is the map's measurement: the line is flow's 1, 2, 3 and the tooltip flow's 3 CFS.
    Stage reads 40, 50, 60 and would bend the line if mixed in."""
    station = _station(usgs, 2)
    for hours_ago, flow, stage in ((2, "1", "40"), (1, "2", "50"), (0, "3", "60")):
        _reading(station, "00060", flow, hours_ago, unit="cfs")
        _reading(station, "00065", stage, hours_ago, unit="ft")
    client = _client()

    rows, _ = _rows(page, client)

    row = rows["TREND-2"]
    assert row["sparkline_points"] == ONE_TWO_THREE
    assert row["latest_tooltip"] == "Latest: 3.00 cfs"  # not wording: a value and its unit
    assert _map_reading(client)["TREND-2"] == (3.0, "cfs")


@pytest.mark.parametrize("page", PAGES)
def test_the_measurement_with_the_newest_reading_is_drawn(usgs, page):
    """Rain was last recorded a day ago, stage an hour ago: the line is stage's, as the map's."""
    station = _station(usgs, 3)
    for hours_ago, rain in ((30, "4.65"), (27, "4.70"), (24, "4.80")):
        _reading(station, "00045", rain, hours_ago, unit="in")
    for hours_ago, stage in ((3, "1"), (2, "2"), (1, "3")):
        _reading(station, "00065", stage, hours_ago, unit="ft")
    client = _client()

    rows, _ = _rows(page, client)

    assert rows["TREND-3"]["sparkline_points"] == ONE_TWO_THREE
    assert rows["TREND-3"]["latest_tooltip"] == "Latest: 3.00 ft"  # not wording: a value and its unit
    assert _map_reading(client)["TREND-3"] == (3.0, "ft")


@pytest.mark.parametrize("page", PAGES)
def test_a_rejected_reading_is_not_drawn(usgs, page):
    """The newest stage reading, 900, was rejected: the line is 1, 2, 3 and the tooltip 3 ft."""
    station = _station(usgs, 4)
    for hours_ago, stage in ((3, "1"), (2, "2"), (1, "3")):
        _reading(station, "00065", stage, hours_ago, unit="ft")
    _reading(station, "00065", "900", 0, unit="ft", status="rejected")

    rows, _ = _rows(page, _client())

    assert rows["TREND-4"]["sparkline_points"] == ONE_TWO_THREE
    assert rows["TREND-4"]["latest_tooltip"] == "Latest: 3.00 ft"  # not wording: a value and its unit


@pytest.mark.parametrize("page", PAGES)
def test_one_reading_draws_no_line_and_none_says_so(usgs, page):
    one = _station(usgs, 5)
    _reading(one, "00065", "7", 0, unit="ft")
    _station(usgs, 6)

    rows, _ = _rows(page, _client())

    assert rows["TREND-5"]["sparkline_points"] is None
    assert rows["TREND-5"]["latest_tooltip"] == "Latest: 7.00 ft"  # not wording: a value and its unit
    assert rows["TREND-6"]["sparkline_points"] is None
    assert rows["TREND-6"]["latest_tooltip"] is None
    if page == "datasync:station_list":
        assert (rows["TREND-5"]["reading_count"], rows["TREND-6"]["reading_count"]) == (1, 0)
