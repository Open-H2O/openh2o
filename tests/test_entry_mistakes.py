# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typing mistakes a person makes entering records, and what the entry forms do with them.

* A ledger amount with the wrong sign for its source type is refused with an
  error beside the amount, never with a page that says nothing.
* A meter reading entered late, between two others, leaves the later reading
  figured from it, so the months add up to what the meter moved.
* A second reading for one meter on one day is refused, so a slip entered twice
  counts once.
"""
import datetime as dt
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import Client
from django.urls import reverse

from measurements.models import MeterReading
from parcels.models import ParcelLedger
from tests.factories import ParcelFactory
from tests import ledger_districts
from tests.test_current_records import meter_field

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    user = get_user_model().objects.create_user(username="entry-clerk", password="pw-entry-12345")
    c = Client()
    c.force_login(user)
    return c


@pytest.fixture
def well():
    ledger_districts.seed_reference()
    field, _ = meter_field("F", -120.55, [(dt.date(2025, 6, 30), "1000")])
    return field.wellirrigatedparcel_set.first().well


def _read(client, well, day, value):
    return client.post(
        reverse("wells:meter_reading_add", kwargs={"pk": well.pk}),
        {"reading_date": day, "current_value": value},
    )


def _pumped():
    return MeterReading.objects.current().filter(
        reading_date__date__gt=dt.date(2025, 6, 30)
    ).aggregate(total=Sum("calculated_volume"))["total"]


@pytest.mark.parametrize(
    "source, amount",
    [("meter_reading", "12.5"), ("surface_diversion", "12.5"), ("recharge", "-12.5"), ("allocation", "-12.5")],
)
def test_a_wrong_sign_is_refused_beside_the_amount(client, source, amount):
    parcel = ParcelFactory()
    response = client.post(
        reverse("accounting:ledger_create"),
        {
            "parcel": parcel.pk, "transaction_date": "2025-07-31", "effective_date": "2025-07-31",
            "amount_acre_feet": amount, "source_type": source, "description": "",
        },
    )
    assert ParcelLedger.objects.count() == 0
    errors = response.context["form"].errors
    assert list(errors) == ["amount_acre_feet"]
    assert errors["amount_acre_feet"][0] in response.content.decode()


def test_a_late_reading_does_not_count_the_same_water_twice(client, well):
    assert _read(client, well, "2025-08-31", "1080").status_code == 302
    assert _read(client, well, "2025-07-31", "1050").status_code == 302
    assert _pumped() == D("80")
    august = MeterReading.objects.current().get(reading_date__date=dt.date(2025, 8, 31))
    assert (august.previous_value, august.calculated_volume) == (D("1050"), D("30"))


def test_a_late_reading_above_the_next_one_is_refused(client, well):
    _read(client, well, "2025-08-31", "1080")
    response = _read(client, well, "2025-07-31", "1500")
    assert list(response.context["reading_form"].errors) == ["current_value"]
    assert _pumped() == D("80")


def test_a_second_reading_on_one_day_is_refused(client, well):
    _read(client, well, "2025-07-31", "1050")
    response = _read(client, well, "2025-07-31", "1050")
    assert list(response.context["reading_form"].errors) == ["reading_date"]
    assert _pumped() == D("50")
