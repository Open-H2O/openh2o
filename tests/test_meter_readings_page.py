# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Meter readings page: every current meter, and the month's readings in one save.

The figures are worked by hand. Every well here is rated 950 gpm, which can pump
130.1 AF in 31 days.
"""
import datetime as dt
import re
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from measurements.models import Meter, MeterReading
from tests.factories import ParcelFactory, ReportingPeriodFactory, WellFactory
from wells.models import WellMeter

pytestmark = pytest.mark.django_db

JULY = "2026-07-31"


def _metered(name, serial, last="1000", unit="acre_feet"):
    well = WellFactory(name=name, capacity_gpm=Decimal("950"))
    meter = Meter.objects.create(serial_number=serial, unit=unit)
    link = WellMeter.objects.create(well=well, meter=meter)
    MeterReading.objects.create(
        meter=meter, current_value=Decimal(last),
        reading_date=timezone.make_aware(dt.datetime(2026, 6, 30, 12)),
    )
    return link


def _client(**flags):
    user = get_user_model().objects.create_user(
        username=f"reader{len(flags)}", password="pw-page-12345", **flags
    )
    client = Client()
    client.force_login(user)
    return client


def _save(client, typed, all_date=JULY, **extra):
    data = {"all_date": all_date, **extra}
    for link, value in typed:
        data[f"{link.pk}-current_value"] = value
    return client.post(reverse("wells:meter_readings"), data)


def _readings(link):
    return [
        (timezone.localtime(r.reading_date).date().isoformat(), r.current_value, r.calculated_volume)
        for r in MeterReading.objects.current().filter(meter=link.meter).order_by("reading_date")
    ]


def test_the_page_lists_each_current_meter_with_its_last_reading():
    _metered("North", "SN-1", last="1234", unit="gallons")

    page = _client().get(reverse("wells:meter_readings")).content.decode()

    assert all(text in page for text in ("North", "SN-1", "Gallons", "1,234.00", "Jun 30, 2026"))


def test_good_rows_are_saved_an_odd_one_waits_and_a_blank_one_is_ignored():
    north, south, east, west = (
        _metered("North", "SN-1"), _metered("South", "SN-2"),
        _metered("East", "SN-3"), _metered("West", "SN-4"),
    )
    client = _client()

    response = _save(client, [(north, "1080"), (south, "1166.8"), (east, "1020"), (west, "")])

    assert response.status_code == 200
    assert [v for _row, v in response.context["saved"]] == [Decimal("20"), Decimal("80")]
    assert _readings(north)[-1] == (JULY, Decimal("1080"), Decimal("80"))
    assert (len(_readings(south)), len(_readings(west))) == (1, 1)
    page = response.content.decode()
    assert "2 readings saved" in page and "80.0 AF" in page and "reading: 1,130 " in page
    waiting = {row["link"].pk: row for row in response.context["rows"] if row["reason"]}
    assert list(waiting) == [south.pk]
    key = waiting[south.pk]["odd_key"]
    assert f'name="{south.pk}-accept_odd" value="{key}"' in page and 'value="1166.8"' in page

    # A tick made for another figure saves nothing.
    _save(client, [(south, "11668")], **{f"{south.pk}-accept_odd": key})
    assert len(_readings(south)) == 1

    _save(client, [(south, "1166.8")], **{f"{south.pk}-accept_odd": key})
    assert _readings(south)[-1] == (JULY, Decimal("1166.8"), Decimal("166.8"))


def test_a_rows_own_date_wins():
    north = _metered("North", "SN-1")

    _save(_client(), [(north, "1010")], **{
        f"{north.pk}-reading_date": "2026-07-15",
    })

    assert _readings(north)[-1][0] == "2026-07-15"


@pytest.mark.parametrize("value, day, words", [
    ("900", JULY, "1,000.00"),
    ("1010", "2031-07-31", "after today"),
    ("1000", "2026-06-30", "already has a reading"),
    ("1010", "", "Give the date"),
])
def test_a_refused_row_stays_on_the_page_with_its_reason(value, day, words):
    north = _metered("North", "SN-1")

    response = _save(_client(), [(north, value)], all_date=day)

    [row] = response.context["rows"]
    assert words in row["reason"] and row["odd_key"] == ""
    assert len(_readings(north)) == 1


def test_a_refused_rows_fields_point_at_their_reason():
    """A screen reader reads the reason with the field, not only the eye below it."""
    north, south = _metered("North", "SN-1"), _metered("South", "SN-2")

    page = _save(_client(), [(north, "900")]).content.decode()

    def field(link, name):
        return re.search(rf'<input[^>]*name="{link.pk}-{name}"[^>]*>', page).group(0)

    said = re.search(r'aria-describedby="([^"]+)"', field(north, "current_value")).group(1)
    assert "1,000.00" in re.search(rf'<span[^>]*id="{said}"[^>]*>([^<]*)<', page).group(1)
    assert f'aria-describedby="{said}"' in field(north, "reading_date")
    assert 'aria-invalid="true"' in field(north, "current_value")
    for name in ("current_value", "reading_date"):
        assert "aria-describedby" not in field(south, name) and "aria-invalid" not in field(south, name)


def test_a_reading_that_looks_too_high_is_a_question_and_not_an_error():
    north, south = _metered("North", "SN-1"), _metered("South", "SN-2")

    client = _client()
    response = _save(client, [(north, "99999")])
    page = response.content.decode()
    assert (response.context["high_count"], response.context["refused_count"]) == (1, 0)
    assert 'class="alert-warning"' in page and 'class="alert-error"' not in page
    assert "aria-invalid" not in page and len(_readings(north)) == 1

    both = _save(client, [(north, "99999"), (south, "900")])
    assert (both.context["high_count"], both.context["refused_count"]) == (1, 1)


def test_the_date_for_all_starts_on_today():
    _metered("North", "SN-1")

    page = _client().get(reverse("wells:meter_readings"))

    assert page.context["all_date"] == timezone.localdate().isoformat()


def test_a_viewer_reads_the_list_and_cannot_save():
    north = _metered("North", "SN-1")
    viewer = _client(read_only=True)

    page = viewer.get(reverse("wells:meter_readings"))
    assert page.status_code == 200
    assert "SN-1" in page.content.decode() and f"{north.pk}-current_value" not in page.content.decode()

    assert _save(viewer, [(north, "1010")]).status_code == 403
    assert len(_readings(north)) == 1


def test_two_hundred_meters_take_a_fixed_number_of_queries(monkeypatch):
    monkeypatch.setattr("accounting.engine_run.request_for_months", lambda *a, **k: [])
    links = [_metered(f"W{n}", f"S{n}") for n in range(200)]
    client = _client()
    url = reverse("wells:meter_readings")

    def count(action):
        with CaptureQueriesContext(connection) as found:
            assert action().status_code == 200
        return len(found)

    many_get = count(lambda: client.get(url))
    two = count(lambda: _save(client, [(k, "1002") for k in links[:2]], all_date="2026-07-01"))
    all_of_them = count(lambda: _save(client, [(k, "1004") for k in links], all_date="2026-07-02"))
    WellMeter.objects.exclude(pk=links[0].pk).delete()
    one_get = count(lambda: client.get(url))

    assert many_get == one_get
    assert all_of_them == two
    assert MeterReading.objects.count() == 402


def test_the_home_card_needs_a_meter():
    ParcelFactory()
    client = _client()
    link = reverse("wells:meter_readings")

    assert f'href="{link}"' not in client.get(reverse("index")).content.decode()
    _metered("North", "SN-1")
    page = client.get(reverse("index")).content.decode()
    assert f'href="{link}"' in page
    # not wording: the old sublabel, which sent a meter reading to the ledger.
    assert "meter reading, delivery" not in page


def test_the_wells_page_links_to_the_readings_and_the_import():
    page = _client().get(reverse("wells:list")).content.decode()

    assert f'href="{reverse("wells:meter_readings")}"' in page
    assert f'href="{reverse("wells:meter_reading_import")}"' in page


def test_a_typed_reading_below_the_last_one_names_the_way_out_for_a_replaced_meter():
    north = _metered("North", "SN-1")

    [row] = _save(_client(), [(north, "20")]).context["rows"]

    assert "1,000.00" in row["reason"] and "host administrator" in row["reason"]
    assert len(_readings(north)) == 1


def test_a_typed_reading_before_a_finalized_year_is_refused_for_the_later_reading():
    north = _metered("North", "SN-1")
    MeterReading.objects.create(
        meter=north.meter, current_value=Decimal("1100"), previous_value=Decimal("1000"),
        calculated_volume=Decimal("100"),
        reading_date=timezone.make_aware(dt.datetime(2026, 10, 31, 12)),
    )
    ReportingPeriodFactory(
        name="FY2099", start_date=dt.date(2026, 10, 1), end_date=dt.date(2027, 9, 30),
        is_finalized=True,
    )

    [row] = _save(_client(), [(north, "1050")], all_date="2026-09-15").context["rows"]

    assert "2026-10-31" in row["reason"] and "FY2099" in row["reason"] and row["odd_key"] == ""
    assert len(_readings(north)) == 2
