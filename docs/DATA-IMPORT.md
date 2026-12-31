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
preview, and OpenH2O saves nothing until you confirm. Of the import screens, only the Use Ledger's Upload CSV page saves at once: new entries
are saved as soon as you upload the file unless Dry run is ticked, and changed amounts
wait for the box.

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

`import_boundary` updates the boundary of the same name at once, or leaves it alone when
nothing differs; it does not keep the old outline, so keep the old file.

---

## 3. File imports

The import screens take a file in two steps: the preview, then Import. OpenH2O keeps
the uploaded file on the server between the preview and Import, so a file can be up
to 25 MB with any number of rows. Import runs in a background process, and the screen
shows the result when it finishes. OpenH2O keeps an upload for a day; after that,
upload the file again. OpenH2O deletes the stored file once Import finishes, whether
or not it succeeds.

### When you import a file again

"On file" means already saved in OpenH2O. OpenH2O compares each file row with the
records on file, not with your last file, and saves changed figures only when you accept
them. The sampling schedule and `import_boundary` are the exceptions. `import_schedule`
and `import_boundary` save every change at once. The schedule screen lists the changes
on its preview, then saves them all when you select Import.

An accepted change to a ledger entry, diversion record, production figure, lab result,
water level or flood recharge estimate is a correction. A new record takes the old one's
place, and the old one stays on file marked as replaced. Other records are updated, and
their change history keeps the old value. A boundary does not have a change history.

| What OpenH2O finds | What it does | Saved |
|---|---|---|
| New: not on file | Saves it | Yes |
| Unchanged: on file, same values | Nothing | — |
| Repeated: same as an earlier row of this file | Skips it\* | No |
| Changed: on file with another figure | Lists it | If accepted |
| Kept: the site's figure stands | Lists it with a reason | Never |
| Finalized: would change a finalized water year | Lists it | Never |
| Unclear: cannot tell which record, or two rows disagree about one | Lists it | No |
| Error: unreadable, or names a place or system not on file | Lists it | No |

\* Diversion rows for one month (added together, equal rows included), outlines sharing
a parcel number or zone name (joined), and repeated point or recharge site names
(errors) are not skipped.

Notes give OpenH2O's remarks on rows: a value left out, a sign reversed, a row taken as
a new well, a new link from a use area to a point, a new analyte.

#### Accept the changes

Check the box below the changes before you select Import, or the screen's own import
button. Only new records are saved if you leave it unchecked, and you upload the file
again to accept the changes later. The schedule and zone screens have no box.

Upload CSV is the only screen that saves before a preview. Clear Dry run on the Use
Ledger's Upload CSV page and upload the file. The new entries are saved and the changed
amounts are listed with the box. Check it and select Save changed figures.

Add `--accept-changes` when you run a command. It saves whatever differs when it runs,
so use the same file soon after the `--dry-run`.

**A file never overwrites these,** even with changes accepted:
- a voided or replaced figure that the file repeats
- ledger, diversion, production, lab, water level and flood recharge estimate figures a
  person corrected or edited on the site
- ledger entries OpenH2O works out itself
- use area and zone outlines
- rows in a finalized water year

A blank cell never clears a value. Other figures are not protected, and a file can list
them as changes. One is a figure typed by hand and never corrected. Another is a value a
person edited on a well, use area, account, water right, point or recharge site, when an
older file has the earlier value. Read the list before accepting.

#### Bring back a voided figure or undo a change

A file never brings a voided figure back. Enter it again on its page; for a lab result,
a host administrator adds it on the administration site. A file row with another figure
than the voided one is imported after you void a wrong figure. Use Correct this record
to undo a change you accepted by mistake. Importing an old file will not undo it.
Correct this record cannot take off a lab detail, such as a method or a date, that a
fuller file added. Edit a well, use area, account, water right or point on its page. A
host administrator changes the location of a well, point or recharge site, and a
recharge site's other imported values, on the administration site.

#### Rows in a finalized water year

A row that matches a record on file is unchanged. A file that repeats finalized months
can therefore be imported every month.

#### Records the file does not have

Ledger, diversion, production, lab and water level imports list records on file that no
row matches; the flood recharge import lists estimates on file, dated between a record's
first and last estimates in the file, that the file does not have. They list only
records between the file's first and last dates, at the file's places and of its kinds.
OpenH2O leaves these records as they are. Places the file leaves out report nothing
missing, and so do lists such as wells or use areas. The schedule import lists every
schedule row the file lacks. A text report shows the first 50 of each list; `--json`
shows all.

#### Run a command

Every `import_` command takes `--dry-run` and `--json`. All but `import_zones`,
`import_schedule` and `import_boundary` take `--accept-changes`. A dry run ends with the
code the real run would, unless the database refuses a row at saving.

| Exit code | Meaning |
|---|---|
| 0 | Every row is on file or was left as it is. Kept and finalized rows were not saved: read those lists. A dry run of `import_schedule` or `import_boundary` ends with 0 even when the real run would change records: read `changed`. |
| 1 | Some rows had errors or were unclear, or the command failed. A real run saves the good rows. The exception is `import_parcels`: it saves nothing if an outline cannot be read, a use area cannot be saved or a headgate does not match a point. Changed figures may also wait: read the counts. |
| 3 | No row failed. Changed figures wait for `--accept-changes`. |

`--json` prints one object on standard output and nothing else there. `counts` gives the
number of rows of each kind; for flood recharge, it counts records, points, APNs and
estimates together. `new`, `repeated` and `unchanged` are counts only. Each other kind
has a list of its rows:
- `changed`, `kept`, `finalized` and `unclear`
- `refused`: the error rows
- `missing`: the records the file lacks
- `notes`: OpenH2O's remarks on rows

Each entry gives `rows` (row 1 is a CSV file's heading line, or the first outline or
point, or the first flood recharge record), `record`, `old`, `new` and `reason`; entries
in `notes` give only `rows` and `reason`. `rows` is empty in `missing` entries, in
`import_boundary` entries and for a use area that cannot be saved; `record` names the
record. The object has `import`, `file` and `error` when the whole file fails.

```json
{"import": "wells", "file": "wells.csv", "dry_run": true, "accept_changes": false,
 "counts": {"new": 0, "changed": 1, "changes_saved": 0, "unchanged": 0, "repeated": 0,
            "kept": 0, "finalized": 0, "unclear": 0, "refused": 0, "missing": 0},
 "changed": [{"rows": [2], "record": "Well 12", "old": {"depth_ft": "340"},
              "new": {"depth_ft": "345"}, "reason": null,
              "old_text": "depth 340 ft", "new_text": "depth 345 ft"}],
 "kept": [], "finalized": [], "unclear": [], "refused": [], "missing": [], "notes": []}
```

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
- **A parcel number already on file.** Another owner is listed when you choose an owner
  column, and saved only if you check the box. An outline whose area differs by over 0.1
  acre or 0.1 percent, whichever is larger, is listed and never saved, because water
  figures use the acres. Change Area (acres) on the use area's page if the file is
  right. A same-size outline elsewhere is not noticed. A voided use area keeps its
  number: its row is listed, not saved. See [When you import a file
  again](#when-you-import-a-file-again).
- The check for a number on file comes before the boundary test.
- A use area counts as inside the boundary when a point on its outline's surface lies
  inside the site's boundaries taken together. Every use area counts as inside on a site
  with no boundary.
- Features with no parcel number are left out and counted. So are features with a number
  over 50 characters, and features with no readable outline (a point, a line or
  unreadable coordinates). A number over 50 characters is never cut down.
- Import writes each new use area with status active and its owner. It reads and counts
  the file again first. 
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

`import_parcels` joins outlines that share an APN into one use area, checks every one
and adds the new ones. When a parcel number is already on file, another owner in the
`OWNER` column is listed and saved only with `--accept-changes`. An outline whose area
differs by over 0.1 acre or 0.1 percent, whichever is larger, is listed and never saved,
because water figures use the acres. Change Area (acres) on the use area's page if the
file is right. A same-size outline elsewhere is not noticed. A voided use area keeps its
number, so its row is listed and not saved. See [When you import a file
again](#when-you-import-a-file-again).

- A feature with no APN is counted as an error and skipped, and the rest of the file
  imports.
- An unreadable outline stops the run with nothing imported, and the message names the
  feature.
- Use areas that cannot be saved also stop the run, and the message names each one
  refused.

A dry run of `import_parcels` ends as the real run would, including use areas that
cannot be saved. Fix those rows first: while one remains, the real run saves nothing. The summary line reads "Imported N parcels"; each one is a
use area.

With a headgate column, `import_parcels` links each use area to its point of diversion.
Each value in the column must be the local name of a point already on the site. A
point's name works too. Import the points of diversion before you run the command with
this column. On a second run, the headgate column links new use areas and use areas already on file.
It leaves an existing link and its share alone. A link someone removed on the site is
listed, not made again, and a voided use area does not get a link.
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
| Well registration ID | `WELL_REG_ID` | `--reg-id-field` | The organization's own number for the well. The import uses it first to find the well on file, before the WCR number and the name. |
| WCR number | `wcr_number` | none | The number of the well's Well Completion Report (WCR) from DWR. It is a separate field from the registration ID, even when a file carries the same value in both. |
| Owner name | `owner_name` | none | |
| Depth (ft) | `depth_ft` | none | |
| Casing diameter (in) | `casing_diameter_in` | none | |
| Capacity (gpm) | `capacity_gpm` | none | |
| Year pumping began | `year_pumping_began` | none | |
| Well type | `well_type` | none | Matched to the name of a well type already on the site, with capital and small letters treated alike. When the file's well type is not one of the site's well types, the command imports the well without a type and reports a warning. |

The command ignores any column that is not in this table and names each one once in
its report. The rest of the file is imported. With `--dry-run`, the command lists
the columns it will read and the columns it will leave out. 

A row for a new well with no latitude and longitude is an error, but a well on file is
still compared on its other columns. A CSV file without any name, latitude or longitude
heading stops the command, which lists the headings it found.

The import looks for the well by registration ID, then WCR number, then name. A well
with the same name but another registration ID or WCR number is another well: the row
becomes a new well, with a note. The row is unclear if its WCR number is on file under
another registration ID, or if more than one well could match. A row without a name,
registration ID or WCR number matches the well within 1 meter; otherwise `import_wells`
makes a new well and the Import screen refuses it.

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

The Import screen and `import_infrastructure` find a well the way `import_wells` does.
They find a point of diversion, recharge site or storage pond by name, capital letters
aside, and list changed values. The first row is used, and the later row is an error,
when a point or site name appears twice in the file. A row may name a use area not
linked to the point on file. That use area is listed and not linked, because the link
divides the point's water; add it on the point's page.

A point of diversion that names a water right needs that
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

A water level row is unchanged when its well, date and depth or reason are on file. If
the row and the level on file both give a time of day and the times differ, the row is
another measurement and is saved. Another depth for one level on file is a changed
figure. It is unclear instead in two cases: the row gives a time and the level on file
has only a date, or OpenH2O cannot tie the row to one level.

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
| `APPLICATION_NUMBER` | yes | Becomes the right's ID. When a right is already on file, the import compares it with the cells the file fills, leaving out face values and rates in other units. A changed value is listed and saved only when accepted. |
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
headgate. The preview shows how many rows were combined. 

When the point, month and type are on file, the file's total for the month is compared
with the record, so a file holding part of a month gives a lower total, listed as a
changed figure. Do not accept it: a second file does not add to the first, so import one
file that holds the whole month. A row's whole month is left out and listed as an error
when its volume cannot be read, because the total would be short.

A row in a finalized water year is unchanged when it matches a record on file; any other
row in that year is listed and not saved. To change a record in a finalized year, an
administrator uses Correct this record on the record's page.

In the mapping step you also choose a measurement method and a data state. The method and data state chosen for a diversion file apply to its new records; a
changed record keeps its own. The measurement methods are:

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

### Flood diversions under section 1242.1: the Flood Diversions page and `import_flood_recharge`

OpenH2O keeps a record for each diversion of floodwater for groundwater recharge under
California Water Code section 1242.1. The section has the diverter file a notice, a
preliminary report and a final report with the State Water Board and any applicable
groundwater sustainability agency (GSA) for the basin. OpenH2O calls these the filings.

The Flood Diversions page is in the sidebar under Sources and monitoring, at
`/recharge/flood/`. Add flood diversion opens the entry page at `/recharge/flood/add/`.
Operators and Administrators can add and edit records; Viewers can read them.

A record needs only the diverter name, the waterbody and the date and time diversion
began. The record's page takes, once the record is saved:

- points of diversion
- parcels by assessor parcel number (APN)
- estimates of acre-feet diverted
- files: a map of the area under water, and the flood notice

Editing a record asks for a reason. A record is voided, not deleted.

Due dates show in the site's time zone. The Board counts a filing from the time it
receives the form.

| Filing | Due |
|---|---|
| Notice | No later than 48 hours after diversion begins, and 48 hours before it whenever feasible |
| Preliminary report (Initial on the Board's form) | 14 days after the day diversion began |
| Final report | 15 days after the day diversion ended; no date shows until the end time is entered |

The record's page, opened from its diverter name on the Flood Diversions page, shows
each filing as sent, due or past its due date, once for the Board and once for the GSA.
Mark a filing sent for that recipient, with the date and time, after you send it. Mark
the filing sent for the GSA once all GSAs have it, when there are several. Only the
Board's filings show when No GSA applies is checked.

Each filing has a Sheet link that opens a page to print. The sheet lists the record's
values under the section numbers of the Board's form: 1 to 7 for the notice, 1 to 14 for
the reports. It uses the latest estimate dated on or before the day it is opened. The
notice asks for the amount to be diverted and each report for the amount diverted, so
add a new estimate before you open each sheet. Copy the values onto the Board's form,
and check the section 14 self-certification statements that apply on a preliminary or
final report. The sheet prints only the map file's name: attach the map as a PDF or JPG
file. Attach the flood notice itself to each report, and to the notice if it has no
website. Write the date the GSA was notified in section 13 of a report by hand, because
the sheet shows it only after that filing is marked sent for the GSA. Sign the form and
send it to the Board and the GSA. OpenH2O does not submit reports to the state.

Section 1242.1 lets a diverter take floodflows for recharge without an appropriative
water right when its conditions are met. OpenH2O does not check whether a diversion
meets them.

The record does not credit a water account, does not add water to a basin recharge pool
and is not counted in the Recharge totals. Log a recharge event on the recharge site's
page if the GSA for the basin credits recharge.

Section 1242.1 applies only to diversions begun before January 1, 2029. OpenH2O keeps a
record that starts later, and the record's page says so.

#### Load flood diversions from a file

`import_flood_recharge` reads a JSON file holding one record, a list of records, or an
object with a `records` list. There is no import screen.

| Key | What to give |
|---|---|
| `diverter_name`, `waterbody`, `started_at` | Required. A second file matches the record on all three, so correct a wrong one on the record's page first; a file corrected alone adds a second record. A correction to capitals or extra spaces alone in a diverter name or waterbody is not listed or saved. |
| `started_at`, `ended_at` | A date and time, such as `2026-01-03T19:53`. It is read in the site's time zone unless it has an offset such as `-08:00`. A date without a time is an error. Times are kept to the minute. |
| `facility_name`, `county`, `notice_agency`, `flood_threshold`, `notice_method`, `notes` | Text, as on the entry page. Here `notes` is the record's own notes; the `notes` list in the command's results is separate. |
| `notice_link` | A web address. Anything else is an error in the record. |
| `max_inundated_acres` | The maximum area under water, in acres. |
| `gsas` | The GSAs, as text. It unchecks the No GSA applies box on a record that has it checked, once the change is accepted. |
| `no_applicable_gsa` | `true` or `false`. `true` clears the GSAs on file once the change is accepted. A record that gives both `gsas` and `true` here has an error. |
| `recharge_site` | The name of a recharge site on file. A name not on file is an error. |
| `points` | A list. Each item has `name`, `latitude` and `longitude` in decimal degrees. An item can also give `point_of_diversion`, the name of a point of diversion on file; a name not on file is an error. A new point that names one and leaves out the coordinates takes that point's coordinates, and also its name when `name` is left out. A second file matches points by name, so correct a wrong name on the record's page first. A correction to capitals or extra spaces alone in a point name is not listed or saved. A point without a `name` is matched through its point of diversion. Coordinates within 1 meter of those on file count as unchanged, and change history does not keep a point's old coordinates. A positive longitude is listed in the results' `notes`, also when it is a change waiting for `--accept-changes`. Longitudes west of 0 degrees are negative. |
| `parcels` | A list. Each item is an APN as text, or an object with `apn` and, optionally, `parcel`, the number of a parcel on file. A parcel not on file is an error. APNs are kept as written. An APN is linked to a parcel only when `parcel` names it. A second file matches parcels by APN, so correct a wrong APN on the record's page first. |
| `estimates` | A list. Each item has `as_of` (YYYY-MM-DD), `acre_feet` (the amount diverted to that date, more than zero) and an optional `note`. A second file matches estimates by date, so correct a wrong date on the record's page first. A changed amount is listed, and with `--accept-changes` it is saved as a correction that keeps the old one. |
| Sent times, files and any other key | Not read. The command names these keys in the results' `notes` list for each record. Enter sent times and add files on the record's page. |
| A key left blank or out | Never clears a value on file. |
| A key given twice in one object | Stops the whole file. The error names the key. |
| A bad point, APN or estimate | Only that item is left out. The record's other new parts are saved, changed values still wait for `--accept-changes`, and the command ends with exit code 1. |
| An error in the record's own values, such as its times or a recharge site not on file | Nothing of that record is saved. |
| A record, point or APN given by another one's old key while the file also gives that one's current key | Not saved, because it is unclear: the file may hold a real second one. Add it by hand: a record on the Flood Diversions page, a point or APN on the record's page. |
| A new record whose dates overlap a record on file with the same diverter and waterbody | Saved. The results' `notes` list names one such record. Check that the two are not one diversion. |

```json
{"records": [{
  "diverter_name": "Alder Farms",
  "waterbody": "Butte Creek",
  "county": "Butte",
  "started_at": "2026-01-03T19:53",
  "ended_at": "2026-01-10T01:00",
  "notice_agency": "Alder Flood Control District",
  "max_inundated_acres": 120.5,
  "gsas": "Alder Groundwater Sustainability Agency",
  "points": [{"name": "Pump 1", "latitude": 39.5, "longitude": -121.8}],
  "parcels": ["021-060-005-000"],
  "estimates": [{"as_of": "2026-01-04", "acre_feet": 40},
                {"as_of": "2026-01-10", "acre_feet": 210.25}]
}]}
```

Copy the file into the `web` container, try it with `--dry-run`, then import it:

```bash
docker compose cp flood.json web:/tmp/
docker compose exec web python manage.py import_flood_recharge /tmp/flood.json --dry-run
docker compose exec web python manage.py import_flood_recharge /tmp/flood.json
```

New records, points, APNs and estimates in a second file are saved at once; changed
values are listed and saved only with `--accept-changes`. Even with changes accepted,
the import does not save:

- a voided record
- a record given by a diverter name, waterbody or start time a person has since changed,
  with all its parts
- a point or APN a person removed, or one given by a name or number a person has since
  changed
- an estimate a person corrected
- an estimate with the same date and amount as one that was voided or replaced

Accepting an older file's changes can put back other values a person edited on the site,
so read the changes the dry run lists first. [When you import a file
again](#when-you-import-a-file-again) covers the rest.

### Ledger entries: `import_ledger_csv` or the Upload CSV page

To bring water use and supply history from an earlier system, import a CSV file of
ledger entries. The command and the Upload CSV page on the Use Ledger
(`/accounting/ledger/upload/`) read the same columns and check them the same way.
The page offers a template file to download. Upload CSV saves the new entries at once unless Dry run is ticked, and lists the changed
amounts with a box to check before Save changed figures.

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
so it refuses a file downloaded with a past As of date, because a row corrected or
voided since that date would be listed and not saved. Download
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

A ledger row is matched on use area, date, source type and, where both give one, water
type. The same amount is unchanged, and another amount is a changed figure. Two file
rows that differ only in description or transaction date are two entries, and both
count. Only a row equal in every column is a repeat. A row is unclear when two or more
entries on file could be the one it revises, or two file rows could revise one entry.
See [When you import a file again](#when-you-import-a-file-again).

A row in a finalized water year is unchanged when it matches a record on file; any other
row in that year is listed and not saved. To change an entry in a finalized year, an administrator corrects
it on the ledger page.

You create each water year on the Water Years page or with `create_water_year`. A water year starts on the first day of a month and ends on the last day of a month. Give each water year a name.

OpenH2O files each imported entry under the water year that contains its date. An entry
dated outside every water year on the site stays unfiled until someone creates a water
year that covers its date.

With the command, `--reporting-period` limits the import to one water year: give its
name exactly as the Water Years page shows it. With `--reporting-period`, a row outside the year given is an error, unless it falls in
a finalized water year. The command reads a comma-separated file unless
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

OpenH2O reads a lab file by its column headings. It compares each row with the results on file and lists the rows it does not save. These
rules apply to a lab file:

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
  Sample Date; a blank Analyte Name; a blank or
  unreadable Result; and a blank Result flagged as a non-detect with no reporting level.
- A row in a finalized water year is unchanged when it matches a record on file; any
  other row in that year is listed and not saved.
- **Same sample, analyte and value:** unchanged.
- **Same analysis date, another value:** a changed figure. A present or absent result is
  an error: void the old one, then import.
- **Second analysis:** another analysis date, unit, reporting level, method, laboratory
  or certificate on both sides, or another value without dates on both; saved beside the
  first.
- **Fuller file:** added details are a change if neither side has a date or nothing else
  differs. Do not accept it for a real second analysis.
- **Corrected result:** keeps its value and does not take details.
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
- **A month and type given twice:** when both rows give one figure, the first row is
  kept. Neither is saved when they give two figures: a row that matches the record on
  file is unchanged, and a row that differs from it is unclear.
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

A lone January figure is marked as the whole year's when neither the file nor the site
has another month of that year and type. This applies to the eAR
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

A production month and type on file as a whole-system figure with the same volume is
unchanged; another volume is a changed figure. A month is an error if it has figures by
facility or if its year has a whole-year figure. A month in a finalized year is listed
unless it matches.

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

OpenH2O loads the sampling schedule from the state's report. You can load it with the
`import_schedule` command or on the page `/drinking/schedule/import/`, which the button
**Import the state's schedule** on the Schedule page opens. Open the water system on
[Drinking Water Watch](https://sdwis.waterboards.ca.gov/PDWW/), choose New Format under
Monitoring Schedules, click Monitoring Schedules for All Sampling Points and press Excel
on the Last and Next Sample Report. The file loads as downloaded. Add the sampling
points first: each row names one by its PS Code, and OpenH2O skips a row whose PS Code
it does not have.

OpenH2O finds the analyte by its Analyte Number, then by its name. The Schedule shows
the analyte's name from the file when neither matches. OpenH2O saves a frequency of 1,
3, 12, 36, 72, 108 or 120 months as Monthly, Quarterly, Annual, or Every 3, 6, 9 or 10
years. It saves any other number as Other, with a note on a new row. Next due keeps the
month and year, with no day.

A newer file changes only the frequency, Last done and Next due of a row already on the
schedule. The row's notes and group stay. A blank date or a frequency of 0 leaves that
value as it is. A row the file does not have stays on the schedule. The page saves
nothing until you press Import. The command saves at once unless you give `--dry-run`,
which lists each change, counts the rows it would add and saves nothing.

Try a file first, then load it:

```bash
docker compose cp sample-schedule.xlsx web:/tmp/
docker compose exec web python manage.py import_schedule /tmp/sample-schedule.xlsx --dry-run
docker compose exec web python manage.py import_schedule /tmp/sample-schedule.xlsx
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

A zone on file with the same name and type is left as it is; another outline is only
listed. Another name, contact or email for a water account is listed and saved only when
accepted. A use area that is in another account is listed and not moved. A use area
someone removed from the account is not put back. See [When you import a file
again](#when-you-import-a-file-again).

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
- Flood diversions: `/recharge/flood/add/`. Sent times and files go on each record's
  page, because `import_flood_recharge` does not read them.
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
   Load flood diversions after this step, because their file can name recharge sites,
   points of diversion and parcels, and each of these must already be on file.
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
