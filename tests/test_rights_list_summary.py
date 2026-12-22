# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Water rights list: the summary above it and the added columns.

Two rights in one water year. Right A has one point of diversion with two
records of 120 AF and 80 AF; Right B has no point of diversion. Worked out by
hand: diverted 200.00 from 2 records, 1 of 2 rights with records, 1 right
with no point of diversion. The list states diverted beside face value and
prints no figure against it.
"""
from datetime import date
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from surface.models import WaterRight
from surface.views import rights_summary
from tests.factories import (
    DiversionRecordFactory,
    PointOfDiversionFactory,
    ReportingPeriodFactory,
    WaterRightFactory,
)

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"rightslistuser{n}")
    email = factory.Sequence(lambda n: f"rightslistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def two_rights():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    a = WaterRightFactory(right_id="RL-A", face_value_acre_feet=Decimal("150.0000"))
    b = WaterRightFactory(right_id="RL-B")
    pod = PointOfDiversionFactory(water_right=a)
    for month, af in ((date(2026, 5, 1), "120.0000"), (date(2026, 6, 1), "80.0000")):
        DiversionRecordFactory(point_of_diversion=pod, reporting_period=period, month=month,
                               volume_acre_feet=Decimal(af))
    return {"period": period, "a": a, "b": b}


def test_the_summary_counts_the_years_diversions(two_rights):
    summary, per_row = rights_summary(WaterRight.objects.all(), two_rights["period"])
    assert summary["count"] == 2
    assert summary["pods"] == 1
    assert summary["diverted"] == Decimal("200.0000")
    assert summary["records"] == 2
    assert summary["with_records"] == 1
    assert summary["no_pod"] == 1
    assert summary["no_records"] == 1
    assert per_row[two_rights["a"].pk]["diverted"] == Decimal("200.0000")
    assert per_row[two_rights["b"].pk]["pods"] == 0


def test_the_list_sets_diverted_beside_face_value_and_no_more(two_rights):
    client = Client()
    client.force_login(UserFactory())
    response = client.get(f"/surface/rights/?period={two_rights['period'].pk}")
    assert response.status_code == 200
    body = response.content.decode()
    # not wording: figures the table prints. 200.00 diverted against a 150.00
    # face value: the 50.00 difference is not printed on the list.
    assert "150.00" in body and "200.00" in body
    assert "50.00" not in body.replace("150.00", "")
    swap = client.get(
        f"/surface/rights/?period={two_rights['period'].pk}&q=RL-B", HTTP_HX_REQUEST="true"
    )
    assert 'id="rights-summary" hx-swap-oob="true"' in swap.content.decode()
    assert swap.context["summary"]["count"] == 1
