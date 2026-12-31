# SPDX-License-Identifier: AGPL-3.0-or-later
"""``import_water_levels`` places each row as the Import water levels screen does."""
import io
import json
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from measurements.models import WaterMeasurement
from tests.factories import WellFactory
from wells import water_level_import

pytestmark = pytest.mark.django_db

#: One new level, one repeat of it, a second new one, a well not on file and a depth
#: that is not a number.
FILE = (
    "well,date,depth\n"
    "Probe,2031-03-05,50\n"
    "Probe,2031-03-05,50\n"
    "Probe,2031-04-05,51\n"
    "Nobody,2031-03-05,50\n"
    "Probe,2031-05-05,deep\n"
)


@pytest.fixture
def well(db):
    return WellFactory(name="Probe")


def _command(tmp_path, text, *args, name="levels.csv"):
    path = tmp_path / name
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_water_levels", str(path), *args, stdout=out)
    except CommandError as exc:
        return exc.returncode, out.getvalue()
    return 0, out.getvalue()


def _depths():
    return sorted(WaterMeasurement.objects.current().values_list("value", flat=True))


def test_the_command_counts_as_the_screen_does(tmp_path, well):
    columns, rows = water_level_import.parse_csv(io.StringIO(FILE))
    screen = water_level_import.plan_rows(rows, water_level_import.auto_map(columns))

    code, out = _command(tmp_path, FILE, "--json")

    counts = json.loads(out)["counts"]
    assert counts == screen["comparison"].as_json()["counts"]
    assert (code, counts["new"], counts["repeated"], counts["refused"]) == (1, 2, 1, 2)
    assert _depths() == [Decimal("50"), Decimal("51")]


def test_a_dry_run_writes_nothing(tmp_path, well):
    code, out = _command(tmp_path, FILE, "--dry-run", "--json")
    assert (code, json.loads(out)["counts"]["new"]) == (1, 2)
    assert not WaterMeasurement.objects.exists()


def test_a_revised_depth_waits_until_accepted(tmp_path, well):
    head = "well,date,depth\n"
    _command(tmp_path, head + "Probe,2031-03-05,50\n")
    revised = head + "Probe,2031-03-05,55\n"

    assert _command(tmp_path, revised)[0] == 3
    assert _depths() == [Decimal("50")]

    assert _command(tmp_path, revised, "--accept-changes", name="april.csv")[0] == 0
    assert _depths() == [Decimal("55")]
    assert WaterMeasurement.objects.current().get().change_reason.startswith(
        "From the file april.csv: "
    )


def test_a_column_is_named_by_hand(tmp_path, well):
    text = "Site,Day,Water\nProbe,2031-03-05,50\n"
    args = ["--column", "well=Site", "--column", "date=Day", "--column", "depth=Water"]
    assert _command(tmp_path, text, *args)[0] == 0
    assert _depths() == [Decimal("50")]


def test_a_file_without_the_needed_columns_saves_nothing(tmp_path, well):
    code, out = _command(tmp_path, "well,depth\nProbe,50\n", "--json")
    assert code == 1
    assert json.loads(out)["error"]
    assert not WaterMeasurement.objects.exists()
