# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Use Areas summary counts what the list's filter selects.

Four use areas, worked by hand: A on a canal, B with a well, C with both, D
with neither. A and B are in one groundwater zone, C in another, D in none.
Only A has an account and only B an irrigation method. D has no outline.
"""
from decimal import Decimal

import pytest

from parcels.models import IrrigationMethod, Parcel, ParcelIrrigationMethod
from parcels.views import use_area_summary
from tests.factories import (
    ParcelFactory,
    ParcelZoneFactory,
    WaterAccountParcelFactory,
    WellIrrigatedParcelFactory,
    ZoneFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def four_use_areas():
    from tests.factories import PointOfDiversionParcelFactory

    a = ParcelFactory(parcel_number="UA-A", area_acres=Decimal("10.00"), owner_name="North Farm")
    b = ParcelFactory(parcel_number="UA-B", area_acres=Decimal("20.50"), owner_name="North Farm")
    c = ParcelFactory(parcel_number="UA-C", area_acres=Decimal("30.25"), owner_name="South Farm")
    d = ParcelFactory(parcel_number="UA-D", area_acres=None, owner_name="South Farm", geometry=None)
    east, west = ZoneFactory(name="East GSA"), ZoneFactory(name="West GSA")
    ParcelZoneFactory(parcel=a, zone=east)
    ParcelZoneFactory(parcel=b, zone=east)
    ParcelZoneFactory(parcel=c, zone=west)
    PointOfDiversionParcelFactory(parcel=a)
    PointOfDiversionParcelFactory(parcel=c)
    WellIrrigatedParcelFactory(parcel=b)
    WellIrrigatedParcelFactory(parcel=c)
    WaterAccountParcelFactory(parcel=a)
    ParcelIrrigationMethod.objects.create(parcel=b, method=IrrigationMethod.objects.first())
    return a, b, c, d


def test_the_whole_list(four_use_areas):
    summary, rows = use_area_summary(Parcel.objects.all(), None)
    assert summary["count"] == 4
    assert summary["acres"] == Decimal("60.75")
    assert summary["zones"] == [("East GSA", 2), ("West GSA", 1)]
    assert (summary["canal_only"], summary["well_only"], summary["canal_and_well"], summary["neither"]) == (1, 1, 1, 1)
    assert (summary["method_set"], summary["no_account"], summary["no_outline"]) == (1, 3, 1)
    assert summary["year"] is None
    a = four_use_areas[0]
    assert rows[a.pk]["zones"] == ["East GSA"] and rows[a.pk]["wells"] == 0 and len(rows[a.pk]["canals"]) == 1


def test_the_summary_follows_the_filter(four_use_areas):
    summary, _rows = use_area_summary(Parcel.objects.filter(owner_name="South Farm"), None)
    assert summary["count"] == 2
    assert summary["acres"] == Decimal("30.25")
    assert summary["zones"] == [("West GSA", 1)]
    assert (summary["canal_only"], summary["well_only"], summary["canal_and_well"], summary["neither"]) == (0, 0, 1, 1)
    assert (summary["method_set"], summary["no_account"], summary["no_outline"]) == (0, 2, 1)
