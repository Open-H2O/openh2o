# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Surface diversions list: the summary beside the map and the added columns.

Three points in one water year, worked out by hand. Upstream diverts 400 AF
and returns 300 AF to the stream; Downstream re-diverts that return flow,
taking 100 AF; Idle has no record in the year and no use area. Diverted
500.00 (the re-diverted 100.00 counted at both points, shown under it),
returned to stream 300.00, net diversion 200.00, three records.
"""
from datetime import date
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from surface.models import PointOfDiversion, PointOfDiversionParcel
from surface.views import pods_summary
from tests.factories import (
    DiversionRecordFactory,
    ParcelFactory,
    PointOfDiversionFactory,
    ReportingPeriodFactory,
)

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"podlistuser{n}")
    email = factory.Sequence(lambda n: f"podlistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def three_points():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    up = PointOfDiversionFactory(name="Upstream", stream_name="River A")
    down = PointOfDiversionFactory(name="Downstream", stream_name="River A", rediverted_from=up)
    idle = PointOfDiversionFactory(name="Idle", stream_name="Canal B")
    for pod in (up, down):
        PointOfDiversionParcel.objects.create(
            point_of_diversion=pod, parcel=ParcelFactory(parcel_number=f"PL-{pod.name}")
        )
    DiversionRecordFactory(point_of_diversion=up, reporting_period=period, month=date(2026, 5, 1),
                           volume_acre_feet=Decimal("250.0000"), returned_af=Decimal("200.0000"))
    DiversionRecordFactory(point_of_diversion=up, reporting_period=period, month=date(2026, 6, 1),
                           volume_acre_feet=Decimal("150.0000"), returned_af=Decimal("100.0000"))
    DiversionRecordFactory(point_of_diversion=down, reporting_period=period, month=date(2026, 6, 1),
                           volume_acre_feet=Decimal("100.0000"), returned_af=Decimal("0"))
    return {"period": period, "up": up, "down": down, "idle": idle}


def test_net_diversion_adds_and_the_rediverted_part_is_shown(three_points):
    summary, per_row = pods_summary(PointOfDiversion.objects.all(), three_points["period"])
    assert summary["count"] == 3
    assert summary["streams"] == 2
    assert summary["diverted"] == Decimal("500.0000")
    assert summary["rediverted"] == Decimal("100.0000")
    assert summary["returned"] == Decimal("300.0000")
    assert summary["net"] == Decimal("200.0000")
    assert summary["records"] == 3
    assert summary["no_records"] == 1
    assert summary["no_use_area"] == 1
    assert per_row[three_points["up"].pk]["diverted"] == Decimal("400.0000")
    assert per_row[three_points["up"].pk]["last"] == date(2026, 6, 1)
    assert per_row[three_points["idle"].pk]["last"] is None


def test_the_filter_swap_carries_the_summary(three_points):
    client = Client()
    client.force_login(UserFactory())
    period = three_points["period"].pk
    page = client.get(f"/surface/?period={period}")
    assert page.status_code == 200
    # not wording: an element id and a figure the page prints.
    assert 'id="pods-summary"' in page.content.decode() and "200.00" in page.content.decode()
    swap = client.get(f"/surface/?period={period}&q=Idle", HTTP_HX_REQUEST="true")
    assert 'id="pods-summary" hx-swap-oob="true"' in swap.content.decode()
    assert swap.context["summary"]["count"] == 1
