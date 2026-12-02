# SPDX-License-Identifier: AGPL-3.0-or-later
"""A point of diversion has a kind: into a canal or ditch, or straight to use with no canal.

A point into a canal or ditch loses water in the canal as before. A point that
takes water straight to use (a pump or a pipe with no canal) has no canal-loss
step: the month's whole net diversion is divided among its use areas, or
delivered to its recharge site, and its page has no canal-losses card. Every
point starts as a canal point, so no site's figures move until an operator
changes a point.

The worked example is the canal of tests/test_canal_losses.py: 100 AF diverted,
5 AF returned, 95.0000 AF at the headgate; shares 0.01 / 0.12 / 0.02 take
0.9500 + 11.4000 + 1.9000 = 14.2500 AF from a canal point. Field demands 50, 30
and 60 at 0.75 cap the fields at 66.67, 40 and 80, more than 95, so all the
water that reaches the fields is handed out.
"""

from decimal import Decimal

import pytest
from django.urls import reverse

from accounting.services import CONVEYANCE_SEEPAGE_POOL
from accounting.models import AllocationCarryover
from surface.forms import PointOfDiversionForm
from surface.models import CanalMonthLoss, PointOfDiversion
from surface.services import allocate_district_delivery
from tests.factories import (
    DiversionRecordFactory,
    PointOfDiversionFactory,
    ReportingPeriodFactory,
    ZoneFactory,
)
from tests.test_canal_losses import EFF, JAN, _canal, _split_total
from tests.test_canal_water_table import _login

pytestmark = pytest.mark.django_db


def _no_canal(pod):
    pod.kind = "no_canal"
    pod.save()
    return pod


def test_every_point_starts_as_a_canal_point():
    assert PointOfDiversionFactory().kind == "canal"
    assert PointOfDiversion._meta.get_field("kind").default == "canal"


def test_a_canal_point_still_loses_water_in_the_canal():
    rp, pod, fields = _canal()

    allocate_district_delivery(pod, rp, efficiency=EFF)

    loss = CanalMonthLoss.objects.get(point_of_diversion=pod, month=JAN)
    assert loss.evaporation_af == Decimal("0.9500")
    assert loss.available_af == Decimal("80.7500")
    assert _split_total() == Decimal("80.7500")


def test_a_no_canal_point_divides_its_whole_net_diversion():
    rp, pod, fields = _canal()
    _no_canal(pod)

    allocate_district_delivery(pod, rp, efficiency=EFF)

    loss = CanalMonthLoss.objects.get(point_of_diversion=pod, month=JAN)
    assert loss.evaporation_af == Decimal("0")
    assert loss.seepage_af == Decimal("0")
    assert loss.spill_af == Decimal("0")
    assert loss.available_af == Decimal("95.0000")
    assert _split_total() == Decimal("95.0000")


def test_a_no_canal_point_serving_no_use_area_delivers_its_whole_net_diversion():
    rp = ReportingPeriodFactory()
    pod = PointOfDiversionFactory(kind="no_canal")  # evaporation share 0.01 by default
    DiversionRecordFactory(
        point_of_diversion=pod,
        reporting_period=rp,
        month=JAN,
        volume_acre_feet=Decimal("100"),
        returned_af=Decimal("0"),
    )

    allocate_district_delivery(pod, rp, efficiency=EFF)

    loss = CanalMonthLoss.objects.get(point_of_diversion=pod, month=JAN)
    assert loss.evaporation_af == Decimal("0")
    assert loss.unserved_af == Decimal("100.0000")


def test_shares_that_would_take_the_whole_do_not_stop_a_no_canal_point():
    rp, pod, fields = _canal(fractions=("0.50", "0.40", "0.20"))
    _no_canal(pod)

    allocate_district_delivery(pod, rp, efficiency=EFF)

    assert _split_total() == Decimal("95.0000")


def test_a_point_switched_to_no_canal_clears_its_losses_on_the_next_run():
    rp, pod, fields = _canal()
    zone = ZoneFactory()
    allocate_district_delivery(pod, rp, efficiency=EFF)
    pool = AllocationCarryover.objects.filter(zone=zone, origin=CONVEYANCE_SEEPAGE_POOL)
    assert pool.get().amount_af == Decimal("11.4000")

    _no_canal(pod)
    allocate_district_delivery(pod, rp, efficiency=EFF)

    loss = CanalMonthLoss.objects.get(point_of_diversion=pod, month=JAN)
    assert (loss.evaporation_af, loss.seepage_af, loss.spill_af) == (
        Decimal("0"),
        Decimal("0"),
        Decimal("0"),
    )
    assert not pool.exists()
    assert _split_total() == Decimal("95.0000")


# The form and the page ------------------------------------------------------


def _form_data(pod, **overrides):
    data = {
        "name": pod.name,
        "status": "active",
        "loss_basis": "default",
        "lining": "",
        "evaporation_fraction": "0.0100",
        "seepage_fraction": "0",
        "spill_fraction": "0",
    }
    data.update(overrides)
    return data


def test_the_edit_form_sets_the_kind():
    pod = PointOfDiversionFactory()
    form = PointOfDiversionForm(_form_data(pod, kind="no_canal"), instance=pod)
    assert form.is_valid(), form.errors
    assert form.save().kind == "no_canal"


def test_a_form_post_without_the_kind_keeps_the_points_kind():
    pod = PointOfDiversionFactory(kind="no_canal")
    form = PointOfDiversionForm(_form_data(pod), instance=pod)
    assert form.is_valid(), form.errors
    assert form.save().kind == "no_canal"


def _page(pod):
    response = _login().get(reverse("surface:pod_detail", args=[pod.pk]))
    assert response.status_code == 200
    return response.content.decode()


def test_a_canal_points_page_keeps_its_losses_card_and_columns():
    rp, pod, fields = _canal()
    allocate_district_delivery(pod, rp, efficiency=EFF)

    html = _page(pod)

    # The losses card shows the seepage share, and the month's seepage of
    # 95 x 0.12 = 11.40 AF is a column in Where the water went.
    assert "12.00%" in html
    section = html[html.index('id="where-the-water-went"') :]
    assert "11.40" in section


def test_a_no_canal_points_page_has_no_losses_card_and_no_loss_columns():
    rp, pod, fields = _canal()
    _no_canal(pod)
    allocate_district_delivery(pod, rp, efficiency=EFF)

    html = _page(pod)

    assert "Losses in the canal below this headgate" not in html
    assert "12.00%" not in html
    section = html[html.index('id="where-the-water-went"') :]
    assert ">Canal losses<" not in section
    assert ">Evaporation<" not in section
    # The month still shows the whole 95.00 AF divided among the use areas.
    assert "95.00" in section


# The demonstration ------------------------------------------------------------


def test_the_demonstrations_river_take_and_hydroelectric_diversion_have_no_canal():
    from core.management.commands.seed_merced_pod_lining import apply_demo_pod_lining

    riparian = PointOfDiversionFactory(name="MER-POD-009-DEMO Bottomlands Riparian Take")
    hydro = PointOfDiversionFactory(
        name="MER-POD-010-DEMO Merced Falls Hydroelectric Diversion"
    )
    atwater = PointOfDiversionFactory(name="MER-POD-004-DEMO Atwater Canal Headgate")

    apply_demo_pod_lining()

    for pod in (riparian, hydro, atwater):
        pod.refresh_from_db()
    assert riparian.kind == "no_canal"
    assert hydro.kind == "no_canal"
    assert atwater.kind == "canal"


# Default wording, approved by the maintainer on 2026-12-02. To change the wording, update this test in the same commit.
def test_the_conveyance_field_words_are_the_approved_ones():
    field = PointOfDiversion._meta.get_field("kind")
    assert field.verbose_name == "Conveyance"
    assert field.choices == [
        ("canal", "Into a canal or ditch"),
        ("no_canal", "Straight to use, no canal"),
    ]
    assert field.help_text == (
        "Into a canal or ditch: each month, OpenH2O subtracts the canal losses "
        "below before dividing the water. Straight to use, no canal: OpenH2O "
        "does not subtract canal losses, and the shares below are not used."
    )


def test_a_year_that_still_holds_losses_keeps_its_loss_columns():
    # Calculated as a canal point (a finalized year keeps these rows), then
    # switched to straight to use with no recalculation: the year's stored
    # 14.25 AF of losses stay on the page, so its columns add up to 95.00.
    rp, pod, fields = _canal()
    allocate_district_delivery(pod, rp, efficiency=EFF)
    _no_canal(pod)

    html = _page(pod)

    assert "Losses in the canal below this headgate" not in html
    section = html[html.index('id="where-the-water-went"') :]
    assert ">Evaporation<" in section
    assert "11.40" in section
