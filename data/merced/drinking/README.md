<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Merced drinking-water demonstration data

Every file here is published public record, carried verbatim except where a
section below says otherwise. Nothing in this directory is synthesized,
estimated, or filled in. It is the source data for `seed_merced_drinking`, which
extends the Merced Subbasin demonstration with the drinking-water domain.

## The City of Merced

`CA2410009` (CITY OF MERCED) is a groundwater community water system serving
93,692 people (EPA Envirofacts), and all 21 of its sampled source wells fall
inside the same `lower_merced_subbasin.geojson` boundary the rest of the demo
uses.

## Files

| File | Source | Retrieved |
|---|---|---|
| `merced_lab_results_3yr.tab.gz` | DDW EDT Library, `SDWIS4.zip` → `SDWIS4.tab` (file dated 2026-06-11), rows for `CA2410009` only | 2026-07-27 |
| `envirofacts_water_system.json` | EPA Envirofacts `WATER_SYSTEM/PWSID/CA2410009` | 2026-07-27 |
| `envirofacts_facilities.json` | EPA Envirofacts `WATER_SYSTEM_FACILITY/PWSID/CA2410009` | 2026-07-27 |
| `envirofacts_geographic_area.json` | EPA Envirofacts `GEOGRAPHIC_AREA/PWSID/CA2410009` | 2026-07-27 |
| `sampling_points.json` | PS Codes and names from the lab file; coordinates and screen intervals from GAMA | 2026-07-27 |

Sources:

- DDW EDT Library: <https://www.waterboards.ca.gov/drinking_water/certlic/drinkingwater/EDTlibrary.html>
- EPA Envirofacts SDWIS REST: <https://data.epa.gov/efservice/>
- GAMA "Ground Water - Water Quality Results", *Division of Drinking Water
  (2020 - present)*: <https://data.ca.gov/dataset/ground-water-water-quality-results>

## The lab results

`merced_lab_results_3yr.tab.gz` is the state's own SDWIS4 export, unedited
except for two filters: rows whose Water System Number is `CA2410009`, and
sample dates within the three years ending on the file's last Merced sample.

Every row in this file reaches the database.

| | In this file | Loaded by the seed |
|---|---|---|
| Window | 2023-05-21 → 2026-05-21 (exactly three years) | |
| Results | 22,367 | 22,367 |
| Sample events | 334 by point and date | 559 by the platform's own key |
| Sampling points | 27 | 27 |
| Analytes | 159 distinct in the file | 159 carry a result, of 178 in the vocabulary |
| Non-detects | 21,615 | 21,615 |
| Detections | 752 | 752 |

**Sample events:** 334 collapses every sample taken at one point on one day into
a single event. The platform keys an event on point + date + time + sample type
(`drinking/importer.py`), so a point sampled twice in a day is two collections.
559 is the count under that rule.

**Analytes:** 159 is a property of this file; 178 is a property of the database.
`Analyte` is a shared vocabulary, not a per-file tally. `seed_drinking` seeds 33
federal analytes from EPA's NPDWR table, this file contributes 159, and 14 names
appear in both, so a database holding both reads 178, of which the 159 from
here are the ones carrying a result. Do not read 178 as a count of anything in
this directory.

A selection of the detections, not all of them (`NITRATE-NITRITE` is a separate
analyte with 32 more):

| Analyte | Detections | Range |
|---|---|---|
| Nitrate | 133 | 1.3 – 5.8 mg/L |
| Arsenic | 24 | 2 – 8.1 µg/L |
| Hexavalent chromium | 22 | 0.83 – 5 µg/L |
| Fluoride | 68 | 0.1 – 0.22 mg/L |

Re-importing a file must not double it, so the importer identifies a result by
the whole measurement (`drinking.importer._IDENTITY_FIELDS`: the value, the
reporting level, the unit, the method, the laboratory, the analysis date). Two
rows are one result only when they say the same thing in every respect. Loading
this file twice is a no-op; loading it once keeps all 22,367 rows. Where the
file carries two analyses of one sample, the platform shows both and picks
neither.

Because the file is the state's native layout, it also feeds the import screen
directly: `drinking.importer` parses it with no transformation, which is what
lets the seed create results through the same code path an operator uses.

## Sampling points

The 27 PS Codes in the lab file, all of which resolve to a real EPA facility.
`point_type` is assigned by the seed from the facility type the state's own file
reports:

| Facility type | Points | `point_type` |
|---|---|---|
| `WL` well | 21 | `source` |
| `TP` treatment plant | 1 | `entry_point` |
| `DS` distribution system | 5 | `distribution`, except the LCR tap (`tap`) |

Coordinates come from GAMA, which publishes a latitude and longitude per PS
Code. Screen intervals are carried for only 3 of the 21 wells. GAMA reports a
screen top of `0` for the rest, and those are left out. Well depth is `NaN`
throughout and is likewise left NULL.

## Personal contact details are stripped

EPA's `WATER_SYSTEM` record carries a named individual's name, email, phone and
fax. `drinking/models.py` maps the mailing address only. The committed files
leave out the contact fields: `admin_name`, `org_name`, `email_addr`,
`phone_number`, `phone_ext_number`, `alt_phone_number` and `fax_number`.
Leave them out of any new fetch too.
Everything else is byte-for-byte what EPA returned.
