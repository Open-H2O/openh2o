# SPDX-License-Identifier: AGPL-3.0-or-later
"""The map and notice files of a flood recharge record, and the page's map."""
import json
import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import MultiPolygon, Point, Polygon
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeFile,
    FloodRechargeParcel,
    FloodRechargePoint,
)

from .factories import ParcelFactory

pytestmark = pytest.mark.django_db

REASON = "typed on the wrong record"
PDF = b"%PDF-1.4\n%flood map\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def client():
    c = Client()
    c.force_login(get_user_model().objects.create_user(username="clerk", password="x"))
    return c


@pytest.fixture
def record():
    return FloodRechargeDiversion.objects.create(
        diverter_name="Alder Farms", waterbody="Butte Creek", started_at=timezone.now()
    )


def send(client, record, name, content, kind="map", browser_type="application/pdf"):
    return client.post(
        reverse("recharge:flood_file_add", args=[record.pk]),
        {"kind": kind, "file": SimpleUploadedFile(name, content, content_type=browser_type)},
    )


@pytest.mark.parametrize(
    "content, content_type, extension",
    [(PDF, "application/pdf", "pdf"), (PNG, "image/png", "png"), (JPEG, "image/jpeg", "jpg")],
)
def test_a_pdf_png_or_jpeg_is_kept_under_a_random_name_by_what_its_bytes_are(
    client, record, content, content_type, extension
):
    response = send(client, record, "my map.bin", content, browser_type="text/html")
    assert response.status_code == 302
    kept = record.files.get()
    assert (kept.content_type, kept.original_name, kept.size) == (content_type, "my map.bin", len(content))
    assert re.fullmatch(rf"recharge/flood/{record.pk}/[0-9a-f]{{32}}\.{extension}", kept.file.name)
    assert kept.file.read() == content


@pytest.mark.parametrize(
    "name, content",
    [
        ("drawing.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
        ("map.pdf", b"<html><body>not a map</body></html>"),
        ("big.pdf", PDF + b"0" * (11 * 1024 * 1024)),
    ],
    ids=["svg", "html-named-pdf", "eleven-megabytes"],
)
def test_other_files_are_refused_beside_the_control(client, record, name, content):
    response = send(client, record, name, content)
    assert response.status_code == 200
    assert "data-file-error" in response.content.decode()
    assert FloodRechargeFile.objects.count() == 0


def test_a_file_downloads_as_an_attachment_with_nosniff(client, record):
    send(client, record, "map.pdf", PDF)
    kept = record.files.get()
    url = reverse("recharge:flood_file_download", args=[record.pk, kept.pk])
    response = client.get(url)
    assert response.status_code == 200
    assert response["Content-Disposition"].startswith("attachment;")
    assert response["X-Content-Type-Options"] == "nosniff"
    assert b"".join(response.streaming_content) == PDF
    assert Client().get(url).status_code == 302


def test_a_file_is_voided_and_kept(client, record):
    send(client, record, "map.pdf", PDF)
    kept = record.files.get()
    page = reverse("recharge:flood_detail", args=[record.pk])
    client.post(reverse("core:record_void", args=["flood_file", kept.pk]), {"void_reason": REASON})
    kept.refresh_from_db()
    assert kept.void_reason == REASON
    assert FloodRechargeFile.objects.current().count() == 0
    assert kept.file.storage.exists(kept.file.name)
    assert REASON in client.get(page).content.decode()


def test_a_voided_record_takes_no_file(client, record):
    FloodRechargeDiversion.objects.filter(pk=record.pk).update(voided_at=timezone.now())
    assert send(client, record, "map.pdf", PDF).status_code == 404


def test_the_map_has_the_points_and_the_linked_parcel_outlines(client, record):
    ring = ((-121.85, 39.60), (-121.84, 39.60), (-121.84, 39.61), (-121.85, 39.61), (-121.85, 39.60))
    parcel = ParcelFactory(parcel_number="021-060-005-000", area_acres=D("40"),
                           geometry=MultiPolygon(Polygon(ring), srid=4326))
    FloodRechargeParcel.objects.create(diversion=record, apn=parcel.parcel_number, parcel=parcel)
    FloodRechargeParcel.objects.create(diversion=record, apn="021-060-009-000")
    FloodRechargePoint.objects.create(diversion=record, name="North", location=Point(-121.84, 39.6))
    FloodRechargePoint.objects.create(diversion=record, name="South", location=Point(-121.85, 39.5))
    body = client.get(reverse("recharge:flood_detail", args=[record.pk])).content.decode()

    def collection(element):
        found = re.search(rf'<script id="{element}" type="application/json">(.*?)</script>', body, re.S)
        return json.loads(found.group(1))["features"]

    points = collection("flood-map-points")
    outlines = collection("flood-map-parcels")
    assert [f["geometry"]["coordinates"] for f in points] == [[-121.84, 39.6], [-121.85, 39.5]]
    assert [f["geometry"]["type"] for f in outlines] == ["MultiPolygon"]
