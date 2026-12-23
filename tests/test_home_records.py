# SPDX-License-Identifier: AGPL-3.0-or-later
"""Home's records under the task cards.

The two latest water years with their status and the last month calculated;
the reports not yet marked filed; the sampling visits whose date has passed or
falls this month or next, counted as Schedule counts them; and the latest
changes a signed-in person made, never a command's. Each part shows only when
it has rows.

All data is INVENTED (invented test data).
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from html import unescape

import pghistory
import pytest
from django.test import Client
from django.utils import timezone

from accounting.models import CalculationRun
from config.views import _home_changes, _home_reports, _home_sampling, _home_water_years
from core.models import User
from drinking.models import SamplingSchedule, WaterSystem
from reporting.models import ReportSubmission, ReportTemplate
from tests.factories import (
    AnalyteFactory,
    ParcelFactory,
    ReportingPeriodFactory,
    SamplingPointFactory,
    SystemFacilityFactory,
    WaterSystemFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def reader():
    user = User.objects.create(
        username="home-records", email="home-records@example.org", is_active=True
    )
    client = Client()
    client.force_login(user)
    return user, client


def words(response):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", response.content.decode())).split())


def _run(parcel, month):
    return CalculationRun.objects.create(
        parcel=parcel, period=month.strftime("%Y-%m"), period_start=month,
        gross_et_af=Decimal("0"), net_consumptive_use_af=Decimal("0"),
        effective_precip_af=Decimal("0"), surface_water_af=Decimal("0"),
        final_af=Decimal("0"), breakdown=[],
    )


def _report(period, report_type, status):
    template, _ = ReportTemplate.objects.get_or_create(
        report_type=report_type, defaults={"name": f"Invented {report_type}"}
    )
    return ReportSubmission.objects.create(
        report_template=template, reporting_period=period, status=status
    )


def test_the_two_latest_water_years_carry_status_and_the_last_month_calculated():
    older = ReportingPeriodFactory(
        name="WY INVENTED A", start_date=date(2023, 10, 1), end_date=date(2024, 9, 30),
        is_finalized=True,
    )
    newer = ReportingPeriodFactory(
        name="WY INVENTED B", start_date=date(2024, 10, 1), end_date=date(2025, 9, 30)
    )
    ReportingPeriodFactory(
        name="WY INVENTED OLDEST", start_date=date(2022, 10, 1), end_date=date(2023, 9, 30)
    )
    parcel = ParcelFactory()
    _run(parcel, date(2024, 11, 1))
    _run(parcel, date(2025, 2, 1))

    years = _home_water_years()

    assert [y.name for y in years] == ["WY INVENTED B", "WY INVENTED A"]
    assert years[0].pk == newer.pk and years[0].calculated_through == date(2025, 2, 1)
    assert years[1].pk == older.pk and years[1].calculated_through is None


def test_a_report_marked_filed_is_left_out():
    period = ReportingPeriodFactory()
    draft = _report(period, "gears_by_well", "draft")
    _report(period, "gears_by_et", "filed")

    shown, count = _home_reports()

    assert [s.pk for s in shown] == [draft.pk]
    assert count == 1


@pytest.fixture
def schedule_points():
    WaterSystem.objects.all().delete()
    system = WaterSystemFactory(pwsid="XX0000009", name="Invented Home District")
    facility = SystemFacilityFactory(system=system)
    a = SamplingPointFactory(facility=facility, ps_code="XX0000009_001_001")
    b = SamplingPointFactory(facility=facility, ps_code="XX0000009_002_002")
    return system, a, b


def _row(system, point, group, due):
    return SamplingSchedule.objects.create(
        system=system, sampling_point=point, analyte=AnalyteFactory(),
        sample_group=group, frequency="annual", last_done=date(2020, 1, 1),
        next_due=due, next_due_is_month=True,
    )


def test_sampling_counts_visits_by_month_and_lists_those_still_to_come(schedule_points):
    system, a, b = schedule_points
    today = date(2026, 12, 23)
    # One visit of two rows whose month has passed.
    _row(system, a, "INVENTED GROUP P", date(2026, 10, 1))
    _row(system, a, "INVENTED GROUP P", date(2026, 10, 1))
    # This month: its month has not passed yet.
    _row(system, b, "INVENTED GROUP P", date(2026, 12, 1))
    # Next month, two visits at two points.
    _row(system, a, "INVENTED GROUP Q", date(2027, 1, 1))
    _row(system, b, "INVENTED GROUP Q", date(2027, 1, 1))
    # The month after next is not counted.
    _row(system, a, "INVENTED GROUP R", date(2027, 2, 1))

    sampling = _home_sampling(today)

    assert sampling["passed"] == 1
    assert sampling["this_month_count"] == 1
    assert sampling["next_month_count"] == 2
    assert [v["sampling_point"].ps_code for v in sampling["coming"]] == [
        "XX0000009_002_002", "XX0000009_001_001", "XX0000009_002_002",
    ]


def test_recent_changes_hold_a_persons_change_and_not_a_commands(reader):
    user, _client = reader
    period = ReportingPeriodFactory()
    with pghistory.context(user=user.pk):
        by_person = _report(period, "gears_by_well", "draft")
    with pghistory.context(command="invented-command"):
        _report(period, "gears_by_et", "draft")

    rows = _home_changes()

    assert [row.object_id for row in rows] == [by_person.pk]
    assert rows[0].record_url == f"/reporting/reports/{by_person.pk}/"


def test_home_shows_the_parts_that_have_rows(reader, schedule_points):
    user, client = reader
    period = ReportingPeriodFactory(name="WY INVENTED C")
    with pghistory.context(user=user.pk):
        _report(period, "gears_by_well", "draft")
    system, a, _b = schedule_points
    _row(system, a, "INVENTED GROUP Z", timezone.localdate().replace(day=1) + timedelta(days=40))

    text = words(client.get("/"))

    assert "WY INVENTED C" in text
    assert "Reports not marked filed" in text
    assert "Sampling due" in text and "INVENTED GROUP Z" in text
    assert "Recent changes" in text and "added by home-records@example.org" in text


def test_home_without_records_has_none_of_the_parts(reader):
    _user, client = reader
    ReportSubmission.objects.all().delete()
    SamplingSchedule.objects.all().delete()

    html = client.get("/").content.decode()

    assert 'class="home-records' not in html
