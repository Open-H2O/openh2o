# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Recharge sites list: the summary beside the map and the added columns.

Two sites, water year Oct 1, 2025 to Sep 30, 2026. Basin A has events of
60 AF (Feb 2026) and 40 AF (Mar 2026), and one of 999 AF before the year
(Aug 2025). Basin B has no event. Worked out by hand: recharged 100.00 from
2 events, 1 of 2 sites with events; Basin A's last event Mar 1, 2026.
"""
from datetime import date
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client

from recharge.models import RechargeSite
from recharge.views import recharge_summary
from tests.factories import RechargeEventFactory, RechargeSiteFactory, ReportingPeriodFactory

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"rechargelistuser{n}")
    email = factory.Sequence(lambda n: f"rechargelistuser{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def two_sites():
    period = ReportingPeriodFactory(
        name="WY 2025-2026", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30)
    )
    a = RechargeSiteFactory(name="Basin A")
    b = RechargeSiteFactory(name="Basin B")
    for day, af in ((date(2025, 8, 1), "999.0000"), (date(2026, 2, 1), "60.0000"),
                    (date(2026, 3, 1), "40.0000")):
        RechargeEventFactory(recharge_site=a, start_date=day, volume_acre_feet=Decimal(af))
    return {"period": period, "a": a, "b": b}


def test_the_summary_counts_the_years_events(two_sites):
    summary, per_row = recharge_summary(RechargeSite.objects.all(), two_sites["period"])
    assert summary["count"] == 2
    assert summary["recharged"] == Decimal("100.0000")
    assert summary["events"] == 2
    assert summary["with_events"] == 1
    assert summary["no_events"] == 1
    assert per_row[two_sites["a"].pk]["last"] == date(2026, 3, 1)
    assert per_row[two_sites["b"].pk]["recharged"] == Decimal("0")


def test_the_filter_swap_carries_the_summary(two_sites):
    client = Client()
    client.force_login(UserFactory())
    period = two_sites["period"].pk
    page = client.get(f"/recharge/?period={period}")
    assert page.status_code == 200
    # not wording: an element id and a figure the page prints.
    assert 'id="recharge-summary"' in page.content.decode() and "100.00" in page.content.decode()
    swap = client.get(f"/recharge/?period={period}&q=Basin B", HTTP_HX_REQUEST="true")
    assert 'id="recharge-summary" hx-swap-oob="true"' in swap.content.decode()
    assert swap.context["summary"]["count"] == 1
