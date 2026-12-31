# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every ``import_*`` command takes --dry-run and --json and ends with an honest code.

The commands are the ones Django knows, so a command added later is held to the
same contract: it needs a sample here before these tests pass.

The exit codes are 0 when every row is on file or deliberately left, 1 when a row
was refused or the command failed, and 3 when changed values wait for
``--accept-changes``.
"""
import json

import pytest
from django.core.management import call_command, get_commands, load_command_class
from django.core.management.base import CommandError

from measurements.models import Meter
from tests.factories import (
    BoundaryFactory,
    ParcelFactory,
    PointOfDiversionFactory,
    SamplingPointFactory,
    SystemFacilityFactory,
    WaterSystemFactory,
    WellFactory,
)
from tests.schedule_files import state_csv, state_row
from wells.models import WellMeter

pytestmark = pytest.mark.django_db

COMMANDS = sorted(name for name in get_commands() if name.startswith("import_"))


def _parser(name):
    command = load_command_class(get_commands()[name], name)
    return command.create_parser("manage.py", name)


def _options(name):
    return {option for action in _parser(name)._actions for option in action.option_strings}


# -- one sample a command ---------------------------------------------------------------------

PS = "CA9999001_001_001"


def _square(x, width=0.004, **properties):
    ring = [[x, 37.3], [x + width, 37.3], [x + width, 37.304], [x, 37.304], [x, 37.3]]
    return json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": properties,
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }]})


def _accounts(tmp):
    ParcelFactory(parcel_number="UA-1")
    head = "parcel number,account number,account name\n"
    return {
        "file": "accounts.csv", "args": ["--account-type", "farm_unit"],
        "good": head + "UA-1,PA-1,Farm\n", "changed": head + "UA-1,PA-1,Ranch\n",
        "bad": head + "UA-9,PA-1,Farm\n",
    }


def _boundary(tmp):
    return {
        "file": "boundary.geojson", "flag": "--file", "args": [],
        "good": _square(-120.5, name="Site"), "bad": "not a map file",
    }


def _diversions(tmp):
    point = PointOfDiversionFactory()
    head = "date,acre_feet\n"
    return {
        "file": "book.csv", "args": ["--point", str(point.pk)],
        "good": head + "2031-10-05,10\n", "changed": head + "2031-10-05,20\n",
        "bad": head + "2031-10-05,lots\n",
    }


def _flood(tmp):
    record = {
        "diverter_name": "Alder Farms", "waterbody": "Butte Creek", "county": "Butte",
        "started_at": "2031-01-03T19:53-08:00",
    }
    return {
        "file": "flood.json", "args": [],
        "good": json.dumps(record),
        "changed": json.dumps({**record, "county": "Glenn"}),
        "bad": json.dumps({**record, "waterbody": ""}),
    }


def _infrastructure(tmp):
    head = "name,lat,lon,owner_name\n"
    return {
        "file": "wells.csv", "args": ["--type", "well"],
        "good": head + "Probe,37.3,-120.5,Ann\n", "changed": head + "Probe,37.3,-120.5,Bea\n",
        "bad": head + "Probe,95,-120.5,Ann\n",
    }


def _lab(tmp):
    SamplingPointFactory(ps_code=PS)
    head = "PS Code,Sample Date,Analyte Name,Result,Units,Analysis Date\n"
    return {
        "file": "lab.csv", "args": [],
        "good": head + f"{PS},2031-03-05,Nitrate,5,ug/L,2031-03-07\n",
        "changed": head + f"{PS},2031-03-05,Nitrate,6,ug/L,2031-03-07\n",
        "bad": head + "CA0000000_000_000,2031-03-05,Nitrate,5,ug/L,2031-03-07\n",
    }


def _ledger(tmp):
    ParcelFactory(parcel_number="UA-1")
    head = "parcel_number,effective_date,amount_acre_feet,source_type\n"
    return {
        "file": "book.csv", "args": [],
        "good": head + "UA-1,2031-10-31,5,csv_import\n",
        "changed": head + "UA-1,2031-10-31,6,csv_import\n",
        "bad": head + "UA-9,2031-10-31,5,csv_import\n",
    }


def _parcels(tmp):
    return {
        "file": "areas.geojson", "args": [],
        "good": _square(-120.5, APN="UA-1", OWNER="Ann"),
        "changed": _square(-120.5, APN="UA-1", OWNER="Bea"),
        "bad": _square(-120.5, APN="", OWNER="Ann"),
    }


def _production(tmp):
    SystemFacilityFactory(system=WaterSystemFactory(pwsid="CA9999001"))
    head = "PWSID,Year,Month,TypeCode,Units of Measure As Reported,Quantity as in Units Reported\n"
    return {
        "file": "production.csv", "args": [],
        "good": head + "CA9999001,2031,February,GW,MG,100\n",
        "changed": head + "CA9999001,2031,February,GW,MG,120\n",
        "bad": head + "CA9999001,2031,February,GW,MG,lots\n",
    }


def _schedule(tmp):
    SamplingPointFactory(ps_code="XX0000001_001_001")
    return {
        "file": "schedule.csv", "args": [],
        "good": state_csv([state_row()]),
        "bad": state_csv([state_row(**{"PS Codes": "XX0000001_009_009"})]),
    }


def _meter_readings(tmp):
    well = WellFactory(name="Probe")
    meter = Meter.objects.create(serial_number="SN-1", unit="acre_feet")
    WellMeter.objects.create(well=well, meter=meter)
    head = "well,meter,date,reading\n"
    return {
        "file": "readings.csv", "args": [],
        "good": head + "Probe,SN-1,2025-06-30,100\n", "changed": head + "Probe,SN-1,2025-06-30,120\n",
        "bad": head + "Nobody,SN-1,2025-06-30,100\n",
    }


def _rights(tmp):
    head = "APPLICATION_NUMBER,WATER_RIGHT_TYPE,PRIMARY_OWNER_NAME\n"
    return {
        "file": "rights.csv", "args": [],
        "good": head + "A1,Riparian,Ann\n", "changed": head + "A1,Riparian,Bea\n",
        "bad": head + "A2,Riparian,\n",
    }


def _water_levels(tmp):
    WellFactory(name="Probe")
    head = "well,date,depth\n"
    return {
        "file": "levels.csv", "args": [],
        "good": head + "Probe,2025-06-30,100\n", "changed": head + "Probe,2025-06-30,120\n",
        "bad": head + "Nobody,2025-06-30,100\n",
    }


def _wells(tmp):
    head = "WELL_NAME,LATITUDE,LONGITUDE,depth_ft\n"
    return {
        "file": "wells.csv", "args": [],
        "good": head + "Probe,37.3,-120.5,120\n", "changed": head + "Probe,37.3,-120.5,140\n",
        "bad": head + "Probe,,,120\n",
    }


def _zones(tmp):
    BoundaryFactory()
    return {
        "file": "zones.geojson", "args": ["--zone-type", "management_area"],
        "good": _square(-120.5, name="East"), "bad": _square(-120.5, name=""),
    }


SAMPLES = {
    "import_accounts": _accounts,
    "import_boundary": _boundary,
    "import_diversion_records": _diversions,
    "import_flood_recharge": _flood,
    "import_infrastructure": _infrastructure,
    "import_lab_results": _lab,
    "import_ledger_csv": _ledger,
    "import_meter_readings": _meter_readings,
    "import_parcels": _parcels,
    "import_production": _production,
    "import_schedule": _schedule,
    "import_water_levels": _water_levels,
    "import_water_rights": _rights,
    "import_wells": _wells,
    "import_zones": _zones,
}


def _arguments(tmp_path, sample, text, name=None):
    path = tmp_path / (name or sample["file"])
    if text is not None:
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    flag = [sample["flag"]] if "flag" in sample else []
    return [*flag, str(path), *sample["args"]]


def _run(command, args, capsys):
    """The exit code and everything the command wrote on standard output."""
    capsys.readouterr()
    try:
        call_command(command, *args)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, capsys.readouterr().out


def _object(out):
    """Standard output as one JSON object, and nothing else."""
    found = json.loads(out)
    assert isinstance(found, dict)
    return found


# -- the contract -----------------------------------------------------------------------------


def test_every_import_command_has_a_sample():
    assert COMMANDS == sorted(SAMPLES)


@pytest.mark.parametrize("command", COMMANDS)
def test_the_command_takes_dry_run_and_json(command):
    assert {"--dry-run", "--json"} <= _options(command)


@pytest.mark.parametrize("command", COMMANDS)
def test_a_good_file_prints_one_object_and_exits_0_every_time(command, tmp_path, capsys):
    sample = SAMPLES[command](tmp_path)
    args = _arguments(tmp_path, sample, sample["good"])

    code, out = _run(command, [*args, "--json", "--dry-run"], capsys)
    assert (code, _object(out)["dry_run"], _object(out)["counts"]["new"] > 0) == (0, True, True)

    code, out = _run(command, [*args, "--json"], capsys)
    assert (code, _object(out)["file"]) == (0, sample["file"])

    # The same file again writes nothing and says so.
    code, out = _run(command, [*args, "--json"], capsys)
    counts = _object(out)["counts"]
    assert (code, counts["new"], counts["changed"]) == (0, 0, 0)


@pytest.mark.parametrize("command", COMMANDS)
def test_a_refused_row_exits_1(command, tmp_path, capsys):
    sample = SAMPLES[command](tmp_path)
    args = _arguments(tmp_path, sample, sample["bad"])

    for extra in (["--dry-run"], []):
        code, out = _run(command, [*args, "--json", *extra], capsys)
        assert code == 1
        _object(out)


@pytest.mark.parametrize("command", COMMANDS)
def test_a_missing_file_prints_one_object_with_an_error_and_exits_1(command, tmp_path, capsys):
    sample = SAMPLES[command](tmp_path)
    args = _arguments(tmp_path, sample, None)

    code, out = _run(command, [*args, "--json"], capsys)

    found = _object(out)
    assert code == 1
    assert found["file"] == sample["file"] and found["error"]


@pytest.mark.parametrize("command", COMMANDS)
def test_a_wrong_option_names_the_file_whatever_its_ending(command, tmp_path, capsys):
    sample = SAMPLES[command](tmp_path)
    args = _arguments(tmp_path, sample, sample["good"])

    code, out = _run(command, [*args, "--json", "--no-such-option"], capsys)

    assert code == 1
    assert _object(out)["file"] == sample["file"]


@pytest.mark.parametrize("command", COMMANDS)
def test_a_changed_value_exits_3_until_it_is_accepted(command, tmp_path, capsys):
    if "--accept-changes" not in _options(command):
        pytest.skip("this command saves no change on request")
    sample = SAMPLES[command](tmp_path)
    _run(command, _arguments(tmp_path, sample, sample["good"]), capsys)
    args = _arguments(tmp_path, sample, sample["changed"])

    code, out = _run(command, [*args, "--json"], capsys)
    assert (code, _object(out)["counts"]["changed"]) == (3, 1)

    code, out = _run(command, [*args, "--json", "--accept-changes"], capsys)
    assert (code, _object(out)["counts"]["changes_saved"]) == (0, 1)
