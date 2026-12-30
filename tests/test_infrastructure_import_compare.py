# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a wells, points, ponds or recharge sites file.

``import_infrastructure`` and the Import screen compare each row with the record
on file: points and sites by name, wells as ``import_wells`` finds them. Figures,
counts and exit codes are asserted, not sentences.
"""
import io
import json

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from recharge.models import RechargeSite
from surface.models import PointOfDiversion, PointOfDiversionEvent, PointOfDiversionParcel
from tests.factories import ParcelFactory, WellFactory
from tests.import_flow import import_and_read, token_of
from wells.models import Well
from django.db import DatabaseError
from core import pending_imports
from infrastructure import importer
from django.utils import timezone
from surface.models import PointOfDiversionParcel
from tests.factories import WellFactory
from pathlib import Path

pytestmark = pytest.mark.django_db

FILES = {
    "well": ("name,lat,lon,owner_name", "Probe,37.3,-120.5,{}"),
    "diversion": ("name,lat,lon,stream_name", "Probe,37.3,-120.5,{}"),
    "storage": ("name,lat,lon,operator", "Probe,37.3,-120.5,{}"),
    "recharge_site": ("name,lat,lon,operator", "Probe,37.3,-120.5,{}"),
}
FIELD = {"well": "owner_name", "diversion": "stream_name", "storage": "operator",
         "recharge_site": "operator"}
MODEL = {"well": Well, "diversion": PointOfDiversion, "storage": RechargeSite,
         "recharge_site": RechargeSite}


FIXTURES = Path(__file__).parent / "fixtures" / "real_map_files"


def _text(infra_type, value):
    head, row = FILES[infra_type]
    return f"{head}\n{row.format(value)}\n"


def _run(tmp_path, infra_type, text, *args):
    path = tmp_path / "file.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_infrastructure", str(path), "--type", infra_type, *args, stdout=out)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, infra_type, text, *args):
    code, out = _run(tmp_path, infra_type, text, "--json", *args)
    return code, json.loads(out)


def _value(infra_type):
    return getattr(MODEL[infra_type].objects.get(name="Probe"), FIELD[infra_type])


@pytest.mark.parametrize("infra_type", list(FILES))
def test_the_same_file_twice_writes_nothing(tmp_path, infra_type):
    assert _run(tmp_path, infra_type, _text(infra_type, "Ann"))[0] == 0

    code, out = _json(tmp_path, infra_type, _text(infra_type, "Ann"), "--accept-changes")

    assert code == 0
    assert out["counts"]["unchanged"] == 1 and out["counts"]["new"] == 0
    assert MODEL[infra_type].objects.filter(name="Probe").count() == 1


@pytest.mark.parametrize("infra_type", list(FILES))
def test_a_changed_value_is_listed_and_saved_only_when_accepted(tmp_path, infra_type):
    _run(tmp_path, infra_type, _text(infra_type, "Ann"))

    code, out = _json(tmp_path, infra_type, _text(infra_type, "Bea"))
    assert code == 3 and _value(infra_type) == "Ann"
    assert out["changed"][0]["new"] == {FIELD[infra_type]: "Bea"}

    code, out = _json(tmp_path, infra_type, _text(infra_type, "Bea"), "--accept-changes")
    assert code == 0 and out["counts"]["changes_saved"] == 1
    assert _value(infra_type) == "Bea"


def test_a_point_figure_is_compared_at_the_stored_precision(tmp_path):
    text = "name,lat,lon,max_rate_cfs\nProbe,37.3,-120.5,1.23456\n"
    _run(tmp_path, "diversion", text)
    written = PointOfDiversionEvent.objects.count()

    code, out = _json(tmp_path, "diversion", text)

    assert code == 0 and out["counts"]["unchanged"] == 1
    assert PointOfDiversionEvent.objects.count() == written


def test_a_storage_pond_keeps_its_type_when_the_file_has_no_type_column(tmp_path):
    RechargeSite.objects.create(
        name="Probe", site_type="storage_tank", location=Point(-120.5, 37.3, srid=4326)
    )

    code, out = _json(tmp_path, "storage", "name,lat,lon\nProbe,37.3,-120.5\n", "--accept-changes")

    assert code == 0 and out["counts"]["unchanged"] == 1
    assert RechargeSite.objects.get().site_type == "storage_tank"


def test_a_use_area_that_is_not_linked_is_kept_and_not_linked(tmp_path):
    ParcelFactory(parcel_number="UA-1")
    _run(tmp_path, "diversion", "name,lat,lon\nProbe,37.3,-120.5\n")

    code, out = _json(
        tmp_path, "diversion", "name,lat,lon,parcel_number\nProbe,37.3,-120.5,UA-1\n",
        "--accept-changes",
    )

    assert code == 0 and out["counts"]["kept"] == 1
    assert PointOfDiversionParcel.objects.count() == 0


def test_a_repeated_point_name_in_one_file_stays_a_row_error(tmp_path):
    code, out = _json(
        tmp_path, "diversion", "name,lat,lon\nProbe,37.3,-120.5\nprobe,37.3,-120.5\n"
    )

    assert code == 1 and out["counts"]["new"] == 1
    assert [e["rows"] for e in out["refused"]] == [[3]]


def test_two_points_of_one_name_leave_the_row_unclear(tmp_path):
    for _ in range(2):
        PointOfDiversion.objects.create(name="Probe", location=Point(-120.5, 37.3, srid=4326))

    code, out = _json(tmp_path, "diversion", _text("diversion", "Ann"), "--accept-changes")

    assert code == 1 and out["counts"]["unclear"] == 1
    assert not PointOfDiversion.objects.exclude(stream_name="").exists()


def test_a_well_is_found_as_import_wells_finds_it(tmp_path):
    well = WellFactory(
        name="Old name", well_registration_id="R1", location=Point(-120.5, 37.3, srid=4326)
    )

    code, out = _json(
        tmp_path, "well", "name,lat,lon,reg_id\nNew name,37.3,-120.5,R1\n", "--accept-changes"
    )

    well.refresh_from_db()
    assert code == 0 and well.name == "New name" and Well.objects.count() == 1


def test_a_well_on_file_needs_no_location_and_a_new_one_does(tmp_path):
    WellFactory(name="Probe", well_registration_id=None, location=Point(-120.5, 37.3, srid=4326))
    text = "name,lat,lon\nProbe,,\nOther,,\n"

    code, out = _json(tmp_path, "well", text)

    assert code == 1
    assert out["counts"]["unchanged"] == 1 and out["counts"]["refused"] == 1
    assert out["refused"][0]["rows"] == [3]


def test_a_dry_run_ends_as_the_real_run_and_writes_nothing(tmp_path):
    _run(tmp_path, "diversion", _text("diversion", "Ann"))
    text = _text("diversion", "Bea") + "Other,37.4,-120.5,Cy\n"

    code, out = _json(tmp_path, "diversion", text, "--dry-run")
    assert code == 3 and out["counts"]["new"] == 1
    assert _run(tmp_path, "diversion", text, "--dry-run", "--accept-changes")[0] == 0
    assert PointOfDiversion.objects.count() == 1 and _value("diversion") == "Ann"


def test_a_value_the_column_cannot_hold_is_refused_in_a_dry_run(tmp_path):
    text = f"name,lat,lon,stream_name\nProbe,37.3,-120.5,{'x' * 201}\n"

    code, out = _json(tmp_path, "diversion", text, "--dry-run")

    assert code == 1 and out["counts"]["refused"] == 1 and out["counts"]["new"] == 0


# -- the Import screen ------------------------------------------------------------------------


@pytest.fixture
def client_in(db):
    user = get_user_model().objects.create_user(
        username="infra", email="infra@example.com", password="x-testpass-1"
    )
    client = Client()
    client.force_login(user)
    return client


MAPPING = {
    "infra_type": "diversion", "map:name": "name", "map:latitude": "lat",
    "map:longitude": "lon", "map:stream_name": "stream_name",
}


def test_the_screen_saves_a_changed_value_only_when_ticked(client_in, tmp_path):
    _run(tmp_path, "diversion", _text("diversion", "Ann"))

    def preview():
        upload = SimpleUploadedFile("p.csv", _text("diversion", "Bea").encode())
        return client_in.post(
            reverse("infrastructure:import_preview"), {"infra_type": "diversion", "file": upload}
        )

    def press(shown, **data):
        return import_and_read(
            client_in, reverse("infrastructure:import_commit"), token_of(shown),
            {**MAPPING, **data},
        )

    shown = preview()
    compared = shown.context["compared"]
    assert compared["changed"]["count"] == 1
    assert f'value="{compared["token"]}"' in shown.content.decode()
    press(shown)
    assert _value("diversion") == "Ann"

    shown = preview()
    again = client_in.post(
        reverse("infrastructure:import_preview"), {"token": token_of(shown), **MAPPING}
    )
    result = press(again, accept_changes=again.context["compared"]["token"])

    assert result.context["changes_saved"] == 1
    assert _value("diversion") == "Bea"
    assert PointOfDiversion.objects.count() == 1


def test_a_change_refused_at_saving_is_printed(tmp_path, monkeypatch):
    _run(tmp_path, "well", _text("well", "Ann"))

    def refuse(self, *args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(Well, "save", refuse)

    dry, _ = _run(tmp_path, "well", _text("well", "Bea"), "--accept-changes", "--dry-run")
    real, printed = _run(tmp_path, "well", _text("well", "Bea"), "--accept-changes")

    assert (dry, real) == (1, 1)
    assert "refused for the test" in printed and "Probe" in printed


def test_a_note_about_another_well_of_the_name_is_printed_and_on_the_screen(tmp_path):
    WellFactory(name="Probe", wcr_number="W1", well_registration_id=None)
    text = "name,lat,lon,wcr_number\nProbe,37.3,-120.5,W2\n"

    code, printed = _run(tmp_path, "well", text, "--dry-run")

    assert code == 0 and "WCR number W1" in printed
    rows = [{"name": "Probe", "lat": "37.3", "lon": "-120.5", "wcr": "W2"}]
    mapping = {"name": "name", "latitude": "lat", "longitude": "lon", "wcr_number": "wcr"}
    *_, comparison = importer.import_infrastructure(rows, mapping, "well", dry_run=True)
    [note] = pending_imports.comparison_for_screen(comparison)["notes"]["rows"]
    assert "WCR number W1" in note["reason"]


@pytest.mark.parametrize("columns", [
    ["lat", "latitude", "lon", "longitude", "well_name", "name"],
    ["name", "well_name", "longitude", "lon", "latitude", "lat"],
])
def test_of_two_columns_that_fit_the_same_one_is_always_taken(columns):
    mapping = importer.auto_map_columns(columns, "well")

    assert (mapping["name"], mapping["latitude"], mapping["longitude"]) == (
        "name", "latitude", "longitude"
    )
    assert not any(
        isinstance(names, (set, frozenset))
        for table in importer.ALIASES.values() for names in table.values()
    )


def test_a_name_and_wcr_number_from_one_column_leave_a_renamed_well_alone(tmp_path):
    WellFactory(
        name="Renamed by hand", wcr_number="W1", well_registration_id=None,
        location=Point(-120.5, 37.3, srid=4326),
    )

    code, body = _json(tmp_path, "well", "WCRNUMBER,lat,lon\nW1,37.3,-120.5\n")

    assert (code, body["changed"]) == (0, [])


def test_an_infinite_year_is_a_row_error(tmp_path):
    text = "name,lat,lon,year_pumping\nProbe,37.3,-120.5,Infinity\nGood,37.3,-120.6,1990\n"

    code, body = _json(tmp_path, "well", text)

    assert code == 1 and [line["rows"] for line in body["refused"]] == [[2]]
    assert list(Well.objects.values_list("name", flat=True)) == ["Good"]


@pytest.mark.parametrize("word", ["N/A", "None", "-"])
def test_a_blank_word_changes_nothing(tmp_path, word):
    _run(tmp_path, "storage", _text("storage", "Ann"))

    code, body = _json(tmp_path, "storage", _text("storage", word), "--accept-changes")

    assert (code, body["changed"], _value("storage")) == (0, [], "Ann")


@pytest.mark.parametrize("geometry", ["POINT (nan nan)", "POINT (inf 37)"])
def test_a_geometry_that_is_no_place_is_a_row_error(tmp_path, geometry):
    code, body = _json(tmp_path, "storage", f"name,geometry\nProbe,{geometry}\n")

    assert code == 1 and [line["rows"] for line in body["refused"]] == [[2]]
    assert not RechargeSite.objects.exists()


def test_a_new_point_is_not_linked_to_a_voided_use_area(tmp_path):
    ParcelFactory(parcel_number="UA-V", voided_at=timezone.now(), void_reason="test")

    code, _ = _run(tmp_path, "diversion", "name,lat,lon,apn\nProbe,37.3,-120.5,UA-V\n")

    assert code == 0 and not PointOfDiversionParcel.objects.exists()


@pytest.mark.parametrize(
    "name,column",
    [("sj_valley_subbasins_2227.zip", "Basin_Subb"), ("sj_valley_subbasins_names.kml", "Name")],
)
def test_the_command_reads_a_zipped_shapefile_and_a_kml(name, column):
    out = io.StringIO()

    call_command(
        "import_infrastructure", str(FIXTURES / name), "--type", "storage",
        "--column", f"name={column}", "--json", stdout=out,
    )

    assert json.loads(out.getvalue())["counts"]["new"] == 5
    assert RechargeSite.objects.count() == 5
