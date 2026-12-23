# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Monitoring stations list: the summary beside the map.

Three stations, water year Oct 1, 2025 to Sep 30, 2026. North (source One,
syncing, up to date) has readings on Feb 1 and Mar 1, 2026, and one on
Aug 1, 2025, before the year. South (source Two, syncing, dormant) has no
reading. West (source One, not syncing, dormant) has one reading on
Apr 1, 2026. Worked out by hand, for all three: 3 stations, One 2 and Two 1;
2 syncing, 1 not; 1 up to date, 2 dormant; 3 readings in the year, from 2 of
the 3 stations. With the default Syncing filter the page selects North and
South only: 2 stations, 2 readings, 1 of 2 with readings.
"""
from datetime import UTC, date, datetime
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from datasync.models import DataRecordStaging
from datasync.views import stations_summary
from tests.factories import DataSourceFactory, MonitoredStationFactory, ReportingPeriodFactory

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"stationlistuser{n}")
    email = factory.Sequence(lambda n: f"stationlistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


def _reading(station, day):
    when = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    DataRecordStaging.objects.create(
        data_source=station.data_source, station=station, raw_data={},
        observation_date=when, parameter_code="gw_level", statistic="",
        value=Decimal("1"), status="published", published_at=when,
    )


@pytest.fixture
def three_stations():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    one = DataSourceFactory(name="Source One")
    two = DataSourceFactory(name="Source Two")
    north = MonitoredStationFactory(data_source=one, station_name="North")
    south = MonitoredStationFactory(data_source=two, station_name="South")
    west = MonitoredStationFactory(data_source=one, station_name="West", is_active=False)
    for day in (date(2025, 8, 1), date(2026, 2, 1), date(2026, 3, 1)):
        _reading(north, day)
    _reading(west, date(2026, 4, 1))
    return {"period": period, "north": north, "south": south, "west": west}


def test_the_summary_counts_sources_reporting_and_the_years_readings(three_stations):
    s = three_stations
    stations = [s["north"], s["south"], s["west"]]
    health = {s["north"].pk: "fresh", s["south"].pk: "dead", s["west"].pk: "dead"}
    summary = stations_summary(stations, health, s["period"], "all")
    assert summary["count"] == 3
    assert summary["sources"] == [("Source One", 2), ("Source Two", 1)]
    assert (summary["syncing"], summary["not_syncing"]) == (2, 1)
    assert summary["show_syncing"] is True
    assert (summary["fresh"], summary["stale"], summary["dead"]) == (1, 0, 2)
    assert summary["readings"] == 3
    assert summary["with_readings"] == 2


def test_the_filter_swap_carries_the_summary(three_stations):
    client = Client()
    client.force_login(UserFactory())
    period = three_stations["period"].pk
    page = client.get(f"/datasync/stations/?period={period}")
    assert page.status_code == 200
    # not wording: an element id the page carries.
    assert 'id="stations-summary"' in page.content.decode()
    summary = page.context["summary"]
    assert (summary["count"], summary["readings"], summary["with_readings"]) == (2, 2, 1)
    assert summary["show_syncing"] is False
    swap = client.get(f"/datasync/stations/?period={period}&q=South", HTTP_HX_REQUEST="true")
    assert 'id="stations-summary" hx-swap-oob="true"' in swap.content.decode()
    assert swap.context["summary"]["count"] == 1
