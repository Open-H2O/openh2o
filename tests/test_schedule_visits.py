# SPDX-License-Identifier: AGPL-3.0-or-later
"""
The Schedule page lists sampling visits, with filters first and a summary.

Rows at one sampling point with the same group, frequency and dates are one
visit; its analytes open under it. A row with no group is a visit of its own.
The filters (sampling point, group, frequency, the year a row is next due) are
plain GET params, and the summary counts what they select: visits, analytes,
sampling points, analytes by group and by frequency, and the span of dates.

All data is INVENTED (invented test data).
"""

import re
from datetime import date
from html import unescape

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client
from django.urls import reverse

from drinking.models import SamplingSchedule, WaterSystem
from drinking.views.schedule import schedule_summary, schedule_visits
from tests.factories import (
    AnalyteFactory,
    SamplingPointFactory,
    SystemFacilityFactory,
    WaterSystemFactory,
)


class _UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"visits{n}")
    email = factory.Sequence(lambda n: f"visits{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def writer(db):
    client = Client()
    client.force_login(_UserFactory())
    return client


@pytest.fixture
def system(db):
    WaterSystem.objects.all().delete()  # see tests/test_production_import.py::le_grand
    return WaterSystemFactory(pwsid="XX0000001", name="Invented Test Water District")


@pytest.fixture
def points(system):
    facility = SystemFacilityFactory(system=system)
    return (
        SamplingPointFactory(facility=facility, ps_code="XX0000001_001_001", name="INVENTED WELL A"),
        SamplingPointFactory(facility=facility, ps_code="XX0000001_002_002", name="INVENTED WELL B"),
    )


def words(response):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", response.content.decode())).split())


def add(system, point, name, group="", frequency="every_3_years",
        last=date(2024, 8, 21), due=date(2027, 8, 1), **fields):
    return SamplingSchedule.objects.create(
        system=system, sampling_point=point, analyte=AnalyteFactory(name=name),
        sample_group=group, frequency=frequency, last_done=last,
        next_due=due, next_due_is_month=True, **fields,
    )


@pytest.fixture
def schedule(system, points):
    a, b = points
    add(system, a, "INVENTED ANALYTE ONE", "INVENTED GROUP P")
    add(system, a, "INVENTED ANALYTE TWO", "INVENTED GROUP P")
    add(system, a, "INVENTED ANALYTE THREE", "INVENTED GROUP P")
    add(system, a, "INVENTED ANALYTE FOUR", "INVENTED GROUP Q", "annual",
        date(2026, 2, 4), date(2027, 2, 1))
    add(system, b, "INVENTED ANALYTE FIVE", "INVENTED GROUP P")
    add(system, b, "INVENTED ANALYTE SIX", "", "annual", date(2026, 3, 1), date(2029, 3, 1))


def visits_of(rows):
    for row in rows:
        row.date_passed = False
    return schedule_visits(rows)


def test_rows_with_the_same_point_group_frequency_and_dates_are_one_visit(schedule):
    visits = visits_of(list(SamplingSchedule.objects.select_related("sampling_point", "analyte")))
    sizes = sorted(len(v["rows"]) for v in visits)
    assert sizes == [1, 1, 1, 3]


def test_a_different_date_makes_a_different_visit(system, points):
    a, _ = points
    add(system, a, "INVENTED ANALYTE ONE", "INVENTED GROUP P")
    add(system, a, "INVENTED ANALYTE TWO", "INVENTED GROUP P", last=date(2024, 9, 1))
    visits = visits_of(list(SamplingSchedule.objects.select_related("sampling_point", "analyte")))
    assert len(visits) == 2


def test_rows_with_no_group_are_never_joined(system, points):
    a, _ = points
    add(system, a, "INVENTED ANALYTE ONE")
    add(system, a, "INVENTED ANALYTE TWO")
    visits = visits_of(list(SamplingSchedule.objects.select_related("sampling_point", "analyte")))
    assert len(visits) == 2


def test_visits_run_earliest_due_first(schedule):
    visits = visits_of(list(SamplingSchedule.objects.select_related("sampling_point", "analyte")))
    dues = [v["next_due"] for v in visits]
    assert dues == sorted(dues)


def test_the_summary_counts_visits_analytes_points_groups_and_frequencies(schedule):
    rows = list(SamplingSchedule.objects.select_related("sampling_point", "analyte"))
    summary = schedule_summary(rows, visits_of(rows))
    assert summary["visits"] == 4
    assert summary["rows"] == 6
    assert summary["points"] == 2
    assert dict(summary["groups"]) == {
        "INVENTED GROUP P": 4, "INVENTED GROUP Q": 1, "No group": 1,
    }
    assert summary["frequencies"] == [("Annual", 2), ("Every 3 years", 4)]
    assert summary["earliest"].next_due == date(2027, 2, 1)
    assert summary["latest"].next_due == date(2029, 3, 1)
    assert summary["last_done"] == date(2026, 3, 1)


def test_the_page_lists_a_visit_with_its_analyte_count_and_names(writer, schedule):
    shown = words(writer.get(reverse("drinking:schedule")))
    assert "4 sampling visits, earliest date first" in shown
    assert "3 analytes" in shown
    for name in ("INVENTED ANALYTE ONE", "INVENTED ANALYTE TWO", "INVENTED ANALYTE THREE"):
        assert name in shown
    assert "INVENTED WELL A" in shown


def test_the_group_filter_selects_its_rows_and_the_summary_follows(writer, schedule):
    response = writer.get(reverse("drinking:schedule"), {"group": "invented group q"})
    shown = words(response)
    assert "Selected schedule" in shown
    assert "1 sampling visit, earliest date first" in shown
    assert response.context["summary"]["rows"] == 1


def test_the_point_frequency_and_year_filters_select_their_rows(writer, schedule, points):
    _, b = points
    assert writer.get(reverse("drinking:schedule"), {"sampling_point": b.pk}).context["summary"]["rows"] == 2
    assert writer.get(reverse("drinking:schedule"), {"frequency": "annual"}).context["summary"]["rows"] == 2
    assert writer.get(reverse("drinking:schedule"), {"due": "2027"}).context["summary"]["rows"] == 5


def test_a_filter_matching_nothing_keeps_the_filters_and_lists_no_visit(writer, schedule):
    response = writer.get(reverse("drinking:schedule"), {"due": "1999"})
    html = response.content.decode()
    assert response.context["visits"] == []
    assert 'name="sampling_point"' in html
    assert 'class="schedule-visit"' not in html


def test_the_form_saves_a_group(writer, system, points):
    a, _ = points
    response = writer.post(reverse("drinking:schedule_add"), {
        "group_label": "Invented Coliform", "sampling_point": a.pk,
        "sample_group": "INVENTED GROUP R", "frequency": "monthly",
        "last_done": "", "next_due": "", "notes": "",
    })
    assert response.status_code == 302
    assert SamplingSchedule.objects.get().sample_group == "INVENTED GROUP R"
