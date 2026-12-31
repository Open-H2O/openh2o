# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flood recharge record: what it keeps, what it refuses, and what it never writes.

A diversion under Water Code 1242.1 has its own record. It credits no water
account and puts nothing in a basin's recharge pool, even when it names a
recharge site that has both a zone and an account.
"""
import datetime as dt
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from django.urls import reverse

from accounting.models import AccountCredit, AllocationCarryover, CalculationRequest, WaterAccount
from core.changes import changes_for
from core.corrections import correct, void
from parcels.models import ParcelLedger
from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeParcel,
    FloodRechargePoint,
)

from .factories import ParcelFactory, RechargeSiteFactory, ZoneFactory

pytestmark = pytest.mark.django_db

PT = ZoneInfo("America/Los_Angeles")
REASON = "typed on the wrong record"


def at(*parts):
    return dt.datetime(*parts, tzinfo=PT)


def diversion(**values):
    fields = {"diverter_name": "Alder Farms", "waterbody": "Butte Creek",
              "started_at": at(2026, 1, 3, 19, 53)}
    fields.update(values)
    return FloodRechargeDiversion.objects.create(**fields)


def person():
    return get_user_model().objects.create_user(username="clerk", password="x")


def test_a_record_is_saved_with_only_the_diverter_the_waterbody_and_the_start():
    record = diversion()
    record.full_clean()
    stored = FloodRechargeDiversion.objects.get(pk=record.pk)
    assert stored.ended_at is None
    assert stored.no_applicable_gsa is False
    assert stored.started_at.astimezone(PT).strftime("%Y-%m-%d %H:%M") == "2026-01-03 19:53"
    assert [
        getattr(stored, f"{report}_sent_{recipient}_at")
        for report in ("notice", "preliminary", "final")
        for recipient in ("board", "gsa")
    ] == [None] * 6


@pytest.mark.parametrize("name", ["diverter_name", "waterbody", "started_at"])
def test_the_required_fields_are_required(name):
    record = FloodRechargeDiversion(diverter_name="Alder Farms", waterbody="Butte Creek",
                                    started_at=at(2026, 1, 3, 19, 53))
    setattr(record, name, None if name == "started_at" else "")
    with pytest.raises(ValidationError) as refused:
        record.full_clean()
    assert list(refused.value.message_dict) == [name]


def test_an_end_before_the_start_is_refused_by_the_form_check_and_the_table():
    record = FloodRechargeDiversion(diverter_name="Alder Farms", waterbody="Butte Creek",
                                    started_at=at(2026, 1, 3, 19, 53), ended_at=at(2026, 1, 3, 19, 52))
    with pytest.raises(ValidationError) as refused:
        record.full_clean()
    assert list(refused.value.message_dict) == ["ended_at"]
    with pytest.raises(IntegrityError), transaction.atomic():
        record.save()


def test_an_end_at_the_start_is_accepted():
    diversion(ended_at=at(2026, 1, 3, 19, 53)).full_clean()


def test_a_start_in_2029_saves():
    record = diversion(started_at=at(2029, 2, 1, 8, 0))
    record.full_clean()
    assert FloodRechargeDiversion.objects.filter(pk=record.pk).exists()


@pytest.mark.parametrize(
    "longitude, latitude, accepted",
    [
        (-121.84, 39.6, True),
        (121.84, 39.6, True),  # the sign left off saves; the page warns beside it
        (-180.0, -90.0, True),
        (-180.5, 39.6, False),
        (-121.84, 90.5, False),
    ],
)
def test_a_point_keeps_its_coordinates_inside_the_globe(longitude, latitude, accepted):
    point = FloodRechargePoint(diversion=diversion(), name="Pump 1", location=Point(longitude, latitude, srid=4326))
    if accepted:
        point.full_clean()
    else:
        with pytest.raises(ValidationError) as refused:
            point.full_clean()
        assert list(refused.value.message_dict) == ["location"]


def test_an_apn_is_kept_as_written_and_is_named_once_per_record():
    record = diversion()
    FloodRechargeParcel.objects.create(diversion=record, apn="021-060-005-000")
    assert record.parcels.get().apn == "021-060-005-000"
    with pytest.raises(IntegrityError), transaction.atomic():
        FloodRechargeParcel.objects.create(diversion=record, apn="021-060-005-000")
    FloodRechargeParcel.objects.create(diversion=diversion(), apn="021-060-005-000")


@pytest.mark.parametrize("volume", ["0", "-1"])
def test_an_estimate_is_more_than_zero(volume):
    estimate = FloodRechargeEstimate(diversion=diversion(), as_of=dt.date(2026, 1, 5), acre_feet=D(volume))
    with pytest.raises(ValidationError) as refused:
        estimate.full_clean()
    assert list(refused.value.message_dict) == ["acre_feet"]
    with pytest.raises(IntegrityError), transaction.atomic():
        estimate.save()


def test_a_revised_estimate_keeps_the_old_one():
    old = FloodRechargeEstimate.objects.create(diversion=diversion(), as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    correct(old, user=person(), reason=REASON, changes={"acre_feet": D("60")})
    assert list(FloodRechargeEstimate.objects.order_by("pk").values_list("acre_feet", flat=True)) == [
        D("50.0000"), D("60.0000"),
    ]
    assert [e.acre_feet for e in FloodRechargeEstimate.objects.current()] == [D("60.0000")]


def test_a_voided_record_stays_on_file_and_its_estimates_no_longer_count():
    record = diversion()
    FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    assert void(record, user=person(), reason=REASON) == []
    assert FloodRechargeDiversion.objects.get(pk=record.pk).void_reason == REASON
    assert FloodRechargeDiversion.objects.current().count() == 0
    assert FloodRechargeEstimate.objects.current().count() == 0
    assert FloodRechargeEstimate.objects.count() == 1


def test_the_record_and_each_child_keep_change_history():
    record = diversion()
    point = FloodRechargePoint.objects.create(diversion=record, name="Pump 1", location=Point(-121.84, 39.6))
    parcel = FloodRechargeParcel.objects.create(diversion=record, apn="021-060-005-000")
    estimate = FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    for row in (record, point, parcel, estimate):
        assert [e.pgh_label for e in row.events.all()] == ["insert"]


def test_a_flood_points_coordinates_are_recorded_however_they_are_written():
    point = FloodRechargePoint.objects.create(diversion=diversion(), name="Pump 1", location=Point(-121.84, 39.6))
    FloodRechargePoint.objects.filter(pk=point.pk).update(location=Point(-121.85, 39.6, srid=4326))
    assert [(e.pgh_label, e.latitude, e.longitude) for e in point.events.order_by("pgh_id")] == [
        ("insert", 39.6, -121.84),
        ("before_update", 39.6, -121.84),
        ("update", 39.6, -121.85),
    ]


def test_a_longitude_changed_on_the_page_is_one_history_entry_with_the_reason(client):
    record = diversion()
    point = FloodRechargePoint.objects.create(diversion=record, name="Pump 1", location=Point(-121.84, 39.6))
    client.force_login(person())
    response = client.post(
        reverse("recharge:flood_point_edit", args=[record.pk, point.pk]),
        {"name": "Pump 1", "latitude": "39.6", "longitude": "-121.85", "point_of_diversion": "",
         "reason": "Read from the pump's GPS tag."},
    )
    assert response.status_code == 302

    changed, added = changes_for(point)
    assert added.action == "added"
    assert (changed.action, changed.note) == ("changed", "Read from the pump's GPS tag.")
    assert [(c.name, c.before, c.after) for c in changed.changes] == [("Longitude", "-121.84", "-121.85")]


def test_a_flood_record_writes_no_ledger_row_account_credit_or_pool_deposit():
    account = WaterAccount.objects.create(name="Alder", account_number="A-1", unit_kind="farm_unit")
    site = RechargeSiteFactory(zone=ZoneFactory(), water_account=account)
    parcel = ParcelFactory()

    def counts():
        return (ParcelLedger.objects.count(), AccountCredit.objects.count(),
                AllocationCarryover.objects.count(), CalculationRequest.objects.count())

    before = counts()
    record = diversion(recharge_site=site, ended_at=at(2026, 1, 10, 1, 0), max_inundated_acres=D("40"))
    FloodRechargePoint.objects.create(diversion=record, name="Pump 1", location=Point(-121.84, 39.6))
    FloodRechargeParcel.objects.create(diversion=record, apn=parcel.parcel_number, parcel=parcel)
    estimate = FloodRechargeEstimate.objects.create(diversion=record, as_of=dt.date(2026, 1, 5), acre_feet=D("50"))
    user = person()
    correct(estimate, user=user, reason=REASON, changes={"acre_feet": D("60")})
    void(record, user=user, reason=REASON)

    assert counts() == before
