# SPDX-License-Identifier: AGPL-3.0-or-later
"""Domestic wells: the well type, who published a well's record, and the
demonstration's domestic wells from DWR's well completion reports.

The published file carries street addresses, parcel numbers, driller names and
remarks beside each well. The frozen copy here may hold the well's own columns
and nothing else, and only wells DWR placed at the center of their one-mile
section, so that no point on the map is somebody's home.
"""
import importlib
import json
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.gis.geos import GEOSGeometry, Point, Polygon
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse

from core.models import SiteConfig
from tests.factories import WellFactory
from wells.models import Well, WellIrrigatedParcel, WellMeter, WellType

MERCED = Path(settings.BASE_DIR) / "data" / "merced"
WELLS_FILE = MERCED / "domestic_wells.json"
COUNT = 43
REQUIRED_KEYS = {
    "registration_id", "wcr_number", "completed", "depth_ft", "screen_top_ft",
    "screen_bottom_ft", "casing_diameter_in", "latitude", "longitude",
}
OPTIONAL_KEYS = {"tested_yield_gpm"}


def _rows():
    return json.loads(WELLS_FILE.read_text())["wells"]


def _load():
    call_command("seed_well_types", stdout=StringIO())
    call_command("seed_merced_domestic_wells", stdout=StringIO())
    return Well.objects.filter(well_type__name="Domestic")


# -- the type ------------------------------------------------------------------


def _add_domestic():
    migration = importlib.import_module("wells.migrations.0011_domestic_well_type")
    migration.add_domestic(apps, None)


@pytest.mark.django_db
def test_the_seed_adds_domestic():
    call_command("seed_well_types", stdout=StringIO())
    assert WellType.objects.filter(name="Domestic").count() == 1


@pytest.mark.django_db
def test_an_upgraded_site_gains_domestic():
    WellType.objects.create(name="Production")
    _add_domestic()
    assert set(WellType.objects.values_list("name", flat=True)) == {"Production", "Domestic"}


@pytest.mark.django_db
def test_the_migration_leaves_an_empty_table_empty():
    """A site with the wells module off keeps its well type table empty."""
    WellType.objects.all().delete()
    _add_domestic()
    assert not WellType.objects.exists()


@pytest.mark.django_db
def test_the_migration_keeps_a_type_the_site_already_wrote():
    WellType.objects.create(name="domestic")
    _add_domestic()
    assert list(WellType.objects.values_list("name", flat=True)) == ["domestic"]


# -- the frozen records ----------------------------------------------------------


def test_the_file_holds_the_wells_own_columns_and_nothing_else():
    rows = _rows()
    assert len(rows) == COUNT
    for row in rows:
        assert REQUIRED_KEYS <= set(row) <= REQUIRED_KEYS | OPTIONAL_KEYS


def test_each_record_is_one_well_in_the_subbasin_and_its_depths_agree():
    rows = _rows()
    for key in ("registration_id", "wcr_number"):
        assert len({row[key] for row in rows}) == COUNT
    # One per section, and a section's wells share its center point.
    assert len({(row["latitude"], row["longitude"]) for row in rows}) == COUNT
    outline = json.loads((MERCED / "lower_merced_subbasin.geojson").read_text())
    basin = GEOSGeometry(json.dumps(outline["features"][0]["geometry"]))
    for row in rows:
        assert basin.contains(Point(row["longitude"], row["latitude"], srid=4326))
        assert 0 < row["screen_top_ft"] < row["screen_bottom_ft"] <= row["depth_ft"]
        assert date(2000, 1, 1) <= date.fromisoformat(row["completed"])


# -- the selection rule ------------------------------------------------------------

SQUARE = Polygon.from_bbox((-121.0, 37.0, -120.0, 38.0))
SQUARE.srid = 4326


def _record(number, **changes):
    return {
        "WCRNUMBER": number, "B118WELLUSE": "Domestic", "RECORDTYPE": "New",
        "METHODOFDETERMINATIONLL": "Derived from TRS", "LLACCURACY": "Centroid of Section",
        "DECIMALLATITUDE": 37.5, "DECIMALLONGITUDE": -120.5,
        "TOWNSHIP": "07S", "RANGE": "13E", "SECTION": "30",
        "DATEWORKENDED": "2005-06-01T00:00:00", "TOTALCOMPLETEDDEPTH": 200,
        "TOPOFPERFORATEDINTERVAL": "150", "BOTTOMOFPERFORATEDINTERVAL": "190",
        "CASINGDIAMETER": "6", "WELLYIELD": None, "WELLYIELDUNITOFMEASURE": "GPM",
        "WELLLOCATION": "1 Invented Rd", "APN": "000-000-000", "DRILLERNAME": "Invented Drilling",
        "OTHEROBSERVATIONS": "An invented remark", "PERMITNUMBER": "X1",
        "OWNERASSIGNEDWELLNUMBER": "Invented",
        **changes,
    }


def _select(*records):
    from core.management.commands.fetch_merced_domestic_wells import select

    return select(records, SQUARE)


def test_the_rule_takes_the_newest_well_of_a_section_without_its_address():
    chosen = _select(
        _record("WCR-A"),
        _record("WCR-B", DATEWORKENDED="2010-06-01T00:00:00", WELLYIELD="50"),
        _record("WCR-C", SECTION="31", DECIMALLATITUDE=37.6),
    )
    assert [row["wcr_number"] for row in chosen] == ["WCR-B", "WCR-C"]
    assert [row["registration_id"] for row in chosen] == ["MER-DOM-001", "MER-DOM-002"]
    assert chosen[0]["tested_yield_gpm"] == 50 and "tested_yield_gpm" not in chosen[1]
    # not wording: invented private values that must not reach the file.
    assert "nvented" not in json.dumps(chosen)
    assert "000-000-000" not in json.dumps(chosen)


@pytest.mark.parametrize(
    "changes",
    [
        {"LLACCURACY": "0.1 Ft", "METHODOFDETERMINATIONLL": "GPS"},
        {"B118WELLUSE": "Irrigation"},
        {"RECORDTYPE": "Modification or Repair"},
        {"DECIMALLATITUDE": 38.5},
        {"TOPOFPERFORATEDINTERVAL": None},
        {"TOPOFPERFORATEDINTERVAL": "195"},
        {"BOTTOMOFPERFORATEDINTERVAL": "250"},
        {"CASINGDIAMETER": "0"},
        {"DATEWORKENDED": "1999-12-31T00:00:00"},
        {"DATEWORKENDED": None},
    ],
    ids=["gps", "irrigation", "repair", "outside", "no-screen", "screen-upside-down",
         "screen-below-depth", "no-casing", "before-2000", "undated"],
)
def test_the_rule_leaves_out(changes):
    assert _select(_record("WCR-A", **changes)) == []


@pytest.mark.parametrize(
    "ended, use, kept",
    [
        ("2006-01-01T00:00:00", "Domestic", 0),
        ("2006-01-01T00:00:00", "Unknown", 0),
        (None, "Domestic", 0),
        ("2004-01-01T00:00:00", "Domestic", 1),
        ("2006-01-01T00:00:00", "Irrigation", 1),
    ],
)
def test_a_later_destruction_in_the_section_rules_a_well_out(ended, use, kept):
    destroyed = _record(
        "WCR-D", RECORDTYPE="Destruction", DATEWORKENDED=ended, B118WELLUSE=use
    )
    assert len(_select(_record("WCR-A"), destroyed)) == kept


# -- the demonstration's rows ------------------------------------------------------


@pytest.mark.django_db
def test_the_load_writes_what_the_record_says_and_leaves_the_rest_blank():
    _load()
    wells = _load()
    assert wells.count() == COUNT
    assert Well.objects.count() == COUNT
    row = _rows()[0]
    well = wells.get(well_registration_id=row["registration_id"])
    assert well.name == well.wcr_number == row["wcr_number"]
    assert well.depth_ft == Decimal(str(row["depth_ft"]))
    assert well.screen_top_ft == Decimal(str(row["screen_top_ft"]))
    assert well.screen_bottom_ft == Decimal(str(row["screen_bottom_ft"]))
    assert well.location.x == pytest.approx(row["longitude"])
    for each in wells:
        assert each.record_source and each.notes
        assert (each.owner_name, each.state_well_number, each.pump_type) == ("", "", "")
        assert (each.capacity_gpm, each.year_pumping_began) == (None, None)
    assert not WellIrrigatedParcel.objects.exists() and not WellMeter.objects.exists()


@pytest.mark.django_db
def test_the_invented_details_never_reach_a_published_well():
    _load()
    fields = [f.attname for f in Well._meta.concrete_fields if f.name != "updated_at"]
    before = list(Well.objects.order_by("pk").values_list(*fields))
    call_command("seed_merced_details", stdout=StringIO())
    assert list(Well.objects.order_by("pk").values_list(*fields)) == before


@pytest.mark.django_db
def test_the_load_refuses_without_the_type():
    WellType.objects.all().delete()
    with pytest.raises(CommandError, match="seed_well_types"):
        call_command("seed_merced_domestic_wells", stdout=StringIO())
    assert not Well.objects.exists()


# -- who published it, on the well's page -------------------------------------------


@pytest.fixture
def page(db, django_user_model):
    SiteConfig.objects.all().delete()
    SiteConfig.objects.create(agency_name="Test Agency", demonstration_mode=True)
    client = Client()
    client.force_login(
        django_user_model.objects.create(username="domestic", email="domestic@example.com")
    )
    return lambda well: client.get(reverse("wells:detail", args=[well.pk])).content.decode()


def test_a_published_well_names_its_publisher_and_is_not_called_sample_data(page):
    well = WellFactory(record_source="Example Publisher")
    html = page(well)
    assert "Example Publisher" in html
    assert "badge-demo" not in html


def test_a_well_with_no_publisher_is_still_marked_as_sample_data(page):
    assert "badge-demo" in page(WellFactory())


@pytest.mark.django_db
def test_a_city_supply_well_stores_the_publisher_its_page_prints():
    from drinking.management.commands import seed_merced_drinking as city
    from drinking.provenance import PUBLISHED_SUPPLY_SOURCE
    from tests.factories import SystemFacilityFactory, WaterSystemFactory

    call_command("seed_well_types", stdout=StringIO())
    point = next(
        p for p in city._load_json("sampling_points.json")
        if p["facility_type"] == "WL" and "latitude" in p
    )
    system = WaterSystemFactory()
    facility = SystemFacilityFactory(
        system=system, facility_id=point["facility_id"], well=None
    )
    city.Command(stdout=StringIO())._seed_wells(system)
    facility.refresh_from_db()
    # not wording: the constant the drinking water pages already print.
    assert facility.well.record_source == PUBLISHED_SUPPLY_SOURCE


@pytest.mark.django_db
def test_the_publisher_shows_with_drinking_water_left_out(monkeypatch):
    from wells.views import published_source_publisher

    monkeypatch.setattr("core.modules.is_enabled", lambda name, names=None: name != "drinking")
    # not wording: a made-up value stored on the well and read back.
    assert published_source_publisher(WellFactory(record_source="Example Publisher")) == (
        "Example Publisher"
    )
