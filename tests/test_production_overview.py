# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Production page's chart and summary, and the one unit its figures read in.

A year of groundwater reported in MG: January 2 MG, February 3.5 MG, March
1.25 MG, nothing else. Worked out by hand: 6.75 MG produced or purchased,
3 months reported of 12, highest February 3.50 MG, lowest March 1.25 MG, three
bars. The table's total reads 6.75 MG, never 6,750,000 gal beside months in MG.
"""
from decimal import Decimal

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client
from django.urls import reverse

from drinking.models import SystemProduction
from tests.factories import WaterSystemFactory

pytestmark = pytest.mark.django_db


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"productionview{n}")
    email = factory.Sequence(lambda n: f"productionview{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def auth_client(db):
    client = Client()
    client.force_login(UserFactory())
    return client


@pytest.fixture
def mg_year():
    system = WaterSystemFactory()
    for month, mg in ((1, "2"), (2, "3.5"), (3, "1.25")):
        SystemProduction.objects.create(
            system=system, year=2022, month=month, type_code="GW",
            volume_as_reported=Decimal(mg), unit_as_reported="MG", provenance="typed",
        )
    return system


def test_the_summary_and_the_chart_read_the_year(auth_client, mg_year):
    response = auth_client.get(reverse("drinking:production") + "?year=2022")
    overview = response.context["overview"]
    assert overview["supply"] == "6.75 MG"
    assert overview["months_reported"] == 3
    assert overview["peak"] == {"month": "February", "total": "3.50 MG"}
    assert overview["low"] == {"month": "March", "total": "1.25 MG"}
    assert len(overview["chart"]["bars"]) == 3


def test_the_table_total_reads_in_the_reported_unit(auth_client, mg_year):
    body = auth_client.get(reverse("drinking:production") + "?year=2022").content.decode()
    assert "6.75 MG" in body
    assert "6,750,000 gal" not in body
