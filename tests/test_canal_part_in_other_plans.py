# SPDX-License-Identifier: AGPL-3.0-or-later
"""Canal water counts the same whichever steps the calculation plan has switched on.

The seeded plan has four steps: crop ET, effective precipitation, canal water, and the
floor. A site may switch the floor step or the precipitation step off. The month must
still calculate, the canal water beyond the crop's need must still be stored on the run
(``over_delivery_af``), and the canal part of infiltration of applied water must come out
as it does under the seeded plan.

The fixture, worked by hand once:

* a 10-acre use area with crop ET of 304.8 mm, which is 1 foot, so 10.0000 AF;
* no rain on record, so effective precipitation is 0 when that step runs;
* 20 AF of canal water delivered, at the agency's 0.700 irrigation efficiency, so
  20 x 0.700 = 14.0000 AF the crop could use;
* the crop needed 10.0000 AF, so 14.0000 - 10.0000 = 4.0000 AF is beyond its need, and
  ETAW met by groundwater is 0.

The canal water the crop did not take up is 20 - (14 - 4) = 10.0000 AF.
Balance on a field with no meter: supplies 20 canal; uses 10 crop ET + 10 infiltration;
net 0. A metered field also reads 2 AF on its meter: the crop needed none of it after
canal water (10 - 14 is below 0), so all 2 AF is infiltration of pumped water; supplies
20 + 2 = 22, uses 10 + 10 + 2 = 22, net 0.

Runs in the web container (needs the database).
"""
import datetime as dt
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction

from accounting.models import CalculationPlan, CalculationRun
from accounting.services import consumptive_use_balance
from core.models import SiteConfig
from parcels.models import ParcelLedger
from tests.factories import WellIrrigatedParcelFactory
from tests.test_calculation_run import (
    _et_cache,
    _irrigate,
    _parcel,
    _precip_cache,
    _run,
    _surface_row,
)

pytestmark = pytest.mark.django_db

PERIOD = "2024-02"
ET_MM = 304.8  # 10.0000 AF over 10 acres

# The plan variants: which of the seeded plan's steps are switched off.
PLANS = {
    "seeded": (),
    "floor off": ("clamp_floor",),
    "rain off": ("subtract_effective_precip",),
    "floor and rain off": ("clamp_floor", "subtract_effective_precip"),
}


def _agency():
    config = SiteConfig.objects.first() or SiteConfig(agency_name="Canal test agency")
    config.default_irrigation_efficiency = Decimal("0.700")
    config.save()


def _plan(off):
    """The seeded plan with the named step types switched off."""
    call_command("seed_calculation_plan")
    plan = CalculationPlan.active()
    plan.steps.filter(step_type__in=off).update(enabled=False)
    return plan


def _field(number, *, well, meter_af=None, delivered="20", et_mm=ET_MM):
    parcel = _parcel(number, acres="10")
    _irrigate(parcel)
    if well:
        WellIrrigatedParcelFactory(parcel=parcel)
    _et_cache(parcel, period=PERIOD, et_mm=et_mm)
    if delivered:
        _surface_row(parcel, PERIOD, af=Decimal(delivered))
    if meter_af is not None:
        ParcelLedger.objects.create(
            parcel=parcel,
            transaction_date=dt.date(2024, 2, 15),
            effective_date=dt.date(2024, 2, 15),
            amount_acre_feet=-Decimal(meter_af),
            source_type="meter_reading",
        )
    return parcel


# --------------------------------------------------------------------------
# (1) and (3): more canal water than the crop needs, under every plan.
# --------------------------------------------------------------------------


@pytest.mark.parametrize("plan", list(PLANS))
@pytest.mark.parametrize(
    "kind, well, meter_af, pumped_not_taken_up, net",
    [
        ("well", True, None, "0", "0"),
        ("metered", True, "2", "2", "0"),
        ("no well", False, None, "0", "0"),
    ],
)
def test_canal_water_beyond_need_counts_alike_under_every_plan(
    plan, kind, well, meter_af, pumped_not_taken_up, net
):
    """4.0000 AF beyond need is stored, ETAW met by groundwater is 0, and the canal part
    is 10.0000 AF, whichever steps are on (worked in the module docstring)."""
    _agency()
    _plan(PLANS[plan])
    parcel = _field(f"CANAL-{kind}", well=well, meter_af=meter_af)

    call_command("run_calculations", "--period", PERIOD)

    run = _run(parcel, PERIOD)
    assert run.over_delivery_af == Decimal("4.0000")
    assert run.final_af == Decimal("0.0000")
    balance = consumptive_use_balance([parcel.id])
    assert balance["infiltration_canal"] == Decimal("10.0000")
    assert balance["infiltration_pumped"] == Decimal(pumped_not_taken_up)
    assert balance["net_vs_supply"] == Decimal(net)


# --------------------------------------------------------------------------
# (2) A wet month with no canal water and the floor step off.
# --------------------------------------------------------------------------


@pytest.mark.parametrize("well", [True, False], ids=["well", "no well"])
def test_a_wet_month_with_the_floor_off_calculates_with_no_excess(well):
    """Crop ET 10.0000 AF; 457.2 mm of rain taken whole ("raw") is 15.0000 AF, 5 AF more
    than the crop used. No canal water, so nothing is beyond need from the canal, and
    there is no negative pumping: ETAW met by groundwater is 0."""
    _agency()
    plan = _plan(("clamp_floor",))
    plan.steps.filter(step_type="subtract_effective_precip").update(config={"method": "raw"})
    parcel = _field("WET-FLOOR-OFF", well=well, delivered=None)
    _precip_cache(parcel, period=PERIOD, precip_mm=457.2)

    call_command("run_calculations", "--period", PERIOD)

    run = _run(parcel, PERIOD)
    assert run.effective_precip_af == Decimal("15.0000")
    assert run.over_delivery_af == Decimal("0.0000")
    assert run.final_af == Decimal("0.0000")
    assert run.unmet_demand_af == Decimal("0.0000")


# --------------------------------------------------------------------------
# (4) A stored run with a canal step but no stored delivery.
# --------------------------------------------------------------------------


def _stored_run(parcel, *, delivered, counted):
    return CalculationRun.objects.create(
        parcel=parcel,
        period=PERIOD,
        gross_et_af=Decimal("10"),
        net_consumptive_use_af=Decimal("9"),
        effective_precip_af=Decimal("1"),
        surface_delivered_af=delivered,
        surface_water_af=counted,
        over_delivery_af=Decimal("0"),
        final_af=Decimal("0"),
    )


def test_a_run_stored_before_its_delivery_was_takes_the_ledgers_delivery():
    """The run counted 9 AF of canal water against the crop's need but did not store the
    delivery. The ledger holds 12 AF that month, so 12 - 9 = 3 AF was not taken up.
    Supplies 12 + 1 = 13; uses 10 + 3 = 13; net 0."""
    parcel = _parcel("OLD-RUN-CANAL")
    _irrigate(parcel)
    _stored_run(parcel, delivered=None, counted=Decimal("9"))
    _surface_row(parcel, PERIOD, af=Decimal("12"))

    balance = consumptive_use_balance([parcel.id])

    assert balance["infiltration_canal"] == Decimal("3")
    assert balance["net_vs_supply"] == Decimal("0")


def test_a_run_with_no_canal_step_adds_no_canal_infiltration():
    """No canal step ran (both canal figures blank), so none of the ledger's 12 AF is
    counted as not taken up."""
    parcel = _parcel("NO-CANAL-STEP")
    _irrigate(parcel)
    _stored_run(parcel, delivered=None, counted=None)
    _surface_row(parcel, PERIOD, af=Decimal("12"))

    balance = consumptive_use_balance([parcel.id])

    assert balance["infiltration_canal"] == Decimal("0")


# --------------------------------------------------------------------------
# (5) One run for each use area and month.
# --------------------------------------------------------------------------


def test_a_second_run_for_the_same_use_area_and_month_is_refused():
    parcel = _parcel("TWO-RUNS")
    _stored_run(parcel, delivered=None, counted=None)

    with pytest.raises(IntegrityError), transaction.atomic():
        _stored_run(parcel, delivered=None, counted=None)
