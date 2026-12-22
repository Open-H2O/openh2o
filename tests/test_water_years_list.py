# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Water years list: each year's row says where the year stands.

One water year, one groundwater zone with a 500 AF allocation and two metered
pumping entries of 100 AF and 60 AF. Worked out by hand: allocated 500.00,
used (pumped) 160.00, two ledger entries, twelve months in the year, none
calculated. The list has no search box: a site has a handful of water years.
"""
from datetime import date
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from tests.factories import (
    AllocationPlanFactory,
    ParcelFactory,
    ParcelLedgerFactory,
    ParcelZoneFactory,
    ReportingPeriodFactory,
    WaterTypeFactory,
    ZoneFactory,
)

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"wateryearsuser{n}")
    email = factory.Sequence(lambda n: f"wateryearsuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def one_year():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    gw = WaterTypeFactory(name="Groundwater", code="GW")
    zone = ZoneFactory(name="Water Years GSA", zone_type="management_area")
    parcel = ParcelFactory(parcel_number="WY-A")
    ParcelZoneFactory(parcel=parcel, zone=zone)
    for day, af in ((date(2026, 5, 1), "100.0000"), (date(2026, 6, 1), "60.0000")):
        ParcelLedgerFactory(
            parcel=parcel, reporting_period=period, source_type="meter_reading",
            effective_date=day, amount_acre_feet=-Decimal(af),
        )
    AllocationPlanFactory(zone=zone, water_type=gw, reporting_period=period,
                          allocation_acre_feet=Decimal("500.0000"))
    return period


def test_each_row_carries_the_years_figures(one_year):
    client = Client()
    client.force_login(UserFactory())
    response = client.get("/accounting/reporting-periods/")
    assert response.status_code == 200
    [period] = list(response.context["page_obj"])
    row = period.row
    assert row["months_total"] == 12
    assert row["months_done"] == 0
    assert row["last_calculated"] is None
    assert row["ledger_count"] == 2
    [groundwater] = row["kinds"]
    assert groundwater["total"] == Decimal("500.0000")
    assert groundwater["used"] == Decimal("160.0000")
    body = response.content.decode()
    # not wording: figures and an element id the page prints.
    assert "500.00" in body and "160.00" in body and "0 of 12" in body
    assert 'id="filter-search"' not in body
