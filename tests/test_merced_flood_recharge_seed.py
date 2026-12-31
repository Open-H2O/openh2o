# SPDX-License-Identifier: AGPL-3.0-or-later
"""The demonstration's one flood recharge record, from ``seed_merced_recharge_events``."""
import datetime as dt
from decimal import Decimal as D
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounting.models import AccountCredit, AllocationCarryover
from core import demonstration as demo
from core.models import SiteConfig
from parcels.models import ParcelLedger
from recharge import flood
from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeFile,
    FloodRechargeParcel,
    FloodRechargePoint,
)
from tests.factories import (
    BoundaryFactory,
    ParcelFactory,
    PointOfDiversionFactory,
    PointOfDiversionParcelFactory,
)
from tests.test_merced_recharge_events import _fixture

pytestmark = pytest.mark.django_db


def _ground():
    """The seed's needs, with two fields on the river diversion."""
    _fixture()
    pod = PointOfDiversionFactory(name="MER-POD-009-DEMO Bottomlands Riparian Take")
    for number, acres in (("MER-APN-075", "79.81"), ("MER-APN-076", "133.26")):
        parcel = ParcelFactory(parcel_number=number, area_acres=D(acres))
        PointOfDiversionParcelFactory(point_of_diversion=pod, parcel=parcel)


def _seed():
    call_command("seed_merced_recharge_events", stdout=StringIO())


def _made():
    return tuple(
        model.objects.count()
        for model in (
            FloodRechargeDiversion, FloodRechargePoint, FloodRechargeParcel,
            FloodRechargeEstimate, FloodRechargeFile,
        )
    )


def test_a_second_run_leaves_one_record_two_points_and_three_estimates():
    _ground()

    _seed()
    _seed()

    assert _made() == (1, 2, 2, 3, 0)
    rows = FloodRechargeParcel.objects.all()
    assert sorted(r.apn for r in rows) == ["MER-APN-075", "MER-APN-076"]
    assert all(r.parcel.parcel_number == r.apn for r in rows)


def test_the_record_credits_nothing():
    _ground()
    _seed()
    before = (
        ParcelLedger.objects.count(), AccountCredit.objects.count(),
        AllocationCarryover.objects.count(),
    )

    FloodRechargeDiversion.objects.all().delete()
    _seed()
    assert FloodRechargeDiversion.objects.count() == 1

    assert before == (
        ParcelLedger.objects.count(), AccountCredit.objects.count(),
        AllocationCarryover.objects.count(),
    )


def test_every_report_was_sent_in_order_and_by_its_date():
    _ground()
    _seed()
    record = FloodRechargeDiversion.objects.get()
    assert (record.waterbody, record.diverter_name) == (
        "Merced River", "Halvern Irrigation District"
    )
    assert dt.date(2026, 1, 1) <= timezone.localtime(record.started_at).date()
    assert timezone.localtime(record.ended_at).date() < dt.date(2026, 3, 1)

    states = flood.report_states(record)

    assert [s.state for s in states] == ["sent"] * 6
    for state in states:
        limit = state.due
        sent = state.sent_at if state.report == "notice" else timezone.localtime(state.sent_at).date()
        assert sent <= limit, (state.report, state.recipient)
    board = [getattr(record, f"{r}_sent_board_at") for r in flood.REPORTS]
    assert record.started_at < board[0] < board[1] < record.ended_at < board[2]


def test_the_estimates_grow_between_the_start_and_the_final_report():
    _ground()
    _seed()
    record = FloodRechargeDiversion.objects.get()
    estimates = list(record.estimates.order_by("as_of"))

    amounts = [e.acre_feet for e in estimates]
    assert amounts == sorted(amounts) and len(set(amounts)) == 3
    assert estimates[0].as_of >= timezone.localtime(record.started_at).date()
    assert estimates[-1].as_of <= timezone.localtime(record.final_sent_board_at).date()
    # Each report has an estimate on or before the day it was sent.
    for report in flood.REPORTS:
        day = timezone.localtime(getattr(record, f"{report}_sent_board_at")).date()
        assert flood.estimate_as_of(estimates, day) is not None


@pytest.mark.parametrize("demonstration", [True, False])
def test_the_list_the_record_and_the_sheet_carry_the_demo_chip(demonstration):
    _ground()
    _seed()
    SiteConfig.objects.create(demonstration_mode=demonstration)
    record = FloodRechargeDiversion.objects.get()
    client = Client()
    client.force_login(get_user_model().objects.create_user(username="v", password="x"))

    for name, args in (("flood_list", []), ("flood_detail", [record.pk]), ("flood_sheet", [record.pk])):
        body = client.get(reverse(f"recharge:{name}", args=args)).content.decode()
        assert ("badge-demo" in body) is demonstration, name


def test_removing_the_demonstration_takes_the_record_out():
    _ground()
    _seed()
    BoundaryFactory(name=demo.DEMONSTRATION_BOUNDARY)
    SiteConfig.objects.create(agency_name=demo.DEMONSTRATION_NAME, demonstration_mode=True)

    assert _made()[0] == 1

    call_command("remove_demonstration", stdout=StringIO())

    assert _made() == (0, 0, 0, 0, 0)


def _printed():
    out = StringIO()
    call_command("seed_merced_recharge_events", stdout=out)
    return "flood recharge record" in out.getvalue()


def test_the_seed_says_it_added_the_record_only_when_it_did():
    _ground()

    assert (_printed(), _printed()) == (True, False)


@pytest.mark.parametrize("changed", [
    {"started_at": dt.datetime(2025, 1, 6, 15, 30, tzinfo=dt.timezone.utc)},
    {"facility_name": "Another name"},
])
def test_an_edited_demonstration_record_is_not_added_again(changed):
    _ground()
    _seed()
    FloodRechargeDiversion.objects.update(**changed)

    assert _printed() is False
    assert FloodRechargeDiversion.objects.count() == 1


def test_records_a_person_made_do_not_stop_the_seed():
    _ground()
    _seed()
    one = FloodRechargeDiversion.objects.get()
    FloodRechargeDiversion.objects.create(
        diverter_name=one.diverter_name, waterbody=one.waterbody, started_at=one.started_at
    )

    _seed()

    assert FloodRechargeDiversion.objects.count() == 2
