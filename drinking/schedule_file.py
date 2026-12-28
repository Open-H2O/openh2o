# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Read a sampling schedule file: the state's Excel export, or a CSV.

``read_schedule_file`` turns either into the same thing, the headings and the rows
as text, each row with the number a person sees beside it in Excel. What the rows
mean is ``drinking/schedule_import.py``'s work.

Two sets of headings are known. Drinking Water Watch exports the Last and Next
Sample Report with a title above headings of its own (``PS Codes``, ``Frequency``);
an older layout starts with ``PSCODE`` and ``FREQ MONTHS``. The headings are found
by name, so a title, another column order or an extra column does no harm.
"""
import csv
import io
import logging
import zipfile
from datetime import date, datetime
from typing import NamedTuple

import openpyxl

from core import geofiles

logger = logging.getLogger(__name__)

#: The importer's name for each heading Drinking Water Watch writes differently.
STATE_HEADINGS = {
    "PS CODES": "PSCODE",
    "GROUP NAME": "GROUP",
    "ANALYTE NUMBER": "ANALYTE CODE",
    "ANALYTE NAME": "ANALYTE",
    "LAST SAMPLED": "LAST SAMPLE",
    "FREQUENCY": "FREQ MONTHS",
    "NEXT DUE": "NEXT SAMPLE DUE",
}

#: Every column the importer reads, by its own name.
KNOWN_COLUMNS = frozenset(STATE_HEADINGS.values()) | {"NOTES"}

#: The headings are looked for in this many rows from the top.
_HEADING_ROWS = 10

#: The report has 14 columns; a stray cell far to the right is not read.
_MOST_COLUMNS = 50

WRONG_KIND = (
    "OpenH2O cannot read this kind of file. Choose an Excel (.xlsx) or CSV file. An older"
    " .xls file is not accepted."
)
CANNOT_OPEN = (
    "OpenH2O cannot open this Excel file. It may be damaged, protected by a password or "
    "not an Excel file, so download the report again from Drinking Water Watch and choose"
    " it as it is."
)
TOO_LARGE_OPENED = (
    "OpenH2O cannot import this Excel file because it is too large. Check that it is the "
    "Last and Next Sample Report from Drinking Water Watch."
)
NO_HEADINGS = "This file has no column names on its first line."
NO_ROWS = "This file has column names but no rows below them."


class ScheduleFile(NamedTuple):
    #: The headings as the file spells them.
    columns: list
    #: One ``{heading: text}`` for each row that is not blank.
    rows: list
    #: Each row's number in the spreadsheet, the first line being 1.
    row_numbers: list


def column_name(heading):
    """The importer's name for a file's heading, ignoring case and spacing."""
    name = " ".join(heading.split()).upper()
    return STATE_HEADINGS.get(name, name)


def _cell_text(value):
    """A cell as the text a CSV of the same sheet would hold."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _workbook_lines(raw):
    """The first sheet's rows as lists of text."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            expanded = sum(entry.file_size for entry in archive.infolist())
        if expanded > geofiles.MAX_EXTRACTED_BYTES:
            raise ImportError(TOO_LARGE_OPENED)
        book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        try:
            sheet = book.worksheets[0]
            # A sheet can state a size smaller than what it holds; read what it holds.
            sheet.reset_dimensions()
            return [
                [_cell_text(value) for value in row]
                for row in sheet.iter_rows(max_col=_MOST_COLUMNS, values_only=True)
            ]
        finally:
            book.close()
    except ImportError:
        raise
    except Exception as exc:
        # A damaged, protected or hostile workbook fails in many ways (a bad zip, a missing
        # part, refused XML entities); the person needs the one fact, the log has the rest.
        logger.warning("schedule file not readable as a workbook: %s: %s", type(exc).__name__, exc)
        raise ImportError(CANNOT_OPEN) from exc


def _csv_lines(raw):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # Excel's plain "CSV" on Windows
    try:
        return list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as exc:
        raise ImportError(WRONG_KIND) from exc


def _heading_index(lines):
    """Which line holds the headings: the one naming the most known columns.

    With fewer than two known names anywhere near the top, the first line that is
    not blank stands in, so the missing columns can still be named.
    """
    best, most = None, 1
    first = None
    for index, line in enumerate(lines[:_HEADING_ROWS]):
        if first is None and any(cell.strip() for cell in line):
            first = index
        known = len({column_name(cell) for cell in line} & KNOWN_COLUMNS)
        if known > most:
            best, most = index, known
    return first if best is None else best


def read_schedule_file(file, name=""):
    """Read the file. Raises ImportError with a sentence when it cannot be read."""
    extension = geofiles.extension(name)
    if extension not in (".csv", ".xlsx", ""):
        raise ImportError(WRONG_KIND)
    # The size first, so an oversized file is refused before it is read.
    file.seek(0, io.SEEK_END)
    size = file.tell()
    file.seek(0)
    if size > geofiles.MAX_UPLOAD_BYTES:
        raise ImportError(geofiles.too_large_message(size))
    raw = file.read()

    lines = _workbook_lines(raw) if extension == ".xlsx" else _csv_lines(raw)
    heading = _heading_index(lines)
    if heading is None:
        raise ImportError(NO_HEADINGS)

    headings = [cell.strip() for cell in lines[heading]]
    rows, row_numbers = [], []
    for index, line in enumerate(lines[heading + 1:], start=heading + 2):
        if not any(cell.strip() for cell in line):
            continue
        cells = line + [""] * (len(headings) - len(line))
        row = {}
        for column, cell in zip(headings, cells):
            if column:
                row.setdefault(column, cell)
        rows.append(row)
        row_numbers.append(index)
    if not rows:
        raise ImportError(NO_ROWS)
    return ScheduleFile([column for column in headings if column], rows, row_numbers)
