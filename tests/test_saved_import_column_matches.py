# SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved column match is the column the import reads, or the load stops."""
import json
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounting.models import WaterAccount
from core.models import SavedImport
from measurements.models import MeterReading, WaterMeasurement
from parcels.models import ParcelLedger
from surface.models import DiversionRecord
from tests.factories import (
    ParcelFactory,
    PointOfDiversionFactory,
    WaterRightFactory,
    WellFactory,
)
from tests.test_import_commands_contract import SAMPLES
from tests.test_saved_imports import _file, _run

pytestmark = pytest.mark.django_db


def _save(command, column, *options):
    words = ["save_import", "s", "--command", command, "--column", column]
    for option in options:
        words += ["--option", option]
    return _run(*words)


def _stopped(tmp_path, name, text, *args):
    code, _out, error = _run("load_saved_import", "s", _file(tmp_path, name, text), *args)
    return code, error


def test_a_depth_match_is_not_passed_over_for_another_depth_column(tmp_path):
    WellFactory(name="Zed")
    assert _save("import_water_levels", "depth=DTW")[0] == 0

    code, error = _stopped(
        tmp_path, "levels.csv", "well,date,GSE_GWE,DTW\nZed,2026-06-30,99,12.5\n"
    )

    assert code == 1
    assert "DTW" in error
    assert not WaterMeasurement.objects.exists()


def test_a_well_match_is_not_passed_over_for_another_well_column(tmp_path):
    WellFactory(name="Zed")
    WellFactory(name="Yak")
    _save("import_water_levels", "well=ID")

    code, error = _stopped(
        tmp_path, "levels.csv", "Well_Name,ID,date,depth\nYak,Zed,2026-06-30,12.5\n"
    )

    assert (code, "ID" in error) == (1, True)
    assert not WaterMeasurement.objects.exists()


def test_a_volume_match_is_not_passed_over_for_the_acre_feet_column(tmp_path):
    point = PointOfDiversionFactory()
    assert _save("import_diversion_records", "af=Delivered", f"point={point.pk}")[0] == 0

    code, error = _stopped(tmp_path, "book.csv", "date,acre_feet,Delivered\n2031-10-05,99,10\n")

    assert (code, "Delivered" in error) == (1, True)
    assert not DiversionRecord.objects.exists()


def test_an_account_name_match_is_not_passed_over_for_the_owner_column(tmp_path):
    ParcelFactory(parcel_number="UA-1")
    _save("import_accounts", "account name=Farm", "account-type=farm_unit")

    code, error = _stopped(
        tmp_path, "accounts.csv",
        "parcel number,account number,Owner,Farm\nUA-1,PA-1,Ann Owner,North Farm\n",
    )

    assert (code, "Farm" in error) == (1, True)
    assert not WaterAccount.objects.exists()


@pytest.mark.parametrize("command,column,head,row", [
    ("import_meter_readings", "meter reading=Dial",
     "well,meter,date,reading,Dial", "Probe,SN-1,2025-06-30,100,7"),
    ("import_infrastructure", "well_name=Site",
     "name,Site,lat,lon", "Probe,Other,37.3,-120.5"),
    ("import_lab_results", "station=Site",
     "PS Code,Site,Sample Date,Analyte Name,Result", "CA9999001_001_001,x,2031-03-05,Nitrate,5"),
    ("import_schedule", "PSCODE=Point",
     "PS Codes,Point,Analyte Name,Frequency,Next Due", "A,B,Nitrate,12,2031-01-01"),
    ("import_production", "Water Produced from Surface Water=River",
     "PWSID,Year,Month,TypeCode,River,Quantity as in Units Reported",
     "CA9999001,2031,February,GW,5,100"),
])
def test_a_match_the_import_would_not_read_stops_the_load(command, column, head, row, tmp_path):
    sample = SAMPLES[command](tmp_path)
    args = dict(zip(sample["args"][::2], sample["args"][1::2]))
    assert _save(command, column, *(f"{k[2:]}={v}" for k, v in args.items()))[0] == 0

    code, out, _error = _run(
        "load_saved_import", "s", _file(tmp_path, sample["file"], f"{head}\n{row}\n"), "--json"
    )

    found = json.loads(out)
    assert code == 1
    assert column.split("=")[1] in found["error"]
    assert SavedImport.objects.get().last_loaded_at is None


@pytest.mark.parametrize("command,column,named", [
    ("import_diversion_records", "retuned=Back", "returned"),
    ("import_wells", "depth=Bore", "depth_ft"),
    ("import_wells", "well_name=Name", "WELL_NAME"),
    ("import_meter_readings", "note=Remark", "notes"),
    ("import_water_levels", "depht=DTW", "depth"),
    ("import_accounts", "farm=Farm", "account"),
    ("import_infrastructure", "bore=Bore", "depth_ft"),
    ("import_water_rights", "APPLICATION_NO=App", "APPLICATION_NUMBER"),
    ("import_ledger_csv", "memo=Note", "description"),
    ("import_production", "Total Amount of Potable Water=Total", "TypeCode"),
    ("import_schedule", "PS Number=Point", "PSCODE"),
    ("import_lab_results", "Sampling point name=Site", "ps code"),
])
def test_a_heading_the_import_never_reads_is_refused_when_saved(command, column, named):
    options = {
        "import_accounts": ["account-type=farm_unit"], "import_infrastructure": ["type=well"],
    }.get(command, [])

    code, _out, error = _save(command, column, *options)

    assert code == 1
    assert named in error
    assert not SavedImport.objects.exists()


def test_a_match_that_wins_still_loads(tmp_path):
    well = WellFactory(name="Zed")
    _save("import_water_levels", "msmt_date=When")
    path = _file(tmp_path, "levels.csv", "well,date,When,depth\nZed,2031-01-01,2026-06-30,12.5\n")
    assert _run("load_saved_import", "s", path)[0] == 0
    level = WaterMeasurement.objects.get()
    assert (level.well, level.value) == (well, Decimal("12.5"))
    assert level.measurement_date.year == 2026


def test_a_ledger_match_loads(tmp_path):
    ParcelFactory(parcel_number="UA-1")
    _save("import_ledger_csv", "description=Memo")
    path = _file(
        tmp_path, "book.csv",
        "parcel_number,effective_date,amount_acre_feet,source_type,Memo\n"
        "UA-1,2031-10-31,5,csv_import,check 12\n",
    )
    assert _run("load_saved_import", "s", path)[0] == 0
    assert ParcelLedger.objects.get().description == "check 12"


def test_a_name_with_outer_spaces_is_found(tmp_path):
    SAMPLES["import_meter_readings"](tmp_path)
    _run("save_import", " lead ", "--command", "import_meter_readings")
    path = _file(tmp_path, "r.csv", "well,meter,date,reading\nProbe,SN-1,2025-06-30,100\n")
    assert _run("load_saved_import", " lead ", path)[0] == 0
    assert MeterReading.objects.count() == 1


@pytest.mark.parametrize("command", ["import_water_levels", "import_meter_readings"])
def test_a_command_says_nothing_of_a_page_about_a_file_that_is_not_csv(command, tmp_path):
    path = _file(tmp_path, "levels.txt", "well,date,depth\n")
    with pytest.raises(CommandError) as refused:
        call_command(command, path)
    assert "CSV" in str(refused.value)
    assert "page" not in str(refused.value)


@pytest.mark.parametrize("broken", ["delimiter", "unreadable"])
def test_a_copy_that_cannot_be_made_leaves_no_folder_and_still_prints_json(
    broken, tmp_path, monkeypatch
):
    made = tmp_path / "made"
    made.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(made))
    options = ["delimiter=\\t"] if broken == "delimiter" else []
    assert _save("import_ledger_csv", "description=Memo", *options)[0] == 0
    path = _file(tmp_path, "book.csv", "Memo\nx\n")
    if broken == "unreadable":
        def refuse(*args, **kwargs):
            raise PermissionError("not allowed")

        monkeypatch.setattr("core.saved_imports.rename_headings", refuse)

    code, out, _error = _run("load_saved_import", "s", path, "--json")

    assert code == 1
    assert json.loads(out)["saved_import"] == "s"
    assert json.loads(out)["error"]
    assert list(made.iterdir()) == []


# -- a book whose rows are filled in more than one way ------------------------------------------


@pytest.mark.parametrize("column,text,loaded", [
    ("hours=Hrs", "date,acre_feet,flow_cfs,Hrs\n2031-10-05,10,,\n2031-11-05,,2,12\n", 2),
    ("af=Zz", "date,acre_feet,Zz\n2031-10-05,,10\n", 1),
])
def test_a_column_is_passed_over_only_where_a_row_fills_both(tmp_path, column, text, loaded):
    point = PointOfDiversionFactory()
    assert _save("import_diversion_records", column, f"point={point.pk}")[0] == 0

    code, error = _stopped(tmp_path, "book.csv", text)

    assert code == 0, error
    assert DiversionRecord.objects.count() == loaded


def test_a_headgate_column_is_read_for_a_right_with_no_single_point(tmp_path):
    right = WaterRightFactory(right_id="A000001")
    PointOfDiversionFactory(water_right=right, local_name="North gate")
    PointOfDiversionFactory(water_right=right, local_name="South gate")
    assert _save("import_diversion_records", "headgate=Gate")[0] == 0

    code, error = _stopped(
        tmp_path, "state.csv",
        "APPL_ID,YEAR,MONTH,DIVERSION_TYPE,AMOUNT,Gate\nA000001,2031,11,DIRECT,10,North gate\n",
    )

    assert code == 0, error
    assert DiversionRecord.objects.get().point_of_diversion.local_name == "North gate"


def test_a_headgate_match_stops_where_the_right_gives_the_point(tmp_path):
    right = WaterRightFactory(right_id="A000001")
    PointOfDiversionFactory(water_right=right, local_name="Only gate")
    _save("import_diversion_records", "headgate=Gate")

    code, error = _stopped(
        tmp_path, "state.csv",
        "APPL_ID,YEAR,MONTH,DIVERSION_TYPE,AMOUNT,Gate\nA000001,2031,11,DIRECT,10,Other\n",
    )

    assert (code, "Gate" in error) == (1, True)
    assert not DiversionRecord.objects.exists()
