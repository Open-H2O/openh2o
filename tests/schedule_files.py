# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds invented copies of the state's Last and Next Sample Report.

Drinking Water Watch exports the report as an Excel file: a merged title in row 1,
the headings in row 2, the rows from row 3, analyte numbers and frequencies as
numbers and dates as text. The headings and cell types here are the state's; the
water system, sampling points, analytes and dates are invented.
"""
import csv
import io

from openpyxl import Workbook

TITLE = "LAST AND NEXT SAMPLE REPORT"

STATE_HEADINGS = [
    "PS Codes", "Group Name", "Analyte Number", "Analyte Name", "Detected Level",
    "Less Than", "RL", "Unit", "MCL", "DLR", "Last Sampled", "Frequency",
    "Next Due", "Notes",
]


def state_row(**kwargs):
    """One row of the report, by heading; the defaults are a valid new row."""
    row = dict.fromkeys(STATE_HEADINGS)
    row.update({
        "PS Codes": "XX0000001_001_001", "Group Name": "INORGANIC",
        "Analyte Number": 9001, "Analyte Name": "Test Analyte Alpha",
        "Last Sampled": "08-21-2025", "Frequency": 36, "Next Due": "2028/08",
    })
    row.update(kwargs)
    return row


def _cells(rows, headings):
    """Each row's cells in heading order, the empty cells at its end left off."""
    for row in rows:
        cells = [row.get(heading) for heading in headings]
        while cells and cells[-1] is None:
            cells.pop()
        yield cells


def state_xlsx(rows, headings=STATE_HEADINGS, title=TITLE):
    """The report as Excel file bytes."""
    book = Workbook()
    sheet = book.active
    if title:
        sheet.append([title])
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headings))
    sheet.append(headings)
    for cells in _cells(rows, headings):
        sheet.append(cells)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def state_csv(rows, headings=STATE_HEADINGS, title=TITLE):
    """The same report as Excel saves it in CSV: the title fills one cell of a full row."""
    out = io.StringIO()
    writer = csv.writer(out)
    if title:
        writer.writerow([title] + [""] * (len(headings) - 1))
    writer.writerow(headings)
    for row in rows:
        writer.writerow(["" if row.get(h) is None else row.get(h) for h in headings])
    return out.getvalue().encode()
