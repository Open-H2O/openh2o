# SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved import runs the command it names on the person's file, and keeps no secret."""
import csv
import io
import json

import pytest
from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.db import transaction

from core import saved_imports
from core.models import SavedImport
from core.saved_imports import for_page
from measurements.models import MeterReading
from tests.factories import SamplingPointFactory
from tests.test_import_commands_contract import PS, SAMPLES
from wells.models import Well

pytestmark = pytest.mark.django_db

COMMANDS = sorted(name for name in get_commands() if name.startswith("import_"))
#: The commands whose sample is a delimited text file, so its headings can be renamed.
CSV_COMMANDS = [
    "import_accounts", "import_diversion_records", "import_infrastructure",
    "import_lab_results", "import_ledger_csv", "import_meter_readings", "import_production",
    "import_schedule", "import_water_levels", "import_water_rights", "import_wells",
]


def _run(command, *args):
    """``(exit code, standard output, error sentence)`` of one command."""
    out = io.StringIO()
    try:
        call_command(command, *args, stdout=out)
    except CommandError as exc:
        return exc.returncode, out.getvalue(), str(exc)
    return 0, out.getvalue(), ""


def _save(name, command, args=(), columns=()):
    """Save an import with the sample's own options."""
    words = ["--command", command]
    pairs = iter(args)
    for flag, value in zip(pairs, pairs):
        words += ["--option", f"{flag[2:]}={value}"]
    for theirs, mine in columns:
        words += ["--column", f"{theirs}={mine}"]
    code, out, error = _run("save_import", name, *words)
    assert (code, error) == (0, "")
    return out


def _file(tmp_path, name, text):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return str(path)


def _rolled_back(command, *args):
    """What the command alone would do, leaving nothing."""
    with transaction.atomic():
        code, out, _error = _run(command, *args)
        transaction.set_rollback(True)
    return code, json.loads(out)


def _headings_renamed(text):
    """The text with ``Z `` before every name on the line that holds the headings."""
    text = text.decode("utf-8-sig") if isinstance(text, bytes) else text
    lines = list(csv.reader(io.StringIO(text)))
    widest = max(range(len(lines[:5])), key=lambda i: len([c for c in lines[i] if c]))
    matches = [(heading, f"Z {heading}") for heading in lines[widest] if heading]
    lines[widest] = [f"Z {h}" if h else h for h in lines[widest]]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(lines)
    return out.getvalue(), matches


@pytest.mark.parametrize("command", COMMANDS)
def test_a_saved_import_loads_the_sample_as_the_command_does(command, tmp_path):
    sample = SAMPLES[command](tmp_path)
    path = _file(tmp_path, sample["file"], sample["good"])
    flag = [sample["flag"]] if "flag" in sample else []
    direct_code, direct = _rolled_back(command, *flag, path, *sample["args"], "--json")
    _save("monthly", command, sample["args"])

    code, out, _error = _run("load_saved_import", "monthly", path, "--json")

    found = json.loads(out)
    assert found.pop("saved_import") == "monthly"
    assert (code, found["counts"]) == (direct_code, direct["counts"])
    assert (code, found["file"]) == (0, sample["file"])
    assert found["counts"]["new"] > 0
    saved = SavedImport.objects.get(name="monthly")
    assert saved.last_file == sample["file"]
    assert saved.last_result == {"counts": direct["counts"], "exit_code": 0}
    assert saved.last_loaded_at is not None


@pytest.mark.parametrize("command", CSV_COMMANDS)
def test_renamed_headings_load_the_same(command, tmp_path):
    sample = SAMPLES[command](tmp_path)
    path = _file(tmp_path, sample["file"], sample["good"])
    direct_code, direct = _rolled_back(command, path, *sample["args"], "--json")
    text, matches = _headings_renamed(sample["good"])
    (tmp_path / "renamed").mkdir()
    renamed = _file(tmp_path / "renamed", sample["file"], text)
    # Capitals and outer spaces in a saved heading are set aside.
    # A report may hold columns no import reads; a match for one of those is refused.
    args = dict(zip(sample["args"][::2], sample["args"][1::2]))
    options = {"infra_type": args.get("--type"), "column": None, "name_field": "WELL_NAME",
               "lat_field": "LATITUDE", "lon_field": "LONGITUDE", "reg_id_field": "WELL_REG_ID"}
    reader = saved_imports.command_for(command)
    matches = [(t, m) for t, m in matches if reader.could_read(t, options)]
    assert matches
    _save("monthly", command, sample["args"], [(t, f"  {m.upper()} ") for t, m in matches])

    code, out, _error = _run("load_saved_import", "monthly", renamed, "--json")

    found = json.loads(out)
    assert (code, found["counts"]) == (direct_code, direct["counts"])
    assert (code, found["file"]) == (0, sample["file"])


def test_a_changed_figure_exits_3_and_names_the_persons_file(tmp_path):
    SAMPLES["import_meter_readings"](tmp_path)
    _save("meters", "import_meter_readings", columns=[("reading", "Dial")])
    first = _file(tmp_path, "june.csv", "well,meter,date,Dial\nProbe,SN-1,2025-06-30,100\n")
    assert _run("load_saved_import", "meters", first)[0] == 0
    second = _file(tmp_path, "july.csv", "well,meter,date,Dial\nProbe,SN-1,2025-06-30,120\n")

    code, out, error = _run("load_saved_import", "meters", second)
    assert code == 3
    assert "--accept-changes" in error
    assert str(tmp_path) not in out + error
    assert SavedImport.objects.get().last_result["exit_code"] == 3
    assert SavedImport.objects.get().last_result["counts"]["changed"] == 1

    code, _out, _error = _run("load_saved_import", "meters", second, "--accept-changes")
    assert code == 0
    assert MeterReading.objects.current().get().change_reason.startswith("From the file july.csv: ")


def test_a_reading_saved_on_a_yes_no_longer_counts_as_waiting(tmp_path):
    SAMPLES["import_meter_readings"](tmp_path)
    Well.objects.update(capacity_gpm=1)
    _save("meters", "import_meter_readings", columns=[("reading", "Dial")])
    first = _file(tmp_path, "june.csv", "well,meter,date,Dial\nProbe,SN-1,2025-06-30,100\n")
    assert _run("load_saved_import", "meters", first)[0] == 0
    second = _file(tmp_path, "july.csv", "well,meter,date,Dial\nProbe,SN-1,2025-07-31,999999\n")

    assert _run("load_saved_import", "meters", second)[0] == 3
    assert "1 waiting" in for_page(SavedImport.objects.get())["counts"]

    assert _run("load_saved_import", "meters", second, "--accept-changes")[0] == 0
    assert "waiting" not in for_page(SavedImport.objects.get())["counts"]


def test_a_missing_heading_stops_the_load_by_name(tmp_path):
    SAMPLES["import_meter_readings"](tmp_path)
    _save("meters", "import_meter_readings", columns=[("reading", "Dial")])
    path = _file(tmp_path, "readings.csv", "well,meter,date,reading\nProbe,SN-1,2025-06-30,100\n")

    code, out, error = _run("load_saved_import", "meters", path)
    assert code == 1
    assert "Dial" in error
    assert not MeterReading.objects.exists()
    assert SavedImport.objects.get().last_loaded_at is None

    code, out, _error = _run("load_saved_import", "meters", path, "--json")
    found = json.loads(out)
    assert (code, found["saved_import"], found["file"]) == (1, "meters", "readings.csv")
    assert "Dial" in found["error"]


def test_two_columns_with_one_heading_stop_the_load(tmp_path):
    SAMPLES["import_meter_readings"](tmp_path)
    _save("meters", "import_meter_readings", columns=[("reading", "Dial")])
    path = _file(
        tmp_path, "readings.csv", "well,meter,date,Dial,Reading\nProbe,SN-1,2025-06-30,100,7\n"
    )
    code, _out, error = _run("load_saved_import", "meters", path)
    assert code == 1
    assert "reading" in error.lower()
    assert not MeterReading.objects.exists()


SECRET = "s3cr3t-Zq9"


@pytest.mark.parametrize("text", [
    f"https://user:{SECRET}@host/x",
    f"https://{SECRET}@host/x",
    f"sftp ops@{SECRET}.example/in",
    f"https://host/x?token={SECRET}",
    f"https://host/x?a=1&X-Amz-Signature={SECRET}",
    f"https://host/x#access_token={SECRET}",
    f"https://host/x?api%5Fkey={SECRET}",
    f"Open https://host/x?client_secret={SECRET} and save the file.",
    f"user:{SECRET}@host",
    f"ops@{SECRET}:/incoming/lab.csv",
])
@pytest.mark.parametrize("field", ["--location", "--how-to-get", "--option"])
def test_a_secret_is_refused_and_never_printed(text, field):
    value = f"pwsid={text}" if field == "--option" else text
    words = ["save_import", "lab", "--command", "import_production", field, value]
    out = io.StringIO()
    with pytest.raises(CommandError) as refused:
        call_command(*words, stdout=out, stderr=out)
    assert SECRET not in str(refused.value) + out.getvalue()
    assert not SavedImport.objects.exists()


def test_an_address_and_an_email_address_are_kept():
    words = [
        "--command", "import_lab_results",
        "--location", "https://example.gov/data/lab.tab?year=2031",
        "--how-to-get", "Ask lab@example.com for the month's file, then save it as CSV.",
    ]
    assert _run("save_import", "lab", *words)[0] == 0


@pytest.mark.parametrize("words", [
    ["--command", "loaddata"],
    ["--command", "import_nothing"],
    ["--command", "import_wells", "--option", "no-such=1"],
    ["--command", "import_wells", "--option", "accept-changes"],
    ["--command", "import_wells", "--option", "dry-run"],
    ["--command", "import_wells", "--option", "json"],
    ["--command", "import_wells", "--option", "settings=x"],
    ["--command", "import_boundary", "--option", "file=x.geojson"],
    ["--command", "import_wells", "--option", "format=spreadsheet"],
    ["--command", "import_diversion_records", "--option", "point=first"],
    ["--command", "import_accounts"],
    ["--command", "import_boundary", "--column", "name=Basin"],
    ["--command", "import_parcels", "--column", "APN=Parcel"],
    ["--command", "import_zones", "--option", "zone-type=management_area", "--column", "a=b"],
    ["--command", "import_flood_recharge", "--column", "county=County"],
    ["--command", "import_wells", "--location", "/srv/wells.shp", "--column", "WELL_NAME=Name"],
    ["--command", "import_wells", "--column", "WELL_NAME=Name", "--column", "name=name "],
    ["--command", "import_wells", "--column", "WELL_NAME"],
])
def test_what_cannot_be_saved_is_refused(words):
    assert _run("save_import", "x", *words)[0] == 1
    assert not SavedImport.objects.exists()


def test_a_command_of_a_module_the_site_leaves_out_is_refused(settings):
    settings.OPENH2O_MODULES = ("core", "geography", "measurements", "standards")
    assert _run("save_import", "x", "--command", "import_wells")[0] == 1
    assert not SavedImport.objects.exists()


def test_save_updates_only_what_it_is_given_and_remove_takes_it_out():
    _run("save_import", "w", "--command", "import_wells", "--location", "shared drive",
         "--column", "WELL_NAME=Name")
    code, out, _error = _run("save_import", "w", "--how-to-get", "Export it.")
    assert code == 0
    assert "shared drive" in out and "Export it." in out
    saved = SavedImport.objects.get()
    assert (saved.command, saved.columns) == ("import_wells", {"WELL_NAME": "Name"})
    assert _run("save_import", "w", "--remove")[0] == 0
    assert not SavedImport.objects.exists()


def test_repeated_options_reach_the_command_and_the_list_shows_them(tmp_path):
    SAMPLES["import_production"](tmp_path)
    words = [
        "--command", "import_production", "--option", "operator-unit=MG",
        "--option", "operator-year=2031", "--option", "column=month=When",
        "--option", "column=groundwater=Wells",
    ]
    assert _run("save_import", "log", *words)[0] == 0
    path = _file(tmp_path, "log.csv", "When,Wells\nJanuary,100\n")
    assert _run("load_saved_import", "log", path)[0] == 0

    code, out, _error = _run("load_saved_import", "--json")
    [item] = json.loads(out)["saved_imports"]
    assert code == 0
    assert item["options"]["column"] == ["month=When", "groundwater=Wells"]
    assert (item["name"], item["last_file"], item["last_result"]["counts"]["new"]) == (
        "log", "log.csv", 1
    )


def test_a_dry_run_records_nothing(tmp_path):
    sample = SAMPLES["import_meter_readings"](tmp_path)
    _save("meters", "import_meter_readings")
    path = _file(tmp_path, "readings.csv", sample["good"])
    assert _run("load_saved_import", "meters", path, "--dry-run")[0] == 0
    saved = SavedImport.objects.get()
    assert (saved.last_loaded_at, saved.last_file, saved.last_result) == (None, "", {})
    assert not MeterReading.objects.exists()


@pytest.mark.parametrize("delimiter,first,rows", [
    (",", '"Site, source",Analyte Name,Result', 'CA1,"Smith, J ""north""",5\r\n\r\nCA2,"two\nlines",6\r\n'),
    ("\t", '"Site, source"\tAnalyte Name\tResult', 'CA1\t"Smith, J"\t5\r\n\r\nCA2\t\u00e9\t6\r\n'),
])
def test_only_the_heading_line_changes(delimiter, first, rows):
    raw = b"\xef\xbb\xbf" + f"{first}\r\n{rows}".encode()

    out = saved_imports.rename_headings(raw, {"PS Code": "Site, source"}, delimiter, 1, "monthly")

    heading = delimiter.join(["PS Code", "Analyte Name", "Result"])
    assert out == b"\xef\xbb\xbf" + f"{heading}\r\n{rows}".encode()


def test_a_cp1252_file_keeps_its_encoding():
    raw = "Nom\xe9,Result\n\xe9t\xe9,1\n".encode("cp1252")
    out = saved_imports.rename_headings(raw, {"name": "nom\xe9"}, ",", 1, "monthly")
    assert out == "name,Result\n\xe9t\xe9,1\n".encode("cp1252")


def test_a_tab_separated_lab_file_in_a_txt_file_loads(tmp_path):
    SamplingPointFactory(ps_code=PS)
    _save("lab", "import_lab_results", columns=[("PS Code", "Site")])
    head = "Site\tSample Date\tAnalyte Name\tResult\tUnits\n"
    path = _file(tmp_path, "lab.txt", head + f"{PS}\t2031-03-05\tNitrate\t5\tug/L\n")
    code, out, _error = _run("load_saved_import", "lab", path, "--json")
    assert (code, json.loads(out)["counts"]["new"]) == (0, 1)


def test_column_matches_are_not_used_on_a_map_file(tmp_path):
    _run("save_import", "w", "--command", "import_wells", "--column", "WELL_NAME=Name")
    path = _file(tmp_path, "wells.shp", "x")
    code, _out, error = _run("load_saved_import", "w", path)
    assert code == 1
    assert "CSV" in error


def test_the_temporary_copy_is_deleted_also_on_failure(tmp_path, monkeypatch):
    made = tmp_path / "made"
    made.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(made))
    SAMPLES["import_meter_readings"](tmp_path)
    _save("meters", "import_meter_readings", columns=[("reading", "Dial")])
    path = _file(tmp_path, "readings.csv", "well,meter,date,Dial\nNobody,SN-1,2025-06-30,100\n")
    assert _run("load_saved_import", "meters", path)[0] == 1
    assert list(made.iterdir()) == []


def test_a_word_the_command_does_not_know_is_not_printed_back():
    with pytest.raises(CommandError) as refused:
        call_command("save_import", "x", f"--locaton=https://user:{SECRET}@host/x")
    assert SECRET not in str(refused.value)


@pytest.mark.parametrize("text", [
    f"https://bob%3A{SECRET}%40h.org/x",
    f"https://h.org/x?token%3D{SECRET}",
    f"https://h.org/x%3Ftoken%3D{SECRET}",
    f"https://h.org/x?next=https%3A%2F%2Fh.org%2Fx%3Ftoken%3D{SECRET}",
    f"https://h.org/x?next=https%253A%252F%252Fh.org%252Fx%253Ftoken%253D{SECRET}",
    f"https://h.org/x?username={SECRET}",
    f"https://h.org/x?user={SECRET}",
    f"https://h.org/x?login={SECRET}",
    f"https://h.org/x?jwt={SECRET}",
    f"https://h.org/x?session={SECRET}",
    f"https://h.org/x?sessionid={SECRET}",
    f"https://h.org/x?code={SECRET}",
    f"https://h.org/x?apikey={SECRET}",
    f"https://h.org/x?AccountKey={SECRET}",
    f"https://h.org/x?token ={SECRET}",
    f"https://h.org/x? token = {SECRET}",
    f"https://h.org/x?\ntoken={SECRET}",
    f"password={SECRET};server=h",
    f"Server=h;Pwd={SECRET}",
    f"curl -u bob:{SECRET} https://h.org/x",
    f"curl -H 'Authorization: Bearer {SECRET}' https://h.org/x",
    f"Send the header Bearer {SECRET}",
    f"password: {SECRET}",
    f"Password = {SECRET}",
    f"passwd: {SECRET}",
    f"pwd = {SECRET}",
    f"passcode: {SECRET}",
    f"token: {SECRET}",
    f"API key: {SECRET}",
    f"secret = {SECRET}",
    f"https://h.org/x?refreshtoken={SECRET}",
    f"https://h.org/x?apitoken={SECRET}",
    f"https://h.org/x?usertoken={SECRET}",
    f"https://h.org/x?tokens={SECRET}",
    f"https://h.org/x?authorization={SECRET}",
    f"https://h.org/x?passphrase={SECRET}",
    f"https://h.org/x?pw={SECRET}",
    f"https://h.org/x?pass={SECRET}",
    f"https://h.org/x?userid={SECRET}",
    f"https://h.org/x?username={SECRET}",
    f"https://h.org/x?PHPSESSID={SECRET}",
    f"https://h.org/x?sessionid={SECRET}",
    f"https://h.org/x?sid={SECRET}",
    f"https://h.org/x?pin={SECRET}",
    f"https://h.org/x?user_password={SECRET}",
    f"https://h.org/x?client_secret={SECRET}",
    f"https://h.org/x;jsessionid={SECRET}",
    f"https://h.org/x#code={SECRET}",
    f"https://h.org/x?a=1&key={SECRET}",
    f"pass: {SECRET}",
    f"pw: {SECRET}",
    f"passphrase: {SECRET}",
    f"passwords: {SECRET}",
    f"client_secret: {SECRET}",
    f"client secret: {SECRET}",
    f"access key: {SECRET}",
    f'{{"password": "{SECRET}"}}',
    f"{{'token': '{SECRET}'}}",
    f'"api_key": "{SECRET}"',
    f"set DB_PASSWORD={SECRET} first",
    f"set API_TOKEN={SECRET} first",
    f"password={SECRET}",
    f"wget --http-password {SECRET} https://h.org/x",
    f"tool --password {SECRET}",
    f"tool --password={SECRET}",
    f"sshpass -p {SECRET} ssh host",
    f"Sign in, pass: {SECRET}",
])
def test_a_secret_written_another_way_is_refused(text):
    assert saved_imports.secret_in(text), text
    out = io.StringIO()
    with pytest.raises(CommandError) as refused:
        call_command(
            "save_import", "x", "--command", "import_wells", "--how-to-get", text,
            stdout=out, stderr=out,
        )
    assert SECRET not in str(refused.value) + out.getvalue()


@pytest.mark.parametrize("text", [
    "https://h.org/s?keyword=wells",
    "https://h.org/s?author=bob",
    "https://h.org/s?monkey=1",
    "https://h.org/s?zip_code=95814",
    "Ping bob@office",
    "Each pump gives 2@500 gpm",
    "Read at 10:30@noon",
    "jane@district.org/bob@district.org",
    "Ask lab@example.com for the file.",
    "The password is kept in the office safe.",
    "Ask for the password.",
    "The key account has its own token folder.",
    "Key = the well name",
    "Code = A means active, B means idle",
    "user = the operator who read the meter",
    "Step 1; key=column A",
    "Columns: well; code = status; date",
    "Set year = 2026; user = all",
    "login = the name on the sheet",
    "Second pass: check the totals.",
    "Use --ask-password so it prompts.",
    "The pin: marks the well on the map.",
])
def test_ordinary_text_is_kept(text):
    assert saved_imports.secret_in(text) == ""
