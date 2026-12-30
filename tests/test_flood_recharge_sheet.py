# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sheet a person copies onto the Board's form: its sections and figures."""
import datetime as dt
import html
import re
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.files.base import ContentFile
from django.test import Client
from django.urls import reverse
from django.utils.html import strip_tags

from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeFile,
    FloodRechargeParcel,
    FloodRechargePoint,
)

pytestmark = pytest.mark.django_db

PT = ZoneInfo("America/Los_Angeles")


def at(*parts):
    return dt.datetime(*parts, tzinfo=PT)


@pytest.fixture(autouse=True)
def pacific(settings, tmp_path):
    settings.TIME_ZONE = "America/Los_Angeles"
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def client():
    c = Client()
    c.force_login(get_user_model().objects.create_user(username="clerk", password="x"))
    return c


def on(monkeypatch, *parts):
    moment = at(*parts)
    monkeypatch.setattr("django.utils.timezone.now", lambda: moment)


def diversion(**values):
    fields = {"diverter_name": "Alder Farms", "waterbody": "Butte Creek", "county": "Butte",
              "started_at": at(2026, 1, 3, 19, 53), "ended_at": at(2026, 1, 10, 1, 0),
              "gsas": "Alder GSA", "max_inundated_acres": D("40.00"),
              "preliminary_sent_gsa_at": at(2026, 1, 9, 8, 0), "final_sent_gsa_at": at(2026, 1, 11, 8, 0)}
    fields.update(values)
    record = FloodRechargeDiversion.objects.create(**fields)
    for day, volume in ((5, "50"), (10, "95")):
        FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, day), acre_feet=D(volume))
    return record


def sheet(client, record, report):
    response = client.get(reverse("recharge:flood_sheet", args=[record.pk]), {"report": report})
    assert response.status_code == 200
    return response.content.decode()


def words(markup):
    return " ".join(strip_tags(markup).split())


def section(markup, number):
    found = re.search(rf'<section id="sheet-{number}">(.*?)</section>', markup, re.S)
    return None if found is None else words(found.group(1))


@pytest.mark.parametrize("report, last", [("notice", 7), ("preliminary", 14), ("final", 14)])
def test_each_report_prints_its_own_sections(client, monkeypatch, report, last):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = sheet(client, diversion(), report)
    printed = [n for n in range(1, 16) if section(body, n) is not None]
    assert printed == list(range(1, last + 1))


def test_coordinates_print_to_five_places_with_the_sign_kept_and_numbered(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion()
    for name, longitude in (("A", -121.84), ("B", -121.85), ("C", 121.86)):
        FloodRechargePoint.objects.create(diversion=record, name=name, location=Point(longitude, 39.6))
    found = section(sheet(client, record, "notice"), 6)
    for shown in ("POD #1", "POD #2", "POD #3", "-121.84000", "-121.85000", "121.86000", "39.60000"):
        assert shown in found
    assert "-121.86" not in found


def test_the_notice_carries_the_time_the_apns_and_the_map_file(client, monkeypatch):
    on(monkeypatch, 2026, 1, 6, 9, 0)
    record = diversion()
    for apn in ("021-060-005-000", "021-060-009-000"):
        FloodRechargeParcel.objects.create(diversion=record, apn=apn)
    FloodRechargeFile.objects.create(
        diversion=record, kind="map", file=ContentFile(b"%PDF-", name="x.pdf"),
        original_name="inundation.pdf", content_type="application/pdf", size=5,
    )
    body = sheet(client, record, "notice")
    assert "Jan 3, 2026, 7:53 PM PST" in section(body, 2)
    assert "inundation.pdf" in section(body, 5)
    assert "021-060-005-000, 021-060-009-000" in section(body, 7)
    assert "Jan 6, 2026" in words(body)


def test_a_sheet_prints_the_latest_estimate_on_or_before_the_day_it_is_opened(client, monkeypatch):
    record = diversion()
    on(monkeypatch, 2026, 1, 6, 9, 0)
    assert "50.00" in section(sheet(client, record, "notice"), 4)
    on(monkeypatch, 2026, 1, 12, 9, 0)
    final = sheet(client, record, "final")
    assert "95.00" in section(final, 4)
    assert "95.00" in section(final, 10)
    assert "50.00" not in words(final)


def test_the_preliminary_has_no_end_date_and_the_final_has_one(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion()
    preliminary = section(sheet(client, record, "preliminary"), 9)
    assert "Jan 3, 2026" in preliminary and "Jan 10, 2026" not in preliminary
    final = section(sheet(client, record, "final"), 9)
    assert "Jan 3, 2026" in final and "Jan 10, 2026" in final
    assert "PM" not in final


def test_section_13_carries_that_reports_gsa_sent_date(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion()
    preliminary = section(sheet(client, record, "preliminary"), 13)
    assert "Alder GSA" in preliminary and "Jan 9, 2026" in preliminary
    final = section(sheet(client, record, "final"), 13)
    assert "Jan 11, 2026" in final and "Jan 9, 2026" not in final
    assert "40.00" in section(sheet(client, record, "final"), 11)


def test_with_no_applicable_gsa_section_13_names_none_and_has_no_date(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion(no_applicable_gsa=True, gsas="")
    found = section(sheet(client, record, "final"), 13)
    assert "Jan 11, 2026" not in found
    assert 'id="sheet-no-gsa"' in sheet(client, record, "final")


def test_the_self_certification_boxes_are_printed_unticked(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = sheet(client, diversion(), "preliminary")
    assert body.count("data-statement") == 18
    assert "checked" not in re.search(r'<section id="sheet-14">(.*?)</section>', body, re.S).group(1).replace(
        "unchecked", "")


BOARD_FORM = """
Any barns, ponds, or lands where manure or waste from an animal facility that generates
waste from the feeding and housing of animals for more than 45 days per year in a confined
area that is not vegetated are applied.

Any agricultural field that has been identified as an outlier with respect to nitrogen
application by any of the following: The board, appropriate regional board,
agricultural coalition charged with implementation of the Irrigated Lands Regulatory
Program.

Any area that could cause damage to critical levees, infrastructure, wastewater and drinking
water systems, drinking water wells or drinking water supplies, or exacerbate the threat of
flood and other health and safety concerns.

Any area that has not been in active irrigated agricultural cultivation within the past three
years, including grazing lands, annual grasslands, and natural habitats. This limitation does
not apply to facilities already constructed for the purpose of groundwater recharge or
managed wetlands.

Diversions utilize existing infrastructure.

Diversions do not require new permanent construction.

Diversions utilize temporary pumps.

Diversions from tributaries to the Sacramento-San Joaquin Delta would occur under excess
conditions as described in Water Board's Technical Guidance document.

Screens constructed of any rigid material, perforated, woven, or slotted, that provides water
passage while physically excluding fish.

Screen face is parallel to the flow and adjacent to the water\u2019s edge.

Upstream and downstream transitions to the screen structure are designed and constructed
to minimize eddies upstream of, in front of, and downstream of the screen, while
minimizing entrainment to the degree feasible.

Diverter has reviewed fish screen recommendations and design parameters as described in
Water Board's Technical Guidance document.

Has adopted a local plan of flood control.

Has considered flood risk as part of its most recently adopted general plan.

Diversion trigger identified by local or regional agency in a Proclaimed Drought County, per
Executive Order N-16-25.

Has given notice via its internet website/electronic distribution list/emergency notification
service/another means of public notice, that flows downstream of the point of diversion are
at imminent risk of flooding and inundation of land, roads, or structures. Request provide
notice as attachment.

Ceased when the flood conditions described in the public notice have abated to the point
there is no longer a risk of flooding.

PERSON OR ENTITY MAKING THE DIVERSION FOR GROUNDWATER RECHARGE
DOES NOT CLAIM ANY WATER RIGHT BASED ON THAT DIVERSION AND RECHARGE.
"""
BOARD_PAGE = ("https://www.waterboards.ca.gov/waterrights/water_issues/programs/"
              "groundwater-recharge/recharge-diversions.html")


def test_section_14_is_the_boards_eighteen_statements_word_for_word(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = sheet(client, diversion(), "final")
    printed = [html.unescape(words(li)) for li in re.findall(r"<li data-statement>(.*?)</li>", body, re.S)]
    board = [" ".join(block.split()) for block in BOARD_FORM.strip().split("\n\n")]
    assert len(board) == 18
    assert printed == board


def test_the_sheet_links_the_boards_page_and_gives_no_email_address(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = sheet(client, diversion(), "final")
    assert f'href="{BOARD_PAGE}"' in body
    assert "FloodDiversion@waterboards.ca.gov" not in body


def test_section_13_labels_the_gsa_date_as_the_form_does(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = sheet(client, diversion(), "final")
    # Default wording, approved by the maintainer on 2026-12-30. To change the wording, update this test in the same commit.
    assert "<dt>Date of notification</dt><dd>Jan 11, 2026</dd>" in body


def test_the_preliminary_shows_a_dash_for_the_end_date(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    assert "<dt>Ended</dt><dd>&mdash;</dd>" in sheet(client, diversion(), "preliminary")


def test_the_sheet_says_it_is_not_submitted_to_the_state(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    body = words(sheet(client, diversion(), "notice"))
    # Default wording, approved by the maintainer on 2026-12-30. To change the wording, update this test in the same commit.
    assert "OpenH2O does not submit reports to the state." in body


def test_the_record_page_opens_each_reports_sheet(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion()
    body = client.get(reverse("recharge:flood_detail", args=[record.pk])).content.decode()
    for report in ("notice", "preliminary", "final"):
        assert f'{reverse("recharge:flood_sheet", args=[record.pk])}?report={report}' in body


def test_an_unknown_report_or_a_voided_record_has_no_sheet(client, monkeypatch):
    on(monkeypatch, 2026, 1, 12, 9, 0)
    record = diversion()
    url = reverse("recharge:flood_sheet", args=[record.pk])
    assert client.get(url, {"report": "annual"}).status_code == 404
    assert Client().get(url, {"report": "notice"}).status_code == 302
    FloodRechargeDiversion.objects.filter(pk=record.pk).update(voided_at=at(2026, 1, 12, 8, 0))
    assert client.get(url, {"report": "notice"}).status_code == 404
