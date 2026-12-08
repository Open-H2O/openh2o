# Merced parcel picker

This QGIS project is where a person picks the crop fields that become the
demonstration's use areas and tags each one with the diversion that serves it
(`served_by`), its `water_source` and its `well_group`. The 74 field outlines and their
`UniqueID`, `MAIN_CROP`, `COUNTY` and `ACRES` come from DWR's Statewide Crop Mapping,
2023 final (layer i15), clipped to the Merced Subbasin, with urban fields, fields with
no crop code and fields under 4,000 square meters dropped; the 2 river parcels that
bring the use areas to 76 are Merced County assessor parcels from the basin picker's
file `selected_river_ag_parcels.geojson`, not from this picker. The tags are one
person's judgment, and the seeds invent the rest: owners, water rights, MER-APN numbers
and wells.

## Workflow

1. **Build the picker** (re-run only to refresh the crop data):
   ```sh
   python fetch_crop_fields.py   # -> .gpkg
   sh build_picker_project.sh    # -> .qgz
   ```
2. **Pick fields**: open `merced_parcel_picker.qgz` in QGIS:
   - The **Crop fields** layer is on top, colored by crop class, semi-transparent
     over satellite. Canals (cyan) and diversion headgates (gold stars) are
     labeled for reference.
   - Toggle editing on the Crop fields layer (pencil icon), click a field, and
     in the form set:
     - **served_by**: which diversion headgate feeds this field
     - **water_source**: surface (canal only) / groundwater (well only) /
       conjunctive (both)
     - **well_group** (optional, groundwater fields): fields given the same id share one well
   - Tag every field a diversion serves. Leave the rest blank.
   - **Save** (toggle editing off → Save).
3. **Run `extract_selection.py`.** It extracts the tagged fields to
   `../selected_parcels.geojson`, which is committed. Then run, inside the `web` container:
   ```sh
   python manage.py seed_merced_parcels_from_selection
   ```
   which rebuilds the 76 use areas `MER-APN-001` to `MER-APN-076` from
   `selected_parcels.geojson` (74 fields) and the optional
   `selected_river_ag_parcels.geojson` (2 river parcels; without it the run leaves 74
   use areas and removes `MER-APN-075` and `MER-APN-076` with their records), along with
   their GSA zone links, 24 wells, 59 links to points of diversion and 59 links to water
   rights; it needs `seed_merced_operations` and `seed_merced_gsas` first, keeps the
   cached OpenET rows (`OpenETCache`) of unchanged outlines and drops a moved outline's rows, deletes any `MER-APN-` use area the files no
   longer produce, and is safe to repeat.

## Files

| File | Role | Git |
|------|------|-----|
| `fetch_crop_fields.py` | fetch DWR fields -> build GeoPackage | committed |
| `build_picker_project.py` / `.sh` | assemble the QGIS project | committed |
| `merced_*.geojson` | reference layers exported from the platform DB | committed |
| `merced_parcel_picker.gpkg` / `.qgz` | the picker (regenerable) | ignored |
| `../selected_parcels.geojson` | The saved selection (the source of truth) | committed when made |
