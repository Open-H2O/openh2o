# Merced Demonstration Data

Boundary and reference data for the Merced demonstration.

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
| **Merced Subbasin** | DWR Bulletin 118 basin **5-022.04** ("San Joaquin Valley – Merced") | 800.9 sq mi (512,606 ac) |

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
  Bulletin 118 basin outline are different areas, and neither figure is a mistake.

## Rivers, canals, and stations

The boundary file holds the subbasin's outline, with its basin number, name and area,
and no rivers, canals or monitoring stations. Real flowlines and
monitoring stations are populated by driving the platform's own loaders
against it (3DHP rivers/canals + station discovery):

```bash
python manage.py seed_merced_base
python manage.py auto_populate --boundary "Merced Subbasin" --steps flowlines,stations
```

Merced Irrigation District's fine canal laterals are only partially present
in USGS 3DHP; the main canals and natural rivers are. MID's full GIS would
need a data request to Merced Irrigation District, which is out of scope for the base layer.

### `flowlines.json`: the frozen flowlines

`auto_populate` is the only networked step in the `seed_merced` sequence; every
other step reads committed files in this directory. With the flowlines frozen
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

The file has no generated-at timestamp, hostname or git hash. Re-running
the dump against an unchanged database produces a byte-identical file, so
`git diff` is an honest answer to "have the stations moved?"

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

Four-month-old readings count as fresh for the 17 SGMA stations, because
`freshness.py` records their expected cadence as 120 days. Without a stored
`last_data_at` they read as dormant.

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

## OpenET's field list (`openet_fields.json`)

| | |
|---|---|
| **What** | The OpenET fields that overlap the demonstration's 76 use areas: each field's number, acres and outline, each use area's acres inside each field, and each field's monthly crop ET and rain as OpenET's field list sent them |
| **Measured** | 78 fields, 84 overlaps, 1,872 field-months (78 fields × 24 months, October 2024 to September 2026) |
| **Figures** | Crop ET is OpenET's ensemble; rain is gridMET's, as OpenET's field list sends it. Both in millimetres, exactly as sent |
| **Source** | OpenET (https://etdata.org): the outlines, crop ET and rain are OpenET's data |
| **Received** | 2026-11-14 (Pacific), from OpenET's field list (https://etdata.org) |
| **Used by** | `load_openet_fields_fixture`, and therefore `scripts/rebuild-golden.sh` |

Each use area keeps its own outline. Its crop use for a month is each overlapping
field's crop ET over that field's acres inside the use area, added up. Rain is
figured field by field the same way. Land in a use area that lies outside every OpenET
field adds nothing to its crop use or rain. In this file, 69 use areas overlap one field,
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

The file has no time of its own: no generated-at stamp, host name or git hash.
The received day belongs to the data. The loader refuses a field or month without a
received day, a month received before it ended, and a use area this database does
not have, and writes nothing.

Load it (the use areas must exist first; `seed_merced` creates them):

```bash
python manage.py load_openet_fields_fixture
```
