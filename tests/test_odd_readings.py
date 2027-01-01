# SPDX-License-Identifier: AGPL-3.0-or-later
"""A meter reading that looks wrong is asked about before it is saved.

The expected figures are worked by hand. A well rated 950 gpm can pump
950 x 1,440 x 31 = 42,408,000 gallons in 31 days, which is 130.1 AF.
"""
import datetime as dt
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from measurements import readings
from measurements.models import Meter, MeterReading
from tests.factories import WellFactory
from wells.forms import MeterReadingForm
from wells.models import WellMeter

pytestmark = pytest.mark.django_db

TODAY = dt.date(2026, 12, 1)


def _history(*pairs, meter_type="totalizer"):
    history = readings.History(meter_type)
    for day, value in pairs:
        history.add(day, Decimal(value))
    return history


def _judge(value, history, *, unit="acre_feet", capacity=950, day=dt.date(2026, 7, 31), **kwargs):
    return readings.judge(
        unit, day, Decimal(value), history,
        capacity_gpm=Decimal(capacity) if capacity else None, today=TODAY, **kwargs,
    )


# -- the rule ---------------------------------------------------------------------------------


def test_more_than_the_well_can_pump_in_the_days_between_is_odd():
    before = _history((dt.date(2026, 6, 30), "1000"))
    high = _judge("1166.8", before)
    assert (high.volume, high.refusal) == (Decimal("166.8"), None)
    assert all(figure in high.odd for figure in ("166.8 AF", "31 days", "950 gpm", "reading: 1,130 "))
    assert _judge("1120", before).odd == ""


@pytest.mark.parametrize("unit, before, typed, highest", [
    ("acre_feet", "1000", "1166.8", "1,130"),  # 1,000 + 130.145
    ("gallons", "0", "43000000", "42,408,000"),  # 950 x 1,440 x 31
    ("acre_feet", "1000", "1200", "1,004.19"),  # one day: 4.198 AF
])
def test_the_reading_the_message_gives_is_accepted(unit, before, typed, highest):
    day = dt.date(2026, 7, 31) if highest != "1,004.19" else dt.date(2026, 7, 1)
    history = _history((dt.date(2026, 6, 30), before))
    odd = _judge(typed, history, unit=unit, day=day).odd
    assert f"Highest likely reading: {highest} (950 gpm)" in odd
    assert _judge(highest.replace(",", ""), history, unit=unit, day=day).odd == ""


def test_an_extra_digit_is_odd_and_the_reading_meant_is_not():
    before = _history((dt.date(2026, 6, 30), "40700"))
    assert _judge("407801", before).odd
    assert _judge("40780", before).odd == ""


def test_gallons_are_compared_as_acre_feet():
    before = _history((dt.date(2026, 6, 30), "0"))
    assert _judge("43000000", before, unit="gallons").odd
    assert _judge("42000000", before, unit="gallons").odd == ""


def test_without_a_capacity_three_times_the_highest_daily_average_is_odd():
    # Three averages: 31 AF in 31 days, 31 in 31 and 62 in 31. The highest is 2 AF a day.
    months = (
        (dt.date(2026, 3, 31), "0"), (dt.date(2026, 5, 1), "31"),
        (dt.date(2026, 6, 1), "62"), (dt.date(2026, 7, 2), "124"),
    )
    day = dt.date(2026, 8, 2)
    before = _history(*months)
    assert _judge("324", before, capacity=None, day=day).odd  # 200 AF, 6.5 a day
    assert _judge("304", before, capacity=None, day=day).odd == ""  # 180 AF, 5.8 a day
    # Two averages are not enough to ask about anything.
    assert _judge("9999", _history(*months[:3]), capacity=None, day=day).odd == ""
    # With a capacity the three times rule is not used.
    assert _judge("230", before, capacity=950, day=day).odd == ""


def test_a_first_reading_and_a_rate_are_never_odd():
    assert _judge("999999", _history()).odd == ""
    rate = _history((dt.date(2026, 6, 30), "1"), meter_type="flow")
    assert _judge("999999", rate, unit="cfs").odd == ""


def test_the_refusals():
    before = _history((dt.date(2026, 6, 30), "1000"))
    assert _judge("1100", before, day=dt.date(2031, 8, 31)).refusal[0] == "date"
    assert "1,000.00" in _judge("900", before).refusal[1]
    assert "1,050.00" in _judge("1100", before, next_value=Decimal("1050")).refusal[1]
    assert _judge("200001000", before).refusal[0] == "value"  # past what a volume holds


# -- the same figures the correction path stores ------------------------------------------------


def _metered_well(*monthly, capacity="950", unit="acre_feet", serial="SN-1"):
    well = WellFactory(capacity_gpm=Decimal(capacity) if capacity else None)
    meter = Meter.objects.create(serial_number=serial, unit=unit)
    WellMeter.objects.create(well=well, meter=meter)
    previous = None
    for day, value in monthly:
        MeterReading.objects.create(
            meter=meter, current_value=Decimal(value), previous_value=previous,
            calculated_volume=None if previous is None else Decimal(value) - previous,
            reading_date=timezone.make_aware(dt.datetime.combine(day, dt.time(12))),
        )
        previous = Decimal(value)
    return well, meter


@pytest.mark.parametrize("meter_type", ["totalizer", "flow"])
@pytest.mark.parametrize("value", ["130.5", "90"])
def test_volume_of_agrees_with_the_refiguring_of_the_next_reading(meter_type, value):
    from core.corrections import refigure_next_reading

    _well, meter = _metered_well((dt.date(2026, 6, 30), "100"), (dt.date(2026, 7, 31), value))
    Meter.objects.filter(pk=meter.pk).update(meter_type=meter_type)
    first = MeterReading.objects.select_related("meter").order_by("reading_date").first()
    refigure_next_reading(first)
    stored = MeterReading.objects.order_by("reading_date").last().calculated_volume
    assert readings.volume_of(meter_type, Decimal(value), Decimal("100")) == stored


# -- the well page ----------------------------------------------------------------------------


@pytest.fixture
def client():
    user = get_user_model().objects.create_user(username="odd-reader", password="pw-odd-12345")
    found = Client()
    found.force_login(user)
    return found


def _post(client, well, **data):
    return client.post(reverse("wells:meter_reading_add", args=[well.pk]), data)


def test_the_form_asks_about_an_odd_reading_and_the_box_saves_it(client):
    well, _meter = _metered_well((dt.date(2026, 6, 30), "1000"))
    data = {"reading_date": "2026-07-31", "current_value": "1166.8"}

    response = _post(client, well, **data)
    page = response.content.decode()
    key = response.context["reading_form"].odd_key
    assert MeterReading.objects.count() == 1
    assert "reading: 1,130 " in page and 'name="accept_odd"' in page and f'value="{key}"' in page

    # A tick made for another figure saves nothing.
    _post(client, well, reading_date="2026-07-31", current_value="11668", accept_odd=key)
    assert MeterReading.objects.count() == 1

    response = _post(client, well, **data, accept_odd=key)
    assert response.status_code == 302
    assert MeterReading.objects.order_by("reading_date").last().calculated_volume == Decimal("166.8")
    assert any("166.8 AF" in str(m) for m in get_messages(response.wsgi_request))


def test_the_form_refuses_a_date_after_today(client):
    well, _meter = _metered_well((dt.date(2026, 6, 30), "1000"))
    response = _post(client, well, reading_date="2031-08-31", current_value="1001")
    assert response.context["reading_form"].errors["reading_date"]
    assert MeterReading.objects.count() == 1


def test_the_well_page_shows_the_unit_and_the_last_reading(client):
    well, _meter = _metered_well((dt.date(2026, 6, 30), "1234"), unit="gallons")
    page = client.get(reverse("wells:detail", args=[well.pk])).content.decode()
    assert "Gallons" in page and "1,234.00" in page and "Jun 30, 2026" in page


def test_a_correction_is_not_asked_and_takes_any_date():
    well, meter = _metered_well((dt.date(2026, 6, 30), "1000"), (dt.date(2026, 7, 31), "1100"))
    last = MeterReading.objects.order_by("reading_date").last()
    for day in ("2026-07-31", "2031-07-31"):
        form = MeterReadingForm(
            {"reading_date": day, "current_value": "900000"},
            well=well, meter=meter, exclude_pk=last.pk,
        )
        assert form.is_valid(), form.errors
