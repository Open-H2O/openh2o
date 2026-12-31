# SPDX-License-Identifier: AGPL-3.0-or-later
"""The well page keeps its promise: it shows the measurement history it names.

ISS-145. ``templates/wells/detail.html`` has said *"Well details, linked
meters, and measurement history"* since the page was written, and the view
never queried a single reading. Phase 132 seeded the readings and 133-02
doubled them to two water years; this test is what makes the sentence true.

Every expected figure is a pasted literal worked out by hand from the fixture
below, never ``> 0`` and never a re-derivation of the page's own arithmetic
(WRITING.md copy rule 12, review questions 1 and 2). The hand computation:

* Meter reads. Three totalizer reads on one meter, 1,200.00 -> 1,234.50 ->
  1,300.00 -> 1,412.25. The deltas the seed writes into ``calculated_volume``
  are 34.50, 65.50 and 112.25 AF. The first read is 30 September 2025, the last
  day of WY 2024-2025; the other two are October and November 2025, WY
  2025-2026. So the page carries both water-year headings and lists the reads
  newest first.
* Water levels from a logger. Daily readings on a second well's transducer,
  a few days at the end of each of four months. The month's close is its LAST
  non-anomalous reading:
    Aug 2025 close 79.50 (readings 79.00, 79.50)
    Sep 2025 close 80.35 (80.10, 80.20, 80.35), change 80.35 - 79.50 = 0.85
    Oct 2025 close 81.75 (81.00, 81.75), change 1.40
    Nov 2025 close 82.90 (82.00, 82.90, and an anomalous 2.14 logged LATER the
      same day that must not win), change 1.15
  Aug and Sep 2025 fall in WY 2024-2025; Oct and Nov 2025 in WY 2025-2026.
* Water levels from a hand-entered record, on a well with no logger: 86.9398
  on 10 September 2025 and 87.5136 on 10 October 2025 render as 86.94 and
  87.51 in the Visits table, newest first. A well with no logger has no
  monthly digest (151.6-04), so no change is printed.
"""
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from measurements.models import (
    Meter,
    MeterReading,
    Sensor,
    SensorMeasurement,
    WaterMeasurement,
)
from standards.models import ObservedProperty
from tests.factories import WellFactory, WellIrrigatedParcelFactory, ParcelFactory
from wells.views import render_measurement_history
from wells.models import WellMeter

pytestmark = pytest.mark.django_db

SECTION_HEADING = "Measurement history"
EMPTY_SENTENCE = "No meter read or water-level reading is recorded for this well."


def _login():
    from core.models import User

    user = User.objects.create(
        username="historian",
        email="historian@example.com",
        password=make_password("testpass123"),
        is_active=True,
    )
    client = Client()
    client.force_login(user)
    return client


def _at(y, m, d, hour=14):
    """A field-visit timestamp in the project's own time zone."""
    return timezone.make_aware(datetime(y, m, d, hour, 0))


def _depth_property():
    return ObservedProperty.objects.get_or_create(
        key="groundwater_level_depth", defaults={"name": "Depth to groundwater"}
    )[0]


def _metered_well():
    well = WellFactory(name="Metered well")
    meter = Meter.objects.create(serial_number="MTR-TEST-1", unit="acre_feet")
    WellMeter.objects.create(well=well, meter=meter, is_current=True)
    reads = [
        (_at(2025, 9, 30), "1200.0000", "1234.5000", "34.5000", "approved"),
        (_at(2025, 10, 31), "1234.5000", "1300.0000", "65.5000", "approved"),
        (_at(2025, 11, 30), "1300.0000", "1412.2500", "112.2500", "estimated"),
    ]
    for when, prev, cur, vol, quality in reads:
        MeterReading.objects.create(
            meter=meter,
            reading_date=when,
            previous_value=Decimal(prev),
            current_value=Decimal(cur),
            calculated_volume=Decimal(vol),
            quality=quality,
        )
    return well


def _logged_well():
    well = WellFactory(name="Logged well")
    prop = _depth_property()
    sensor = Sensor.objects.create(
        name="test transducer", sensor_type="pressure_transducer", well=well,
        exclude_anomalies=True,
    )
    points = [
        (2025, 8, 30, "79.0000"), (2025, 8, 31, "79.5000"),
        (2025, 9, 28, "80.1000"), (2025, 9, 29, "80.2000"), (2025, 9, 30, "80.3500"),
        (2025, 10, 30, "81.0000"), (2025, 10, 31, "81.7500"),
        (2025, 11, 29, "82.0000"), (2025, 11, 30, "82.9000"),
    ]
    for y, m, d, v in points:
        SensorMeasurement.objects.create(
            sensor=sensor, observed_property=prop, measurement_date=_at(y, m, d, 6),
            value=Decimal(v), unit="ft",
        )
    # Logged after the day's real reading, flagged as the instrument out of the
    # water. It is the newest row in November and must not be November's close.
    SensorMeasurement.objects.create(
        sensor=sensor, observed_property=prop, measurement_date=_at(2025, 11, 30, 9),
        value=Decimal("2.1400"), unit="ft", is_anomalous=True,
    )
    return well


def _sounded_well():
    well = WellFactory(name="Sounded well")
    prop = _depth_property()
    for y, m, d, v in [(2025, 9, 10, "86.9398"), (2025, 10, 10, "87.5136")]:
        WaterMeasurement.objects.create(
            name="sounder", measurement_type="groundwater_level", observed_property=prop,
            value=Decimal(v), unit="ft", measurement_date=_at(y, m, d, 10), well=well,
        )
    return well


def _page(well):
    return _login().get(reverse("wells:detail", args=[well.pk])).content.decode()


def test_the_meter_reads_render_with_their_literal_values_and_deltas():
    html = _page(_metered_well())
    assert SECTION_HEADING in html
    for literal in ("1,234.50", "34.50", "1,300.00", "65.50", "1,412.25", "112.25"):
        assert literal in html, literal


def test_the_reads_are_grouped_by_water_year_and_listed_newest_first():
    html = _page(_metered_well())
    assert "WY 2025-2026" in html
    assert "WY 2024-2025" in html
    # Newest read first: November 2025, then October, then the September read
    # that closes the earlier water year.
    assert html.index("1,412.25") < html.index("1,300.00") < html.index("1,234.50")
    assert html.index("WY 2025-2026") < html.index("WY 2024-2025")


def test_a_read_that_was_not_approved_says_so():
    html = _page(_metered_well())
    section = html[html.index(SECTION_HEADING):]
    assert section.count("estimated") == 1


def test_the_monthly_water_level_closes_are_literal_for_two_months_in_each_water_year():
    html = _page(_logged_well())
    section = html[html.index(SECTION_HEADING):]
    # WY 2024-2025: August and September 2025.
    assert "79.50" in section
    assert "80.35" in section
    assert "0.85" in section
    # WY 2025-2026: October and November 2025.
    assert "81.75" in section
    assert "1.40" in section
    assert "82.90" in section
    assert "1.15" in section
    # The anomalous row is not the close, and does not print.
    assert "2.14" not in section
    assert "WY 2025-2026" in section and "WY 2024-2025" in section


def test_each_water_year_of_the_depth_digest_closes_on_its_net_change():
    """The digest keeps step with the meter table beside
    it, so each water year closes with a row. A close is a level and never
    sums; the monthly changes add to the year's net change, and that is the
    figure the closing row prints (typed here from the fixture, not summed)."""
    html = _page(_logged_well())
    section = html[html.index(SECTION_HEADING):]
    digest = section[section.index("Logger, monthly close"):]
    table = digest[digest.index("<table"):digest.index("</table>")]
    closing = re.findall(r'<tr class="row-subtotal">.*?</tr>', table, re.S)
    assert len(closing) == 2
    assert "Net change, WY 2025-2026" in closing[0]
    assert ">+2.55<" in closing[0]
    assert "Net change, WY 2024-2025" in closing[1]
    assert ">+0.85<" in closing[1]
    # The Close cell of a closing row is empty: a level is never summed.
    assert closing[0].count("<td></td>") == 1


def test_a_well_with_only_a_hand_entered_record_gets_visits_and_no_digest():
    """The visits table is that well's record. A monthly digest of the same
    rows would print the hand levels as movement, so only a logger gets one."""
    html = _page(_sounded_well())
    section = html[html.index(SECTION_HEADING):]
    assert "Visits &middot; depth to water, ft below land surface" in section
    table = section[section.index("<table"):section.index("</table>")]
    assert "86.94" in table
    assert "87.51" in table
    assert table.index("87.51") < table.index("86.94")
    assert "Logger, monthly close" not in section
    assert "Net change" not in section
    assert "0.57" not in section
    assert "hand-entered" not in section


def test_the_logger_digest_reads_the_logger_only_where_a_well_has_both_records():
    well = _logged_well()
    prop = _depth_property()
    WaterMeasurement.objects.create(
        name="sounder", measurement_type="groundwater_level", observed_property=prop,
        value=Decimal("55.5500"), unit="ft", measurement_date=_at(2025, 9, 15, 10), well=well,
    )
    section = _page(well)
    section = section[section.index(SECTION_HEADING):]
    digest = section[section.index("Logger, monthly close"):]
    digest = digest[:digest.index("</table>")]
    assert "80.35" in digest
    assert "55.55" not in digest
    # The hand level is a visit, beside the digest.
    visits = section[section.index("Visits &middot;"):]
    assert "55.55" in visits[:visits.index("</table>")]


def test_a_well_with_nothing_recorded_renders_the_empty_sentence_and_no_table():
    html = _page(WellFactory(name="Bare well"))
    section = html[html.index(SECTION_HEADING):]
    # The head is a .row-between (the heading and the import link), so the
    # sentence follows the first `</div>`, not the heading.
    section = section[section.index("</div>") + len("</div>"):]
    section = section[: section.index("</div>")]
    assert EMPTY_SENTENCE in section
    assert "<table" not in section


# ---------------------------------------------------------------------------
# 143-10 (R-111, R-114): the meter table's water-year subtotal and the
# irrigated-parcel share, each a pasted literal, never a re-derivation of
# what the page itself computes (measurement_history.py's own delta_total,
# wells/views.py's own pumping_percent).
# ---------------------------------------------------------------------------


def _th_texts(section):
    return re.findall(r"<th[^>]*>(.*?)</th>", section, re.S)


def test_the_water_year_subtotal_sums_the_deltas_and_names_the_unit_once():
    """R-111: the closing row totals the Delta column; the unit sits in the
    meter's own head line and on no header."""
    well = WellFactory(name="Subtotal well")
    meter = Meter.objects.create(serial_number="MTR-TEST-2", unit="acre_feet")
    WellMeter.objects.create(well=well, meter=meter, is_current=True)
    MeterReading.objects.create(
        meter=meter, reading_date=_at(2025, 10, 31),
        previous_value=Decimal("100.0000"), current_value=Decimal("110.0000"),
        calculated_volume=Decimal("10.0000"), quality="approved",
    )
    MeterReading.objects.create(
        meter=meter, reading_date=_at(2025, 11, 30),
        previous_value=Decimal("110.0000"), current_value=Decimal("130.0000"),
        calculated_volume=Decimal("20.0000"), quality="approved",
    )

    html = _page(well)
    section = html[html.index(SECTION_HEADING):]
    table = section[section.index("<table"):section.index("</table>") + len("</table>")]

    (subtotal_row,) = re.findall(r'<tr class="row-subtotal">.*?</tr>', table, re.S)
    assert ">30.00<" in subtotal_row
    assert "MTR-TEST-2 &middot; reads in acre-feet (AF)" in section
    for header in _th_texts(table):
        assert "(AF)" not in header


def test_irrigated_parcel_shares_render_as_the_raw_fraction():
    """146-02 D3 retargets R-114: an editable share replaced the rounded whole
    percent (`the row shows "share 1.0000" and the edit control`, 146-02-PLAN.md
    Task 2). The fraction is shown to four decimals, not rounded to a percent,
    because the share is now something an operator can also set directly."""
    well = WellFactory(name="Shared well")
    WellIrrigatedParcelFactory(well=well, parcel=ParcelFactory(), fraction=Decimal("1.0000"))
    WellIrrigatedParcelFactory(well=well, parcel=ParcelFactory(), fraction=Decimal("0.2500"))

    html = _page(well)
    assert "share 1.0000" in html
    assert "share 0.2500" in html


def _replaced_meter_well():
    """OLD-1 read 40 AF until 1 April 2026, then NEW-1 read 25.5 AF."""
    well = WellFactory(name="Swapped well")
    old = Meter.objects.create(serial_number="OLD-1", unit="acre_feet")
    new = Meter.objects.create(serial_number="NEW-1", unit="acre_feet")
    WellMeter.objects.create(
        well=well, meter=old, is_current=False, removed_date=date(2026, 4, 1)
    )
    WellMeter.objects.create(well=well, meter=new, installed_date=date(2026, 4, 1))
    for meter, when, value, volume in (
        (old, _at(2026, 3, 1), "1040", "40"),
        (new, _at(2026, 7, 1), "525.5", "25.5"),
        # Read before NEW-1 went on this well, so it is not this well's water.
        (new, _at(2026, 2, 1), "500", "800"),
    ):
        MeterReading.objects.create(
            meter=meter, reading_date=when, current_value=Decimal(value),
            calculated_volume=Decimal(volume),
        )
    return well


def test_a_replaced_meters_reads_and_their_total_stay_on_the_well_page():
    html = _page(_replaced_meter_well())

    for literal in ("Meter OLD-1", "Meter NEW-1", "1,040.00", "40.00", "25.50"):
        assert literal in html, literal
    assert "800.00" not in html


def test_voiding_a_reading_of_a_meter_since_moved_redraws_the_well_it_counted_on():
    first, second = WellFactory(name="First well"), WellFactory(name="Second well")
    meter = Meter.objects.create(serial_number="MOVED-1", unit="acre_feet")
    WellMeter.objects.create(
        well=first, meter=meter, is_current=False, removed_date=date(2026, 4, 1)
    )
    WellMeter.objects.create(well=second, meter=meter, installed_date=date(2026, 4, 1))
    early, _late = (
        MeterReading.objects.create(
            meter=meter, reading_date=when, current_value=Decimal(value),
            calculated_volume=Decimal(value),
        )
        for when, value in ((_at(2026, 3, 1), "31"), (_at(2026, 5, 1), "77"))
    )

    response = render_measurement_history(RequestFactory().get("/"), early)

    body = response.content.decode()
    assert "31.00" in body and "77.00" not in body
