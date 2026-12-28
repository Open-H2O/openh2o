# SPDX-License-Identifier: AGPL-3.0-or-later
"""The schedule import reads the report as Drinking Water Watch exports it.

The state's file is an Excel file with a title above its headings, headings of its
own (PS Codes, Frequency, Next Due) and dates written MM-DD-YYYY. The import used
to refuse it and to refuse a CSV saved from it. All data is invented
(tests/schedule_files.py).
"""
import io
import zipfile
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import CommandError
from django.urls import reverse
from openpyxl import Workbook

from core import geofiles
from core.models import PendingImport
from drinking.models import SamplingSchedule
from tests.import_flow import import_and_read, token_of
from tests.schedule_files import STATE_HEADINGS, state_csv, state_row, state_xlsx
from tests.test_schedule_import import (  # noqa: F401  (fixtures)
    PS_1,
    PS_2,
    analytes,
    auth_client,
    existing,
    only_row,
    run,
    snapshot,
    system,
    words,
)

ROWS = [
    state_row(),
    state_row(**{"Analyte Number": 9002, "Analyte Name": "Test Analyte Beta", "Frequency": 12,
                 "Last Sampled": "03-05-2024", "Next Due": "2025/03", "Notes": "DUE NOW"}),
    state_row(**{"PS Codes": PS_2, "Analyte Number": "C123", "Analyte Name": "Test Analyte Delta",
                 "Group Name": "REGULATED VOC", "Frequency": 33, "Next Due": "2027/01"}),
]


def imported(tmp_path, content, name="LAST AND NEXT SAMPLE REPORT.xlsx", *args):
    path = tmp_path / name
    path.write_bytes(content)
    return run(str(path), *args)


def preview(client, content, name="LAST AND NEXT SAMPLE REPORT.xlsx"):
    return client.post(
        reverse("drinking:schedule_import_preview"), {"file": SimpleUploadedFile(name, content)}
    )


# -- the state's Excel file ------------------------------------------------------


def test_the_states_excel_file_fills_the_schedule(system, analytes, tmp_path):
    imported(tmp_path, state_xlsx(ROWS))

    assert SamplingSchedule.objects.count() == 3
    alpha = SamplingSchedule.objects.get(analyte=analytes["alpha"])
    assert alpha.sampling_point.ps_code == PS_1
    assert alpha.sample_group == "INORGANIC"
    assert alpha.frequency == "every_3_years"
    assert alpha.last_done == date(2025, 8, 21)
    assert alpha.next_due == date(2028, 8, 1)
    assert alpha.next_due_is_month is True


def test_an_analyte_number_held_as_a_number_finds_the_analyte_by_its_code(system, analytes, tmp_path):
    imported(tmp_path, state_xlsx([state_row(**{"Analyte Number": 9002, "Analyte Name": "Another name"})]))
    assert only_row().analyte == analytes["beta"]


def test_an_analyte_code_with_a_letter_is_read_as_text(system, analytes, tmp_path):
    analytes["gamma"].ddw_code = "C123"
    analytes["gamma"].save()
    imported(tmp_path, state_xlsx([state_row(**{"Analyte Number": "C123", "Analyte Name": "Another name"})]))
    assert only_row().analyte == analytes["gamma"]


def test_the_screen_previews_and_imports_the_states_excel_file(auth_client, system, analytes):
    shown = preview(auth_client, state_xlsx(ROWS))
    assert shown.context["new_count"] == 3
    assert shown.context["error_count"] == 0
    assert not SamplingSchedule.objects.exists()

    import_and_read(auth_client, reverse("drinking:schedule_import_commit"), token_of(shown))
    assert SamplingSchedule.objects.count() == 3


@pytest.mark.parametrize("form", ["csv with its title", "csv", "xlsx without a title", "columns moved"])
def test_every_form_of_the_report_gives_the_same_schedule(system, analytes, tmp_path, form):
    imported(tmp_path, state_xlsx(ROWS))
    expected = snapshot()
    SamplingSchedule.objects.all().delete()

    content, name = {
        "csv with its title": (state_csv(ROWS), "report.csv"),
        "csv": (state_csv(ROWS, title=None), "report.csv"),
        "xlsx without a title": (state_xlsx(ROWS, title=None), "report.xlsx"),
        "columns moved": (state_xlsx(ROWS, headings=STATE_HEADINGS[::-1]), "report.xlsx"),
    }[form]
    imported(tmp_path, content, name)

    assert len(expected) == 3
    assert snapshot() == expected


# -- what the state's rows hold --------------------------------------------------


def test_due_now_is_left_out_of_the_notes_and_any_other_note_is_kept(system, analytes, tmp_path):
    imported(tmp_path, state_xlsx([
        state_row(Notes="DUE NOW"),
        state_row(**{"PS Codes": PS_2, "Notes": "Composite"}),
    ]))
    assert SamplingSchedule.objects.get(sampling_point__ps_code=PS_1).notes == ""
    assert SamplingSchedule.objects.get(sampling_point__ps_code=PS_2).notes == "Composite"


def test_a_frequency_of_0_with_no_due_date_is_saved_as_other_with_no_date(system, analytes, tmp_path):
    imported(tmp_path, state_xlsx([
        state_row(**{"Frequency": 0, "Last Sampled": None, "Next Due": None, "Notes": "DUE NOW"}),
    ]))
    row = only_row()
    assert row.frequency == "other"
    assert row.last_done is None
    assert row.next_due is None
    assert row.next_due_is_month is False
    assert row.notes != ""
    assert "0 months" not in row.notes


def test_due_now_with_no_due_date_is_kept_in_the_notes(system, analytes, tmp_path):
    """With no date, the page cannot say the sample is due, so the state's flag is the only sign."""
    imported(tmp_path, state_xlsx([
        state_row(**{"Next Due": None, "Notes": "DUE NOW"}),
        state_row(**{"PS Codes": PS_2, "Next Due": None}),
    ]))
    assert "due" in SamplingSchedule.objects.get(sampling_point__ps_code=PS_1).notes
    assert SamplingSchedule.objects.get(sampling_point__ps_code=PS_2).notes == ""


def test_a_frequency_of_0_and_a_blank_due_date_change_nothing_on_a_row_already_there(system, analytes, tmp_path):
    kept = existing(system, PS_1, analyte=analytes["alpha"], frequency="annual",
                    last_done=date(2025, 8, 21), next_due=date(2026, 8, 1), next_due_is_month=True)
    imported(tmp_path, state_xlsx([state_row(**{"Frequency": 0, "Next Due": None})]))
    row = only_row()
    assert row.pk == kept.pk
    assert row.frequency == "annual"
    assert row.next_due == date(2026, 8, 1)


# -- what the person is told -----------------------------------------------------


@pytest.mark.parametrize("content, name, number", [
    (state_xlsx([state_row(), state_row(**{"PS Codes": "XX0000001_999_001"})]), "r.xlsx", 4),
    (state_csv([state_row(), state_row(**{"PS Codes": "XX0000001_999_001"})]), "r.csv", 4),
    (state_csv([state_row(**{"PS Codes": "XX0000001_999_001"})], title=None), "r.csv", 2),
], ids=["xlsx", "csv with its title", "csv"])
def test_an_error_names_the_row_the_person_sees_in_excel(system, analytes, tmp_path, content, name, number):
    lines = imported(tmp_path, content, name)
    (error,) = [ln for ln in lines if "XX0000001_999_001" in ln]
    assert error.startswith(f"Row {number}: ")


def test_an_unreadable_cell_is_named_by_the_files_own_heading(system, analytes, tmp_path):
    lines = imported(tmp_path, state_xlsx([state_row(**{"Next Due": "soon"})]))
    (error,) = [ln for ln in lines if ln.startswith("Row 3: ")]
    assert "'soon' in Next Due" in error
    assert not SamplingSchedule.objects.exists()


def test_a_missing_column_is_named_as_the_states_file_names_it(auth_client, system, analytes, tmp_path):
    content = state_xlsx([state_row()], headings=[h for h in STATE_HEADINGS if h != "Next Due"])
    with pytest.raises(CommandError) as raised:
        imported(tmp_path, content)
    assert "no Next Due column" in str(raised.value)
    assert "NEXT SAMPLE DUE" not in str(raised.value)
    assert "no Next Due column" in words(preview(auth_client, content))


# -- files that cannot be read ---------------------------------------------------


def _entities_workbook():
    """The report with a sheet whose text expands to a billion copies of one word."""
    entities = "".join(
        f'<!ENTITY e{n} "{f"&e{n - 1};" * 10}">' if n else '<!ENTITY e0 "water">' for n in range(10)
    )
    source = zipfile.ZipFile(io.BytesIO(state_xlsx([state_row()])))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            body = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                body = (
                    f"<!DOCTYPE worksheet [{entities}]>"
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                    '<row r="1"><c r="A1" t="inlineStr"><is><t>&e9;</t></is></c></row></sheetData></worksheet>'
                ).encode()
            target.writestr(name, body)
    return out.getvalue()


def _empty_workbook():
    out = io.BytesIO()
    Workbook().save(out)
    return out.getvalue()


UNREADABLE = {
    "text named xlsx": lambda: b"PS Codes,Analyte Name\nXX0000001_001_001,Test\n",
    "a password": lambda: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600,
    "cut short": lambda: state_xlsx(ROWS)[:900],
    "a zip that is no workbook": lambda: _zip_of("notes.txt", b"hello"),
    "entities": _entities_workbook,
    "empty": _empty_workbook,
    "headings only": lambda: state_xlsx([]),
}


def _zip_of(name, body):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        target.writestr(name, body)
    return out.getvalue()


@pytest.mark.parametrize("kind", list(UNREADABLE))
def test_a_file_that_cannot_be_read_is_refused_and_nothing_is_kept(auth_client, system, analytes, tmp_path, kind):
    content = UNREADABLE[kind]()
    response = preview(auth_client, content)
    assert response.status_code == 200
    assert response.context["error"]
    assert not PendingImport.objects.exists()
    with pytest.raises(CommandError):
        imported(tmp_path, content)
    assert not SamplingSchedule.objects.exists()


def test_a_workbook_that_expands_past_the_limit_is_refused_before_it_is_opened(
    system, analytes, tmp_path, monkeypatch
):
    content = state_xlsx(ROWS)
    monkeypatch.setattr(geofiles, "MAX_EXTRACTED_BYTES", 1024)
    monkeypatch.setattr("openpyxl.load_workbook", lambda *a, **k: pytest.fail("the workbook was opened"))
    with pytest.raises(CommandError):
        imported(tmp_path, content)
    assert not SamplingSchedule.objects.exists()


def test_the_production_import_still_takes_csv_only():
    from drinking import production_import

    with pytest.raises(ImportError):
        production_import.parse_csv(io.BytesIO(state_xlsx(ROWS)), "report.xlsx")
