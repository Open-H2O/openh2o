# SPDX-License-Identifier: AGPL-3.0-or-later
"""A month of meter readings from a file: ``import_meter_readings`` and its screen.

The figures are worked by hand. Every well here is rated 950 gpm, which can pump
130.1 AF in 31 days.
"""
import datetime as dt
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core import corrections
from measurements.models import Meter, MeterReading
from tests.factories import ReportingPeriodFactory, WellFactory
from wells import meter_reading_import
from wells.models import WellMeter

pytestmark = pytest.mark.django_db

HEAD = "well,meter,date,reading\n"


def _well(name="North", *, serial="SN-1", unit="acre_feet", capacity=950, **monthly):
    well = WellFactory(name=name, capacity_gpm=Decimal(capacity))
    if serial:
        meter = Meter.objects.create(serial_number=serial, unit=unit)
        WellMeter.objects.create(well=well, meter=meter)
    return well


def _read(serial, day, value, previous=None):
    return MeterReading.objects.create(
        meter=Meter.objects.get(serial_number=serial),
        reading_date=timezone.make_aware(dt.datetime.combine(dt.date.fromisoformat(day), dt.time(12))),
        current_value=Decimal(value),
        previous_value=None if previous is None else Decimal(previous),
        calculated_volume=None if previous is None else Decimal(value) - Decimal(previous),
    )


def _volumes(serial="SN-1"):
    """``[(day, reading, volume)]`` of the readings that count, oldest first."""
    return [
        (timezone.localtime(r.reading_date).date().isoformat(), r.current_value, r.calculated_volume)
        for r in MeterReading.objects.current()
        .filter(meter__serial_number=serial).order_by("reading_date")
    ]


def D(text):
    return None if text is None else Decimal(text)


def _run(tmp_path, capsys, text, *args, name="readings.csv"):
    path = tmp_path / name
    path.write_text(text)
    capsys.readouterr()
    try:
        call_command("import_meter_readings", str(path), "--json", *args)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, json.loads(capsys.readouterr().out)


def _reasons(out, name="refused"):
    return " ".join(item["reason"] for item in out[name])


# -- a file, and the same file again ------------------------------------------------------------


def test_the_same_file_twice_writes_nothing(tmp_path, capsys):
    _well()
    text = HEAD + "North,SN-1,2025-06-30,1000\nNorth,SN-1,2025-07-31,1080\n"

    code, out = _run(tmp_path, capsys, text)
    assert (code, out["counts"]["new"], out["counts"]["check"]) == (0, 2, 0)
    assert _volumes() == [("2025-06-30", D("1000"), None), ("2025-07-31", D("1080"), D("80"))]

    history = MeterReading.pgh_event_model.objects.count()
    code, out = _run(tmp_path, capsys, text)
    assert (code, out["counts"]["new"], out["counts"]["unchanged"]) == (0, 0, 2)
    assert (MeterReading.objects.count(), MeterReading.pgh_event_model.objects.count()) == (2, history)


def test_a_revised_reading_waits_and_accepting_moves_both_volumes(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    _read("SN-1", "2025-07-31", "1050", "1000")
    _read("SN-1", "2025-08-31", "1130", "1050")
    text = HEAD + "North,SN-1,2025-07-31,1060\n"

    code, out = _run(tmp_path, capsys, text)
    assert (code, out["counts"]["changed"], out["counts"]["changes_saved"]) == (3, 1, 0)
    assert [v for _d, _r, v in _volumes()] == [None, D("50"), D("80")]

    code, out = _run(tmp_path, capsys, text, "--accept-changes")
    assert (code, out["counts"]["changes_saved"]) == (0, 1)
    assert [v for _d, _r, v in _volumes()] == [None, D("60"), D("70")]


def test_an_estimate_or_a_note_alone_is_not_a_change(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    text = "well,meter,date,reading,estimated,notes\nNorth,SN-1,2025-06-30,1000,yes,Checked\n"

    code, out = _run(tmp_path, capsys, text)

    assert (code, out["counts"]["unchanged"], out["counts"]["changed"]) == (0, 1, 0)


def test_estimated_and_notes_are_saved_with_the_reading(tmp_path, capsys):
    _well()
    text = "Well,Meter,Date,Dial,estimated,notes\nNorth,SN-1,6/30/2025,\"40,780\",yes,By phone\n"

    code, _out = _run(tmp_path, capsys, text, "--column", "reading=Dial")

    saved = MeterReading.objects.get()
    assert (code, saved.current_value, saved.quality, saved.notes) == (0, D("40780"), "estimated", "By phone")


# -- odd readings -------------------------------------------------------------------------------

ODD = HEAD + "North,SN-1,2025-07-31,1166.8\nNorth,SN-1,2025-08-31,1200\n"


def test_an_odd_reading_waits_and_the_next_is_figured_from_the_last_saved_one(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")

    code, out = _run(tmp_path, capsys, ODD)

    assert (code, out["counts"]["check"], out["counts"]["new"]) == (3, 1, 1)
    assert "166.8 AF" in _reasons(out, "check") and "130.1 AF" in _reasons(out, "check")
    assert out["check"][0]["new"]["current_value"] == "1166.8"
    assert _volumes() == [("2025-06-30", D("1000"), None), ("2025-08-31", D("1200"), D("200"))]

    code, out = _run(tmp_path, capsys, ODD, "--accept-changes")
    assert (code, out["counts"]["new"]) == (0, 1)
    assert [v for _d, _r, v in _volumes()] == [None, D("166.8"), D("33.2")]


def test_accepting_on_the_first_run_saves_both_right(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")

    code, out = _run(tmp_path, capsys, ODD, "--accept-changes", "--dry-run")
    assert (code, out["counts"]["new"], MeterReading.objects.count()) == (0, 2, 1)

    code, out = _run(tmp_path, capsys, ODD, "--accept-changes")
    assert (code, out["counts"]["new"], out["counts"]["check"]) == (0, 2, 1)
    assert [v for _d, _r, v in _volumes()] == [None, D("166.8"), D("33.2")]


def test_an_odd_reading_above_the_next_good_one_is_refused(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    text = HEAD + "North,SN-1,2025-07-31,11000\nNorth,SN-1,2025-08-31,1100\n"

    code, out = _run(tmp_path, capsys, text, "--accept-changes")

    assert (code, out["counts"]["check"], out["counts"]["refused"]) == (1, 0, 1)
    assert "1,100.00" in _reasons(out)
    assert [r for _d, r, _v in _volumes()] == [D("1000"), D("1100")]


def test_of_two_odd_readings_that_cannot_both_stand_one_is_refused(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    text = HEAD + "North,SN-1,2025-07-31,5000\nNorth,SN-1,2025-08-31,4000\n"

    code, out = _run(tmp_path, capsys, text, "--accept-changes")

    assert (out["counts"]["refused"], out["counts"]["check"]) == (1, 1)
    assert [r for _d, r, _v in _volumes()] == [D("1000"), D("4000")]


# -- order ----------------------------------------------------------------------------------------


def test_a_late_reading_divides_the_volume_between_the_two_on_file(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    _read("SN-1", "2025-08-31", "1080", "1000")

    code, _out = _run(tmp_path, capsys, HEAD + "North,SN-1,2025-07-31,1030\n")

    assert code == 0
    assert [v for _d, _r, v in _volumes()] == [None, D("30"), D("50")]


def test_a_reading_above_the_next_or_below_the_one_before_is_refused(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")
    _read("SN-1", "2025-08-31", "1080", "1000")
    text = HEAD + "North,SN-1,2025-07-31,1090\nNorth,SN-1,2025-09-30,1070\nNorth,SN-1,2031-09-30,1090\n"

    code, out = _run(tmp_path, capsys, text)

    assert (code, out["counts"]["refused"], MeterReading.objects.count()) == (1, 3, 2)
    assert "1,080.00" in _reasons(out) and "after today" in _reasons(out)


def test_a_changed_reading_past_a_neighbour_is_refused_and_two_that_fit_are_not(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "100")
    _read("SN-1", "2025-07-31", "150", "100")
    _read("SN-1", "2025-08-31", "200", "150")

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2025-07-31,250\n", "--accept-changes")
    assert (code, out["counts"]["refused"], out["counts"]["changed"]) == (1, 1, 0)

    both = HEAD + "North,SN-1,2025-07-31,210\nNorth,SN-1,2025-08-31,230\n"
    code, out = _run(tmp_path, capsys, both, "--accept-changes")
    assert (code, out["counts"]["changes_saved"]) == (0, 2)
    assert [v for _d, _r, v in _volumes()] == [None, D("110"), D("20")]


# -- what the site's own figures keep -------------------------------------------------------------


def test_a_voided_or_corrected_reading_is_kept(tmp_path, capsys):
    _well()
    user = get_user_model().objects.create_user(username="keeper", password="pw-keep-12345")
    voided = _read("SN-1", "2025-06-30", "1000")
    fixed = _read("SN-1", "2025-07-31", "1500")
    corrections.void(voided, user=user, reason="Read the wrong meter.")
    corrections.correct(fixed, user=user, reason="Typed wrongly.", changes={"current_value": D("1050")})
    text = HEAD + "North,SN-1,2025-06-30,1000\nNorth,SN-1,2025-07-31,1500\n"

    code, out = _run(tmp_path, capsys, text, "--accept-changes")

    assert (code, out["counts"]["kept"], out["counts"]["new"], out["counts"]["changed"]) == (0, 2, 0, 0)


def test_a_late_reading_that_would_move_a_finalized_year_is_finalized(tmp_path, capsys):
    _well()
    _read("SN-1", "2024-08-31", "1000")
    _read("SN-1", "2024-10-31", "1100", "1000")
    ReportingPeriodFactory(
        name="FY2099", start_date=dt.date(2024, 10, 1), end_date=dt.date(2025, 9, 30),
        is_finalized=True,
    )

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2024-09-30,1050\n")

    assert (code, out["counts"]["finalized"], out["counts"]["refused"]) == (1, 0, 1)
    assert MeterReading.objects.count() == 2
    # The row's own date is in an open year: the reason is the later reading's.
    assert "2024-10-31" in _reasons(out) and "FY2099" in _reasons(out)


# -- which meter --------------------------------------------------------------------------------


def test_a_new_serial_adds_a_meter_to_a_well_that_has_none(tmp_path, capsys):
    well = _well(serial="")
    text = HEAD + "North,NEW-9,2025-07-31,500000\nNorth,NEW-9,2025-06-30,100000\n"

    code, out = _run(tmp_path, capsys, text, "--unit", "gallons", "--dry-run")
    assert (code, out["counts"]["new"], Meter.objects.count()) == (0, 2, 0)

    code, out = _run(tmp_path, capsys, text, "--unit", "gallons")
    link = WellMeter.objects.get()
    assert (code, link.well, link.meter.serial_number, link.meter.unit, link.meter.meter_type) == (
        0, well, "NEW-9", "gallons", "totalizer"
    )
    # The file does not say when the meter went in, and the well never had another.
    assert (link.is_current, link.installed_date) == (True, None)
    assert "NEW-9" in _reasons(out, "notes")
    assert [v for _d, _r, v in _volumes("NEW-9")] == [None, D("400000")]


def test_a_meter_that_cannot_be_told_is_not_guessed(tmp_path, capsys):
    _well("North")
    _well("Bare", serial="")
    _well("Other", serial="SN-2")
    rows = [
        "North,NEW-1,2025-06-30,1",   # the well already has a meter
        "North,SN-2,2025-06-30,1",    # a meter of another well
        "Bare,NEW-2,2025-06-30,1",    # two new serial numbers for one well
        "Bare,NEW-3,2025-07-31,2",
    ]

    code, out = _run(tmp_path, capsys, HEAD + "\n".join(rows) + "\n", "--unit", "gallons")

    assert (code, out["counts"]["unclear"], out["counts"]["new"]) == (1, 4, 0)
    assert (Meter.objects.count(), MeterReading.objects.count()) == (2, 0)


def test_a_row_with_no_serial_number_goes_to_the_only_current_meter(tmp_path, capsys):
    _well("North")
    _well("Bare", serial="")
    text = "well,date,reading\nNorth,2025-06-30,1000\nBare,2025-06-30,1000\n"

    code, out = _run(tmp_path, capsys, text)

    assert (code, out["counts"]["new"], out["counts"]["refused"]) == (1, 1, 1)
    assert "serial number" in _reasons(out)


@pytest.mark.parametrize("args, expected", [
    ((), "--unit"),
])
def test_a_new_meter_needs_a_unit(tmp_path, capsys, args, expected):
    _well("Bare", serial="")

    code, out = _run(tmp_path, capsys, HEAD + "Bare,NEW-1,2025-06-30,1\n", *args)

    assert (code, out["counts"]["refused"], Meter.objects.count()) == (1, 1, 0)
    assert expected in _reasons(out)


def test_a_unit_that_is_not_the_meters_and_a_rate_are_refused(tmp_path, capsys):
    _well("North")
    _well("Flow", serial="SN-C", unit="cfs")

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2025-06-30,1\n", "--unit", "gallons")
    assert (code, out["counts"]["refused"]) == (1, 1)

    code, out = _run(tmp_path, capsys, HEAD + "Flow,SN-C,2025-06-30,1\n")
    assert (code, out["counts"]["refused"]) == (1, 1)
    assert "cubic feet per second" in _reasons(out)
    assert MeterReading.objects.count() == 0


def test_kwh_is_refused(tmp_path, capsys):
    _well("North")

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2025-06-30,1\n", "--unit", "kWh")

    assert code == 1 and "kWh" in out["error"]
    assert MeterReading.objects.count() == 0


# -- size -----------------------------------------------------------------------------------------


def test_the_queries_do_not_grow_with_the_rows(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("accounting.engine_run.request_for_months", lambda *a, **k: [])
    for n in range(200):
        _well(f"W{n}", serial=f"S{n}")

    def queries(wells, days, month):
        text = HEAD + "".join(
            f"W{w},S{w},2025-{month:02d}-{day:02d},{month * 100 + day}\n"
            for w in range(wells) for day in range(1, days + 1)
        )
        with CaptureQueriesContext(connection) as found:
            code, out = _run(tmp_path, capsys, text)
        assert (code, out["counts"]["new"]) == (0, wells * days)
        return len(found)

    few = queries(2, 5, 3)
    many = queries(200, 25, 4)

    # 5,000 rows are written in batches of 1,000.
    assert many <= few + 12


def test_the_months_saved_are_recalculated(tmp_path, capsys, monkeypatch):
    asked = []
    monkeypatch.setattr(
        "accounting.engine_run.request_for_months",
        lambda trigger, months, **k: asked.append((trigger, [m.isoformat()[:7] for m in months])) or [],
    )
    _well()
    _read("SN-1", "2025-06-30", "1000")
    _read("SN-1", "2025-08-31", "1080", "1000")

    _run(tmp_path, capsys, HEAD + "North,SN-1,2025-07-31,1030\n")

    assert asked == [("ledger_saved", ["2025-07", "2025-08"])]


# -- the screen ------------------------------------------------------------------------------------


@pytest.fixture
def client():
    user = get_user_model().objects.create_user(username="meter-importer", password="pw-mi-12345")
    found = Client()
    found.force_login(user)
    return found


def _preview(client, text, **extra):
    upload = SimpleUploadedFile("readings.csv", text.encode(), content_type="text/csv")
    return client.post(reverse("wells:meter_reading_import_preview"), {"file": upload, **extra})


def _commit(client, preview, **extra):
    data = {"token": preview.context["token"], "unit": preview.context["unit"]}
    data.update({f"map:{row['field']}": row["guess"] for row in preview.context["field_rows"]})
    started = client.post(reverse("wells:meter_reading_import_commit"), {**data, **extra})
    return client.get(reverse("core:pending_import_status", args=[started.context["token"]]))


def test_the_screen_asks_about_an_odd_reading_before_it_saves_it(client):
    _well()
    _read("SN-1", "2025-06-30", "1000")

    preview = _preview(client, ODD)
    page = preview.content.decode()
    box = preview.context["compared"]["token"]
    assert (preview.context["new_count"], MeterReading.objects.count()) == (1, 1)
    assert "130.1 AF" in page and f'value="{box}"' in page

    result = _commit(client, preview)
    assert (result.context["created"], MeterReading.objects.count()) == (1, 2)

    again = _preview(client, ODD)
    result = _commit(client, again, accept_changes=again.context["compared"]["token"])
    assert result.context["created"] == 1
    assert [v for _d, _r, v in _volumes()] == [None, D("166.8"), D("33.2")]


# -- a changed reading that looks wrong ------------------------------------------------------------

#: One digit too many: 162,640.5 AF in 30 days, on a well that can pump 165.7 AF.
SLIP = HEAD + "North,SN-1,2026-11-30,180701.938\n"


def _slip_on_file():
    _well(capacity=1250)
    _read("SN-1", "2026-10-31", "18061.3938")
    _read("SN-1", "2026-11-30", "18070.1938", "18061.3938")


def test_a_changed_reading_that_looks_wrong_says_so_before_it_is_saved(tmp_path, capsys):
    _slip_on_file()

    code, out = _run(tmp_path, capsys, SLIP)

    assert (code, out["counts"]["changed"], out["counts"]["check"]) == (3, 1, 0)
    reason = out["changed"][0]["reason"]
    assert "162,640.5 AF" in reason and "30 days" in reason and "165.7 AF" in reason

    path = tmp_path / "readings.csv"
    with pytest.raises(CommandError):
        call_command("import_meter_readings", str(path))
    line = next(x for x in capsys.readouterr().out.splitlines() if "180701.938" in x)
    assert line.endswith(reason)


def test_accepting_a_wrong_looking_change_saves_the_usual_reason(tmp_path, capsys):
    _slip_on_file()

    code, out = _run(tmp_path, capsys, SLIP, "--accept-changes")

    saved = "From the file readings.csv: 18070.1938 became 180701.938."
    assert (code, out["counts"]["changes_saved"], out["changed"][0]["reason"]) == (0, 1, saved)
    assert MeterReading.objects.current().get(current_value=D("180701.938")).change_reason == saved


def test_a_small_revision_has_no_reason(tmp_path, capsys):
    _slip_on_file()

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2026-11-30,18071.1938\n")

    assert (code, out["counts"]["changed"], out["changed"][0]["reason"]) == (3, 1, None)


@pytest.mark.parametrize("filed, day, before, after, said", [
    # 290 AF after the 1,010 on file, and 100 AF after the file's 1,200.
    ("1020", "2026-10-31", "1200", "1300", None),
    # 90 AF in 30 days would pass; 89 AF in the 15 days after the file's own row does not.
    ("1020", "2026-11-15", "1011", "1100", "89.0 AF used in 15 days"),
    # A held reading in the same file is the one before all the same.
    ("1150", "2026-11-15", "1100", "1200", "100.0 AF used in 15 days"),
], ids=["changed", "new", "held"])
def test_a_change_is_measured_from_the_reading_the_file_puts_before_it(
    tmp_path, capsys, filed, day, before, after, said
):
    _well(capacity=1250)
    _read("SN-1", "2026-09-30", "1000")
    _read("SN-1", "2026-10-31", "1010", "1000")
    _read("SN-1", "2026-11-30", filed, "1010")
    text = HEAD + f"North,SN-1,{day},{before}\nNorth,SN-1,2026-11-30,{after}\n"

    _code, out = _run(tmp_path, capsys, text)

    last = next(item for item in out["changed"] if item["new"]["current_value"] == after)
    assert last["reason"] is None if said is None else said in last["reason"]


def test_the_screen_shows_a_wrong_looking_change_and_its_box_covers_the_question(client):
    _slip_on_file()

    preview = _preview(client, SLIP)
    page = preview.content.decode()
    [line] = preview.context["compared"]["changed"]["rows"]
    row = page[page.index("<td>North, SN-1, 2026-11-30") :]
    assert "165.7 AF" in line["reason"] and line["reason"] in row[: row.index("</tr>")]
    box = preview.context["compared"]["token"]

    # The same figures, asked about another way: the old box no longer answers.
    WellFactory._meta.model.objects.update(capacity_gpm=Decimal("1300"))
    again = _preview(client, SLIP)
    assert again.context["compared"]["token"] != box
    result = _commit(client, again, accept_changes=box)
    assert result.context["tick_stale"] is True
    assert [r for _d, r, _v in _volumes()] == [D("18061.3938"), D("18070.1938")]


def test_the_import_page_is_there(client):
    assert client.get(reverse("wells:meter_reading_import")).status_code == 200


@pytest.mark.parametrize("heading,field", [
    ("Reading Date", "date"), ("Read Date", "date"), ("date_read", "date"),
    ("state well number", "well"), ("well reg id", "well"), ("registration_id", "well"),
    ("wcr number", "well"), ("meter serial", "meter"), ("current reading", "reading"),
    ("current value", "reading"),
])
def test_a_heading_is_read_with_a_space_or_an_underscore(heading, field):
    assert meter_reading_import.auto_map([heading]) == {field: heading}


def test_a_changed_reading_before_a_finalized_year_is_refused_for_the_later_reading(tmp_path, capsys):
    _well()
    _read("SN-1", "2024-08-31", "1000")
    _read("SN-1", "2024-09-15", "1040", "1000")
    _read("SN-1", "2024-10-31", "1100", "1040")
    ReportingPeriodFactory(
        name="FY2099", start_date=dt.date(2024, 10, 1), end_date=dt.date(2025, 9, 30),
        is_finalized=True,
    )

    code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2024-09-15,1050\n", "--accept-changes")

    assert (code, out["counts"]["finalized"], out["counts"]["refused"]) == (1, 0, 1)
    assert "2024-10-31" in _reasons(out) and "FY2099" in _reasons(out)
    assert [v for _d, v, _vol in _volumes()] == [D("1000"), D("1040"), D("1100")]


# -- which meter a row with no serial number went to ---------------------------------------------


def _three_wells():
    for name, serial, first in (("North", "SN-1", "1000"), ("South", "SN-2", "500"), ("East", "SN-3", "100")):
        _well(name, serial=serial)
        _read(serial, "2025-06-30", first)


#: One row already saved, one new, one changed, one that looks too high, and one with a serial.
NO_SERIAL = HEAD + (
    "North,,2025-06-30,1000\n"
    "North,,2025-07-31,1080\n"
    "South,,2025-06-30,510\n"
    "East,,2025-07-31,900\n"
    "North,SN-1,2025-08-31,1150\n"
)


def _no_serial(out):
    return [
        (item["rows"], item["well"], item["date"], D(item["new"]["current_value"]), item["meter"])
        for item in out["no_serial"]
    ]


NEW_ROW = ([3], "North", "2025-07-31", D("1080"), "SN-1")
CHANGED_ROW = ([4], "South", "2025-06-30", D("510"), "SN-2")
WAITING_ROW = ([5], "East", "2025-07-31", D("900"), "SN-3")


def test_a_row_with_no_serial_number_is_listed_with_its_meter(tmp_path, capsys):
    _three_wells()

    _code, out = _run(tmp_path, capsys, NO_SERIAL, "--dry-run")
    assert _no_serial(out) == [NEW_ROW, CHANGED_ROW, WAITING_ROW]
    assert out["counts"]["no_serial"] == 3

    # An import lists only what it saved.
    _code, out = _run(tmp_path, capsys, NO_SERIAL)
    assert _no_serial(out) == [NEW_ROW]

    _code, out = _run(tmp_path, capsys, NO_SERIAL, "--accept-changes")
    assert _no_serial(out) == [CHANGED_ROW, WAITING_ROW]


def test_the_printed_report_lists_the_meter_of_a_row_with_no_serial_number(tmp_path, capsys):
    _three_wells()
    path = tmp_path / "readings.csv"
    path.write_text(NO_SERIAL)
    capsys.readouterr()

    with pytest.raises(CommandError):
        call_command("import_meter_readings", str(path), "--dry-run")

    lines = capsys.readouterr().out.splitlines()
    at = next(n for n, line in enumerate(lines) if "Readings with no serial number" in line)
    assert [line.strip() for line in lines[at + 1 : at + 4]] == [
        "Row 3: North, SN-1, 2025-07-31; 1080",
        "Row 4: South, SN-2, 2025-06-30; 510",
        "Row 5: East, SN-3, 2025-07-31; 900",
    ]


def test_the_screen_lists_the_meter_of_a_row_with_no_serial_number(client):
    _three_wells()

    preview = _preview(client, NO_SERIAL)
    listed = preview.context["compared"]["no_serial"]
    assert [(r["file_rows"], r["well"], r["meter"]) for r in listed["rows"]] == [
        ([3], "North", "SN-1"), ([4], "South", "SN-2"), ([5], "East", "SN-3"),
    ]
    page = preview.content.decode()
    card = page[page.index("Readings with no serial number") :]
    card = card[: card.index("</table>")]
    assert all(text in card for text in ("Meter", "North", "2025-07-31", "1080", "SN-1", "SN-3"))
    assert "will go to the well's current meter" in card

    result = _commit(client, preview)
    listed = result.context["compared"]["no_serial"]
    assert [(r["file_rows"], r["meter"]) for r in listed["rows"]] == [([3], "SN-1")]
    page = result.content.decode()
    card = page[page.index("Readings with no serial number") :]
    card = card[: card.index("</table>")]
    assert "SN-1" in card and "SN-3" not in card and "will go to" not in card


def test_a_file_that_gives_every_serial_number_has_no_such_list(client):
    _well()
    _read("SN-1", "2025-06-30", "1000")

    preview = _preview(client, HEAD + "North,SN-1,2025-07-31,1080\n")

    assert preview.context["compared"]["no_serial"]["count"] == 0
    assert "Readings with no serial number" not in preview.content.decode()


# -- a meter that may have been replaced ---------------------------------------------------------


def test_a_reading_below_the_one_before_says_how_a_replaced_meter_gets_in(tmp_path, capsys):
    _well()
    _read("SN-1", "2025-06-30", "1000")

    _code, out = _run(tmp_path, capsys, HEAD + "North,SN-1,2025-07-31,20\n")

    assert out["counts"]["refused"] == 1
    reason = _reasons(out)
    assert "1,000.00" in reason and "host administrator" in reason and "Is current" in reason


def test_a_new_serial_on_a_well_with_a_meter_names_it_and_the_way_out(tmp_path, capsys):
    _well()
    two = _well("South", serial="SN-2")
    WellMeter.objects.create(well=two, meter=Meter.objects.create(serial_number="SN-3", unit="acre_feet"))

    _code, out = _run(tmp_path, capsys, HEAD + "North,NEW-1,2025-07-31,5\nSouth,NEW-2,2025-07-31,5\n")

    assert out["counts"]["unclear"] == 2
    north, south = (item["reason"] for item in out["unclear"])
    assert "NEW-1" in north and "current meter, SN-1." in north and "host administrator" in north
    assert "SN-3 and SN-2" in south or "SN-2 and SN-3" in south
