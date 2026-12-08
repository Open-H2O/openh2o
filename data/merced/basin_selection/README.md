# Merced basin picker

This QGIS project is where a person chooses which Merced County assessor parcels become
the demonstration's recharge basins and names, in `feeds_via`, the canal or river that
fills each; the five El Nido basins share one intake on the El Nido Canal. The parcel
outlines and APNs and the El Nido Canal flowline are real; the basin names, the operator
Halvern Irrigation District, the capacities, the recharge volumes and that intake's
water right `MER-WR-011-DEMO` are invented.

## Why this exists

The DWR crop layer only maps farmland, so it cannot show basin sites. This pulls
the county's parcels, flags the parcels that are not cropped, and lets a person
pick basins from those. The basin seed links each basin to a point of diversion.

## Workflow

1. **Build the picker** (re-run only to refresh from source data):
   ```sh
   python fetch_parcels.py      # county parcels -> non-ag candidates
   python build_basin_gpkg.py   # -> .gpkg
   sh build_picker_project.sh   # -> .qgz
   ```

   `fetch_parcels.py` pulls Merced County assessor parcels and keeps the
   sizable ones not covered by crops. The reference hydrography is exported from
   the live DB by `_export_reference_layers.py`, run inside the `web` container; its committed
   output is `merced_river_flowlines.geojson` / `merced_existing_basins.geojson`
   / `merced_diversions.geojson`. Re-run it only if the DB hydrography changes.
2. **Pick basins**: open `merced_basin_picker.qgz` in QGIS:
   - The **Open non-ag parcels** layer (teal) is on top: the
     candidate basin land. **Ag parcels** (orange) is cropland; basins do
     not go there. Canals (cyan) and named rivers (blue) are labeled;
     **Diversion headgates** (gold stars) mark where surface water is pulled;
     the existing basins (magenta dashes) are reference only.
   - A basin plausibly sits on a teal parcel a labeled canal or river can
     flood, usually near one of the gold headgates or along a named canal.
   - Toggle editing on the Open non-ag parcels layer (pencil icon), click a
     parcel that should become a recharge basin, and in the form set:
     - **name**: the basin name
     - **operator**: the value typed here is ignored; the seed sets every recharge site to the fictional "Halvern Irrigation District" (`DEMO_OPERATOR`) so that no real district is named on invented basins
     - **capacity_acre_feet**: design capacity hint (optional)
     - **feeds_via**: the name of the canal or river that fills it. Read it off
       the labeled canal/river layers; mix canal-fed and river-fed by what the
       map shows nearby. This is the field the seed resolves to a real
       `Flowline`, so it must match a real waterway name.
   - Leave the rest blank. A parcel counts as a basin only once `feeds_via` is set.
   - **Save** (toggle editing off → Save).
3. **Run `extract_selection.py`.** It extracts the tagged basins to
   `../selected_basins.geojson`, which is committed. Check that every `feeds_via`
   resolves to a real `Flowline` name.
4. **Run `seed_merced_basins_from_selection`.** Reads
   `data/merced/selected_basins.geojson` and
   `data/merced/selected_river_ag_parcels.geojson` and builds 7 recharge sites: 5 El
   Nido basins sharing one new intake, `MER-BPOD-001 El Nido Canal Recharge Intake`,
   snapped onto the El Nido Canal and carrying the invented right `MER-WR-011-DEMO`, and
   2 Flood-MAR sites linked to the existing `MER-POD-009` from `seed_merced_operations`.
   Run it after `seed_merced_parcels_from_selection` and before
   `seed_merced_recharge_events`, once the boundary, the three GSA zones, the "Post-1914
   Appropriative" right type and a flowline named "El Nido Canal" exist. It first
   deletes every recharge site of the demonstration's operator, with their recharge
   events and measurements, and the basin carry-overs `seed_merced_recharge_events`
   wrote, so run `seed_merced_recharge_events` and `seed_merced_measurements` again
   after it.

## Files

| File | Role | Git |
|------|------|-----|
| `fetch_parcels.py` | pull county parcels -> non-ag basin candidates | committed |
| `build_basin_gpkg.py` | assemble the picker GeoPackage | committed |
| `build_picker_project.py` / `.sh` | assemble the QGIS project | committed |
| `_export_reference_layers.py` | dump river flowlines + basins + headgates from the DB | committed |
| `merced_candidate_parcels.geojson` | non-ag county parcels (the pick canvas) | committed |
| `merced_river_flowlines.geojson` | named 3DHP rivers (feed options, reference) | committed |
| `merced_diversions.geojson` | existing diversion headgates (reference) | committed |
| `merced_existing_basins.geojson` | earlier demonstration basins (reference only) | committed |
| `esri_world_imagery.xml` | satellite basemap definition (GDAL TMS) | committed |
| `merced_basin_picker.gpkg` / `.qgz` | the picker (regenerable) | ignored |
| `../selected_basins.geojson` | The saved selection (the source of truth) | committed when made |

Canals and the subbasin outline are reused in place from `../parcel_selection/`,
not duplicated. The cropland layer is `merced_ag_parcels.geojson`, which
`fetch_parcels.py` writes and git ignores.
