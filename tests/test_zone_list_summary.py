# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Zones list: the summary beside the map and the allocation columns.

Two groundwater zones in one water year, one with water left and one over.
The summary adds Available and Pumped across the two (both are amounts of the
same kind of water in the same year, so they add), counts the zones below
zero and the acre-feet they are short, and never prints a total of Remaining:
one zone's water left over does not cover another zone's pumping.

Every expected figure is worked out by hand from the fixture and pasted.
"""
from datetime import date
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from geography.models import Zone
from geography.views import zone_summary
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

    username = factory.Sequence(lambda n: f"zonelistuser{n}")
    email = factory.Sequence(lambda n: f"zonelistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def two_zones():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    gw = WaterTypeFactory(name="Groundwater", code="GW")
    left = ZoneFactory(name="Zone With Water Left", zone_type="management_area")
    over = ZoneFactory(name="Zone Over Allocation", zone_type="management_area")
    bare = ZoneFactory(name="Zone With Nothing", zone_type="custom")
    a = ParcelFactory(parcel_number="ZL-A", area_acres=Decimal("40.00"))
    b = ParcelFactory(parcel_number="ZL-B", area_acres=Decimal("60.00"))
    ParcelZoneFactory(parcel=a, zone=left)
    ParcelZoneFactory(parcel=b, zone=over)
    for parcel, pumped in ((a, Decimal("100.0000")), (b, Decimal("260.0000"))):
        ParcelLedgerFactory(
            parcel=parcel,
            reporting_period=period,
            source_type="meter_reading",
            effective_date=date(2026, 6, 15),
            amount_acre_feet=-pumped,
        )
    AllocationPlanFactory(zone=left, water_type=gw, reporting_period=period,
                          allocation_acre_feet=Decimal("500.0000"))
    AllocationPlanFactory(zone=over, water_type=gw, reporting_period=period,
                          allocation_acre_feet=Decimal("200.0000"))
    return {"period": period, "left": left, "over": over, "bare": bare}


def test_the_summary_adds_one_kind_of_water_and_counts_zones_below_zero(two_zones):
    summary, per_row = zone_summary(Zone.objects.order_by("name"), two_zones["period"])
    assert summary["count"] == 3
    assert summary["use_areas"] == 2
    assert summary["acres"] == Decimal("100.00")
    [groundwater] = summary["kinds"]
    assert groundwater["name"] == "Groundwater"
    assert groundwater["available"] == Decimal("700.0000")
    assert groundwater["used"] == Decimal("360.0000")
    assert groundwater["short"] == 1
    assert groundwater["short_af"] == Decimal("60.00")
    assert groundwater["left"] == 1
    assert "remaining" not in groundwater
    assert summary["no_allocation"] == 1
    assert summary["no_use_areas"] == 1
    [over_row] = per_row[two_zones["over"].pk]["budgets"]
    assert over_row["remaining"] == Decimal("-60.0000")
    assert per_row[two_zones["left"].pk]["acres"] == Decimal("40.00")


def test_the_page_and_its_filter_swap_carry_the_summary(two_zones):
    client = Client()
    client.force_login(UserFactory())
    period = two_zones["period"].pk
    page = client.get(f"/map/zones/?period={period}")
    assert page.status_code == 200
    body = page.content.decode()
    assert 'id="zone-summary"' in body
    # not wording: figures the table and the panel print.
    assert "&minus;60.00" in body
    assert "1 zone, 60.00 AF" in body
    # Remaining is never totalled: 400.00 less 60.00.
    assert "340.00" not in body

    swap = client.get(
        f"/map/zones/?period={period}&zone_type=custom", HTTP_HX_REQUEST="true"
    )
    assert swap.status_code == 200
    swapped = swap.content.decode()
    assert 'id="zone-summary" hx-swap-oob="true"' in swapped
    assert swap.context["summary"]["count"] == 1
    assert swap.context["summary"]["kinds"] == []
