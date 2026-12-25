# SPDX-License-Identifier: AGPL-3.0-or-later
"""The station map's points answer quickly when a site holds many readings.

The request used to join every reading to the stations table. PostgreSQL expects one row from
the "not replaced" half of ``current()``, so it compared every reading with every station: 6.7
seconds for 98,874 readings and 335 stations. The stations are already in hand, so the
readings are now filtered by their ids, and only the newest reading of each station is read.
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

WHEN = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)


def _station(source, number):
    return MonitoredStation.objects.create(
        data_source=source, external_station_id=f"SPEED-{number}", station_name=f"Speed {number}",
        location=Point(-120.5, 37.3), is_active=True,
    )


def _reading(station, code, value, when=WHEN, statistic=""):
    return DataRecordStaging.objects.create(
        data_source=station.data_source, station=station, raw_data={}, observation_date=when,
        parameter_code=code, statistic=statistic, value=Decimal(value), unit="u",
        status="published", published_at=WHEN,
    )


def _points():
    user = User.objects.create(username="speed", email="speed@example.com", is_active=True)
    client = Client()
    client.force_login(user)
    with CaptureQueriesContext(connection) as queries:
        features = client.get(reverse("datasync:stations_freshness_geojson")).json()["features"]
    readings = [q["sql"] for q in queries if 'FROM "datasync_datarecordstaging"' in q["sql"]]
    return {f["properties"]["external_station_id"]: f["properties"] for f in features}, readings


def test_the_reading_queries_do_not_join_the_stations_table():
    source = DataSource.objects.create(code="cdec", name="CDEC", is_active=True)
    _reading(_station(source, 1), "20", "5")

    points, readings = _points()

    assert points["SPEED-1"]["latest_value"] == 5.0
    assert len(readings) == 2
    assert [sql for sql in readings if "datasync_monitoredstation" in sql] == []


def test_only_the_newest_reading_of_each_station_is_read():
    source = DataSource.objects.create(code="cdec", name="CDEC", is_active=True)
    first, second = _station(source, 1), _station(source, 2)
    for days, value in ((0, "7"), (1, "8"), (2, "9")):
        _reading(first, "20", value, WHEN - timedelta(days=days))
    _reading(second, "20", "3", WHEN - timedelta(days=4))

    points, readings = _points()

    assert points["SPEED-1"]["latest_value"] == 7.0
    assert points["SPEED-2"]["latest_value"] == 3.0
    (latest,) = [sql for sql in readings if "COUNT(" not in sql]
    with connection.cursor() as cursor:
        cursor.execute(latest)
        assert len(cursor.fetchall()) == 2


def test_two_measurements_at_one_moment_always_give_the_same_one():
    """The lowest parameter code, whichever was stored first."""
    source = DataSource.objects.create(code="cdec", name="CDEC", is_active=True)
    first, second = _station(source, 1), _station(source, 2)
    _reading(first, "1", "12.21")
    _reading(first, "20", "88")
    _reading(second, "20", "23")
    _reading(second, "1", "4.86")

    points, _ = _points()

    assert points["SPEED-1"]["latest_value"] == 12.21
    assert points["SPEED-2"]["latest_value"] == 4.86
