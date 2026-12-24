# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Reporting Settings page holds the GEARS correspondence ID.

The ID used to be editable only on the administration site. It now has its own
row on the Settings page, the report page's missing-ID check links to it, and
the check leaves the report page once the ID is on file, though the report's
stored checks were taken before.
"""
import pytest
from django.test import Client
from django.urls import reverse

from core.models import SiteConfig, User
from reporting.models import ReportingProfile, ReportSubmission, ReportTemplate
from reporting.validators import validate_report
from tests.factories import ReportingPeriodFactory

pytestmark = pytest.mark.django_db

URL = "/reporting/settings/"


@pytest.fixture
def enforced(settings):
    settings.ACCESS_CONTROL_ENFORCED = True


def _client(username, **flags):
    user = User.objects.create_user(
        username=username,
        email=f"{username}@example.org",
        password="a-good-passw0rd",
        is_active=True,
        **flags,
    )
    client = Client()
    client.force_login(user)
    return client


def _missing_id_checks(period):
    return [w for w in validate_report(period, "gears_by_well") if w.get("settings")]


def test_the_route_is_named_reporting_settings():
    assert reverse("reporting:reporting_settings") == URL


def test_an_administrator_gets_the_page_with_the_field(enforced):
    response = _client("rs-admin", is_staff=True).get(URL)
    assert response.status_code == 200
    assert 'name="gears_correspondence_id"' in response.content.decode()


def test_a_signed_in_non_administrator_is_sent_away_on_an_enforced_site(enforced):
    response = _client("rs-operator").get(URL)
    assert response.status_code == 302
    assert not response.url.startswith(URL)


def test_saving_on_a_site_with_no_profile_makes_one_named_after_the_agency(enforced):
    SiteConfig.objects.update_or_create(defaults={"agency_name": "Probe Valley GSA"})
    assert not ReportingProfile.objects.exists()

    response = _client("rs-save", is_staff=True).post(
        URL, {"gears_correspondence_id": "  GC-4417  "}
    )

    assert response.status_code == 302
    profile = ReportingProfile.objects.get()
    assert profile.gears_correspondence_id == "GC-4417"
    assert profile.legal_entity_name == "Probe Valley GSA"


def test_saving_changes_the_one_profile_and_makes_no_second(enforced):
    ReportingProfile.objects.create(legal_entity_name="Probe GSA", gears_correspondence_id="OLD-1")

    _client("rs-change", is_staff=True).post(URL, {"gears_correspondence_id": "NEW-2"})

    assert list(ReportingProfile.objects.values_list("gears_correspondence_id", flat=True)) == [
        "NEW-2"
    ]


def test_the_missing_id_check_is_marked_for_the_settings_link():
    period = ReportingPeriodFactory()
    assert len(_missing_id_checks(period)) == 1

    ReportingProfile.objects.create(legal_entity_name="Probe GSA", gears_correspondence_id="GC-1")
    assert _missing_id_checks(period) == []


def test_the_report_page_links_the_check_and_drops_it_once_the_id_is_on_file(enforced):
    period = ReportingPeriodFactory()
    template, _ = ReportTemplate.objects.get_or_create(
        report_type="gears_by_well", defaults={"name": "Probe Settings Template"}
    )
    sub = ReportSubmission.objects.create(
        report_template=template,
        reporting_period=period,
        status="draft",
        validation_warnings=validate_report(period, "gears_by_well"),
    )
    client = _client("rs-report", is_staff=True)
    page = reverse("reporting:report_detail", args=[sub.pk])

    before = client.get(page).content.decode()
    assert f'href="{URL}"' in before

    ReportingProfile.objects.create(legal_entity_name="Probe GSA", gears_correspondence_id="GC-77")
    after = client.get(page).content.decode()
    assert f'href="{URL}"' not in after
    assert "GC-77" in after


def test_a_site_without_wells_has_no_row_and_no_page(enforced, monkeypatch):
    """GEARS files are groundwater reports, so a site without wells has no use for the ID."""
    from core.modules import ALL_MODULE_NAMES, enabled_modules, settings_entries_for

    kept = [name for name in ALL_MODULE_NAMES if name != "wells"]
    labels = [entry.label for entry in settings_entries_for(enabled_modules(kept))]
    assert "Reporting Settings" not in labels
    assert "Delivery Settings" in labels

    import reporting.views

    monkeypatch.setattr(reporting.views, "report_family_is_available", lambda family: False)
    assert _client("rs-no-wells", is_staff=True).get(URL).status_code == 404
