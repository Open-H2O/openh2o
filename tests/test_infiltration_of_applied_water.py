# SPDX-License-Identifier: AGPL-3.0-or-later
"""Infiltration of applied water counts canal water and pumped water alike.

The consumptive-use balance (Dashboard, account and use area pages) lists under Uses the
crop's ET and the applied water the crop did not take up. Canal water the crop did not
take up is the month's delivery less the part the crop used: the part counted against its
need (``surface_water_af``) less any excess over that need (``over_delivery_af``). A run
with no canal step adds none. Every expected figure below is worked by hand from the
fixture.
"""
from datetime import date
from decimal import Decimal

import pytest

from accounting.models import CalculationRun
from accounting.services import account_consumptive_balance, consumptive_use_balance
from tests.factories import (
    ParcelFactory,
    ParcelLedgerFactory,
    ReportingPeriodFactory,
    UsageLocationFactory,
    WaterAccountFactory,
    WaterAccountParcelFactory,
    WellIrrigatedParcelFactory,
)

pytestmark = pytest.mark.django_db


def _run(parcel, period, *, gross_et, net_cu, precip, delivered=None, counted=None, excess="0",
         percolation_gw=None):
    """One parcel-month run with its canal step's three figures set explicitly."""
    return CalculationRun.objects.create(
        parcel=parcel,
        period=period,
        gross_et_af=Decimal(str(gross_et)),
        net_consumptive_use_af=Decimal(str(net_cu)),
        effective_precip_af=Decimal(str(precip)),
        surface_delivered_af=None if delivered is None else Decimal(str(delivered)),
        surface_water_af=None if counted is None else Decimal(str(counted)),
        over_delivery_af=Decimal(str(excess)),
        deep_percolation_gw_af=None if percolation_gw is None else Decimal(str(percolation_gw)),
        final_af=Decimal("0"),
    )


def _canal(parcel, rp, day, magnitude):
    """A canal delivery ledger row, stored negative."""
    return ParcelLedgerFactory(
        parcel=parcel,
        reporting_period=rp,
        effective_date=day,
        amount_acre_feet=Decimal(str(-abs(magnitude))),
        source_type="surface_diversion",
    )


def _canal_only(number):
    parcel = ParcelFactory(parcel_number=number)
    UsageLocationFactory(parcel=parcel)
    return parcel


def test_canal_water_the_crop_did_not_take_up_counts_under_uses():
    """12 AF delivered at 75 percent: 9 AF counted against a 9 AF need, 3 AF not taken up.

    Supplies 12 canal + 1 rain = 13; uses 10 crop ET + 3 infiltration = 13; balance 0.
    """
    rp = ReportingPeriodFactory()
    parcel = _canal_only("CANAL-ONLY-1")
    _run(parcel, "2024-03", gross_et=10, net_cu=9, precip=1, delivered=12, counted=9)
    _canal(parcel, rp, date(2024, 3, 1), 12)

    result = consumptive_use_balance([parcel.id], rp)

    assert result["water_not_consumed"] == Decimal("3")
    assert result["uses_total"] == Decimal("13")
    assert result["net_vs_supply"] == Decimal("0")


def test_a_short_canal_month_leaves_the_unmet_need_as_the_balance():
    """8 AF delivered, 6 counted against a 9 AF need: 2 AF not taken up, 3 AF of need unmet.

    Supplies 8 + 1 = 9; uses 10 + 2 = 12; balance -3, the need no recorded water met.
    """
    rp = ReportingPeriodFactory()
    parcel = _canal_only("CANAL-SHORT-1")
    _run(parcel, "2024-04", gross_et=10, net_cu=9, precip=1, delivered=8, counted=6)
    _canal(parcel, rp, date(2024, 4, 1), 8)

    result = consumptive_use_balance([parcel.id], rp)

    assert result["water_not_consumed"] == Decimal("2")
    assert result["net_vs_supply"] == Decimal("-3")


def test_canal_water_beyond_the_crops_need_is_infiltration_too():
    """20 AF delivered at 75 percent: 15 counted, 6 of it beyond a 9 AF need, so 11 not taken up.

    Supplies 20 + 1 = 21; uses 10 + 11 = 21; balance 0.
    """
    rp = ReportingPeriodFactory()
    parcel = _canal_only("CANAL-OVER-1")
    _run(parcel, "2024-05", gross_et=10, net_cu=9, precip=1, delivered=20, counted=15, excess=6)
    _canal(parcel, rp, date(2024, 5, 1), 20)

    result = consumptive_use_balance([parcel.id], rp)

    assert result["water_not_consumed"] == Decimal("11")
    assert result["net_vs_supply"] == Decimal("0")


def test_canal_and_pumped_water_not_taken_up_add_together():
    """A well field with canal water: 2.5 AF of pumped water and 2.5 AF of canal water not taken up."""
    rp = ReportingPeriodFactory()
    parcel = ParcelFactory(parcel_number="BOTH-1")
    WellIrrigatedParcelFactory(parcel=parcel)
    _run(parcel, "2024-06", gross_et=20, net_cu=17, precip=3, delivered=10, counted="7.5",
         percolation_gw="2.5")
    _canal(parcel, rp, date(2024, 6, 1), 10)

    result = consumptive_use_balance([parcel.id], rp)

    assert result["water_not_consumed"] == Decimal("5")


def test_an_accounts_infiltration_is_the_sum_of_its_use_areas():
    """3 AF from one canal use area and 11 AF from another: the account lists 14."""
    rp = ReportingPeriodFactory()
    account = WaterAccountFactory()
    first = _canal_only("ACCT-CANAL-1")
    second = _canal_only("ACCT-CANAL-2")
    WaterAccountParcelFactory(water_account=account, parcel=first)
    WaterAccountParcelFactory(water_account=account, parcel=second)
    _run(first, "2024-03", gross_et=10, net_cu=9, precip=1, delivered=12, counted=9)
    _canal(first, rp, date(2024, 3, 1), 12)
    _run(second, "2024-05", gross_et=10, net_cu=9, precip=1, delivered=20, counted=15, excess=6)
    _canal(second, rp, date(2024, 5, 1), 20)

    result = account_consumptive_balance(account, rp)

    assert result["water_not_consumed"] == Decimal("14")


def test_a_floor_above_zero_adds_no_canal_water_that_was_not_delivered():
    """A floor step set above 0 raises the month's running figure and stores the raise as
    over-delivery, canal water or not.

    No delivery, a 2 AF floor raise: the canal part is 0, not 2. 4 AF delivered, 3 AF
    counted, a 5 AF raise: 4 - (3 - 5) = 6 is more than was delivered, so the canal part
    is the 4 AF delivery.
    """
    rp = ReportingPeriodFactory()
    dry = _canal_only("FLOOR-DRY")
    _run(dry, "2024-03", gross_et=1, net_cu=1, precip=0, delivered=0, counted=0, excess=2)
    wet = _canal_only("FLOOR-WET")
    _run(wet, "2024-03", gross_et=4, net_cu=4, precip=0, delivered=4, counted=3, excess=5)
    _canal(wet, rp, date(2024, 3, 1), 4)

    assert consumptive_use_balance([dry.id], rp)["water_not_consumed"] == Decimal("0")
    assert consumptive_use_balance([wet.id], rp)["water_not_consumed"] == Decimal("4")
