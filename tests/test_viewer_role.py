# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Viewer (read-only) role (147-02 Task 1).

A viewer signs in and reads every page; every unsafe request it makes is
refused by ``core.access.ReadOnlyMiddleware`` with a 403 and one sentence in
plain words, on every route, whatever ACCESS_CONTROL_ENFORCED says. An
operator's identical request still goes through. The allowlist (the viewer's
own sign-in and account, the feedback button and their
own contact details) is pinned here by name.
"""
import datetime as dt
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, override_settings
from django.urls import reverse
from django.utils.http import urlencode

from core.access import (
    READ_ONLY_MESSAGE,
    VIEWER_ALLOWED_URL_NAME_PREFIX,
    VIEWER_ALLOWED_URL_NAMES,
    is_write_page,
    viewer_may_post,
)
from parcels.models import ParcelLedger
from tests.factories import ParcelFactory

pytestmark = pytest.mark.django_db

User = get_user_model()


def _user(username, **flags):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.org",
        password="a-good-passw0rd",
        is_active=True,
        **flags,
    )


@pytest.fixture
def viewer():
    return _user("viewer", read_only=True)


@pytest.fixture
def operator():
    return _user("operator")


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _ledger_post(client, parcel):
    return client.post(
        reverse("accounting:ledger_create"),
        {
            "parcel": parcel.pk,
            "transaction_date": "2026-03-01",
            "effective_date": "2026-03-01",
            "amount_acre_feet": "-1.2500",
            "source_type": "manual_entry",
            "description": "viewer test",
        },
    )


def _area_patch(client, parcel, value):
    return client.patch(
        reverse("parcels:edit_field", args=[parcel.pk]),
        data=urlencode({"field": "area_acres", "value": value, "reason": "Remeasured the field."}),
        content_type="application/x-www-form-urlencoded",
    )


def _refused(response):
    return (response.status_code, READ_ONLY_MESSAGE in response.content.decode())


# -- The model -------------------------------------------------------------------


def test_a_viewer_cannot_also_be_an_administrator():
    for flags in ({"agency_admin": True}, {"is_staff": True}):
        user = User(username="both", read_only=True, **flags)
        with pytest.raises(ValidationError) as exc:
            user.clean()
        assert exc.value.messages == [
            "A viewer cannot also be an administrator. Choose one role."
        ]


def test_can_write_is_false_only_for_an_active_viewer():
    assert User(read_only=True, is_active=True).can_write is False
    assert User(read_only=False, is_active=True).can_write is True
    assert User(read_only=False, is_active=False).can_write is False


def test_role_label_reads_the_flags():
    assert User(agency_admin=True).role_label == "Administrator"
    assert User(is_staff=True).role_label == "Administrator"
    assert User(read_only=True).role_label == "Viewer"
    assert User().role_label == "Operator"


# -- Refused on every route --------------------------------------------------------


@pytest.mark.parametrize("enforced", [True, False])
def test_a_viewer_ledger_entry_is_refused_and_an_operators_is_not(viewer, operator, enforced):
    parcel = ParcelFactory(parcel_number="VIEW-001")
    with override_settings(ACCESS_CONTROL_ENFORCED=enforced):
        assert _refused(_ledger_post(_client(viewer), parcel)) == (403, True)
        assert ParcelLedger.objects.filter(parcel=parcel).count() == 0

        response = _ledger_post(_client(operator), parcel)
        assert response.status_code == 302
        entry = ParcelLedger.objects.get(parcel=parcel)
        assert entry.amount_acre_feet == Decimal("-1.2500")
        assert entry.effective_date == dt.date(2026, 3, 1)


@pytest.mark.parametrize("enforced", [True, False])
def test_a_viewer_area_patch_is_refused_and_an_operators_is_not(viewer, operator, enforced):
    parcel = ParcelFactory(parcel_number="VIEW-002", area_acres="12.50")
    with override_settings(ACCESS_CONTROL_ENFORCED=enforced):
        assert _refused(_area_patch(_client(viewer), parcel, "99.00")) == (403, True)
        parcel.refresh_from_db()
        assert parcel.area_acres == Decimal("12.50")

        assert _area_patch(_client(operator), parcel, "12.75").status_code == 200
        parcel.refresh_from_db()
        assert parcel.area_acres == Decimal("12.75")


def test_a_viewer_post_to_the_django_admin_is_refused(viewer):
    response = _client(viewer).post("/admin/accounting/parcelledger/add/", {})
    assert _refused(response) == (403, True)


def test_a_viewer_post_to_an_unknown_address_is_refused(viewer):
    assert _client(viewer).post("/no-such-page/", {}).status_code == 403


def test_a_viewer_put_and_delete_are_refused(viewer):
    parcel = ParcelFactory(parcel_number="VIEW-003")
    url = reverse("parcels:edit_field", args=[parcel.pk])
    client = _client(viewer)
    assert client.put(url, data="").status_code == 403
    assert client.delete(url).status_code == 403


def test_a_viewer_still_reads_pages(viewer):
    parcel = ParcelFactory(parcel_number="VIEW-004")
    client = _client(viewer)
    for url in (
        reverse("accounting:dashboard"),
        reverse("accounting:ledger_list"),
        reverse("parcels:detail", args=[parcel.pk]),
        reverse("change_history"),
    ):
        assert client.get(url).status_code == 200, url


def test_an_inactive_viewer_is_not_special_cased(viewer):
    """Sign-in refuses an inactive account already; the middleware keys on active."""
    viewer.is_active = False
    viewer.save()
    from core.access import is_viewer

    assert is_viewer(viewer) is False


# -- The allowlist -----------------------------------------------------------------


def test_the_allowlist_is_exactly_this():
    assert VIEWER_ALLOWED_URL_NAMES == frozenset(
        {"feedback:submit", "profile", "choose_password", "accounting:period_fingerprint_check"}
    )
    assert VIEWER_ALLOWED_URL_NAME_PREFIX == "account_"
    assert viewer_may_post("account_logout") is True
    assert viewer_may_post("account_change_password") is True
    assert viewer_may_post("accounting:ledger_create") is False
    assert viewer_may_post("core:user_set_role") is False
    assert viewer_may_post("") is False


def test_a_viewer_can_sign_out(viewer):
    client = _client(viewer)
    response = client.post(reverse("account_logout"))
    assert response.status_code == 302
    assert "_auth_user_id" not in client.session


def test_a_viewer_can_change_their_own_password(viewer):
    client = _client(viewer)
    response = client.post(
        reverse("account_change_password"),
        {
            "oldpassword": "a-good-passw0rd",
            "password1": "another-good-passw0rd",
            "password2": "another-good-passw0rd",
        },
    )
    assert response.status_code == 302
    viewer.refresh_from_db()
    assert viewer.check_password("another-good-passw0rd") is True


def test_a_viewer_can_edit_their_own_contact_details(viewer):
    response = _client(viewer).post(
        reverse("profile"),
        {"first_name": "Robin", "last_name": "Vale", "phone": "", "title": ""},
    )
    assert response.status_code == 302
    viewer.refresh_from_db()
    assert (viewer.first_name, viewer.last_name) == ("Robin", "Vale")


# Feedback is off unless a deployment turns it on (FEEDBACK_ENABLED defaults to
# False), so the test turns it on itself rather than relying on a local .env.
@override_settings(FEEDBACK_ENABLED=True)
def test_a_viewer_reaches_the_feedback_intake(viewer):
    # The honeypot answer is the view's own ({"ok": true, "ref": null}) and
    # stores nothing, so it proves the request reached the view.
    response = _client(viewer).post(reverse("feedback:submit"), {"website": "x"})
    assert response.status_code == 200
    assert response.json() == {"ok": True, "ref": None}


def test_a_viewer_has_no_sidebar_switch_to_flip(viewer):
    """The sidebar has one shape, so there is no route that sets a mode."""
    assert _client(viewer).get("/nav-mode/", {"mode": "admin"}).status_code == 404
    assert viewer_may_post("set_nav_mode") is False


def test_the_template_flag_is_false_only_for_a_viewer(viewer, operator):
    url = reverse("accounting:dashboard")
    assert _client(viewer).get(url).context["user_can_write"] is False
    assert _client(operator).get(url).context["user_can_write"] is True
    assert Client().get(reverse("about")).context["user_can_write"] is True


# -- Pages that exist only to change something -------------------------------------

#: Every URL name (outside the Django admin) whose page exists only to change
#: something, on a deployment running every module. A viewer's GET of any of
#: them is refused like a POST. Pinned so a read page can never match by
#: accident and a new write page is a deliberate addition here.
WRITE_PAGES = [
    "accounting:account_create", "accounting:account_edit", "accounting:account_import",
    "accounting:account_import_commit", "accounting:account_import_preview",
    "accounting:allocation_create",
    "accounting:assign_parcel", "accounting:csv_upload", "accounting:ledger_create",
    "accounting:methodology_step_config", "accounting:methodology_step_move",
    "accounting:methodology_step_toggle", "accounting:parcel_search_for_assignment",
    "accounting:period_create", "accounting:period_finalize", "accounting:remove_parcel",
    "core:pending_import_status", "core:record_correct", "core:record_void",
    "core:user_create", "core:user_email_edit", "datasync:station_add",
    "datasync:station_reading_add", "datasync:station_toggle",
    "drinking:facility_add", "drinking:facility_edit", "drinking:import",
    "drinking:import_commit", "drinking:import_preview", "drinking:onboard",
    "drinking:onboard_commit", "drinking:onboard_lookup", "drinking:onboard_points",
    "drinking:onboard_points_add", "drinking:production_add", "drinking:production_import",
    "drinking:production_import_commit", "drinking:production_import_preview",
    "drinking:schedule_add", "drinking:schedule_edit", "drinking:schedule_import",
    "drinking:schedule_import_commit", "drinking:schedule_import_preview",
    "geography:zone_create",
    "geography:zone_edit", "geography:zone_import", "geography:zone_import_commit",
    "geography:zone_import_preview", "geography:zone_parcel_assign", "geography:zone_parcel_remove",
    "geography:zones_assign",
    "infrastructure:add", "infrastructure:import", "infrastructure:import_commit",
    "infrastructure:import_preview", "infrastructure:parcel_create", "parcels:edit_field",
    "parcels:fallow_period_add", "parcels:fallow_period_end_edit",
    "parcels:use_area_import", "parcels:use_area_import_commit",
    "parcels:use_area_import_preview", "recharge:event_create",
    "recharge:event_edit", "recharge:flood_add", "recharge:flood_edit",
    "recharge:flood_estimate_add", "recharge:flood_file_add", "recharge:flood_parcel_add", "recharge:flood_parcel_edit",
    "recharge:flood_parcel_remove", "recharge:flood_point_add", "recharge:flood_point_edit",
    "recharge:flood_point_remove", "recharge:flood_sent_edit", "reporting:report_generate",
    "surface:device_add", "surface:device_edit", "surface:device_mark_removed",
    "surface:diversion_import", "surface:diversion_import_commit",
    "surface:diversion_import_preview", "surface:diversion_record_create",
    "surface:diversion_record_edit", "surface:pod_edit",
    "surface:pod_link_right", "surface:pod_parcel_edit_share",
    "surface:water_right_assign_parcel", "surface:water_right_create",
    "surface:water_right_edit", "surface:water_right_import",
    "surface:water_right_import_commit", "surface:water_right_import_preview",
    "surface:water_right_remove_parcel", "wells:edit_field",
    "wells:irrigated_parcel_edit_share", "wells:meter_reading_add",
    "wells:meter_reading_import", "wells:meter_reading_import_commit",
    "wells:meter_reading_import_preview",
    "wells:water_level_add", "wells:water_level_import",
    "wells:water_level_import_commit", "wells:water_level_import_preview",
]


def _all_url_names():
    from django.urls import URLPattern, URLResolver, get_resolver

    names = []

    def walk(resolver, prefix=""):
        for pattern in resolver.url_patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern, f"{prefix}{pattern.namespace}:" if pattern.namespace else prefix)
            elif isinstance(pattern, URLPattern) and pattern.name:
                names.append(prefix + pattern.name)

    walk(get_resolver())
    return set(names)


def test_the_write_pages_are_exactly_these():
    matched = sorted(n for n in _all_url_names() if not n.startswith("admin:") and is_write_page(n))
    assert matched == WRITE_PAGES


def test_a_viewer_opening_a_write_page_by_address_is_refused(viewer, operator):
    url = reverse("accounting:ledger_create")
    assert _refused(_client(viewer).get(url)) == (403, True)
    response = _client(operator).get(url)
    assert response.status_code == 200
    assert READ_ONLY_MESSAGE not in response.content.decode()


def test_a_viewer_adding_or_ending_a_fallow_period_is_refused(viewer, operator):
    parcel = ParcelFactory(parcel_number="VIEW-006")
    client = _client(viewer)
    add = reverse("parcels:fallow_period_add", args=[parcel.pk])
    end = reverse("parcels:fallow_period_end_edit", args=[parcel.pk])
    assert _refused(client.post(add, {"start_month": "2026-03-01"})) == (403, True)
    assert _refused(client.get(add)) == (403, True)
    assert _refused(client.post(end, {"end_month": "2026-05-01"})) == (403, True)
    assert _refused(client.get(end)) == (403, True)
    assert not parcel.fallow_periods.exists()

    response = _client(operator).post(
        add, {"start_month": "2026-03-01", "reason": "The field is left fallow this spring."}
    )
    assert response.status_code == 200
    assert parcel.fallow_periods.count() == 1


def test_a_viewer_opening_an_inline_editor_is_refused(viewer):
    parcel = ParcelFactory(parcel_number="VIEW-005")
    response = _client(viewer).get(
        reverse("parcels:edit_field", args=[parcel.pk]), {"field": "area_acres"}
    )
    assert _refused(response) == (403, True)


def test_a_viewer_cannot_fetch_or_type_a_reading_and_an_operator_can(viewer, operator):
    """The two station-page writes (151.6-05): Update readings now and Add a reading."""
    from django.contrib.gis.geos import Point

    from datasync.models import DataRecordStaging, DataSource, DataSyncLog, MonitoredStation

    usgs, _ = DataSource.objects.get_or_create(code="usgs", defaults={"name": "USGS NWIS"})
    hand, _ = DataSource.objects.get_or_create(
        code="manual", defaults={"name": "Entered by hand"}
    )
    gauge = MonitoredStation.objects.create(
        data_source=usgs, external_station_id="VIEW-F1", station_name="Viewer fetch gauge",
        location=Point(-120.0, 37.0, srid=4326),
    )
    staff = MonitoredStation.objects.create(
        data_source=hand, external_station_id="VIEW-H1", station_name="Viewer hand gauge",
        location=Point(-120.0, 37.0, srid=4326),
    )
    fetch = reverse("datasync:station_fetch_now", args=[gauge.pk])
    add = reverse("datasync:station_reading_add", args=[staff.pk])
    typed = {"observation_date": "2026-10-30", "value": "3.42", "parameter": "00065"}

    client = _client(viewer)
    assert _refused(client.post(fetch)) == (403, True)
    assert _refused(client.post(add, typed)) == (403, True)
    assert _refused(client.get(add)) == (403, True)
    assert not DataSyncLog.objects.exists()
    assert not DataRecordStaging.objects.exists()

    assert _client(operator).post(add, typed).status_code == 302
    assert DataRecordStaging.objects.count() == 1


def test_a_viewer_cannot_preview_or_import_the_states_schedule_and_an_operator_can(viewer, operator):
    """152-03.3 (ISS-374): the two new POST routes, and the upload page, refuse a viewer."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    from drinking.models import SamplingSchedule

    # Invented test data.
    text = (
        "PSCODE,ANALYTE,FREQ MONTHS,NEXT SAMPLE DUE\n"
        "XX0000001_001_001,Invented Group,12,2035/07\n"
    )
    preview = reverse("drinking:schedule_import_preview")
    commit = reverse("drinking:schedule_import_commit")
    page = reverse("drinking:schedule_import")

    client = _client(viewer)
    upload = SimpleUploadedFile("schedule.csv", text.encode(), content_type="text/csv")
    assert _refused(client.post(preview, {"file": upload})) == (403, True)
    assert _refused(client.post(commit, {"token": "00000000-0000-0000-0000-000000000000"})) == (403, True)
    assert _refused(client.get(page)) == (403, True)
    assert not SamplingSchedule.objects.exists()

    upload = SimpleUploadedFile("schedule.csv", text.encode(), content_type="text/csv")
    response = _client(operator).post(preview, {"file": upload})
    assert response.status_code == 200
    assert READ_ONLY_MESSAGE not in response.content.decode()
