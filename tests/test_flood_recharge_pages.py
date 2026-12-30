# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flood recharge pages: the list, one record, and every change made from them.

Checks are on facts (a name, a figure, a date, a control's address), not on the
pages' sentences.
"""
import datetime as dt
import re
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.test import Client
from django.urls import reverse
from django.utils.html import strip_tags

from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeParcel,
    FloodRechargePoint,
)

from .factories import ParcelFactory, PointOfDiversionFactory, RechargeSiteFactory

pytestmark = pytest.mark.django_db

PT = ZoneInfo("America/Los_Angeles")
REASON = "typed on the wrong record"
NOW = dt.datetime(2026, 1, 8, 12, 0, tzinfo=PT)


def at(*parts):
    return dt.datetime(*parts, tzinfo=PT)


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch, settings):
    settings.TIME_ZONE = "America/Los_Angeles"
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)


def _user(name="clerk", **flags):
    return get_user_model().objects.create_user(
        username=name, email=f"{name}@example.org", password="x", **flags
    )


@pytest.fixture
def client():
    c = Client()
    c.force_login(_user())
    return c


def diversion(**values):
    fields = {"diverter_name": "Alder Farms", "waterbody": "Butte Creek",
              "county": "Butte", "started_at": at(2026, 1, 3, 19, 53)}
    fields.update(values)
    return FloodRechargeDiversion.objects.create(**fields)


def page(client, record):
    response = client.get(reverse("recharge:flood_detail", args=[record.pk]))
    assert response.status_code == 200
    return response.content.decode()


def words(html):
    return " ".join(strip_tags(html).split())


def cell(html, report, recipient):
    """The words of one report's cell for one recipient."""
    found = re.search(rf'<td[^>]*id="report-{report}-{recipient}"[^>]*>(.*?)</td>', html, re.S)
    return None if found is None else words(re.sub(r"<form.*?</form>", "", found.group(1), flags=re.S))


def record_post(**values):
    data = {
        "diverter_name": "Alder Farms", "facility_name": "", "waterbody": "Butte Creek",
        "county": "Butte", "started_at": "2026-01-03T19:53", "ended_at": "",
        "notice_agency": "", "flood_threshold": "", "notice_method": "", "notice_link": "",
        "max_inundated_acres": "", "gsas": "", "recharge_site": "", "notes": "",
    }
    data.update(values)
    return data


# -- the list ----------------------------------------------------------------
def test_the_list_shows_each_record_with_its_latest_estimate_and_next_due_date(client):
    record = diversion()
    FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 7), acre_feet=D("95"))
    response = client.get(reverse("recharge:flood_list"))
    assert response.status_code == 200
    body = words(response.content.decode())
    for shown in ("Alder Farms", "Butte Creek", "Butte", "95.00", "Jan 5, 2026"):
        assert shown in body
    assert "50.00" not in body


def test_the_sidebar_links_the_list(client):
    body = client.get(reverse("recharge:list")).content.decode()
    assert f'href="{reverse("recharge:flood_list")}"' in body


# -- add and edit ------------------------------------------------------------
def test_adding_a_record_saves_it_and_opens_its_page(client):
    response = client.post(reverse("recharge:flood_add"), record_post())
    record = FloodRechargeDiversion.objects.get()
    assert response.status_code == 302
    assert response.url == reverse("recharge:flood_detail", args=[record.pk])
    assert record.started_at == at(2026, 1, 3, 19, 53)


def test_no_applicable_gsa_clears_the_gsas(client):
    client.post(reverse("recharge:flood_add"), record_post(gsas="Butte GSA", no_applicable_gsa="on"))
    record = FloodRechargeDiversion.objects.get()
    assert (record.no_applicable_gsa, record.gsas) == (True, "")


def test_an_edit_without_a_reason_is_refused(client):
    record = diversion()
    url = reverse("recharge:flood_edit", args=[record.pk])
    response = client.post(url, record_post(county="Sutter", reason=""))
    assert response.status_code == 200
    record.refresh_from_db()
    assert record.county == "Butte"


def test_an_edit_with_a_reason_is_saved_with_the_reason_in_change_history(client):
    record = diversion()
    client.post(reverse("recharge:flood_edit", args=[record.pk]), record_post(county="Sutter", reason=REASON))
    record.refresh_from_db()
    assert record.county == "Sutter"
    event = record.events.filter(pgh_label="update").order_by("pgh_id").last()
    assert event.pgh_context.metadata["note"] == REASON


# -- the record page ---------------------------------------------------------
def test_the_page_shows_two_points_a_linked_parcel_and_an_apn_as_text(client):
    record = diversion(max_inundated_acres=D("12.00"))
    FloodRechargePoint.objects.create(diversion=record, name="Pump north", location=Point(-121.84, 39.6))
    FloodRechargePoint.objects.create(diversion=record, name="Pump south", location=Point(-121.85, 39.5))
    parcel = ParcelFactory(parcel_number="021-060-005-000", area_acres=D("40.50"))
    FloodRechargeParcel.objects.create(diversion=record, apn=parcel.parcel_number, parcel=parcel)
    FloodRechargeParcel.objects.create(diversion=record, apn="021-060-009-000")
    body = words(page(client, record))
    for shown in ("Pump north", "Pump south", "-121.84000", "39.60000",
                  "021-060-005-000", "021-060-009-000", "40.50", "12.00"):
        assert shown in body


def test_a_positive_longitude_saves_and_is_warned_beside_it(client):
    record = diversion()
    url = reverse("recharge:flood_point_add", args=[record.pk])
    response = client.post(url, {"name": "Pump 1", "latitude": "39.6", "longitude": "121.84",
                                 "point_of_diversion": ""})
    assert response.status_code == 302
    assert record.points.get().location.x == 121.84
    assert "data-positive-longitude" in page(client, record)


def test_a_point_of_diversion_on_file_fills_blank_coordinates_and_name(client):
    record = diversion()
    pod = PointOfDiversionFactory(location=Point(-120.5, 37.25))
    client.post(reverse("recharge:flood_point_add", args=[record.pk]),
                {"name": "", "latitude": "", "longitude": "", "point_of_diversion": pod.pk})
    point = record.points.get()
    assert (point.name, point.location.x, point.location.y) == (pod.name, -120.5, 37.25)


def test_a_latitude_off_the_globe_is_refused(client):
    record = diversion()
    response = client.post(reverse("recharge:flood_point_add", args=[record.pk]),
                           {"name": "Pump 1", "latitude": "95", "longitude": "-121", "point_of_diversion": ""})
    assert response.status_code == 200
    assert record.points.count() == 0


@pytest.mark.parametrize("kind", ["point", "parcel"])
def test_a_point_or_parcel_row_is_edited_and_removed_only_with_a_reason(client, kind):
    record = diversion()
    if kind == "point":
        row = FloodRechargePoint.objects.create(diversion=record, name="Pump 1", location=Point(-121.84, 39.6))
        data = {"name": "Pump 2", "latitude": "39.6", "longitude": "-121.84", "point_of_diversion": ""}
        changed = ("name", "Pump 2")
    else:
        row = FloodRechargeParcel.objects.create(diversion=record, apn="1")
        data = {"apn": "2", "parcel": ""}
        changed = ("apn", "2")
    model = type(row)
    edit = reverse(f"recharge:flood_{kind}_edit", args=[record.pk, row.pk])
    remove = reverse(f"recharge:flood_{kind}_remove", args=[record.pk, row.pk])

    client.post(edit, {**data, "reason": ""})
    client.post(remove, {"reason": ""})
    row.refresh_from_db()
    assert getattr(row, changed[0]) != changed[1]

    client.post(edit, {**data, "reason": REASON})
    row.refresh_from_db()
    assert getattr(row, changed[0]) == changed[1]
    client.post(remove, {"reason": REASON})
    assert not model.objects.filter(pk=row.pk).exists()
    notes = [e.pgh_context.metadata.get("note") for e in model.pgh_event_model.objects.filter(pgh_obj_id=row.pk)
             if e.pgh_context]
    assert notes.count(REASON) >= 2


def test_an_apn_already_on_the_record_is_refused_beside_the_field(client):
    record = diversion()
    FloodRechargeParcel.objects.create(diversion=record, apn="1")
    response = client.post(reverse("recharge:flood_parcel_add", args=[record.pk]), {"apn": "1", "parcel": ""})
    assert response.status_code == 200
    assert record.parcels.count() == 1


def test_a_parcel_on_file_fills_a_blank_apn(client):
    record = diversion()
    parcel = ParcelFactory(parcel_number="021-060-005-000")
    client.post(reverse("recharge:flood_parcel_add", args=[record.pk]), {"apn": "", "parcel": parcel.pk})
    assert record.parcels.get().apn == "021-060-005-000"


# -- the three reports -------------------------------------------------------
def test_a_report_sent_to_the_board_only_still_shows_the_gsa_side_due(client):
    record = diversion(preliminary_sent_board_at=at(2026, 1, 6, 9, 15))
    body = page(client, record)
    assert "Jan 6, 2026" in cell(body, "preliminary", "board")
    assert "Jan 17, 2026" not in cell(body, "preliminary", "board")
    assert "Jan 17, 2026" in cell(body, "preliminary", "gsa")


def test_a_report_past_its_date_says_so_with_the_date(client):
    record = diversion(started_at=at(2025, 12, 1, 8, 0), notice_sent_board_at=at(2025, 12, 2, 8, 0))
    body = page(client, record)
    assert 'data-state="past"' in re.search(r'<td[^>]*id="report-preliminary-board".*?</td>', body, re.S).group(0)
    assert "Dec 15, 2025" in cell(body, "preliminary", "board")
    assert 'data-state="sent"' in re.search(r'<td[^>]*id="report-notice-board".*?</td>', body, re.S).group(0)
    assert "Dec 3, 2025" not in cell(body, "notice", "board")


def test_with_no_applicable_gsa_only_the_board_side_shows(client):
    record = diversion(no_applicable_gsa=True)
    body = page(client, record)
    assert cell(body, "notice", "board") is not None
    assert cell(body, "notice", "gsa") is None
    assert reverse("recharge:flood_sent_edit", args=[record.pk, "notice", "gsa"]) not in body


def test_marking_a_report_sent_stores_the_time(client):
    record = diversion()
    response = client.post(reverse("recharge:flood_sent_edit", args=[record.pk, "notice", "gsa"]),
                           {"sent_at": "2026-01-04T10:30", "reason": ""})
    assert response.status_code == 302
    record.refresh_from_db()
    assert record.notice_sent_gsa_at == at(2026, 1, 4, 10, 30)
    assert record.notice_sent_board_at is None


def test_changing_a_sent_time_needs_a_reason(client):
    record = diversion(final_sent_board_at=at(2026, 1, 4, 10, 30))
    url = reverse("recharge:flood_sent_edit", args=[record.pk, "final", "board"])
    client.post(url, {"sent_at": "2026-01-05T08:00", "reason": ""})
    record.refresh_from_db()
    assert record.final_sent_board_at == at(2026, 1, 4, 10, 30)
    client.post(url, {"sent_at": "", "reason": REASON})
    record.refresh_from_db()
    assert record.final_sent_board_at is None


def test_no_gsa_side_can_be_marked_when_no_gsa_applies(client):
    record = diversion(no_applicable_gsa=True)
    response = client.post(reverse("recharge:flood_sent_edit", args=[record.pk, "notice", "gsa"]),
                           {"sent_at": "2026-01-04T10:30"})
    assert response.status_code == 404
    record.refresh_from_db()
    assert record.notice_sent_gsa_at is None


def test_a_sent_time_later_than_now_is_refused_beside_the_field(client):
    record = diversion()
    url = reverse("recharge:flood_sent_edit", args=[record.pk, "notice", "board"])
    body = words(client.post(url, {"sent_at": "2026-01-08T12:01"}).content.decode())
    record.refresh_from_db()
    assert record.notice_sent_board_at is None
    assert "This time is later than now." in body
    client.post(url, {"sent_at": "2026-01-08T12:00"})
    record.refresh_from_db()
    assert record.notice_sent_board_at == at(2026, 1, 8, 12, 0)


def test_parcels_named_adds_each_linked_parcel_once_and_leaves_out_a_voided_one(client):
    record = diversion()
    first, second, gone = (ParcelFactory(area_acres=D(a)) for a in ("40.00", "25.50", "1000.00"))
    for apn, parcel in (("1", first), ("2", first), ("3", second), ("4", gone)):
        FloodRechargeParcel.objects.create(diversion=record, apn=apn, parcel=parcel)
    type(gone).objects.filter(pk=gone.pk).update(voided_at=at(2026, 1, 7, 8, 0), void_reason=REASON)
    named = re.search(r"Parcels named: ([\d,.]+) acres", words(page(client, record))).group(1)
    assert named == "65.50"


@pytest.mark.parametrize("voided", [False, True])
def test_the_no_sending_note_shows_to_a_reader_and_on_a_voided_record(voided):
    record = diversion()
    if voided:
        FloodRechargeDiversion.objects.filter(pk=record.pk).update(voided_at=NOW, void_reason=REASON)
    c = Client()
    c.force_login(_user("viewer", read_only=True))
    # Default wording, approved by the maintainer on 2026-12-30. To change the wording, update this test in the same commit.
    assert "OpenH2O does not send anything to the State Water Board or the GSA." in words(page(c, record))


def test_the_administration_site_deletes_no_flood_record_and_edits_no_estimate(rf):
    request = rf.get("/")
    request.user = _user("root", is_staff=True, is_superuser=True)
    model_admin = admin.site._registry[FloodRechargeDiversion]
    assert model_admin.has_delete_permission(request) is False
    inlines = {i.model: i for i in model_admin.get_inline_instances(request)}
    assert [i.has_delete_permission(request) for i in inlines.values()] == [False] * len(inlines)
    estimate = inlines[FloodRechargeEstimate]
    assert (estimate.has_add_permission(request, None), estimate.has_change_permission(request)) == (False, False)


# -- estimates, void, sites --------------------------------------------------
def test_an_estimate_is_added_and_corrected_on_the_generic_screen(client):
    record = diversion()
    client.post(reverse("recharge:flood_estimate_add", args=[record.pk]),
                {"as_of": "2026-01-05", "acre_feet": "50", "note": ""})
    old = record.estimates.get()
    response = client.post(reverse("core:record_correct", args=["flood_estimate", old.pk]),
                           {"as_of": "2026-01-05", "acre_feet": "60", "reason": REASON})
    assert response.status_code == 200
    assert [e.acre_feet for e in FloodRechargeEstimate.objects.current()] == [D("60.0000")]
    assert "60.00" in words(response.content.decode())


def test_an_estimate_is_voided_on_the_generic_screen(client):
    record = diversion()
    estimate = FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    client.post(reverse("core:record_void", args=["flood_estimate", estimate.pk]), {"void_reason": REASON})
    estimate.refresh_from_db()
    assert estimate.void_reason == REASON


def test_voiding_keeps_the_record_and_takes_its_controls_away(client):
    record = diversion()
    response = client.post(reverse("core:record_void", args=["flood_diversion", record.pk]), {"void_reason": REASON})
    assert response.headers["HX-Redirect"] == reverse("recharge:flood_detail", args=[record.pk])
    record.refresh_from_db()
    assert record.void_reason == REASON
    body = page(client, record)
    assert REASON in body
    for name, args in [("flood_edit", [record.pk]), ("flood_point_add", [record.pk]),
                       ("flood_sent_edit", [record.pk, "notice", "board"])]:
        url = reverse(f"recharge:{name}", args=args)
        assert f'"{url}"' not in body
        assert client.post(url, {}).status_code == 404


def test_a_recharge_site_named_on_the_record_lists_it(client):
    site = RechargeSiteFactory()
    record = diversion(recharge_site=site)
    body = client.get(reverse("recharge:detail", args=[site.pk])).content.decode()
    assert reverse("recharge:flood_detail", args=[record.pk]) in body


# -- who may write -----------------------------------------------------------
def _write_urls(record, point, parcel):
    one = [record.pk]
    return [
        reverse("recharge:flood_add"),
        reverse("recharge:flood_edit", args=one),
        reverse("recharge:flood_point_add", args=one),
        reverse("recharge:flood_point_edit", args=[record.pk, point.pk]),
        reverse("recharge:flood_point_remove", args=[record.pk, point.pk]),
        reverse("recharge:flood_parcel_add", args=one),
        reverse("recharge:flood_parcel_edit", args=[record.pk, parcel.pk]),
        reverse("recharge:flood_parcel_remove", args=[record.pk, parcel.pk]),
        reverse("recharge:flood_estimate_add", args=one),
        reverse("recharge:flood_sent_edit", args=[record.pk, "notice", "board"]),
        reverse("recharge:flood_file_add", args=one),
    ]


@pytest.mark.parametrize("who, status", [("nobody", 302), ("viewer", 403)])
def test_every_post_is_refused_signed_out_and_to_a_viewer(who, status):
    record = diversion()
    point = FloodRechargePoint.objects.create(diversion=record, name="Pump 1", location=Point(-121.84, 39.6))
    parcel = FloodRechargeParcel.objects.create(diversion=record, apn="1")
    c = Client()
    if who == "viewer":
        c.force_login(_user("viewer", read_only=True))
    for url in _write_urls(record, point, parcel):
        response = c.post(url, {"reason": REASON})
        assert response.status_code == status, url
    assert (record.points.count(), record.parcels.count(), FloodRechargeDiversion.objects.count()) == (1, 1, 1)
