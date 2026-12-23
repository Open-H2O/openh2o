<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Importing your organization's data

This guide explains how to load an organization's own records into OpenH2O. The
demonstration data gives you a complete sample site to explore. In the Setup Wizard you
set the area your site covers.

The wizard's Populate step then downloads records for that area. It runs the same steps
as the `auto_populate` command:

- Groundwater basins downloads DWR's Bulletin 118 groundwater basins from a DWR service
  and makes them zones. It is offered on every site.
- Parcel boundaries downloads use areas from DWR's California parcel map, the LightBox
  statewide parcel layer. It takes every parcel that overlaps the area and has a number
  and an outline, or only the parcels on a list you upload. It is offered when the
  parcels module is on.
- Flowlines downloads streams as USGS 3DHP flowlines from the USGS National Map, a
  national service. It is offered on every site.
- Monitoring stations downloads the stations near the boundary from the USGS, CDEC, DWR
  (two services), CIMIS and NOAA station lists. CIMIS and NOAA need a key. It is offered
  when the datasync module is on.

The basin and parcel downloads, and the CDEC, CIMIS and DWR station lists, cover
California only.

The file imports load the records you already have. Records are often kept as *CSV
files*. A CSV file holds a table as plain text.

Some imports are screens in the browser, and some are commands that you run on the
server. Several are both. On an import screen you upload the file and check a
preview, and OpenH2O saves nothing until you confirm. The Upload CSV page on the Use
Ledger is the one exception: it imports the file at once unless you tick Dry run.

Every import command takes `--dry-run`. With it, the command checks the file and
reports what it would do, and your records stay as they were. Run each command with
`--dry-run` first.

Commands run inside the `web` container, which cannot see the files on your computer.
Copy the file into the container with `docker compose cp` first, then give the command
the `/tmp/` path that the copy created. Every command example in this guide that reads a
file copies it to `/tmp/` first. For a shapefile, copy all of its files and give the
command the path of the `.shp` file. Before you give a shapefile to `import_boundary` or
`import_infrastructure`, zip its files together. An import screen uploads the file from
your browser, so you do not need to copy it.

A zipped shapefile must hold only one shapefile. When a zip holds several, OpenH2O
rejects it and names the first ten and how many more there are; zip the one you want on
its own and try again. OpenH2O reads any projection a `.prj` file states, including the
State Plane and UTM projections that county and state files use. Without a `.prj` file,
it accepts only longitude and latitude.

You can have your own AI agent match a file's columns and import it. The agent works
through the same screens and commands a person uses:

- field-name flags such as `--parcel-number-field`, `--owner-field` and
  `--headgate-field`
- the `--column` option of the infrastructure, water rights, production and accounts
  commands
- the column choices in an import screen's mapping step

Read the [AI operator guide](AI-OPERATOR-GUIDE.md) for more on running an agent. It is
written for an agent, or the person directing one, setting up OpenH2O for an
organization. Its Phase 3, Load data, has a section, "Option B: The organization's own
records", that maps each kind of file to its import screen or command. That guide has
the agent run a preview or dry run first, and stop at each checkpoint to confirm with
you before going on.

---

## 1. The demonstration data

```bash
docker compose exec web python manage.py load_demonstration    # the demonstration data
docker compose exec web python manage.py remove_demonstration  # take it out again
```

`load_demonstration` loads published records from a real groundwater basin, together
with invented sample data: a complete site to explore while you gather your own records.
It does not need a network connection, because every outside record it uses ships with
OpenH2O. `remove_demonstration` removes it and leaves a clean install. On removal, a
site still named "Halvern Valley GSA", the demonstration's name, goes back to its
default settings; a site renamed since keeps its settings, with the demonstration
setting switched off.

Load the demonstration data before the Setup Wizard saves a boundary, with the command above or at the wizard's first question. The wizard saves the site's
boundary, and that boundary counts as a record of the site's own. The load refuses a
site whose content tables hold any row, so loading after the wizard would fail. That
message begins "This site already holds ...", names what the site holds, and ends "so
the demonstration data was not loaded". The load also refuses a site with a module the
demonstration needs switched off, and names the module.

Remove the demonstration data before you run the Setup Wizard and import your own
records; the wizard also tells you to remove it first. Removal deletes every row in the
content tables, so it would delete any records of your own along with the demonstration.
It keeps users and the reference lists every site needs, and trims the analytes and well
types back to those OpenH2O ships, keeping any that a record still uses and any analyte
with limits. It refuses while a switched-off module still holds rows, except the wells,
datasync, parcels and accounting modules, whose rows it removes with the rest.

An administrator can load and remove it from Settings > Setup Wizard > Demonstration
data.

---

## 2. The Setup Wizard

A new site begins at the Setup Wizard (`/setup/`). On a site that does not hold records
of its own and runs the default modules, the wizard first asks how to start: load the
demonstration data, or start with your own records. Choosing to start with your own
records opens the wizard's first step, which offers four choices:

1. Select a boundary already on the site.
2. Upload a boundary file: a zipped shapefile, a KML file or a GeoJSON file.
3. Type an extent by hand.
4. Start without a boundary.

Add a boundary before you use the map, Populate or zones. The wizard's second step
shows the boundary on a map for you to confirm. The third step runs the Populate
downloads described in section 4.

To load a boundary file with a command instead, use `import_boundary`. It reads the same
files as the wizard's upload:

```bash
docker compose cp boundary.geojson web:/tmp/
docker compose exec web python manage.py import_boundary --file /tmp/boundary.geojson --dry-run
docker compose exec web python manage.py import_boundary --file /tmp/boundary.geojson
```

---

## 3. File imports

The import screens take a file in two steps: the preview, then Import. OpenH2O keeps
the uploaded file on the server between the preview and Import, so a file can be up
to 25 MB with any number of rows. Import runs in a background process, and the screen
shows the result when it finishes. OpenH2O keeps an upload for a day; after that,
upload the file again. OpenH2O deletes the stored file once Import finishes, whether
or not it succeeds.

Importing a voided record again adds a new record that counts, and the voided record
stays on file. The ledger entry, diversion record, lab result and production imports
work this way, because each compares a file row only with current records.

A record replaced by a correction is no longer current either. What happens to a
matching file row depends on the import:

- The lab result import matches on the figure too. A file row that matches a replaced
  lab result is imported as a new record.
- The ledger entry import matches on the use area, date, source and figure. A file row
  that matches a replaced entry is imported as a new record when the correction changed
  the figure or the date, and skipped as already on file when it changed only the water
  type or the description.
- The diversion record and production imports match on the month, the point or system,
  and the type, without the figure; the production import also matches on the facility.
  A correction keeps the point or system and can change the month or the type, and a
  production correction can also name a facility. A file row that matches a replaced
  record is skipped as already on file when the correction kept its month, type and
  facility, and imported as a new record when the correction changed the month or the
  type. A production row whose month and type the correction moved onto a named facility
  is listed as a row error.

Use areas are the exception to the voided-record rule. A voided use area keeps its
parcel number, and parcel numbers are unique. The Import use areas screen and
`import_parcels` therefore compare a file's numbers with every use area on file, voided
or not, and skip a number that matches. `import_parcels` counts each skipped number as a
duplicate.

### Use areas: the Import use areas screen, or `import_parcels`

Load use areas before water accounts, because the account import links accounts to use
areas. Load them before ledger entries too, because each ledger entry names a use area.

The well import does not read use areas, so you can import wells at any point.

There are three ways to load use areas in bulk:

- the Setup Wizard's Parcel boundaries step, or `auto_populate --steps parcels`, which
  download them from DWR's California parcel map (section 4)
- `import_parcels` on the server, described below
- the Import use areas screen in the browser

Select Import use areas on the Use Areas page (`/parcels/import/`) to use the screen.
Check the preview, then select Import. The screen follows these rules:

- The screen reads a zipped shapefile (`.zip`), KML (`.kml`) or GeoJSON (`.geojson` or
  `.json`) file of up to 25 MB. It refuses a zip that unzips to more than 50 MB.
- Each parcel number (APN) in the file becomes one use area, and the number fills its
  Parcel number field. Outlines that share a parcel number become one use area whose
  outline holds all of them.
- The screen proposes a column named `APN`, `PARCEL_NUMBER`, `PARCEL` or `PARCELNO` for
  the parcel number. It proposes a column starting `APN_`, then `Name`, then the first
  column, when the file has no column by one of those names.
- Choose the `Name` column for a Google Earth file whose outlines carry only names. Each
  name becomes a use area's parcel number.
- You choose the owner column; the screen proposes none. A column empty on every feature
  is left out of the list.
- Beside each column you choose, the preview shows its first five non-blank values.
- The preview counts the new use areas, their acres rounded to whole acres, the numbers
  already on file, and the outlines outside the site's boundary.
- A number already on file is counted and skipped, and its use area is left unchanged.
  This check comes before the boundary test.
- A use area counts as inside the boundary when a point on its outline's surface lies
  inside the site's boundaries taken together. Every use area counts as inside on a site
  with no boundary.
- Features with no parcel number are left out and counted. So are features with a number
  over 50 characters, and features with no readable outline (a point, a line or
  unreadable coordinates). A number over 50 characters is never cut down.
- Import writes each new use area with status active and its owner. It reads and counts
  the file again first. A use area added under one of the file's numbers since the
  preview is left unchanged.
- The screen does not read a headgate column. Use `import_parcels`, the infrastructure
  diversion import, the Add point of diversion form or the administration site to link a
  use area to its headgate.

The `import_parcels` command reads the same zip, KML, GeoJSON and JSON files. It also
reads an unzipped shapefile. `import_parcels` differs from the Import use areas screen
in four ways:

- it imports use areas outside the boundary;
- it reads the parcel number from the `APN` column unless you name another column;
- it stops at an outline it cannot read;
- it links each use area to its headgate from a headgate column.

```bash
docker compose cp parcels.geojson web:/tmp/
docker compose exec web python manage.py import_parcels /tmp/parcels.geojson --dry-run
docker compose exec web python manage.py import_parcels /tmp/parcels.geojson
```

| Field | Default column name | Flag for a different name | Required |
|---|---|---|---|
| Parcel number (APN) | `APN` | `--parcel-number-field` | yes |
| Owner name | `OWNER` | `--owner-field` | no |
| Headgate | `HEADGATE` | `--headgate-field` | no |
| Outline | the feature's geometry | none | yes |

`import_parcels` joins outlines that share an APN into one use area and checks every
one. It then adds the new ones and skips any APN already on the site. It looks each APN
up among every use area on file, voided ones included, and counts a duplicate as it
skips it.

- A feature with no APN is counted as an error and skipped, and the rest of the file
  imports.
- An unreadable outline stops the run with nothing imported, and the message names the
  feature.
- Use areas that cannot be saved also stop the run, and the message names each one
  refused.

A dry run (`--dry-run`) reports the same counts as a real run. Only a real run finds use
areas that cannot be saved. The summary line reads "Imported N parcels"; each one is a
use area.

With a headgate column, `import_parcels` links each use area to its point of diversion.
Each value in the column must be the local name of a point already on the site. A
point's name works too. Import the points of diversion before you run the command with
this column. The command links new use areas and use areas already on the site. It skips
a use area that is already linked to that point. It never changes a share you set.
OpenH2O divides a point's water among its use areas by acreage until you set a share for
each use area on the point's page. If a value is not the name of a point on the site,
the command lists the value. It then stops without importing any use area. The command
ignores a crop column. OpenH2O's figures for a use area are the same whatever crop the
use area grows.

### Wells: `import_wells`

`import_wells` reads a CSV file or a shapefile. In a CSV file, the location comes
from the latitude and longitude columns.

```bash
docker compose cp wells.csv web:/tmp/
docker compose exec web python manage.py import_wells /tmp/wells.csv --dry-run
docker compose exec web python manage.py import_wells /tmp/wells.csv
```

| Field | Column read | Flag for a different name | Notes |
|---|---|---|---|
| Well name | `WELL_NAME` | `--name-field` | |
| Latitude | `LATITUDE` | `--lat-field` | |
| Longitude | `LONGITUDE` | `--lon-field` | |
| Well registration ID | `WELL_REG_ID` | `--reg-id-field` | The organization's own number for the well. A row whose registration ID is already on the site is skipped. |
| WCR number | `wcr_number` | none | The number of the well's Well Completion Report (WCR) from DWR. It is a separate field from the registration ID, even when a file carries the same value in both. |
| Owner name | `owner_name` | none | |
| Depth (ft) | `depth_ft` | none | |
| Casing diameter (in) | `casing_diameter_in` | none | |
| Capacity (gpm) | `capacity_gpm` | none | |
| Year pumping began | `year_pumping_began` | none | |
| Well type | `well_type` | none | Matched to the name of a well type already on the site, with capital and small letters treated alike. When the file's well type is not one of the site's well types, the command imports the well without a type and reports a warning. |

The command ignores any column that is not in this table and names each one once in
its report. The rest of the file is imported. With `--dry-run`, the command lists
the columns it will read and the columns it will leave out. A row with no latitude
and longitude is skipped.

A well whose name matches a well already on the site is imported as a second well,
and the command names it. Pass `--skip-duplicates` to skip such rows instead.

### Wells, points of diversion, storage ponds and recharge sites: the Import screen

The Import wells button on the Wells page and the Import buttons on the Surface
Diversions and Recharge Sites pages open the same import screen
(`/infrastructure/import/?type=well`, `diversion` or `recharge_site`). Each import
screen links to the others under "Importing something else?", and when the recharge
module is on, that list includes the storage pond import
(`/infrastructure/import/?type=storage`). The screen reads a CSV file, a GeoJSON file,
a zipped shapefile or a KML file of up to 25 MB. A mapping step shows the column
OpenH2O matched to each field, and you can change any match before you import.

The screen recognizes more column names than `import_wells` does. It reads the column
names of the Department of Water Resources' well completion report export, such as
`WCRNUMBER`, `DECIMALLATITUDE`, `DECIMALLONGITUDE` and `TOTALCOMPLETEDDEPTH`. For a
well, it also reads tested yield, casing material, the top and bottom of the well
screen, pump type and measurement method. For a point of diversion, it reads the stream
name, the local name, the maximum rate, the water right (`APPL_ID`) and the parcel the
point serves. For a recharge site, it reads the site type, the capacity in acre-feet
and the operator. Before you upload, the screen lists each column it reads for the type
you chose and marks the required ones: a name, and either latitude and longitude or a
geometry. The mapping step then lists every field for that type. When a file has no
site type column, OpenH2O saves each recharge site row as a spreading basin and each
storage pond row as a storage pond.

Unlike `import_wells`, the screen refuses a row whose name is already on the site or
appears twice in the file. A point of diversion that names a water right needs that
right on the site first, so import the water rights before the points of diversion.

The `import_infrastructure` command reads the same files as the Import screen. It checks
each row by the screen's rules. Give the kind of record after `--type`: `well`,
`diversion`, `storage` or `recharge_site`. To read a value from a column the screen
would not recognize, give `--column`, such as `--column local_name=HEADGATE`. A dry run
lists OpenH2O's name for each value and the column the command reads for it.

```bash
docker compose cp points.csv web:/tmp/
docker compose exec web python manage.py import_infrastructure /tmp/points.csv --type diversion --dry-run
docker compose exec web python manage.py import_infrastructure /tmp/points.csv --type diversion
```

### Water levels: the Import water levels screen

The Import water levels button on the Wells page and in each well's Measurement history
opens the import screen (`/wells/water-levels/import/`). The screen reads a CSV file of
up to 25 MB, such as the groundwater level data DWR publishes
from its SGMA Portal, or the organization's own spreadsheet. Each row is one
visit to a well: a depth to water in feet below land surface, or the reason the depth
was not read.

| Column | DWR's column | Required | Notes |
|---|---|---|---|
| Well | WELL_NAME | yes | The well's name, state well number or WCR number, as the site records it, ignoring capital letters and spaces at either end. OpenH2O lists a row as an error unless exactly one well has that name or number. |
| Date | MSMT_DATE | yes | Written as `YYYY-MM-DD` or `M/D/YYYY`, with or without a time. OpenH2O records a date without a time at noon. |
| Depth | GSE_GWE | a depth or a reason | Feet below land surface. |
| Reason | WLM_QA_DESC | a depth or a reason | One of the twelve reasons on the well page, in DWR's wording. On a row that has a depth, OpenH2O copies DWR's quality remark from this column into the notes. |
| Method | WLM_DESC | no | One of the seven methods on the well page, in DWR's wording. OpenH2O copies any other method into the notes. |
| Notes | MSMT_CMT | no | Copied as written. |

The mapping step shows the column OpenH2O matched to each field, and you can change any
match. The preview counts the new levels, the rows already on file and the errors.
OpenH2O skips a row whose well, date and depth or reason are already on the site or
repeat an earlier row of the file. It lists a row dated in a finalized water year as an
error, in the preview and at import, even when the same level is already on the site.
OpenH2O does not convert units, so convert a file in meters, or one that gives
groundwater elevation or depth below the top of the casing, to depth in feet below land
surface before you import it.

### Water rights: the Water Rights Import screen

The Import button on the Water Rights page opens the import screen
(`/surface/rights/import/`). It reads the CSV list of water rights exported from
eWRIMS, the State Water Resources Control Board's water rights system. A file can
be up to 25 MB.

| Column | Required | Notes |
|---|---|---|
| `APPLICATION_NUMBER` | yes | Becomes the right's ID. A right already on the site is skipped and left as it is. |
| `WATER_RIGHT_TYPE` | yes | A type not yet on the site is added under the name the file uses. |
| `PRIMARY_OWNER_NAME` | yes | The holder of the right. |
| `FACE_VALUE_AMOUNT` / `FACE_VALUE_UNITS` | no | OpenH2O records a face value in acre-feet per year. A face value in other units is left out, and the import results list the right under "Imported with a note". |
| `MAX_DD_APPL` / `MAX_DD_UNITS` | no | OpenH2O records a maximum rate in cubic feet per second. A rate in other units is left out, and the import results list the right under "Imported with a note". |
| `PRIORITY_DATE` | no | Written as `YYYY-MM-DD` or `M/D/YYYY`. A blank date stays blank. |
| `LICENSE_ID`, `PERMIT_ID`, `USE_CODE`, `USE_NET_ACREAGE`, `WATERSHED`, `SOURCE_NAME`, `WATER_RIGHT_STATUS` | no | Copied to the right's license number, permit number, purpose of use, net acreage, watershed, source and status, as eWRIMS records them. |
| `DIRECT_SEASON_START_MONTH_1` / `DIRECT_DIV_SEASON_START_DAY_1` / `DIRECT_DIV_SEASON_END_MONTH_1` / `DIRECT_DIV_SEASON_END_DAY_1` | no | The direct diversion season. |
| `STORAGE_SEASON_START_MONTH_1` / `STORAGE_SEASON_START_DAY_1` / `STORAGE_SEASON_END_MONTH_1` / `STORAGE_SEASON_END_DAY_1` | no | The storage season. |

In the state's list, "NA" and "NaN" stand for a blank. OpenH2O imports "NA" and "NaN" as blanks.

The mapping step shows each column OpenH2O matched, and you can change a match. The
preview shows the first rows, and the import reports how many rights it created and
how many it skipped. When the list leaves out a right's season or maximum rate, you
can add it on the right's edit page (`/surface/rights/<id>/edit/`).

The `import_water_rights` command reads the same file as the Water Rights Import screen.
The command creates the same water rights as the screen. To read a value from a column
the screen would not recognize, give `--column`, such as `--column net_acreage=ACRES`.

```bash
docker compose cp rights.csv web:/tmp/
docker compose exec web python manage.py import_water_rights /tmp/rights.csv --dry-run
docker compose exec web python manage.py import_water_rights /tmp/rights.csv
```

### Diversion records: the diversion import screen and `import_diversion_records`

You can import a file of monthly diversion volumes through Import diversion records on
the Surface Diversions page (`/surface/diversion/import/`) or with the
`import_diversion_records` command. The file is a CSV file, and the screen takes up to
25 MB. OpenH2O reads two layouts and tells them apart by their column headings:

| Layout | Recognized by |
|---|---|
| California's Water Use Reported export | The columns `APPL_ID`, `YEAR`, `MONTH`, `DIVERSION_TYPE` and `AMOUNT` |
| Your own book of deliveries | A point column (`point`, `local_name`, `headgate` or `name`) or a date column (`date` or `month`), and either a volume column (`volume`, `acre_feet` or `af`) or both `flow_cfs` and `hours` |

**How OpenH2O reads a Water Use Reported export**

- `AMOUNT` is in acre-feet.
- `YEAR` is the report year, and `MONTH` is the month number (1 is January, 10 is
  October).
- When the file has a `calendar_month` column (`YYYY-MM`), OpenH2O uses it. Otherwise
  the report-year setting decides the calendar year of each month.
- An `APPL_POD` column names the point of diversion.

**How OpenH2O reads a book of deliveries**

- `date` (the first of the month) or `month` gives the month.
- `acre_feet` and `af` are in acre-feet.
- A `volume` column needs a `unit` column that holds `af`, `gallons`, `ccf`, `mg` or
  `cfs_hours`.
- Without a volume column, OpenH2O converts `flow_cfs` and `hours` at 1.9835 acre-feet
  per cfs-day.
- The optional columns are `type` (direct, storage or use) and `returned`.

OpenH2O looks for each row's point of diversion in this order:

1. The `APPL_POD` column.
2. The water right in `APPL_ID`, when that right has exactly one point on the site.
3. A point column.
4. A point you choose for the whole file in the mapping step. The list offers active
   points only.

OpenH2O saves nothing for a row whose point it cannot find, and the preview names the
row so you can add a point column or choose a whole-file point, then import again.

OpenH2O converts units at 325,851 gallons per acre-foot, 748.05 gallons per CCF,
1,000,000 gallons per MG and 1.9835 acre-feet per cfs-day. The preview names the first
200 rows it converted and counts the rest.

The report-year setting is on the Delivery Settings page, under Reporting year. When a
Water Use Reported file has no `calendar_month` column, OpenH2O uses the setting to
find the calendar year of each month. The report year can be a water year from October
to September, a calendar year, or a season that starts in a month you choose. The Water
year choice always means October to September, even when the site's own water year
starts in another month.

When a file has rows of the type `USE`, the import screen asks how to handle them,
and the mapping step shows how many there are. The choices are:

- leave them out;
- record as water returned the amount by which each `USE` row exceeds its `DIRECT` row
  for the same point and month, up to that `DIRECT` row's volume. OpenH2O rejects a
  `USE` row that has no such `DIRECT` row;
- import them as direct diversions.

OpenH2O keeps your answer and offers it again the next time a file has `USE` rows.

Files from before 2015 can hold `COMBINED` rows. OpenH2O refuses them, because
direct diversion and storage need separate rows.

Rows for the same point, month and type within one file are added together into one
record, because a book of deliveries often lists several deliveries a month at one
headgate. The preview shows how many rows were combined. A record whose point, month
and type are already on the site is skipped and counted. OpenH2O rejects rows for
months in a finalized water year. To change a record in a finalized year, an
administrator uses Correct this record on the record's page.

In the mapping step you also choose a measurement method and a data state. Each choice
applies to every record in the file. The measurement methods are:

- Not stated (the default)
- A measuring device
- A measurement methodology on file
- An alternative compliance plan (for example remote sensing)
- Apportioned from a shared total (23 CCR 934(a)(8))
- Under 10 acre-feet a year: no standard applies
- Estimated while the device was out (23 CCR 937(e)(4))

The Data status field takes Raw, Provisional (the default) or Non-provisional. The data
state leaves every figure as it is.

The preview lists each error message with the rows that have it, naming the first three
and adding "..." when there are more. It also lists the first 500 rows without a point
and counts the rest.

A record may fall in a month whose water year has not been created yet. Such a record is
saved without a water year. The result page's Water year table then shows a "No water
year assigned" row with the count of those records. OpenH2O attaches the diversion
records, unallocated deliveries and ledger rows dated inside that water year when you
create it on the Water Years page or with `create_water_year`.

`import_diversion_records` takes the same choices as flags:

- `--point` names a point for the whole file. Use the number at the end of the point's
  page address, `/surface/diversion/<number>/`.
- `--method` sets the measurement method.
- `--data-state` sets the data state as `raw`, `provisional` or `non_provisional`.
- `--use-rule` sets how `USE` rows are handled: `drop`, `returned` or `as_direct`.

The command prints how many records are not in a water year yet and names
`create_water_year`. A dry run (`--dry-run`) leaves that line out.

```bash
docker compose cp diversions.csv web:/tmp/
docker compose exec web python manage.py import_diversion_records /tmp/diversions.csv \
  --point 42 --dry-run
docker compose exec web python manage.py import_diversion_records /tmp/diversions.csv --point 42
```

### Ledger entries: `import_ledger_csv` or the Upload CSV page

To bring water use and supply history from an earlier system, import a CSV file of
ledger entries. The command and the Upload CSV page on the Use Ledger
(`/accounting/ledger/upload/`) read the same columns and check them the same way.
The page offers a template file to download, and it imports at once unless you tick
Dry run.

| Column | Required | Notes |
|---|---|---|
| `parcel_number` | yes | The APN of a parcel already on the site. |
| `effective_date` | yes | The date the entry applies to. |
| `amount_acre_feet` | yes | Its sign depends on `source_type`. |
| `source_type` | yes | One of the codes in the sign table. |
| `water_type_code` | no | The code of a water type on the site. A negative entry without a water type counts against a groundwater allocation only when its source type is `meter_reading` or `calculated`. |
| `transaction_date` | no | The date the entry was recorded. |
| `description` | no | Any text. |

A ledger file downloaded from the Use Ledger ends with one more column,
`calculation_method`. On a `calculated` row it gives the methodology and its settings
code, for example `Default Methodology, settings a582bd80c59b`, as the row's "How was
this calculated?" page shows them. On every other row it is blank. The import ignores
the column, so a downloaded file imports back unchanged.

A file downloaded with the As of box set to a past date carries a line naming that
date, and the import rejects it. The import compares a file's rows with today's ledger,
so a row corrected or voided since that date would come back as a new entry. Download
today's file to import.

On the ledger, water taken against the allocation is a negative amount and water added to it is a positive amount. The table below gives the sign for each source type. Manual entries, CSV imports and adjustments keep the sign you give them.

When an amount's sign does not match its source type, OpenH2O reverses the sign and
lists every row it changed. OpenH2O lists an `allocation` or `recharge` row with an
amount of 0 as an error and imports the file's other rows.

| `source_type` code | Sign |
|---|---|
| `meter_reading` | negative |
| `manual_entry` | either |
| `csv_import` | either |
| `surface_diversion` | negative |
| `recharge` | positive |
| `allocation` | positive |
| `adjustment` | either |
| `calculated` | negative |

OpenH2O skips a row that repeats the parcel, date, source type and amount of an entry
already on the site or of an earlier row in the file. OpenH2O rejects entries in a
finalized water year. To change an entry in a finalized year, an administrator corrects
it on the ledger page.

You create each water year on the Water Years page or with `create_water_year`. A water year starts on the first day of a month and ends on the last day of a month. Give each water year a name.

OpenH2O files each imported entry under the water year that contains its date. An entry
dated outside every water year on the site stays unfiled until someone creates a water
year that covers its date.

With the command, `--reporting-period` limits the import to one water year: give its
name exactly as the Water Years page shows it. OpenH2O lists each row dated outside that
year as an error and does not import it. The command reads a comma-separated file unless
you pass another character with `--delimiter`.

```bash
docker compose exec web python manage.py create_water_year --name "2024 Water Year" --start 2023-10-01 --end 2024-09-30
```

```bash
docker compose cp ledger.csv web:/tmp/
docker compose exec web python manage.py import_ledger_csv /tmp/ledger.csv \
  --reporting-period "2024 Water Year" --dry-run
docker compose exec web python manage.py import_ledger_csv /tmp/ledger.csv \
  --reporting-period "2024 Water Year"
```

### Drinking water: lab sample results

To import a lab results file, use the `import_lab_results` command or the import
screen at `/drinking/import/`. The Import lab results button on the Sample Results page
opens that screen. The file can be a .csv, .tab or .txt file. The screen takes a file of
up to 25 MB. OpenH2O detects the separator in a .txt file.

California's Division of Drinking Water publishes lab results in its Safe Drinking
Water Information System (SDWIS) files. They are tab-separated files in zip archives,
with one file for each span of years, so unzip the archive before you upload. The
SDWIS4 file holds every water system in California, so upload only the rows for the
water systems on your site.

```bash
docker compose cp lab-results.tab web:/tmp/
docker compose exec web python manage.py import_lab_results /tmp/lab-results.tab --dry-run
docker compose exec web python manage.py import_lab_results /tmp/lab-results.tab
```

OpenH2O reads a lab file by its column headings. It imports the rows it can match to a
sampling point, skips results already on file, and lists the rest as errors:

- OpenH2O recognizes the Division of Drinking Water's own headings, such as `PS Code`,
  `Sample Date`, `Analyte Code` and `Result`, regardless of case and punctuation.
- OpenH2O also reads these common lab headings: Collection Date, Date Sampled,
  Laboratory, Parameter, Constituent, Concentration, Units, UOM, RL, Reporting Limit,
  Analytical Method and Station. A lab file from another state imports once its columns
  carry these headings.
- `import_lab_results` reads a file of any size.
- A file needs PS Code, Sample Date, Analyte Name and Result columns. The preview names
  a missing column: "This file has no ... column."
- A row imports when its PS Code is a sampling point on the site and it has a sample
  date, an Analyte Name and a result.
- A result can be a number, a value such as `<0.005`, or P or A for presence or absence.
- A sample date can be written YYYY-MM-DD, MM-DD-YYYY or M/D/YYYY.
- A blank result imports as a non-detect when the "Less than reporting level" column
  reads Y, yes, true or 1 and a reporting level is given. OpenH2O stores the bound and
  leaves the value empty.
- These rows are listed as errors: a blank or unknown PS Code; a blank or unreadable
  Sample Date; a date in a finalized water year; a blank Analyte Name; a blank or
  unreadable Result; and a blank Result flagged as a non-detect with no reporting level.
- A row whose result is already on file is skipped, and the preview counts it as already
  on file. A row that repeats an earlier row of the same file is skipped, and the
  preview counts it as repeated in this file. Both rows are skipped even in a finalized
  water year.
- A result is already on file when it has the same sample (point, date, time and type)
  and analyte as a stored result. It must also have the same result, unit, less-than
  flag, reporting level, counting error, analysis date, method, laboratory name and
  laboratory certificate number.
- A re-run at another reporting level or on another day is a second result. OpenH2O
  keeps both and chooses neither.
- An unreadable sample time, analysis date, MCL or DLR gives a warning only, and the row
  imports. An unknown sample type is recorded as routine.

A PS Code is the code of a sampling point. For a California water system, OpenH2O
builds each point's PS Code from the PWSID, the facility ID and the point number. For a
system in another state, enter each point's code exactly as it appears in the lab
results file. OpenH2O lists a row as an error when no sampling point on the site has
its PS Code. OpenH2O does not create a sampling point from a lab file, because a
mistyped code would then add a monitoring location that does not exist. Add the
sampling point first with `add_sampling_point` or with Add sampling points on the Water
Systems page (Drinking water > Water Systems). Then import the file again.

An analyte the site does not have yet is added from the file's Analyte Code and Analyte
Name, and the preview says so. When the file carries MCL and DLR columns, OpenH2O stores
those limits as the file reports them, in that row's units, with the file's name and the
date of the import. The screens show the MCL from the lab's file beside each result and
do not compare a result with either limit.

### Drinking water: production by month

You can import a file of a water system's monthly production with the
`import_production` command or the import screen at `/drinking/production/import/`. The
Production page links to that screen. The file is a CSV file, and the screen takes up to
25 MB. OpenH2O tells the first two kinds of file below apart by their column headings.
For any other headings, you choose on the preview what each column holds.

| Layout | Recognized by |
|---|---|
| California's Electronic Annual Report (eAR) production export | The columns `PWSID`, `Year`, `Month`, `TypeCode` and `Quantity as in Units Reported` |
| A monthly log kept on Section 5 of the eAR template | A `Date/Month` column and at least one of the six source columns |
| A monthly log with its own column headings | Any other column headings |

**How OpenH2O reads an eAR production export**

- Each row is one month of one type of water.
- `TypeCode` is one of `GW`, `SW`, `Purchased`, `Sold`, `Recycled`, `NonPotable` and
  `NonPotableSold`, and any other code is a row error.
- `Units of Measure As Reported` is `G`, `MG`, `AF`, `CCF` or blank. A blank unit is a
  row error until you choose a unit for blank rows in the mapping step.
- When the export repeats a month and type of water, OpenH2O keeps the first row and
  reports how many it skipped.
- OpenH2O refuses a row for a month and type of water that already has figures on file
  for named facilities. Voided facility figures do not count. A file's figure is for the
  whole system, so saving it beside facility figures would count the same water twice.
  OpenH2O lists the row as a row error in the preview and when the file is imported, and
  saves the file's other rows. The error reads: "<type> for <month year> is already on
  file by facility (<names>). A figure from a file is for the whole system, so this one
  was not saved: it would count the same water twice."
- `PWSID` must match the site's first water system (lowest PWSID), the one the import screen checks. A second system's file loads with `import_production --pwsid`.

**How OpenH2O reads a log on the eAR template**

- `Date/Month` holds the twelve month names. OpenH2O skips any row whose `Date/Month` is
  not a full month name. The template's `Maximum Day`, `Annual Total` and `Percent
  Treated` rows are three such rows. Once you enter the report year, the preview names
  each skipped row.
- Each source has its own column: "Water Produced from Groundwater (Wells)", "...Surface
  Water", "Finished Water Purchased...", "Water Sold to Another PWS", "Non-potable..."
  and "Recycled".
- The "Total Amount of Potable Water" column is a total on the printed form, and OpenH2O
  does not read it.
- The log does not name the system, year or unit, so on the preview you enter the report
  year and choose one unit for the whole file. Gallons is the default.

**How OpenH2O reads a log with its own column headings**

On the preview you choose the column that holds the month. For each other column you
choose the type of water it holds. The month can be written `2024-01`, `1/2024` or
`January 2024`. A column of month names with no year also works. In that case you enter
the report year. You choose one unit for the whole file. This kind of log has no default
unit. The import takes one column for each type of water. When the log has a column for
each well, add the wells together into one column first.

When a file has a January figure and no other month of that type of water, OpenH2O
marks the January figure as one figure for the whole year. This applies to the eAR
export and to a log on the eAR template.

OpenH2O converts units with the same figures as the other imports: 325,851 gallons
per acre-foot, 1,000,000 gallons per MG and 748.05 gallons per CCF.

OpenH2O refuses a row for a month and type of water that already has figures on file for
named facilities. Voided facility figures do not count. A file's figure is for the whole
system, so saving it beside facility figures would count the same water twice. OpenH2O
lists the row as a row error in the preview and when the file is imported, and saves the
file's other rows.

One facility's figure entered by hand is enough for the file's figure for that month and
type to be refused. You enter it with + Enter water produced, purchased or sold on the
Production page. The file import itself does not write facility figures.

A month and type already on file as a whole-system figure is handled differently. The
file's row is skipped and counted as a duplicate, so importing the same file twice saves
nothing the second time. A month in a finalized water year is listed as an error.

A site can hold more than one water system (section 4 says when). On a site with two or
more, the import screen saves to the first system in PWSID order. `import_production`
needs `--pwsid` to name the system on such a site. The command stops without it, with
"This deployment carries N water system(s); pass --pwsid to say which one." `--pwsid` is
optional on a site with one system, and the command uses the site's system. A PWSID the
site does not hold stops the command with "No water system with PWSID ...".

For a file in the eAR layout, `--unit-for-blank` sets the unit for rows with a blank
unit. For a monthly log, `--operator-year` sets the report year. For a log with its own
column headings, `--column` names what each column holds. `--operator-unit` sets the
unit for the whole file. In these commands, replace `XX1234567` with your system's
PWSID.

```bash
docker compose cp ear-2024-production.csv web:/tmp/
docker compose exec web python manage.py import_production /tmp/ear-2024-production.csv \
  --pwsid XX1234567 --dry-run
docker compose exec web python manage.py import_production /tmp/ear-2024-production.csv --pwsid XX1234567
```

```bash
docker compose cp production-log.csv web:/tmp/
docker compose exec web python manage.py import_production /tmp/production-log.csv \
  --column month=Month --column groundwater="All wells (gallons)" --operator-unit G --dry-run
```

### Drinking water: the sampling schedule

You can import the state's sampling schedule with the `import_schedule` command or the
import screen at `/drinking/schedule/import/`. The Schedule page links to that screen
with **Import the state's schedule**. The import reads the Last and Next Sample Report
from California's Division of Drinking Water. Save the report as a CSV file.

Each row names a sampling point by its PS Code. Add the sampling points before the
import. OpenH2O looks for each row's analyte by its code and then by its name. When no
analyte on the site has the row's code or name, OpenH2O shows the analyte's name under
**What is sampled** on the Schedule page.

`FREQ MONTHS` sets the frequency. OpenH2O saves 1, 3, 12, 36, 72, 108 and 120 months as
Monthly, Quarterly, Annual, Every 3 years, Every 6 years, Every 9 years and Every 10
years. OpenH2O saves any other number as Other. A new schedule row then gives the months
in its notes. The state gives the next due date as a month only. OpenH2O keeps it as a
month.

You can import a newer file over an older one. When a schedule row has the sampling
point and analyte of a row in the file, OpenH2O changes only that schedule row's
frequency, Last done and Next due. The preview lists each change before anything is
saved. A new schedule row gets the file's GROUP as its group and the file's NOTES in
its notes. A changed
schedule row keeps its own notes. A schedule row the newer file leaves out stays on the
schedule. With `--dry-run` the command lists the same changes and saves nothing.

```bash
docker compose cp sample-schedule.csv web:/tmp/
docker compose exec web python manage.py import_schedule /tmp/sample-schedule.csv --dry-run
docker compose exec web python manage.py import_schedule /tmp/sample-schedule.csv
```

---

## 4. Filling in from public sources

### From a boundary

The basin and parcel downloads cover California only. When a site has a boundary,
`auto_populate` downloads four kinds of record for that area from public services:
basins, parcels, streams and monitoring stations. The Setup Wizard's Populate page runs
the same downloads.

The `parcels` step saves every parcel that overlaps the boundary and has a parcel number
and an outline. `--parcel-list` limits the step to the parcels in your CSV file. OpenH2O
reads the numbers from the column headed APN or Parcel number. Write each number as the
whole APN, with or without its dashes. In place of `My Basin`, give the boundary's name.

```bash
# Every parcel that overlaps the boundary
docker compose exec web python manage.py auto_populate --boundary "My Basin" --dry-run
docker compose exec web python manage.py auto_populate --boundary "My Basin"
# Or only the parcels on your list
docker compose cp parcels.csv web:/tmp/
docker compose exec web python manage.py auto_populate --boundary "My Basin" --parcel-list /tmp/parcels.csv --dry-run
docker compose exec web python manage.py auto_populate --boundary "My Basin" --parcel-list /tmp/parcels.csv
```

| Step | Source | What it adds |
|---|---|---|
| `basins` | The California Department of Water Resources' Bulletin 118 groundwater basins | One zone per subbasin |
| `parcels` | The California Department of Water Resources' parcel map | A use area and its acreage for each Assessor Parcel Number (APN) |
| `flowlines` | USGS 3DHP | Streams and canals |
| `stations` | USGS, CDEC, DWR, CIMIS and NOAA | Monitoring stations |

The `stations` step reads from:

- USGS;
- the California Data Exchange Center (CDEC);
- DWR's Water Data Library and SGMA Portal;
- the California Irrigation Management Information System (CIMIS), when its key is set;
- NOAA, when its key is set.

To run some of the steps, list them with commas: `--steps basins,parcels`. If DWR's
parcel map stops responding partway, run the same command again. If the stream
download stops partway, its failure message names the last OBJECTID it saved. Run
`auto_populate --steps flowlines --resume-from` with that OBJECTID.

### From a PWSID, for a drinking-water system

Every public water system has a PWSID, its identification number in EPA's records, in a
form such as `CA1010001`; OpenH2O accepts any form EPA lists, tribal and territory IDs
included. Enter the PWSID on the Add a water system page (`/drinking/onboard/`), or run
`add_water_system PWSID`, and OpenH2O looks it up in EPA's Envirofacts records.

- The page opens with a summary of what confirming saves, headed Not saved yet. It then
  shows the facilities that would be left out, if any, then the system's record (name,
  status, system type, owner type, primary source, county served, mailing address, and
  EPA's population and connection totals), notes on the record, and the facilities to be
  saved. It saves the system and its facilities when you confirm.
- `add_water_system` saves the system and its facilities as soon as it runs. A run with
  `--dry-run` prints EPA's record and what would be saved, and leaves the site's water
  systems and facilities as they were.
- A site keeps the records of one water system. Once a site holds a water system, the
  Add a water system page and `add_water_system` refuse any other PWSID. A site can
  still hold more than one system: when an administrator adds one at `/admin/` under
  Water systems, or when `seed_merced_drinking` is run on a site that already holds a
  system.
- A PWSID other than the system or systems already on the site is refused before any
  lookup: "This site keeps the records of one water system, <name> (<PWSID>). OpenH2O
  did not look up <PWSID> or save anything." Both PWSIDs pass on a site with two
  systems, and any other is refused. A site with no water system takes any PWSID.
- A PWSID that EPA does not list gives "EPA's Envirofacts does not list a water system
  with the PWSID ...". Check the PWSID against the regulator's listing.
- The message reads "OpenH2O could not get the record ... from EPA's Envirofacts
  service" when EPA's service does not answer. The PWSID may still be correct, so try
  again in a few minutes.
- A facility with no state facility ID is left out, because OpenH2O cannot build its PS
  Code. The review and the command list each one.
- Looking up the site's own PWSID again is a refresh. The review and the dry run say the
  system is already on the site. Confirming updates the system and its facilities from
  EPA's record. The command prints "OpenH2O updated <name> (<PWSID>) from EPA's record."
- OpenH2O keeps a copy of each EPA table it reads for each PWSID: the system, its
  facilities and its geographic area. A lookup reads the copy until it is 31 whole days
  old, and the first lookup after that replaces it from EPA's service.
- Confirming reads the same copy the review read, unless the copy turned 31 whole days
  old in between; then OpenH2O fetches it again from EPA. The copy's age is OpenH2O's
  and says nothing about how often EPA updates its own records.

Then add the sampling points. The `add_sampling_point` command adds one sampling point
to a facility. You can also add points one at a time on the Sampling points page. The
Add sampling points link on the Water Systems page opens it. For a California water
system, give the facility ID and the point number. OpenH2O builds the PS Code from the
PWSID, the facility ID and the point number. For a system outside California, give the
point's code with `--ps-code` exactly as it appears in the lab results file. In these
commands, replace `XX1234567` with your system's PWSID and `010` with one of its
facility IDs.

```bash
docker compose exec web python manage.py add_water_system XX1234567 --dry-run
docker compose exec web python manage.py add_water_system XX1234567
docker compose exec web python manage.py add_sampling_point --facility 010 --point-number 001 --type source
```

---

## 5. Zones and water accounts

To make zones from a map file, use Import zones on the Zones page (`/map/zones/import/`)
or the `import_zones` command. To assign each use area to the zone of a chosen type that
holds most of its area, use Assign use areas to zones on the Zones page
(`/map/zones/assign/`) or `assign_zones`. To import water accounts and assign their use
areas, use Import accounts on the Accounts page (`/accounting/accounts/import/`) or
`import_accounts`. The CSV file gives each use area's parcel number and account number,
with the name of each new account. Each new account takes the account type chosen on the
preview or given with `--account-type`.

```bash
docker compose cp management-areas.geojson web:/tmp/
docker compose exec web python manage.py import_zones /tmp/management-areas.geojson \
  --name-column NAME --zone-type management_area --dry-run
docker compose exec web python manage.py assign_zones --zone-type management_area --dry-run
docker compose cp accounts.csv web:/tmp/
docker compose exec web python manage.py import_accounts /tmp/accounts.csv --account-type farm_unit --dry-run
```

---

## 6. What is entered by hand

Each of these records has its own page for entering it by hand; water rights and the
sampling schedule can also be imported from the state's lists, the eWRIMS list with
`import_water_rights` or the import screen at `/surface/rights/import/`, and the Last
and Next Sample Report with `import_schedule` or the screen at
`/drinking/schedule/import/`.

- Water rights, when you do not have the eWRIMS list: `/surface/rights/add/`
- Measuring devices on a point of diversion: from the point's page
- Allocations: `/accounting/allocations/create/`
- Water system facilities that the PWSID lookup did not add: `/drinking/facilities/add/`
- Sampling points: Add sampling points on the Water Systems page (Drinking water > Water Systems) or `add_sampling_point`
- The sampling schedule, when you do not have the state's file: `/drinking/schedule/add/`

Enter a water level, or a visit without a measurement and its reason, on the well's
page under Add a water level. Enter a reading at a station the organization measures
itself, such as a staff gauge, on the station's page under Add a reading. Add the
station first on Add monitoring station (`/datasync/stations/add/`) with the data
source Entered by hand. Readings at a station of a public source, such as CDEC, USGS,
NOAA or DWR, come only from that source, so the station's page has no Add a reading
form.

---

## 7. Order of imports

1. Load the reference lists with `seed_data`. To explore first, load
   [the demonstration data](#1-the-demonstration-data) and remove it before the next
   step. Set the organization's name with `set_organization` or at `/admin/` under
   Core > Site configs.
2. Set a boundary in [the Setup Wizard](#2-the-setup-wizard). On Populate, keep the
   downloads you need and choose every parcel or only those on your list. Without a
   browser, load the boundary with `import_boundary` and run
   [`auto_populate`](#from-a-boundary). Then switch on the stations you want, or run
   `activate_stations`.
3. Import [the use areas](#use-areas-the-import-use-areas-screen-or-import_parcels) the
   wizard did not save, then [the zones](#5-zones-and-water-accounts), and assign the use
   areas to them.
4. Import [the wells](#wells-import_wells) and
   [their water levels](#water-levels-the-import-water-levels-screen).
5. Import [the water rights](#water-rights-the-water-rights-import-screen), then
   [the points of diversion, storage ponds and recharge sites](#wells-points-of-diversion-storage-ponds-and-recharge-sites-the-import-screen).
   Then run `import_parcels` again with the headgate column.
6. For a drinking-water system, add
   [the system and its sampling points](#from-a-pwsid-for-a-drinking-water-system), then
   import [lab results](#drinking-water-lab-sample-results) and
   [production](#drinking-water-production-by-month).
7. Import [the water accounts](#5-zones-and-water-accounts).
8. Set the water year's first month on the Delivery Settings page, and create the water
   years and the allocations. Then import
   [ledger history](#ledger-entries-import_ledger_csv-or-the-upload-csv-page) and
   [diversion records](#diversion-records-the-diversion-import-screen-and-import_diversion_records).
9. Connect the live data sources and set up the update schedule, as
   [DEPLOY.md](../DEPLOY.md) describes.
