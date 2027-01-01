# SPDX-License-Identifier: AGPL-3.0-or-later
"""The words on every import page, in one place.

Each import page is the same page: a file to choose, a Preview button and the
columns the file can have. ``templates/core/import_page.html`` draws it and
this file says what goes in it, so a word changes once and not on twelve pages.

What belongs here is a label, a format or a short condition ("YYYY-MM-DD",
"Required unless the well has one meter"). An account of what OpenH2O does with
the file belongs in docs/DATA-IMPORT.md, and a refusal is written where the row
is refused. See WRITING.md, copy rule 15.
"""
from dataclasses import dataclass, field

from django.urls import reverse

CSV = "CSV, up to 25 MB"
MAP_FILE = "Zipped shapefile, KML or GeoJSON, up to 25 MB"
ANY_FILE = "CSV, zipped shapefile, GeoJSON or KML, up to 25 MB"

DATE = "YYYY-MM-DD or M/D/YYYY"
LAB_DATE = "YYYY-MM-DD, MM-DD-YYYY or M/D/YYYY"


@dataclass(frozen=True)
class Column:
    """One column of the file. ``also`` is the heading another source gives it."""

    name: str
    hint: str = ""
    required: bool = False
    also: str = ""


@dataclass(frozen=True)
class Group:
    """The columns of one kind of file. ``heading`` is blank when a page takes one kind."""

    columns: tuple
    heading: str = ""
    also_heading: str = ""


@dataclass(frozen=True)
class Screen:
    title: str
    back: str
    back_label: str
    preview: str
    file_label: str
    formats: str
    accept: str
    groups: tuple = ()
    #: Where the file comes from: (link text, address, the way to it on that site).
    source: tuple = ()
    #: The crumb links before the page's own, as (label, route); the back link's when empty.
    crumbs: tuple = ()
    #: The element ids the previews and the browser tests use.
    prefix: str = "import"
    area: str = "import-area"
    form_id: str = "import-upload-form"
    #: The preview takes this card's place, by an out-of-band swap of #import-card.
    replaced: bool = False
    wide: bool = False
    #: Hidden fields the form sends with the file.
    hidden: tuple = ()
    #: The other kinds this page can import, as (label, address).
    others: tuple = field(default=())


REQUIRED = True

SCREENS = {
    "meter_readings": Screen(
        title="Import meter readings", back="wells:list", back_label="Wells",
        preview="wells:meter_reading_import_preview",
        file_label="Meter readings file", formats=CSV, accept=".csv",
        groups=(Group((
            Column("Well", "Name, registration ID, state well number or WCR number", REQUIRED),
            Column("Date", DATE, REQUIRED),
            Column("Reading", "", REQUIRED),
            Column("Meter serial number", "Required unless the well has one meter"),
            Column("Notes"),
        )),),
    ),
    "water_levels": Screen(
        title="Import water levels", back="wells:list", back_label="Wells",
        preview="wells:water_level_import_preview",
        file_label="Water levels file", formats=CSV, accept=".csv",
        groups=(Group((
            Column("Well", "Name, state well number or WCR number", REQUIRED, "WELL_NAME"),
            Column("Date", f"{DATE}, time optional", REQUIRED, "MSMT_DATE"),
            Column("Depth", "Feet below land surface", False, "GSE_GWE"),
            Column("Reason", "Required when Depth is blank", False, "WLM_QA_DESC"),
            Column("Method", "", False, "WLM_DESC"),
            Column("Notes", "", False, "MSMT_CMT"),
        ), also_heading="DWR export"),),
    ),
    "accounts": Screen(
        title="Import accounts", back="accounting:accounts_list", back_label="Accounts",
        preview="accounting:account_import_preview",
        file_label="Accounts file", formats=CSV, accept=".csv,.txt", replaced=True,
        groups=(Group((
            Column("Parcel number", "A use area on file", REQUIRED),
            Column("Account number", "", REQUIRED),
            Column("Account name", "Required for a new account"),
            Column("Contact name"),
            Column("Contact email"),
        )),),
    ),
    "use_areas": Screen(
        title="Import use areas", back="parcels:list", back_label="Use Areas",
        preview="parcels:use_area_import_preview",
        file_label="Use areas file", formats=MAP_FILE, accept=".zip,.kml,.geojson,.json",
        replaced=True,
    ),
    "zones": Screen(
        title="Import zones", back="geography:zone_list", back_label="Zones",
        preview="geography:zone_import_preview",
        file_label="Zones file", formats=MAP_FILE, accept=".zip,.kml,.geojson,.json",
        replaced=True,
    ),
    "diversions": Screen(
        title="Import diversion records", back="surface:pod_list", back_label="Surface Diversions",
        preview="surface:diversion_import_preview",
        file_label="Diversions file", formats=CSV, accept=".csv",
        prefix="diversion-import", area="diversion-import-area",
        form_id="diversion-import-upload-form",
        groups=(
            Group((
                Column("APPL_ID", "Water right application number", REQUIRED),
                Column("YEAR", "Report year", REQUIRED),
                Column("MONTH", "1 to 12", REQUIRED),
                Column("DIVERSION_TYPE", "DIRECT, STORAGE or USE", REQUIRED),
                Column("AMOUNT", "Acre-feet", REQUIRED),
                Column("APPL_POD", "Point of diversion name, used in place of APPL_ID"),
                Column("calendar_month", "YYYY-MM, used in place of YEAR and MONTH"),
            ), heading="California Water Use Reported export"),
            Group((
                Column("date or month", "YYYY-MM-DD, YYYY-MM or M/D/YYYY", REQUIRED),
                Column("acre_feet or af", "Or one of the next two pairs", REQUIRED),
                Column("volume and unit", "Units: af, gallons, ccf, mg or cfs_hours"),
                Column("flow_cfs and hours"),
                Column("local_name, headgate, point or name", "Point of diversion, by name or local name"),
                Column("type", "direct, storage or use; blank is direct"),
                Column("returned", "Acre-feet returned to the stream"),
            ), heading="Book of deliveries"),
        ),
    ),
    "water_rights": Screen(
        title="Import water rights", back="surface:water_rights_list", back_label="Water Rights",
        preview="surface:water_right_import_preview",
        file_label="eWRIMS water rights list", formats=CSV, accept=".csv",
        prefix="right-import", area="right-import-area", form_id="right-import-upload-form",
        groups=(Group((
            Column("APPLICATION_NUMBER", "", REQUIRED),
            Column("WATER_RIGHT_TYPE", "", REQUIRED),
            Column("PRIMARY_OWNER_NAME", "Holder", REQUIRED),
            Column("WATER_RIGHT_STATUS"),
            Column("SOURCE_NAME"),
            Column("WATERSHED"),
            Column("FACE_VALUE_AMOUNT"),
            Column("FACE_VALUE_UNITS", "Acre-feet per Year only"),
            Column("MAX_DD_APPL", "Maximum rate"),
            Column("MAX_DD_UNITS", "Cubic Feet per Second only"),
            Column("PRIORITY_DATE", DATE),
            Column("LICENSE_ID"),
            Column("PERMIT_ID"),
            Column("USE_CODE", "Purpose of use"),
            Column("USE_NET_ACREAGE", "Acres"),
            Column("DIRECT_SEASON_START_MONTH_1", "1 to 12"),
            Column("DIRECT_DIV_SEASON_START_DAY_1", "1 to 31"),
            Column("DIRECT_DIV_SEASON_END_MONTH_1", "1 to 12"),
            Column("DIRECT_DIV_SEASON_END_DAY_1", "1 to 31"),
            Column("STORAGE_SEASON_START_MONTH_1", "1 to 12"),
            Column("STORAGE_SEASON_START_DAY_1", "1 to 31"),
            Column("STORAGE_SEASON_END_MONTH_1", "1 to 12"),
            Column("STORAGE_SEASON_END_DAY_1", "1 to 31"),
        )),),
    ),
    "production": Screen(
        title="Import production", back="drinking:production", back_label="Production",
        preview="drinking:production_import_preview",
        file_label="Production file", formats=CSV, accept=".csv", wide=True,
        prefix="production-import", area="production-import-area",
        form_id="production-import-upload-form",
        groups=(
            Group((
                Column("PWSID", "The water system on file", REQUIRED),
                Column("Year", "", REQUIRED),
                Column("Month", "January to December", REQUIRED),
                Column("TypeCode", "GW, SW, Purchased, Sold, Recycled, NonPotable or NonPotableSold", REQUIRED),
                Column("Quantity as in Units Reported", "", REQUIRED),
                Column("Units of Measure As Reported", "G, MG, AF or CCF"),
                Column("DateStartOfMonth", f"{DATE}, used when Month is not a month name"),
            ), heading="eAR export"),
            Group((
                Column("Date/Month", "January to December", REQUIRED),
                Column("Water Produced from Groundwater (Wells)", "At least one of these six"),
                Column("Water Produced from Surface Water"),
                Column("Finished Water Purchased or Received from another PWS"),
                Column("Water Sold to Another PWS"),
                Column("Non-potable (exclude recycled)"),
                Column("Recycled"),
            ), heading="Monthly log on the eAR template"),
            Group((
                Column("Month", "", REQUIRED),
                Column("One column for each type of water", "Wells added together", REQUIRED),
            ), heading="Log with its own column headings"),
        ),
    ),
    "lab_results": Screen(
        title="Import lab results", back="drinking:results", back_label="Sample Results",
        crumbs=(("Water Systems", "drinking:overview"), ("Sample Results", "drinking:results")),
        preview="drinking:import_preview",
        file_label="Lab results file", formats="CSV, TAB or TXT, up to 25 MB",
        accept=".csv,.tab,.txt", wide=True, form_id="drinking-import-form",
        groups=(Group((
            Column("PS Code", "A sampling point on file", REQUIRED),
            Column("Sample Date", LAB_DATE, REQUIRED),
            Column("Analyte Name", "", REQUIRED),
            Column("Result", "A number, less than a number (<0.005), P or A", REQUIRED),
            Column("Sample Time"),
            Column("Sample Type", "RT, RP, SP or TG"),
            Column("Analysis Date", LAB_DATE),
            Column("ELAP Cert#"),
            Column("Lab Name"),
            Column("Analyte Code"),
            Column("Counting Error (±)"),
            Column("Units of Measure", "Such as mg/L"),
            Column("Less Than Reporting Level", "Y when below the reporting level"),
            Column("Reporting Level"),
            Column("Method", "Such as EPA 300.0"),
            Column("Collector"),
            Column("Regulating Agency"),
            Column("MCL"),
            Column("DLR"),
        )),),
    ),
    "schedule": Screen(
        title="Import the state's schedule", back="drinking:schedule", back_label="Schedule",
        crumbs=(("Water Systems", "drinking:overview"), ("Schedule", "drinking:schedule")),
        preview="drinking:schedule_import_preview",
        file_label="Last and Next Sample Report", formats="Excel (.xlsx) or CSV, up to 25 MB",
        accept=".csv,.xlsx", wide=True, prefix="schedule-import", form_id="schedule-import-form",
        source=(
            "Drinking Water Watch", "https://sdwis.waterboards.ca.gov/PDWW/",
            ("your water system", "New Format, under Monitoring Schedules",
             "Monitoring Schedules for All Sampling Points",
             "Last and Next Sample Report", "Excel"),
        ),
        groups=(Group((
            Column("PS Codes", "A sampling point on file", REQUIRED, "PSCODE"),
            Column("Analyte Name", "", REQUIRED, "ANALYTE"),
            Column("Frequency", "Months between samples", REQUIRED, "FREQ MONTHS"),
            Column("Next Due", "YYYY/MM", REQUIRED, "NEXT SAMPLE DUE"),
            Column("Last Sampled", "", False, "LAST SAMPLE"),
            Column("Analyte Number", "", False, "ANALYTE CODE"),
            Column("Group Name", "", False, "GROUP"),
            Column("Notes", "", False, "NOTES"),
        ), also_heading="Also accepted"),),
    ),
}

#: The Use Ledger's upload has its own form (a dry run, no preview step) and the shared column table.
LEDGER_COLUMNS = (Group((
    Column("parcel_number", "A use area on file", REQUIRED),
    Column("effective_date", "YYYY-MM-DD or MM/DD/YYYY", REQUIRED),
    Column("amount_acre_feet", "Negative for use, positive for credits", REQUIRED),
    Column("source_type", "meter_reading, manual_entry, csv_import, surface_diversion, recharge, "
                          "allocation, adjustment or calculated", REQUIRED),
    Column("water_type_code", "A water type on file"),
    Column("description"),
    Column("transaction_date", "Same as effective_date when blank"),
)),)


def import_screen(key_or_screen):
    """What ``core/import_page.html`` needs to draw one import page."""
    screen = SCREENS[key_or_screen] if isinstance(key_or_screen, str) else key_or_screen
    crumbs = screen.crumbs or ((screen.back_label, screen.back),)
    return {
        "screen": screen,
        "back_url": reverse(screen.back),
        "preview_url": reverse(screen.preview),
        "crumbs": [(label, reverse(route)) for label, route in crumbs],
    }
