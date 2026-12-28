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
import importlib
from decimal import Decimal
from io import StringIO

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from accounting.ledger_words import PUMPING_ESTIMATE_WORDS
from accounting.models import CalculationPlan, CalculationRun, ReportingPeriod, WaterType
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


# --------------------------------------------------------------------------
# The upgrade step that removes repeats before the rule is added.
# --------------------------------------------------------------------------


def _upgrade():
    module = importlib.import_module("accounting.migrations.0058_keep_one_run_per_month")
    out = StringIO()
    return module.keep_newest_runs(apps, out=out), out.getvalue(), module.REMOVED_AT_UPGRADE


def _without_the_rule():
    """Drop the rule inside this test's transaction, as a site before the upgrade had it."""
    with connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE accounting_calculationrun DROP CONSTRAINT one_run_per_use_area_month"
        )


def _repeat(parcel, period, minutes_ago):
    run = CalculationRun.objects.create(
        parcel=parcel,
        period=period,
        gross_et_af=Decimal("10"),
        net_consumptive_use_af=Decimal("10"),
        final_af=Decimal(str(minutes_ago)),
    )
    CalculationRun.objects.filter(pk=run.pk).update(
        created_at=timezone.now() - dt.timedelta(minutes=minutes_ago)
    )
    return run


def test_the_upgrade_keeps_the_newest_run_in_an_open_and_a_finalized_year():
    """Two runs for an open month and three for a month in a finalized year: the newest of
    each stays, the other three are removed and recorded with the upgrade's reason."""
    _without_the_rule()
    ReportingPeriod.objects.create(
        name="WY2024", start_date=dt.date(2023, 10, 1), end_date=dt.date(2024, 9, 30)
    )
    parcel = _parcel("REPEATS")
    open_old = _repeat(parcel, "2025-03", 60)
    open_new = _repeat(parcel, "2025-03", 5)
    closed = [_repeat(parcel, "2024-02", m) for m in (90, 30, 10)]
    ReportingPeriod.objects.filter(name="WY2024").update(is_finalized=True)

    removed, printed, reason = _upgrade()

    assert removed == 3
    assert "removed: 3" in printed  # not wording: the count the upgrade prints
    kept = set(CalculationRun.objects.filter(parcel=parcel).values_list("pk", flat=True))
    assert kept == {open_new.pk, closed[2].pk}
    events = apps.get_model("accounting.CalculationRunEvent").objects.filter(
        pgh_obj_id__in=[open_old.pk, closed[0].pk, closed[1].pk], pgh_label="delete"
    )
    assert sorted(
        (e.pgh_obj_id, e.pgh_context.metadata["reason"]) for e in events
    ) == sorted((pk, reason) for pk in (open_old.pk, closed[0].pk, closed[1].pk))


def _estimate(parcel, date, amount, minutes_ago, words=PUMPING_ESTIMATE_WORDS, by=None):
    row = ParcelLedger.objects.create(
        parcel=parcel, transaction_date=date, effective_date=date, source_type="calculated",
        amount_acre_feet=Decimal(amount), description=words, created_by=by,
        water_type=WaterType.objects.get_or_create(name="Groundwater")[0],
    )
    ParcelLedger.objects.filter(pk=row.pk).update(
        created_at=timezone.now() - dt.timedelta(minutes=minutes_ago)
    )
    return row


def test_the_upgrade_removes_a_repeated_run_and_its_groundwater_row_together():
    """Each calculation saves its run and its groundwater row at once, so two started
    together leave two of both. In a finalized year nothing calculates the month again:
    with the run gone and the row left, the year would count the pumping twice."""
    _without_the_rule()
    ReportingPeriod.objects.create(
        name="WY2024", start_date=dt.date(2023, 10, 1), end_date=dt.date(2024, 9, 30)
    )
    parcel, single = _parcel("REPEATS"), _parcel("ONE-RUN")
    for minutes in (90, 10):
        _repeat(parcel, "2024-02", minutes)
    _repeat(single, "2024-02", 10)
    old = _estimate(parcel, dt.date(2024, 2, 1), "-7.0", 90)
    new = _estimate(parcel, dt.date(2024, 2, 1), "-8.0", 10)
    other_month = _estimate(parcel, dt.date(2024, 3, 1), "-3.0", 90)
    other_field = _estimate(single, dt.date(2024, 2, 1), "-5.0", 90)
    typed = ParcelLedger.objects.create(
        parcel=parcel, transaction_date=dt.date(2024, 2, 1), effective_date=dt.date(2024, 2, 1),
        source_type="meter_reading", amount_acre_feet=Decimal("-1.0"), description="typed",
        water_type=new.water_type,
    )
    # A person can enter or upload a row of the type Calculated too. Older or newer than
    # the calculation's own, it stays, and it never stands in for the row that is kept.
    person = get_user_model().objects.create_user(username="typist", email="typist@example.org", password="x")
    day = dt.date(2024, 2, 1)
    entered = [
        _estimate(parcel, day, "-2.0", 120, words="Typed from the paper log", by=person),
        _estimate(parcel, day, "-2.5", 5, words="From the old spreadsheet"),
        _estimate(parcel, day, "-2.6", 4, by=person),
        _estimate(parcel, dt.date(2024, 2, 15), "-2.7", 3),
    ]
    ReportingPeriod.objects.filter(name="WY2024").update(is_finalized=True)

    removed, printed, reason = _upgrade()

    assert removed == 1
    assert set(ParcelLedger.objects.values_list("pk", flat=True)) == {
        new.pk, other_month.pk, other_field.pk, typed.pk, *(row.pk for row in entered)
    }
    event = apps.get_model("parcels.ParcelLedgerEvent").objects.get(
        pgh_obj_id=old.pk, pgh_label="delete"
    )
    assert event.pgh_context.metadata["reason"] == reason
    assert "rows removed with them: 1" in printed  # not wording: the count the upgrade prints


def test_the_upgrade_with_no_repeats_removes_nothing_and_prints_nothing():
    parcel = _parcel("NO-REPEATS")
    _repeat(parcel, "2025-03", 5)

    removed, printed, _reason = _upgrade()

    assert removed == 0
    assert printed == ""
