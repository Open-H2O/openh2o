# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Wells list: the summary beside the map and the added columns.

Two wells in one water year. Well A has a current acre-feet meter with two
reads in the year, of 40 AF and 25.5 AF, one read before the year of 99 AF,
and serves one use area. Well B has no meter, no depth and serves nothing.
Worked out by hand: metered 65.50 AF from 2 readings on 1 well of 1 metered;
one well without a meter, one with no depth, one serving no use area.
"""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from measurements.models import Meter, MeterReading
from tests.factories import ParcelFactory, ReportingPeriodFactory, WellFactory
from wells.models import Well, WellIrrigatedParcel, WellMeter, WellType
from wells.views import wells_summary

pytestmark = pytest.mark.django_db
PACIFIC = ZoneInfo("America/Los_Angeles")


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"wellslistuser{n}")
    email = factory.Sequence(lambda n: f"wellslistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def two_wells():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    a = WellFactory(name="Metered well", depth_ft=Decimal("300.00"))
    b = WellFactory(name="Bare well", depth_ft=None)
    meter = Meter.objects.create(serial_number="ZL-MTR-1", unit="acre_feet")
    WellMeter.objects.create(well=a, meter=meter, is_current=True)
    WellIrrigatedParcel.objects.create(well=a, parcel=ParcelFactory(parcel_number="WL-A"))
    for when, volume, value in (
        (datetime(2025, 9, 15, 12, tzinfo=PACIFIC), "99.0000", "99.0000"),
        (datetime(2026, 3, 1, 12, tzinfo=PACIFIC), "40.0000", "139.0000"),
        (datetime(2026, 7, 1, 12, tzinfo=PACIFIC), "25.5000", "164.5000"),
    ):
        MeterReading.objects.create(
            meter=meter, reading_date=when, current_value=Decimal(value),
            calculated_volume=Decimal(volume),
        )
    return {"period": period, "a": a, "b": b}


def test_the_summary_counts_metered_pumping_in_the_year(two_wells):
    summary, per_row = wells_summary(Well.objects.all(), two_wells["period"])
    assert summary["count"] == 2
    assert summary["metered"] == 1 and summary["unmetered"] == 1
    assert summary["metered_af"] == Decimal("65.5000")
    assert summary["read_count"] == 2
    assert per_row[two_wells["a"].pk]["metered_af"] == Decimal("65.5000")
    assert per_row[two_wells["a"].pk]["use_areas"] == 1
    assert per_row[two_wells["b"].pk]["metered_af"] is None


def test_the_filter_swap_carries_the_summary(two_wells):
    client = Client()
    client.force_login(UserFactory())
    page = client.get(f"/wells/?period={two_wells['period'].pk}")
    assert page.status_code == 200
    body = page.content.decode()
    # not wording: an element id and a figure the page prints.
    assert 'id="wells-summary"' in body and "65.50" in body
    swap = client.get(
        f"/wells/?period={two_wells['period'].pk}&q=Bare", HTTP_HX_REQUEST="true"
    )
    assert 'id="wells-summary" hx-swap-oob="true"' in swap.content.decode()
    assert swap.context["summary"]["count"] == 1


def test_every_well_type_is_counted_zeros_included(two_wells):
    """A type no well has is listed at 0, on the page and under a search."""
    WellType.objects.create(name="Unused type")
    names = set(WellType.objects.values_list("name", flat=True))
    summary, _ = wells_summary(Well.objects.all(), None)
    counts = dict(summary["types"])
    assert set(counts) == names
    assert counts["Unused type"] == 0 and sum(counts.values()) == 2

    Well.objects.filter(pk=two_wells["b"].pk).update(well_type=None)
    counts = dict(wells_summary(Well.objects.all(), None)[0]["types"])
    assert counts["No type"] == 1 and set(counts) == names | {"No type"}

    client = Client()
    client.force_login(UserFactory())
    swap = client.get("/wells/?q=Metered", HTTP_HX_REQUEST="true")
    assert dict(swap.context["summary"]["types"])["Unused type"] == 0
    assert "Unused type" in swap.content.decode()
