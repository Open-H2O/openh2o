# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which readings are let in, by all three ways in: a file, the Meter readings page and the well page.

Worked by hand: a well rated 2,263 gpm can pump 2,263 x 1,440 / 325,851 = 10.0007 AF
a day, and one rated 226.3 gpm 1.0001 AF a day, so 28.0 AF in February 2023.
"""
import contextlib
import datetime as dt
import json
import threading
import time
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, connections
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core import corrections
from measurements import readings
from measurements.models import Meter, MeterReading
from tests.factories import ReportingPeriodFactory, WellFactory
from wells import meter_reading_import
from wells.forms import MeterReadingForm
from wells.models import Well, WellMeter

pytestmark = pytest.mark.django_db

HEAD = "well,meter,date,reading\n"
SLOW, FAST = "226.3", "2263"


def D(text):
    return None if text is None else Decimal(text)


def day(text):
    return dt.date.fromisoformat(text)


def _well(name="ZA", capacity=SLOW):
    return WellFactory(name=name, capacity_gpm=D(capacity))


def _link(well, serial="ZS1", unit="acre_feet", **dates):
    meter, _made = Meter.objects.get_or_create(serial_number=serial, defaults={"unit": unit})
    return WellMeter.objects.create(well=well, meter=meter, **dates)


def _read(serial, date, value, previous=None):
    return MeterReading.objects.create(
        meter=Meter.objects.get(serial_number=serial),
        reading_date=timezone.make_aware(dt.datetime.combine(day(date), dt.time(12))),
        current_value=D(value), previous_value=D(previous),
        calculated_volume=None if previous is None else D(value) - D(previous),
    )


def _values(serial="ZS1"):
    return [
        r.current_value for r in MeterReading.objects.current()
        .filter(meter__serial_number=serial).order_by("reading_date")
    ]


def _file(tmp_path, capsys, text, *args, json_out=True):
    path = tmp_path / "r.csv"
    path.write_text(text)
    capsys.readouterr()
    message = ""
    try:
        call_command("import_meter_readings", str(path), *(["--json"] if json_out else []), *args)
        code = 0
    except CommandError as exc:
        code, message = exc.returncode, str(exc)
    out = capsys.readouterr().out
    return code, json.loads(out) if json_out else message


def _why(out, name="refused"):
    return " ".join(item["reason"] for item in out[name])


def _client(username="checker"):
    user = get_user_model().objects.create_user(username=username, password="pw-chk-12345")
    client = Client()
    client.force_login(user)
    return client


def _page(client, link, value, date, **extra):
    """``(reason, key)`` for the row, both "" when it was saved."""
    response = client.post(reverse("wells:meter_readings"), {
        "all_date": date, f"{link.pk}-current_value": value,
        **{f"{link.pk}-{name}": v for name, v in extra.items()},
    })
    row = next(r for r in response.context["rows"] if r["link"].pk == link.pk)
    return row["reason"], row["odd_key"]


def _form(client, well, value, date, **extra):
    """``(errors, key)`` for the well page's form; both empty when it was saved."""
    response = client.post(
        reverse("wells:meter_reading_add", args=[well.pk]),
        {"reading_date": date, "current_value": value, **extra},
    )
    if response.status_code == 302:
        return {}, ""
    form = response.context["reading_form"]
    return dict(form.errors), form.odd_key


# -- a reading counts only on the days its meter was on the well ----------------------------------


@pytest.mark.parametrize("dates, date, value", [
    ({"installed_date": day("2023-01-31")}, "2022-12-31", "60"),
    ({"installed_date": day("2023-03-01")}, "2023-02-28", "900"),
    ({"removed_date": day("2023-03-01")}, "2023-03-31", "800"),
])
def test_no_way_in_saves_a_reading_no_well_would_count(tmp_path, capsys, dates, date, value):
    well = _well()
    link = _link(well, **dates)
    client = _client()
    named = str(next(iter(dates.values())))

    code, out = _file(tmp_path, capsys, HEAD + f"ZA,,{date},{value}\n")
    assert (code, out["counts"]["unclear"], out["counts"]["new"]) == (1, 1, 0)
    assert "ZS1" in _why(out, "unclear") and named in _why(out, "unclear")

    reason, key = _page(client, link, value, date)
    assert "ZS1" in reason and named in reason and key == ""

    errors, key = _form(client, well, value, date)
    assert list(errors) == ["reading_date"] and "ZS1" in errors["reading_date"][0] and key == ""
    assert _values() == []


def test_a_row_before_the_meter_was_replaced_is_not_put_on_the_new_one(tmp_path, capsys):
    well = _well()
    _link(well, serial="OLD", removed_date=day("2023-03-01"), is_current=False)
    _link(well, serial="NEW", installed_date=day("2023-03-01"))

    code, out = _file(tmp_path, capsys, HEAD + "ZA,,2023-02-28,4950\n")

    assert (code, out["counts"]["unclear"], _values("NEW")) == (1, 1, [])


def test_a_row_with_no_serial_number_takes_the_meter_that_counts_that_day(tmp_path, capsys):
    well = _well()
    _link(well, serial="ONE", removed_date=day("2023-03-01"))
    _link(well, serial="TWO", installed_date=day("2023-03-01"))

    code, _out = _file(tmp_path, capsys, HEAD + "ZA,,2023-02-28,5\nZA,,2023-03-31,7\n")

    assert (code, _values("ONE"), _values("TWO")) == (0, [D("5")], [D("7")])


# -- a yes answers one question -------------------------------------------------------------------

ASKED = HEAD + "ZA,ZS1,2023-02-28,900\n"


def _asked_about():
    """500 on file at January 31; 900 at February 28 is 400 AF, over the 28.0 the well can pump."""
    well = _well()
    link = _link(well)
    january = _read("ZS1", "2023-01-31", "500")
    return well, link, january


def _correct_january(january):
    user = get_user_model().objects.create_user(username="corrector", password="pw-cor-12345")
    corrections.correct(january, user=user, reason="Typed wrongly.", changes={"current_value": D("5")})


def _cut_capacity(_january):
    Well.objects.filter(name="ZA").update(capacity_gpm=D("2.26"))


def _preview(client, text, **extra):
    upload = SimpleUploadedFile("r.csv", text.encode(), content_type="text/csv")
    return client.post(reverse("wells:meter_reading_import_preview"), {"file": upload, **extra})


def _commit(client, preview, **extra):
    data = {"token": preview.context["token"], "unit": preview.context["unit"]}
    data.update({f"map:{row['field']}": row["guess"] for row in preview.context["field_rows"]})
    started = client.post(reverse("wells:meter_reading_import_commit"), {**data, **extra})
    return client.get(reverse("core:pending_import_status", args=[started.context["token"]]))


@pytest.mark.parametrize("change", [_correct_january, _cut_capacity])
def test_a_yes_does_not_outlast_what_was_asked_about(change):
    well, link, january = _asked_about()
    client = _client()
    preview = _preview(client, ASKED)
    token = preview.context["compared"]["token"]
    _reason, page_key = _page(client, link, "900", "2023-02-28")
    _errors, form_key = _form(client, well, "900", "2023-02-28")
    assert token and page_key and form_key

    change(january)

    result = _commit(client, preview, accept_changes=token)
    assert (result.context["tick_stale"], result.context["created"]) == (True, 0)
    reason, new_key = _page(client, link, "900", "2023-02-28", accept_odd=page_key)
    assert reason and new_key != page_key
    errors, _key = _form(client, well, "900", "2023-02-28", accept_odd=form_key)
    assert list(errors) == ["current_value"]
    assert len(_values()) == 1


def test_another_unit_for_a_new_meter_is_another_question():
    _well()
    client = _client()
    text = HEAD + "ZA,ZS1,2023-01-31,0\nZA,ZS1,2023-02-28,50000000\n"
    preview = _preview(client, text, unit="gallons")
    token = preview.context["compared"]["token"]
    assert "153.4 AF" in preview.content.decode()

    result = _commit(client, preview, unit="cubic_feet", accept_changes=token)

    assert (result.context["tick_stale"], result.context["created"]) == (True, 1)
    assert _values() == [D("0")]


# -- a meter on two wells is judged by the well named ---------------------------------------------


def test_the_capacity_is_that_of_the_well_the_row_names(tmp_path, capsys):
    slow, fast = _well("ZS1"), _well("ZS2", FAST)
    link = _link(slow, serial="BOTH")
    _link(fast, serial="BOTH")
    _read("BOTH", "2023-01-31", "0")
    client = _client()

    code, out = _file(tmp_path, capsys, HEAD + "ZS1,BOTH,2023-02-28,100\n")
    assert (code, out["counts"]["check"]) == (3, 1)
    reason, key = _page(client, link, "100", "2023-02-28")
    assert "226.3 gpm" in reason and key
    errors, key = _form(client, slow, "100", "2023-02-28")
    assert "226.3 gpm" in errors["current_value"][0] and key
    assert _values("BOTH") == [D("0")]


# -- a meter that has only read zero use ----------------------------------------------------------


def test_the_first_use_after_three_idle_readings_is_asked_about(tmp_path, capsys):
    well = WellFactory(name="ZA")
    _link(well)
    for date in ("2022-11-30", "2022-12-31", "2023-01-31"):
        _read("ZS1", date, "100")
    _read("ZS1", "2023-02-28", "100", "100")

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-28,407801\n")

    assert (code, out["counts"]["check"], out["counts"]["new"]) == (3, 1, 0)
    why = _why(out, "check")
    assert "407,701.0 AF in 28 days" in why
    assert "AF a day" not in why and "can pump" not in why  # neither of the other two rules
    # No use is still not asked about.
    assert _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-28,100\n")[0] == 0


# -- a dry run and a real run agree ---------------------------------------------------------------


def test_a_figure_that_rounds_past_the_column_is_refused_by_both_runs(tmp_path, capsys):
    _link(_well())
    text = HEAD + "ZA,ZS1,2023-01-31,9999999999.99999\n"

    for extra in (["--dry-run"], []):
        code, out = _file(tmp_path, capsys, text, *extra)
        assert (code, out["counts"]["new"], out["counts"]["refused"]) == (1, 0, 1)
        assert "too large" in _why(out)


def test_an_odd_reading_the_database_refuses_is_not_counted_as_saved(monkeypatch):
    _asked_about()

    def refuse(*args, **kwargs):
        raise DatabaseError("refused for this test")

    monkeypatch.setattr(type(MeterReading.objects), "bulk_create", refuse)
    monkeypatch.setattr(MeterReading, "save", refuse)
    client = _client()
    preview = _preview(client, ASKED)

    result = _commit(client, preview, accept_changes=preview.context["compared"]["token"])

    compared = result.context["compared"]
    assert (result.context["created"], compared["checks_saved"], compared["check"]["count"]) == (0, 0, 0)
    assert "Readings that look too high, saved" not in result.content.decode()


# -- a meter the import adds ----------------------------------------------------------------------


def test_an_older_file_loads_after_a_newer_one_for_a_meter_the_import_added(tmp_path, capsys):
    _well()
    _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-02-28,110\n", "--unit", "acre_feet")
    assert WellMeter.objects.get().installed_date is None

    fuller = HEAD + "ZA,ZS1,2023-01-31,100\nZA,ZS1,2023-02-28,110\nZA,ZS1,2023-03-31,125\n"
    code, out = _file(tmp_path, capsys, fuller)

    assert (code, out["counts"]["new"], _values()) == (0, 2, [D("100"), D("110"), D("125")])


def test_a_meter_that_follows_another_starts_on_its_first_reading(tmp_path, capsys):
    well = _well()
    _link(well, serial="OLD", removed_date=day("2023-03-01"), is_current=False)

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-31,5\n", "--unit", "acre_feet")

    assert code == 0
    assert WellMeter.objects.get(meter__serial_number="ZS1").installed_date == day("2023-03-31")
    assert "install" not in _why(out, "notes")


# -- cells, columns and the last line -------------------------------------------------------------


def test_a_gallons_meter_stores_a_volume_over_a_hundred_million(tmp_path, capsys):
    """By hand: 150,000,000 / 325,851 = 460.3331 AF, under the 590.0 AF the well could pump."""
    well = _well(capacity=FAST)
    _link(well, unit="gallons")
    _read("ZS1", "2023-01-31", "0")

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-31,150000000\n")

    assert (code, out["counts"]["new"], out["counts"]["refused"]) == (0, 1, 0)
    stored = MeterReading.objects.order_by("reading_date").last()
    assert stored.calculated_volume == Decimal("150000000")
    assert readings.acre_feet("gallons", stored.calculated_volume).quantize(Decimal("0.0001")) == (
        Decimal("460.3331")
    )


def test_the_well_form_names_the_later_reading_when_that_reading_is_in_a_finalized_year():
    well = _well()
    _link(well)
    _read("ZS1", "2024-08-31", "1000")
    _read("ZS1", "2024-10-31", "1100", "1000")
    ReportingPeriodFactory(
        name="FY2099", start_date=day("2024-10-01"), end_date=day("2025-09-30"), is_finalized=True
    )
    client = _client()

    errors, _key = _form(client, well, "1050", "2024-09-30")
    [said] = errors["reading_date"]
    assert said.count("2024-10-31") == 2 and said.count("FY2099") == 3

    # A date inside the finalized year is refused for itself, in the lock's own sentence.
    errors, _key = _form(client, well, "1150", "2024-11-30")
    [said] = errors["reading_date"]
    assert said.count("FY2099") == 1 and "2024-10-31" not in said
    assert _values() == [Decimal("1000"), Decimal("1100")]


def test_a_volume_past_the_column_is_refused_in_the_meters_unit(tmp_path, capsys):
    """An earlier reading below zero makes the volume ten billion, one past what is stored."""
    _link(_well(capacity=FAST), unit="gallons")
    _read("ZS1", "2023-01-31", "-1")

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-31,9999999999\n")

    assert code == 1
    assert "10,000,000,000 gallons" in _why(out)


def test_an_acre_foot_volume_the_ledger_cannot_hold_is_still_refused(tmp_path, capsys):
    _link(_well(capacity=FAST))
    _read("ZS1", "2023-01-31", "0")

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-03-31,100000000\n")

    assert (code, out["counts"]["new"], out["counts"]["refused"]) == (1, 0, 1)
    assert "100,000,000 acre-feet" in _why(out)


@pytest.mark.parametrize("blank", ["NA", "n/a", "None", "null", "NaN", "-"])
def test_a_blank_word_is_blank_in_every_cell(tmp_path, capsys, blank):
    _well()
    text = f"well,meter,date,reading,estimated,notes\nZA,{blank},2023-01-31,5,{blank},{blank}\n"

    code, out = _file(tmp_path, capsys, text, "--unit", "acre_feet")

    assert (code, out["counts"]["refused"], Meter.objects.count()) == (1, 1, 0)
    assert "needs a serial number" in _why(out)


def test_the_columns_that_were_not_read_are_named(tmp_path, capsys):
    _link(_well())
    text = "well,meter,date,reading,unit,reader\nZA,ZS1,2023-01-31,200,kWh,Sam\n"

    code, out = _file(tmp_path, capsys, text)

    assert code == 0
    assert [n["reason"] for n in out["notes"]] == ["OpenH2O does not read these columns: unit, reader."]


def test_with_a_refused_row_the_last_line_still_says_what_waits(tmp_path, capsys):
    _link(_well(capacity=SLOW))
    _read("ZS1", "2022-12-31", "400")
    _read("ZS1", "2023-01-31", "500", "400")
    text = ASKED + "ZA,ZS1,2022-12-31,401\nNobody,,2023-02-28,1\n"

    code, message = _file(tmp_path, capsys, text, json_out=False)

    assert code == 1
    assert "1 changed figure and 1 reading that looks too high waiting" in message


# -- below zero -----------------------------------------------------------------------------------


def test_a_totalizer_reading_below_zero_is_refused_in_all_three(tmp_path, capsys):
    well = _well()
    link = _link(well)
    client = _client()

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-01-31,-5\n")
    assert (code, out["counts"]["refused"]) == (1, 1)
    assert "below zero" in _why(out)
    assert "below zero" in _page(client, link, "-5", "2023-01-31")[0]
    assert "below zero" in _form(client, well, "-5", "2023-01-31")[0]["current_value"][0]
    assert _values() == []

    # Nor may a file change the first reading to one.
    _read("ZS1", "2023-01-31", "5")
    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-01-31,-5\n", "--accept-changes")
    assert (code, out["counts"]["refused"], _values()) == (1, 1, [D("5")])


# -- the lock, the second meter, and the same days twice ------------------------------------------


@pytest.mark.parametrize("way", ["page", "well page"])
def test_the_lock_leaves_a_corrections_foreign_key_check_alone(way):
    well = _well()
    link = _link(well)
    client = _client()

    with CaptureQueriesContext(connection) as found:
        if way == "page":
            _page(client, link, "5", "2023-01-31")
        else:
            _form(client, well, "5", "2023-01-31")

    locks = [q["sql"] for q in found if " FOR " in q["sql"] and '"measurements_meter"' in q["sql"]]
    assert locks and all(sql.endswith("FOR NO KEY UPDATE") for sql in locks)


def test_the_well_page_takes_the_meter_that_was_not_removed():
    well = _well()
    _link(well, serial="OLD", removed_date=day("2023-03-01"))
    _link(well, serial="NEW", installed_date=day("2023-03-01"))

    errors, _key = _form(_client(), well, "40", "2023-04-30")

    assert (errors, _values("NEW"), _values("OLD")) == ({}, [D("40")], [])


def test_a_row_is_not_told_a_reading_is_on_file_when_another_row_took_the_date():
    slow, fast = _well("ZS1"), _well("ZS2")
    first, second = _link(slow, serial="BOTH"), _link(fast, serial="BOTH")
    _read("BOTH", "2023-01-31", "0")

    response = _client().post(reverse("wells:meter_readings"), {
        "all_date": "2023-02-28",
        f"{first.pk}-current_value": "150", f"{second.pk}-current_value": "150",
    })

    reasons = {row["link"].pk: row["reason"] for row in response.context["rows"]}
    assert "226.3 gpm" in reasons[first.pk]
    assert reasons[second.pk] == "Another row on this page already gave this meter a reading for this date."


def test_a_replacement_meter_does_not_count_the_old_meters_days_again(tmp_path, capsys):
    well = _well()
    _link(well, serial="OLD", removed_date=day("2023-03-01"), is_current=False)
    text = HEAD + "ZA,NEW,2023-01-31,0\nZA,NEW,2023-02-28,40\nZA,NEW,2023-03-31,60\n"

    code, out = _file(tmp_path, capsys, text, "--unit", "acre_feet")

    assert (code, out["counts"]["unclear"], out["counts"]["new"]) == (1, 2, 1)
    assert "OLD" in _why(out, "unclear") and "2023-03-01" in _why(out, "unclear")
    assert _values("NEW") == [D("60")]
    assert WellMeter.objects.get(meter__serial_number="NEW").installed_date == day("2023-03-31")


# -- two saves at one moment ----------------------------------------------------------------------


def _together(*actions):
    """Run each action in its own thread and connection, started at the same moment."""
    start = threading.Barrier(len(actions))
    failures = []

    def run(action):
        try:
            start.wait(timeout=10)
            action()
        except Exception as exc:  # pragma: no cover - reported below
            failures.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(action,)) for action in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert failures == []


def _slowed(function):
    def slow(*args, **kwargs):
        time.sleep(0.5)
        return function(*args, **kwargs)

    return slow


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("way", ["page", "import", "well page"])
def test_two_saves_at_once_leave_one_reading_for_the_date(monkeypatch, way):
    well = _well()
    link = _link(well)
    monkeypatch.setattr("accounting.engine_run.request_for_months", lambda *a, **k: [])
    monkeypatch.setattr(meter_reading_import, "insert", _slowed(meter_reading_import.insert))
    monkeypatch.setattr(MeterReadingForm, "save", _slowed(MeterReadingForm.save))
    clients = [_client("first"), _client("second")]
    rows = [{"well": "ZA", "date": "2023-01-31", "reading": "5"}]
    mapping = {name: name for name in rows[0]}

    actions = {
        "page": [lambda c=c: _page(c, link, "5", "2023-01-31") for c in clients],
        "well page": [lambda c=c: _form(c, well, "5", "2023-01-31") for c in clients],
        "import": [
            lambda: meter_reading_import.import_readings(rows, mapping, dry_run=False)
            for _ in clients
        ],
    }[way]
    _together(*actions)

    assert _values() == [D("5")]


# -- the figures and the words of a held reading ------------------------------------------------


# not wording: the figures the held sentence prints, so that none above zero reads as zero.
def test_a_held_sentence_never_prints_a_figure_above_zero_as_zero():
    history = readings.History("totalizer")
    for number, value in enumerate(("0", "1000", "2000", "3000")):
        history.add(dt.date(2031, 1, 1) + dt.timedelta(days=10 * number), Decimal(value))

    judged = readings.judge(
        "gallons", dt.date(2031, 2, 10), Decimal("9000"), history, today=dt.date(2031, 3, 1)
    )

    assert "0.02 AF in 10 days, 0.002 AF a day" in judged.odd
    assert "0.0003 AF a day" in judged.odd


@pytest.mark.parametrize("dry_run,heading", [
    (False, "Readings that look too high, not saved:"),
    (True, "Readings that look too high and would be saved:"),
])
def test_the_text_report_names_the_readings_as_the_screens_do(tmp_path, capsys, dry_run, heading):
    _link(_well(capacity=SLOW))
    _read("ZS1", "2022-12-31", "400")
    _read("ZS1", "2023-01-31", "500", "400")
    path = tmp_path / "held.csv"
    path.write_text(ASKED)
    words = ["--dry-run", "--accept-changes"] if dry_run else []

    with contextlib.suppress(CommandError):
        call_command("import_meter_readings", str(path), *words)

    out = capsys.readouterr().out
    assert heading in out
    assert "odd" not in out.lower()


# -- a row with no serial number that is already saved ---------------------------------------------

NO_SERIAL_TWICE = "well,date,reading\nZA,2023-01-31,100\nZA,2023-02-28,120\n"


def _saved_on_the_old_meter(tmp_path, capsys):
    well = _well()
    old = _link(well, serial="OLD-A")
    _file(tmp_path, capsys, NO_SERIAL_TWICE)
    assert _values("OLD-A") == [D("100"), D("120")]
    old.removed_date, old.is_current = day("2023-03-15"), False
    old.save()
    return well


@pytest.mark.parametrize("new_meter", [{}, {"installed_date": day("2023-03-15")}, None],
                         ids=["no installed date", "installed later", "none"])
def test_a_row_with_no_serial_already_saved_is_not_saved_on_another_meter(tmp_path, capsys, new_meter):
    well = _saved_on_the_old_meter(tmp_path, capsys)
    if new_meter is not None:
        _link(well, serial="NEW-A", **new_meter)

    code, out = _file(tmp_path, capsys, NO_SERIAL_TWICE)

    assert (code, out["counts"]["unchanged"], out["counts"]["new"]) == (0, 2, 0)
    assert (out["counts"]["refused"], out["counts"]["unclear"]) == (0, 0)
    assert MeterReading.objects.count() == 2


def test_a_row_with_no_serial_held_by_two_meters_is_still_already_saved(tmp_path, capsys):
    well = _saved_on_the_old_meter(tmp_path, capsys)
    _link(well, serial="NEW-A")
    _read("NEW-A", "2023-01-31", "100")

    code, out = _file(tmp_path, capsys, NO_SERIAL_TWICE)

    assert (code, out["counts"]["unchanged"], out["counts"]["new"]) == (0, 2, 0)
    assert MeterReading.objects.count() == 3


def test_a_row_with_no_serial_that_matches_nothing_saved_goes_to_the_current_meter(tmp_path, capsys):
    well = _saved_on_the_old_meter(tmp_path, capsys)
    _link(well, serial="NEW-A")

    code, out = _file(tmp_path, capsys, "well,date,reading\nZA,2023-03-31,7\n")

    assert (code, out["counts"]["new"]) == (0, 1)
    assert _values("NEW-A") == [D("7")]


# -- the volume of the reading that follows, and of a changed one ----------------------------------

TOO_LARGE = "100,000,000 acre-feet"


def _three_large():
    """Acre-foot readings of 0, 60 million and 120 million: each volume is 60 million."""
    _link(_well(capacity=FAST))
    _read("ZS1", "2023-01-31", "0")
    _read("ZS1", "2023-02-28", "60000000", "0")
    _read("ZS1", "2023-03-31", "120000000", "60000000")
    return list(MeterReading.objects.order_by("reading_date"))


def _volumes_stored():
    return [r.calculated_volume for r in MeterReading.objects.current().order_by("reading_date")]


def test_an_earlier_reading_that_leaves_the_next_too_large_is_refused_from_a_file(tmp_path, capsys):
    _link(_well(capacity=FAST))
    _read("ZS1", "2023-03-31", "150000000")

    code, out = _file(tmp_path, capsys, HEAD + "ZA,ZS1,2023-01-31,0\n")

    assert (code, out["counts"]["new"], out["counts"]["refused"]) == (1, 0, 1)
    assert TOO_LARGE in _why(out)


def test_an_earlier_reading_that_leaves_the_next_too_large_is_refused_on_the_well_page():
    well = _well(capacity=FAST)
    _link(well)
    _read("ZS1", "2023-03-31", "150000000")

    errors, _key = _form(_client(), well, "0", "2023-01-31")

    assert TOO_LARGE in errors["current_value"][0]
    assert _values() == [D("150000000")]


def test_voiding_the_middle_reading_that_would_leave_the_next_too_large_is_refused():
    _first, middle, _last = _three_large()
    user = get_user_model().objects.create_user(username="voider", password="x")

    with pytest.raises(ValueError, match=TOO_LARGE):
        corrections.void(middle, user=user, reason="Read from the wrong dial.")

    assert _values() == [D("0"), D("60000000"), D("120000000")]


@pytest.mark.parametrize("which, value", [(1, "10000000"), (2, "170000000")],
                         ids=["the next one", "its own"])
def test_a_correction_that_leaves_a_volume_too_large_is_refused(which, value):
    rows = _three_large()
    user = get_user_model().objects.create_user(username="fixer", password="x")

    with pytest.raises(ValueError, match=TOO_LARGE):
        corrections.correct(rows[which], user=user, reason="Read from the wrong dial.",
                            changes={"current_value": D(value)})

    assert _volumes_stored()[1:] == [D("60000000"), D("60000000")]


@pytest.mark.parametrize("day_read, value", [("2023-02-28", "10000000"), ("2023-03-31", "170000000")],
                         ids=["the next one", "its own"])
def test_a_changed_row_that_leaves_a_volume_too_large_is_refused_by_both_runs(
    tmp_path, capsys, day_read, value
):
    _three_large()
    text = HEAD + f"ZA,ZS1,{day_read},{value}\n"

    for extra in (["--dry-run"], []):
        code, out = _file(tmp_path, capsys, text, "--accept-changes", *extra)
        assert (code, out["counts"]["changed"], out["counts"]["refused"]) == (1, 0, 1)
        assert TOO_LARGE in _why(out)
    assert _values() == [D("0"), D("60000000"), D("120000000")]


def test_a_row_with_no_serial_on_a_well_with_two_meters_is_asked_for_one(tmp_path, capsys):
    """Two idle meters both read 0, so the figure alone does not say which one the row means."""
    well = _well()
    _link(well, serial="LEFT")
    _link(well, serial="RIGHT")
    _read("LEFT", "2023-01-31", "0")

    code, out = _file(tmp_path, capsys, "well,date,reading\nZA,2023-01-31,0\n")

    assert (code, out["counts"]["unclear"], out["counts"]["unchanged"]) == (1, 1, 0)
    assert "more than one meter" in _why(out, "unclear")
    assert MeterReading.objects.count() == 1
