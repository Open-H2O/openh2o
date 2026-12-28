# Merced demonstration data

This folder holds three kinds of material: frozen copies of the published records the
Merced demonstration is built on (the Merced Subbasin outline, 5,658 flowlines, 335
monitoring stations, 30,951 daily readings, 43 domestic wells and the OpenET field
figures); the hand-made selection files that the seeds turn into invented water records;
and, in subfolders, the QGIS pickers and the City of Merced's published drinking-water records.

## Usage

```bash
python manage.py seed_merced_base   # idempotent; updates in place on re-run
```

This command loads the boundary only; it is the third step of
`load_demonstration`, which loads the whole demonstration. `remove_demonstration`
takes the demonstration off a site again.

## The boundary

| Boundary | What it is | Area |
|----------|-----------|------|
| **Merced Subbasin** | DWR Bulletin 118 basin **5-022.04** ("SAN JOAQUIN VALLEY - MERCED") | 800.9 sq mi (512,606 ac) |

## Data sources and provenance

### `lower_merced_subbasin.geojson`

- **Source:** The Department of Water Resources' Bulletin 118 groundwater basins layer, B118
  FeatureServer (`gis.water.ca.gov/.../i08_B118_CA_GroundwaterBasins`,
  layer 0), filtered to `Basin_Subbasin_Number = '5-022.04'`, reprojected
  to EPSG:4326. This is the same FeatureServer the platform's own
  `auto_populate --steps basins` loader queries.
- **Geometry:** full-resolution MultiPolygon (8,446 vertices).
- **Area note:** the authoritative B118 statutory area is **800.9 sq mi /
  512,606 acres**. The Merced Subbasin GSP cites a smaller ~767 sq mi /
  ~491,000-acre *managed* area; the two differ because the GSP's plan area and the
  Bulletin 118 basin outline are different areas.

## Rivers, canals, and stations

The boundary file holds the subbasin's outline, with its basin number, name and area,
and no rivers, canals or monitoring stations. `load_demonstration` loads the flowlines
and stations from the frozen `flowlines.json` and `stations.json`. Create the boundary
and then fetch its flowlines and stations with `auto_populate` to load them live
instead:

```bash
python manage.py seed_merced_base
python manage.py auto_populate --boundary "Merced Subbasin" --steps flowlines,stations
```

### `flowlines.json`: the frozen flowlines

The rest of the `seed_merced` sequence reads committed files in this directory. With the flowlines frozen
here, CI seeds the demonstration without calling USGS 3DHP and DWR ArcGIS on
every push. Do not delete it as stale cached data.

| | |
|---|---|
| **Frozen** | 2026-07-31 |
| **Rows** | 5,658 flowlines, all in the Merced Subbasin |
| **Feature types** | Canal 2,365 · Channel Line 2,028 · Waterbody Connector 1,187 · Surface Connector 41 · Hydro Unenforced Connector 37 |
| **Size** | 7.2 MB on disk (~2.2 MB of repository weight after git compresses it) |
| **Used by** | `.github/workflows/clean-install.yml` job `demo-identity-guard`, and any offline rebuild |

The boundary is referenced by **natural key** (`["Merced Subbasin"]`), not by
primary key, because primary keys differ between sites.
`geography.BoundaryManager.get_by_natural_key` is what resolves it back.

Regenerate it (needs network, and a database that has already run
`auto_populate`):

```bash
python manage.py seed_merced_base
python manage.py auto_populate --boundary "Merced Subbasin" --steps flowlines,stations
python manage.py dumpdata geography.Flowline --indent 2 --natural-foreign \
  > data/merced/flowlines.json
```

Load it (the boundary must exist first; `seed_merced_base` creates it):

```bash
python manage.py loaddata data/merced/flowlines.json
```

### `stations.json`: the frozen monitoring stations

The monitoring stations `auto_populate` fetches are frozen here for the same
reason the flowlines are.

| | |
|---|---|
| **Frozen** | 2026-08-01 |
| **Rows** | 335 stations: 42 active, 293 inactive |
| **Per source** | `dwr_wdl` 100 (2 active) · `dwr_sgma` 95 (17) · `cdec` 55 (15) · `usgs` 54 (5) · `noaa` 16 (3) · `cimis` 15 (0) |
| **Size** | 106 kB on disk |
| **Used by** | `scripts/rebuild-golden.sh`, and any offline rebuild |
| **Gate** | `data/demo/expected_shape.json` pins `datasync.MonitoredStation` to 335 at tolerance 0 |

Records are keyed by the natural pair **(`source` code,
`external_station_id`)**, never by primary key. `DataSource` has no natural-key
manager (only `geography.Boundary` defines one), so a plain `loaddata` fixture
would bake `data_source_id` integers that differ between sites and silently
attach stations to the wrong source. `load_station_fixture` resolves the codes,
and refuses before writing anything if one is unknown. It never creates a
`DataSource`: `seed_data_sources` owns that table.

`dump_station_fixture` leaves out any generated-at stamp, host name, git hash and
primary key, keeps the list flat and sorts each station's `parameters`, so run again on
an unchanged database it writes the same bytes. A git diff of `stations.json` therefore
shows only real changes: a station added or removed, or a change to its `station_name`,
`lat`, `lon`, `is_active`, `parameters`, `last_data_at`, `usgs_site_id`,
`wqx_monitoring_location_id` or `notes`.

### `last_data_at` is stored

Each active station carries the time its source last published, as an ISO-8601
UTC string. All 42 do:

| Source | Active | Newest published reading |
|---|---|---|
| `cdec` | 15 | 2026-08-01 |
| `dwr_sgma` | 17 | 2026-03-23 |
| `usgs` | 5 | 2026-08-01 |
| `noaa` | 3 | 2026-07-27 |
| `dwr_wdl` | 2 | 2025-03-07 |

The monitoring page compares each station's stored `last_data_at` with the current time
when the page loads. It uses an interval set per source in `datasync/freshness.py`: 120
days for `dwr_sgma` and `dwr_wdl`, 45 days for `openet`, 36 to 72 hours for `cdec`,
`cnrfc`, `usgs`, `cimis` and `noaa`, and 24 hours for any other source. A station reads
"Up to date" while its newest reading is at most 1.5 times its interval old, "Slightly
behind" up to 4 times, and "Dormant" beyond that or with no `last_data_at`, so the same
stored date moves from one label to the next as days pass: a 2026-03-23 SGMA reading
counts as up to date until 2026-09-19 and slightly behind until 2027-07-16.

Regenerate it (read-only; needs a database that already holds the stations):

```bash
python manage.py dump_station_fixture         # -> data/merced/stations.json
```

Load it (the data sources must exist first; `seed_data` creates them):

```bash
python manage.py load_station_fixture
```

The stations' readings are frozen too, in `readings.json`: 30,951 daily readings
of 41 stations, 2024-10-01 to 2026-08-01, loaded by `load_reading_fixture` and
written by `dump_reading_fixture`.

### `domestic_wells.json`: the domestic wells

The 43 domestic wells, taken from DWR's index of well completion reports. Each point is the center of the well's section, and the well itself can be anywhere in that section.

| Retrieved | Rows | Source | Used by |
|---|---|---|---|
| 2026-12-28 | 43 wells | [DWR Well Completion Reports](https://data.cnra.ca.gov/dataset/well-completion-reports), public domain | `seed_merced_domestic_wells` |

`fetch_merced_domestic_wells` keeps a well from DWR's Merced County records when:

- it is a new domestic well that DWR located at its section's center, inside the subbasin;
- it was finished in 2000 or later;
- depth, screen top, screen bottom and casing diameter are all given, with the screen within the depth and the casing 4 to 16 inches;
- no destruction report for a domestic or unknown-use well in the section is undated or dated that day or later.

In each section it keeps the well finished most recently.

The file leaves out, for privacy, the index's street addresses, parcel numbers, owners' own names for their wells, permit numbers, driller names and remarks, and every well located more exactly than its section, because that point can be a home.

Load the file. It does not need the network and can be run by itself on a site that already holds the demonstration, without loading it again:

```
python manage.py seed_merced_domestic_wells
```

Rebuild the file. It needs the network, no build step runs it, and a later run can choose other wells if DWR's index has changed:

```
python manage.py fetch_merced_domestic_wells
```

## OpenET's field list (`openet_fields.json`)

| | |
|---|---|
| **What** | The OpenET fields that overlap the demonstration's 76 use areas: each field's number, acres and outline, each use area's acres inside each field, and each field's monthly crop ET and rain as OpenET's field list sent them |
| **Measured** | 78 fields, 84 overlaps, 1,872 field-months (78 fields × 24 months, October 2024 to September 2026) |
| **Figures** | Crop ET is OpenET's ensemble; rain is gridMET's, as OpenET's field list sends it. Both in millimeters, exactly as sent |
| **Source** | OpenET (https://etdata.org): the outlines, crop ET and rain are OpenET's data |
| **Received** | 2026-11-14, from OpenET's field list (https://etdata.org) |
| **Used by** | `load_openet_fields_fixture`, and therefore `scripts/rebuild-golden.sh` |

Each use area keeps its own outline. Its crop ET for a month is each overlapping
field's crop ET over that field's acres inside the use area, added up. Rain is
figured field by field the same way. Land in a use area that lies outside every OpenET
field adds nothing to its crop ET or rain. In this file, 69 use areas overlap one field,
6 overlap two and one overlaps three.

Every field has crop ET and rain for all 24 months, each figure as OpenET's field list
sent it. OpenH2O did not fill in any of them.
OpenET may revise a month for about 120 days after it ends; the figures here are the
ones it had on the received day.

Each field's outline is OpenET's, as its field list sent it (GeoJSON, longitude
and latitude to six decimals). OpenET's terms ask that OpenET be named as the source
"in all instances" its data is shown or shared: anything that shows or passes on
these outlines names OpenET (https://etdata.org) as the source. The demonstration's
map draws them as a layer that is off until a person turns it on, with OpenET named
on the map while it shows. Each field's acres, and its acres inside each use area,
were measured from these outlines in California Albers (EPSG 3310) after any crossed
edge was repaired. The loader stores each outline as the field's geometry and keeps
the overlaps as this file states them; it does not work them out again.

Rows are keyed by `parcel_number` and OpenET's `field_id`, never by primary key,
because primary keys differ between sites.

Each field row and each month row in `openet_fields.json` carries `received_on`, the day
OpenET's field list sent that outline or that month's figures, repeated once for the whole file in `meta.received`. A figure received within 120
days of its month's last day is labelled Provisional, and a later one Final.
`load_openet_fields_fixture` writes nothing if a field or month has no received day, a
month was received on or before its last day, a month value is not a month, a month or
overlap names a field the file does not list, or an overlap names a use area the
database lacks.

Load it (the use areas must exist first; `seed_merced` creates them):

```bash
python manage.py load_openet_fields_fixture
```

## Other committed files

Three more committed files go into the build.

| File | What it holds | Read by |
|---|---|---|
| `openet_fields_whole_area.json.gz` | 8,766 OpenET fields inside or crossing the Merced Subbasin boundary that have no share in any use area. Each has `field_id`, `area_acres`, `received_on`, `whole_area_only` true and an outline. The file also holds 210,384 field months (October 2024 to September 2026) of `et_mm` and `pr_mm` as OpenET's field list sent them, all received 2026-12-01. Its `shares` list is empty. Nothing committed writes the file, which is 3,631,375 bytes gzipped. | `load_openet_fields_fixture --fixture`, called from `core/demonstration.py` line 99 right after `openet_fields.json`. It feeds the Map page's crop ET layer only, never a use area's figure. The database holds 8,844 fields (78 from `openet_fields.json` plus these 8,766) and 212,256 field months after the load. |
| `selected_river_ag_parcels.geojson` | 2 Merced County assessor parcels: "Merced River Ag Parcel 1" (APN 047080008, 79.8 acres) and "Merced River Ag Parcel 2" (APN 047080011, 133.2 acres). Each is `served_by` `MER-POD-009` with `feeds_via` "Merced River". They were hand-picked from the git-ignored `merced_ag_parcels.geojson`, and no committed script writes this file. | `seed_merced_parcels_from_selection`, which makes use areas `MER-APN-075` and `MER-APN-076`, and `seed_merced_basins_from_selection`, which makes the two Flood-MAR sites. `scripts/export_merced_native.py` and `scripts/benchmarks/gee_eecu_bench.py` also read it. |
| `merced_gsas.geojson` | 3 outlines from the SGMA boundary service's `i03_Groundwater_Sustainability_Agencies` layer for basin 5-022.04, geometry unaltered. The names "Halvern Valley GSA", "Halvern Irrigation-Urban GSA" and "Verdano Island Water District GSA" are fictional, `GSA_ID` 9001, 9002 and 9003 are placeholders, and `GSA_URL` is blank. Refresh only the geometry and keep the fictional names when the service changes, because a plain re-fetch brings back the real agencies' names. | `seed_merced_gsas`, which writes three `management_area` zones and updates them by name, and `scripts/export_merced_native.py`. |
