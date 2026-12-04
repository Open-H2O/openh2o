# Merced Basin Picker

A person chooses which parcels become the Merced demonstration's recharge
basins, on satellite imagery, in QGIS, and names the canal or river that fills
each one.

## Why this exists

The DWR crop layer only maps farmland, so it can't show basin sites. This pulls
the county's parcels, flags the parcels that aren't cropped, and lets a person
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
   the live DB by `_export_reference_layers.py`, run in the deployment; its committed
   output is `merced_river_flowlines.geojson` / `merced_existing_basins.geojson`
   / `merced_diversions.geojson`. Re-run it only if the DB hydrography changes.
2. **Pick basins**: open `merced_basin_picker.qgz` in QGIS:
   - The **Open non-ag parcels** layer (teal) is on top: the
     candidate basin land. **Ag parcels** (orange) is cropland; basins do
     not go there. Canals (cyan) and named rivers (blue) are labelled;
     **Diversion headgates** (gold stars) mark where surface water is pulled;
     the existing basins (magenta dashes) are reference only.
   - A basin plausibly sits on a teal parcel a labelled canal or river can
     flood, usually near one of the gold headgates or along a named canal.
   - Toggle editing on the Open non-ag parcels layer (pencil icon), click a
     parcel that should become a recharge basin, and in the form set:
     - **name**: the basin name
     - **operator**: operating district/GSA (optional)
     - **capacity_acre_feet**: design capacity hint (optional)
     - **feeds_via**: the name of the canal or river that fills it. Read it off
       the labelled canal/river layers; mix canal-fed and river-fed by what the
       map shows nearby. This is the field the seed resolves to a real
       `Flowline`, so it must match a real waterway name.
   - Leave the rest blank. A parcel counts as a basin only once `feeds_via` is set.
   - Tag any teal parcel a labelled canal or river can plausibly flood, including
     parcels that do not touch a headgate.
   - **Save** (toggle editing off → Save).
3. **Run `extract_selection.py`.** It extracts the tagged basins to
   `../selected_basins.geojson`, which is committed. Check that every `feeds_via`
   resolves to a real `Flowline` name.
4. **Run `seed_merced_basins_from_selection`.** It rebuilds the basins
   + basin↔POD links from the real geometry.

## Files

| File | Role | Git |
|------|------|-----|
| `fetch_parcels.py` | pull county parcels -> non-ag basin candidates | committed |
| `build_basin_gpkg.py` | assemble the picker GeoPackage | committed |
| `build_picker_project.py` / `.sh` | assemble the QGIS project | committed |
| `_export_reference_layers.py` | dump river flowlines + basins + headgates from the DB | committed |
| `merced_candidate_parcels.geojson` | non-ag county parcels (the pick canvas) | committed |
| `merced_river_flowlines.geojson` | named NHD rivers (feed options, reference) | committed |
| `merced_diversions.geojson` | existing diversion headgates (reference) | committed |
| `merced_existing_basins.geojson` | earlier demonstration basins (reference only) | committed |
| `esri_world_imagery.xml` | satellite basemap definition (GDAL TMS) | committed |
| `merced_basin_picker.gpkg` / `.qgz` | the picker (regenerable) | ignored |
| `../selected_basins.geojson` | The saved selection (the source of truth) | committed when made |

Canals and the subbasin outline are reused in place from `../parcel_selection/`,
not duplicated. The cropland layer is `merced_ag_parcels.geojson`, which
`fetch_parcels.py` writes and git ignores.
