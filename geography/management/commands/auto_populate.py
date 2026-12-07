# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Auto-populate geographic data for a boundary from public APIs.

Steps:
  basins    — DWR Bulletin 118 groundwater basins (Zone records)
  parcels   — DWR LightBox statewide parcel boundaries (Parcel records)
  flowlines — USGS 3DHP flowlines (Flowline records)
  stations  — Live per-boundary station discovery across every discovery-capable
              provider: USGS, CDEC, DWR WDL, DWR SGMA (key-free) + CIMIS, NOAA
              (key-gated) + CNRFC (fixture-only). OpenET is excluded by design
              (geometry-based, not station-based). (MonitoredStation records)

Usage:
  python manage.py auto_populate --boundary "Merced Subbasin"
  python manage.py auto_populate --boundary 1 --steps basins --dry-run
"""

import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import requests
from django.conf import settings
from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError

from core.modules import is_enabled
from datasync.adapters import get_adapter
from datasync.models import DataSource, MonitoredStation
from geography.models import Boundary, Flowline, Zone
from geography.services.arcgis import (
    ArcGISBatchError,
    ArcGISRefusedError,
    esri_polygon_to_geos,
    esri_polyline_to_geos,
    geos_to_esri_geometry,
    query_by_boundary,
    query_by_object_ids,
    query_feature_server,
)
from parcels.models import Parcel

logger = logging.getLogger(__name__)

B118_BASINS_URL = (
    "https://gis.water.ca.gov/arcgis/rest/services/Geoscientific/"
    "i08_B118_CA_GroundwaterBasins/FeatureServer/0/query"
)

LIGHTBOX_PARCELS_URL = (
    "https://gis.water.ca.gov/arcgis/rest/services/Planning/"
    "i15_Parcels_Assessor_Lightbox/MapServer/0/query"
)

THREEDHP_FLOWLINES_URL = (
    "https://hydro.nationalmap.gov/arcgis/rest/services/"
    "3DHP_all/MapServer/50/query"
)

# Every provider that implements live, per-boundary station discovery, in the
# order the station step attempts them. Module-level so the setup wizard's
# service layer can iterate the SAME list one provider per HTMX poll
# without redefining it. Key-free public APIs are ordered first so they populate
# the catalog even when the key-gated providers skip for lack of a credential.
#
# Intentionally EXCLUDED — do NOT "fix" by adding here:
#   - openet / openet_gee: geometry-based, not station-based. OpenET reads parcel
#     polygons directly (datasync/adapters/openet.py:135), so there are no
#     stations to discover.
#   - cnrfc has no live discovery API (datasync/adapters/cnrfc.py:110); it is
#     listed below only so its offline fixture loads in mock mode. Live discovery
#     returns [] by design.
STATION_SOURCE_CODES = [
    "usgs", "cdec", "dwr_wdl", "dwr_sgma",  # key-free public APIs
    "cimis", "noaa",                         # key-gated (skip cleanly without key)
    "cnrfc",                                 # fixture-only; live discovery returns []
]

# The steps a failed traversal can be resumed into. Flowlines page through an
# ArcGIS FeatureServer one OBJECTID-ordered page at a time, so "carry on after N"
# is meaningful for them and for nothing else here:
#   - parcels  asks for every ID first and saves only parcels not yet on file, so a
#              second run carries on by itself; it never prints a --resume-from
#              hint, and a list run resumed after N reported the listed parcels at
#              or below N as not found.
#   - basins   uses query_by_boundary, which accumulates one flat list; there is
#              no page to resume from.
#   - stations does not page at all — it loops providers, and each provider's
#              discovery is a single call.
RESUMABLE_STEPS = ("flowlines",)


class Command(BaseCommand):
    help = (
        "Auto-populate geographic data (basins, parcels, flowlines, stations) "
        "for a boundary from public APIs."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--boundary",
            required=True,
            help="Name (case-insensitive) or numeric ID of the Boundary.",
        )
        parser.add_argument(
            "--steps",
            default=None,
            help=(
                "Comma-separated list of steps to run. "
                "Valid: basins, parcels, flowlines, stations. Default: all."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be created without writing to the database.",
        )
        parser.add_argument(
            "--resume-from",
            type=int,
            default=None,
            help=(
                "Start the flowlines download after the OBJECTID that a failed "
                "flowlines download prints. Use this option only with --steps "
                "flowlines."
            ),
        )
        parser.add_argument(
            "--parcel-list",
            default=None,
            help=(
                "A CSV file of the parcel numbers to save as use areas. OpenH2O "
                "reads it the same way as the list on the Setup Wizard's Populate "
                "page. Without this file, OpenH2O saves every parcel that overlaps "
                "the boundary and has a parcel number and an outline."
            ),
        )

    def handle(self, *args, **options):
        boundary = self._resolve_boundary(options["boundary"])
        dry_run = options["dry_run"]
        resume_from = options.get("resume_from")

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN: no records will be created."))

        step_registry = self._select_steps(options["steps"])
        self._check_resume_from(step_registry, resume_from)
        self.parcel_list = self._read_parcel_list(options.get("parcel_list"))

        self.stdout.write(
            f"Running {len(step_registry)} step(s) for boundary "
            f"'{boundary.name}' (ID {boundary.pk})..."
        )

        total_created, had_failure = self._run_steps(
            step_registry, boundary, dry_run, resume_from
        )

        if had_failure:
            # A step failed mid-run (e.g. an upstream API died between pages). Do
            # NOT report a green "Done" with an undercount — exit non-zero so a
            # cron/operator sees the run as incomplete. Rows created before the
            # failure persist; re-running finishes the rest (imports are
            # idempotent). Where the failure printed a --resume-from hint, that
            # re-run can skip the pages it already read instead of starting over.
            self.stdout.write(
                self.style.ERROR(
                    "\nINCOMPLETE: one or more steps failed (see errors above). "
                    + (self._dry_run_incomplete(total_created) if dry_run
                       else f"{total_created} record(s) created before the failure(s). ")
                    + "Records created before the failure are kept. Run the command "
                    "again: it skips records already there. Run the flowlines step again "
                    "with --steps flowlines --resume-from <number> if a flowlines download "
                    'printed "resume with --resume-from" and a number; it starts after the '
                    "last record read."
                )
            )
            raise CommandError("auto_populate did not complete: a step failed.")

        if dry_run:
            closing = (f"\nDone. Without --dry-run, OpenH2O would create {total_created} "
                       "total record(s).")
        else:
            closing = f"\nDone. {total_created} total record(s) created."
        self.stdout.write(self.style.SUCCESS(closing))

    @staticmethod
    def _dry_run_incomplete(total):
        """The count sentences of a dry run that had a step fail."""
        return (f"This dry run counted {total} record(s) that a run without --dry-run would "
                "create in the steps that finished, before or after the failure(s). If the "
                f"parcel step stopped partway, {total} also includes the use areas that step "
                "counted before it stopped, though the step did not finish. ")

    @staticmethod
    def _read_parcel_list(path):
        """The ``--parcel-list`` file's numbers, or None without one."""
        if not path:
            return None
        from parcels.parcel_list import ParcelListError, read_parcel_list

        try:
            with open(path, "rb") as handle:
                return read_parcel_list(handle, Path(path).name)
        except FileNotFoundError:
            raise CommandError(f"No file at {path}.") from None
        except ParcelListError as exc:
            raise CommandError(str(exc)) from None

    def _select_steps(self, requested: str | None) -> "OrderedDict[str, Callable[..., int]]":
        """The steps to run, in order: all offered ones, or the ``--steps`` subset."""
        step_registry = OrderedDict([
            ("basins", self._step_basins),
            ("parcels", self._step_parcels),
            ("flowlines", self._step_flowlines),
        ])
        # The stations step writes MonitoredStation rows, so it is offered only
        # where `datasync` is enabled. Without this a demoted deployment could
        # fill a switched-off module's tables straight from the CLI — the same
        # leak `seed_data` was gated for, through a different door. Named
        # explicitly rather than filtered out silently, so `--steps stations`
        # says why instead of "Unknown steps".
        if is_enabled("datasync"):
            step_registry["stations"] = self._step_stations

        # Filter to requested steps
        if requested:
            step_names = [s.strip() for s in requested.split(",")]
            invalid = [s for s in step_names if s not in step_registry]
            if invalid:
                raise CommandError(
                    f"Unknown steps: {', '.join(invalid)}. "
                    f"Valid: {', '.join(step_registry.keys())}"
                )
            step_registry = OrderedDict(
                (k, v) for k, v in step_registry.items() if k in step_names
            )
        return step_registry

    def _check_resume_from(
        self,
        step_registry: "OrderedDict[str, Callable[..., int]]",
        resume_from: int | None,
    ) -> None:
        """Refuse ``--resume-from`` unless exactly one resumable step was asked for."""
        # An OBJECTID is meaningful only inside the layer it came from: the
        # parcels layer's 2,207,678 is a different row from the flowlines
        # layer's, so honouring one key across two steps would silently SKIP
        # rows in the other. Skipping is the only real risk here — double
        # counting is already impossible, because _step_parcels filters existing
        # APNs and _step_flowlines filters existing id3dhp values, and both
        # bulk_create with ignore_conflicts=True. Refuse rather than guess.
        if resume_from is not None:
            resumable = [n for n in step_registry if n in RESUMABLE_STEPS]
            if len(step_registry) != 1 or len(resumable) != 1:
                raise CommandError(
                    "--resume-from works only with --steps flowlines, the one "
                    "download that prints an OBJECTID to resume from "
                    f"(you asked for: {', '.join(step_registry) or 'all steps'}). "
                    "To finish a parcel download, run the same command again: "
                    "OpenH2O saves only the parcels that are not yet on file."
                )

    def _run_steps(
        self,
        step_registry: "OrderedDict[str, Callable[..., int]]",
        boundary: Boundary,
        dry_run: bool,
        resume_from: int | None,
    ) -> tuple[int, bool]:
        """Run each step, reporting as it goes; returns (records created, whether any step failed)."""
        total_created = 0
        had_failure = False
        for step_name, step_fn in step_registry.items():
            self.stdout.write(f"\n--- Step: {step_name} ---")
            try:
                if step_name == "parcels":
                    count = step_fn(boundary, dry_run,
                                    parcel_list=getattr(self, "parcel_list", None))
                elif step_name in RESUMABLE_STEPS:
                    count = step_fn(boundary, dry_run, resume_from=resume_from)
                else:
                    count = step_fn(boundary, dry_run)
                total_created += count
                if dry_run:
                    line = f"  {step_name}: without --dry-run, OpenH2O would create {count} record(s)."
                else:
                    line = f"  {step_name}: {count} record(s) created."
                self.stdout.write(self.style.SUCCESS(line))
            except Exception as exc:
                had_failure = True
                if step_name == "parcels" and getattr(self, "parcel_download", None):
                    # The rows a stopped download wrote count (the closing line
                    # once said 0 when 15 were), and the reason is said in its own words.
                    from parcels.download_words import (
                        COMMAND_RERUN,
                        COMMAND_RERUN_DRY_RUN,
                        command_stop_reason,
                    )

                    total_created += getattr(self, "partial_created", 0)
                    outcome = self.parcel_download
                    if outcome.stopped:
                        self.stdout.write(self.style.ERROR(
                            f"  {step_name} failed: {command_stop_reason(outcome)}"))
                        if outcome.stopped != "refused":
                            rerun = COMMAND_RERUN_DRY_RUN if dry_run else COMMAND_RERUN
                            self.stdout.write(f"  {rerun}")
                        logger.warning("Step parcels stopped: %s", exc)
                        continue
                self.stdout.write(
                    self.style.ERROR(f"  {step_name} failed: {exc}")
                )
                logger.exception("Step %s failed", step_name)
        return total_created, had_failure

    def _resolve_boundary(self, value):
        """Look up Boundary by numeric ID or name (case-insensitive)."""
        if value.isdigit():
            try:
                return Boundary.objects.get(pk=int(value))
            except Boundary.DoesNotExist:
                raise CommandError(f"No boundary found with ID {value}.")

        matches = Boundary.objects.filter(name__icontains=value)
        if matches.count() == 0:
            raise CommandError(f"No boundary found matching '{value}'.")
        if matches.count() > 1:
            names = ", ".join(m.name for m in matches[:5])
            raise CommandError(
                f"Multiple boundaries match '{value}': {names}. "
                "Use the numeric ID or a more specific name."
            )
        return matches.first()

    def _step_basins(self, boundary, dry_run):
        """Fetch DWR Bulletin 118 groundwater basins that intersect the boundary.

        Creates Zone records with zone_type='subbasin' for each basin.
        Idempotent: skips basins that already exist for this boundary.
        """
        self.stdout.write("  Querying B118 FeatureServer...")
        try:
            features = query_by_boundary(B118_BASINS_URL, boundary.geometry)
        except Exception as exc:
            # Surface the failure to handle() so the run is reported incomplete,
            # not a green success with zero/partial records.
            self.stdout.write(self.style.ERROR(f"  API query failed: {exc}"))
            logger.exception("B118 API query failed")
            raise

        self.stdout.write(f"  Found {len(features)} basin(s) intersecting boundary.")

        # Read by the setup wizard: a basin that is already on the site counts 0
        # created, which must not read the same as no basin found.
        self.basins_found = len(features)
        self.basins_existing = 0

        created_count = 0
        # A dry run writes nothing, so it remembers the names it counted: a real run
        # creates a repeated name once and finds it on file the second time.
        counted = set()
        for feature in features:
            attrs = feature.get("attributes", {})
            name = (
                attrs.get("Basin_Subbasin_Name")
                or attrs.get("Basin_Name")
                or "Unknown Basin"
            )
            number = attrs.get("Basin_Subbasin_Number", "")

            # Check for existing zone (idempotent)
            if name in counted or Zone.objects.filter(name=name, boundary=boundary).exists():
                self.stdout.write(f"  Skipping (exists): {name}")
                self.basins_existing += 1
                continue

            # Convert geometry
            esri_geom = feature.get("geometry")
            if not esri_geom:
                self.stdout.write(
                    self.style.WARNING(f"  Skipping (no geometry): {name}")
                )
                continue

            try:
                geom = esri_polygon_to_geos(esri_geom)
            except Exception as exc:
                self.stdout.write(
                    self.style.WARNING(
                        f"  Skipping (bad geometry): {name}: {exc}"
                    )
                )
                continue

            if geom is None:
                self.stdout.write(
                    self.style.WARNING(f"  Skipping (empty geometry): {name}")
                )
                continue

            # A dry run counts what a real run would create, so every step's count
            # line and the closing total mean the same thing in both.
            if dry_run:
                self.stdout.write(f"  Would create: {name} ({number})")
                counted.add(name)
                created_count += 1
            else:
                Zone.objects.create(
                    name=name,
                    boundary=boundary,
                    description=f"DWR Bulletin 118 Basin {number}",
                    geometry=geom,
                    zone_type="subbasin",
                )
                self.stdout.write(f"  Created: {name} ({number})")
                created_count += 1

        return created_count

    def _step_parcels(self, boundary, dry_run, parcel_list=None, progress=None):
        """Download the parcels that overlap the boundary from DWR's LightBox layer.

        Asks for the parcel IDs inside the boundary first, then the parcels 1,000 at
        a time (``query_by_object_ids``): the layer pages wrong by offset
        (measured 2026-11-15). Each batch's new parcels are saved with their acreage in
        the same step (``parcels.areas.fill_area_acres``). ``parcel_list`` is a
        ``{normalized: as written}`` map from ``parcels.parcel_list``; with it, only
        the parcels on the list are saved and every listed number not in the
        download is reported. Running the step again saves only what is missing: a
        number already on file (dashes and capital letters aside) is skipped, and a
        number that repeats in the download is saved once. ``progress(done, total)``
        is called after the IDs and after each batch.

        Leaves the outcome on ``self.parcel_download`` (parcels.download_words) and
        the rows written on ``self.partial_created``, also when it raises.
        """
        from parcels.download_words import ParcelDownload, batch_line, plain, saved_lines
        from parcels.parcel_list import normalize

        outcome = ParcelDownload(mode="list" if parcel_list is not None else "every",
                                 dry_run=dry_run)
        if parcel_list is not None:
            outcome.listed = len(parcel_list)
        self.parcel_download = outcome
        self.partial_created = 0
        state = {"total": 0, "done": 0}

        def on_ids(count):
            state["total"] = count
            outcome.found = count
            if progress:
                progress(0, count, 0)

        on_file = {normalize(n) for n in Parcel.objects.values_list("parcel_number", flat=True)}
        seen = set()
        repeated = set()
        in_download = set()
        no_outline = set()
        self.stdout.write("  Asking DWR's LightBox parcel layer for the parcel IDs...")
        try:
            batches = query_by_object_ids(
                LIGHTBOX_PARCELS_URL,
                geos_to_esri_geometry(boundary.geometry),
                out_fields="PARCEL_APN,SITE_ADDR,SITE_CITY,SITE_STATE,SITE_ZIP",
                on_ids=on_ids,
            )
            for batch, count, features in batches:
                new, already = self._parcels_of_batch(
                    features, outcome, parcel_list, on_file, seen, repeated, in_download,
                    no_outline)
                saved = self._store_parcels(new, dry_run)
                outcome.saved += saved
                outcome.already += already
                self.partial_created = outcome.saved
                state["done"] += len(features)
                self.stdout.write("  " + batch_line(batch, count, saved, already, dry_run))
                if progress:
                    progress(state["done"], state["total"], outcome.saved)
        except ArcGISRefusedError as exc:
            outcome.stopped, outcome.code, outcome.detail = "refused", exc.code, exc.detail
            raise
        except ArcGISBatchError as exc:
            outcome.stopped = "stopped"
            outcome.batch, outcome.batches, outcome.kind = exc.batch, exc.batches, exc.kind
            outcome.code, outcome.detail = exc.code, exc.detail
            outcome.got, outcome.asked = exc.got, exc.asked
            raise
        outcome.repeat_numbers = len(repeated)
        # A number counts once, and only when none of its records had an outline.
        outcome.no_outline = len(no_outline)
        if parcel_list is not None:
            outcome.not_found = [w for key, w in parcel_list.items() if key not in in_download]
        for line in saved_lines(outcome):
            self.stdout.write("  " + plain(line))
        return outcome.saved

    def _parcels_of_batch(self, features, outcome, parcel_list, on_file, seen, repeated,
                          in_download, no_outline):
        """Unsaved Parcels for one batch, and how many were already on file.

        A number joins ``seen`` only once one of its records is saved or found on file,
        so a first record whose outline cannot be read does not hide a good repeat;
        ``no_outline`` holds the numbers with no readable outline so far.
        """
        from parcels.parcel_list import normalize

        new = []
        already = 0
        for feat in features:
            attrs = feat.get("attributes") or {}
            apn = str(attrs.get("PARCEL_APN") or "").strip()
            key = normalize(apn)
            if not key:
                outcome.no_number += 1
                continue
            if parcel_list is not None and key not in parcel_list:
                continue
            in_download.add(key)
            if key in seen:
                # A repeat counts only for a number this run saves: the repeat line
                # says OpenH2O saved one use area for each number.
                if key not in on_file:
                    outcome.repeat_records += 1
                    repeated.add(key)
                continue
            if key in on_file:
                seen.add(key)
                no_outline.discard(key)
                already += 1
                continue
            geom = None
            if feat.get("geometry"):
                try:
                    geom = esri_polygon_to_geos(feat["geometry"])
                except Exception as exc:
                    logger.warning("Bad geometry for %s: %s", apn, exc)
            if geom is None:
                no_outline.add(key)
                continue
            seen.add(key)
            if key in no_outline:
                # An earlier record of this number had no readable outline.
                no_outline.discard(key)
                outcome.repeat_records += 1
                repeated.add(key)
            address = ", ".join(
                p for p in (str(attrs.get(f) or "").strip()
                            for f in ("SITE_ADDR", "SITE_CITY", "SITE_STATE", "SITE_ZIP")) if p
            )
            new.append(Parcel(parcel_number=apn, geometry=geom, address=address, status="active"))
        return new, already

    @staticmethod
    def _store_parcels(new_parcels, dry_run):
        """Save one batch's new parcels and fill their acreage; returns the rows written."""
        from parcels.areas import fill_area_acres

        if dry_run or not new_parcels:
            return len(new_parcels) if dry_run else 0
        numbers = [p.parcel_number for p in new_parcels]
        Parcel.objects.bulk_create(new_parcels, ignore_conflicts=True)
        fill_area_acres(numbers)
        return Parcel.objects.filter(parcel_number__in=numbers).count()

    def _step_flowlines(self, boundary, dry_run, resume_from=None, progress=None):
        """Fetch USGS 3DHP flowlines that intersect the boundary.

        Queries the 3D Hydrography Program MapServer (layer 50)
        page-by-page, creates Flowline records. Idempotent via
        source_id+boundary uniqueness check. ``progress``, when given, is called
        after each page with ``(downloaded, created)`` so far (the Setup Wizard's
        own process writes it into its row).
        """
        self.stdout.write("  Querying USGS 3DHP Flowlines MapServer...")
        esri_geom = geos_to_esri_geometry(boundary.geometry)

        out_fields = "id3dhp,gnisidlabel,featuretypelabel,lengthkm,streamorder"
        created_total = 0
        counted_sids = set()
        downloaded = 0
        page_num = 0

        try:
            pages = query_feature_server(
                THREEDHP_FLOWLINES_URL,
                geometry=esri_geom,
                geometry_type="esriGeometryPolygon",
                spatial_rel="esriSpatialRelIntersects",
                out_fields=out_fields,
                return_geometry=True,
                out_sr=4326,
                max_record_count=2500,
                resume_from=resume_from,
            )

            for features in pages:
                page_num += 1
                downloaded += len(features)
                sid_map = self._flowlines_by_id(features)

                if not sid_map:
                    self.stdout.write(f"  Page {page_num}: 0 valid flowlines, skipping.")
                    if progress is not None:
                        progress(downloaded, created_total)
                    continue

                existing_sids = set(
                    Flowline.objects.filter(
                        source_id__in=list(sid_map.keys()),
                        boundary=boundary,
                    ).values_list("source_id", flat=True)
                )
                if dry_run:
                    # Ids counted on an earlier page: a real run saved them there.
                    existing_sids |= counted_sids & set(sid_map)

                new_flowlines = self._build_flowlines(boundary, sid_map, existing_sids)

                created_total += self._store_flowline_page(
                    page_num, new_flowlines, existing_sids, dry_run
                )
                counted_sids.update(f.source_id for f in new_flowlines)
                if progress is not None:
                    progress(downloaded, created_total)

        except Exception as exc:
            # Propagate so a mid-pagination failure is reported incomplete, not a
            # green success with an undercount. Pages created so far persist.
            self.stdout.write(self.style.ERROR(f"  API query failed: {exc}"))
            logger.exception("3DHP flowlines API query failed")
            raise

        return created_total

    @staticmethod
    def _flowlines_by_id(features: list[dict]) -> dict[str, dict]:
        """One page's features keyed by trimmed 3DHP id, dropping blanks and repeats."""
        sid_map = {}
        for feat in features:
            attrs = feat.get("attributes") or {}
            sid = str(attrs.get("id3dhp") or "").strip()
            if not sid:
                continue
            if sid not in sid_map:
                sid_map[sid] = feat
        return sid_map

    def _build_flowlines(
        self, boundary: Boundary, sid_map: dict[str, dict], existing_sids: set[str]
    ) -> list[Flowline]:
        """Unsaved Flowlines for the page's new ids; a feature with no usable geometry is skipped."""
        new_flowlines = []
        for sid, feat in sid_map.items():
            if sid in existing_sids:
                continue

            attrs = feat.get("attributes") or {}
            geom = None
            esri_feat_geom = feat.get("geometry")
            if esri_feat_geom:
                try:
                    geom = esri_polyline_to_geos(esri_feat_geom)
                except Exception as exc:
                    logger.warning("Bad geometry for %s: %s", sid, exc)

            if geom is None:
                self.stdout.write(
                    self.style.WARNING(f"  Skipping (no geometry): {sid}")
                )
                continue

            new_flowlines.append(
                Flowline(
                    name=str(attrs.get("gnisidlabel") or "").strip(),
                    boundary=boundary,
                    feature_type=str(attrs.get("featuretypelabel") or "").strip(),
                    length_km=attrs.get("lengthkm"),
                    stream_order=attrs.get("streamorder"),
                    source_id=sid,
                    geometry=geom,
                )
            )
        return new_flowlines

    def _store_flowline_page(
        self,
        page_num: int,
        new_flowlines: list[Flowline],
        existing_sids: set[str],
        dry_run: bool,
    ) -> int:
        """Save one page of flowlines (or only count them on a dry run); returns the count."""
        if dry_run:
            self.stdout.write(
                f"  Page {page_num}: would create {len(new_flowlines)} flowline(s)"
            )
            return len(new_flowlines)
        created = Flowline.objects.bulk_create(
            new_flowlines, ignore_conflicts=True
        )
        self.stdout.write(
            f"  Page {page_num}: {len(created)} flowline(s) created "
            f"({len(existing_sids)} existing skipped)"
        )
        return len(created)

    def _step_stations(self, boundary, dry_run):
        """Discover monitoring stations across every discovery-capable provider.

        Live, per-boundary discovery from USGS, CDEC, DWR WDL, DWR SGMA (key-free
        public APIs), CIMIS and NOAA (key-gated — skipped cleanly when no key is
        configured), and CNRFC (fixture-only; no live discovery API). OpenET is
        excluded by design — it is geometry-based, not station-based.

        Creates inactive MonitoredStation records for user curation.
        Idempotent: skips stations that already exist (data_source + external_station_id).
        Fail-soft: one provider failing (or lacking a key) never aborts the others.

        Each provider's work lives in ``_discover_provider`` so the setup wizard
        can discover one provider per short HTMX poll; this command path
        simply loops the full ``STATION_SOURCE_CODES`` list and sums the results.
        """
        total_created = 0
        for code in STATION_SOURCE_CODES:
            created_count, _status = self._discover_provider(boundary, code, dry_run)
            total_created += created_count
        return total_created

    def _discover_provider(self, boundary, code, dry_run):
        """Discover stations from ONE provider. Returns ``(created_count, status)``.

        This is the single source of truth for per-provider discovery, shared by
        the all-providers command loop (``_step_stations``) and the setup wizard's
        one-provider-per-poll service (``run_station_provider_step``). It never
        raises — a failing provider is reported via ``status`` and the stdout
        messages below, so one bad provider never aborts the others (fail-soft).

        ``status`` is one of: ``created`` (ran, made 0+ stations), ``skipped_no_key``
        (key-gated provider with no credential), ``skipped_no_source`` (no
        DataSource row), ``skipped_no_adapter`` (no adapter registered),
        ``timed_out`` (discovery exceeded the bounded timeout), or ``failed``
        (any other error).
        """
        use_mock = getattr(settings, "DATASYNC_MOCK_MODE", False)
        try:
            ds = DataSource.objects.filter(code=code).first()
            if ds is None:
                self.stdout.write(
                    self.style.WARNING(f"  DataSource '{code}' not found, skipping.")
                )
                return 0, "skipped_no_source"

            adapter = get_adapter(code)
            if adapter is None:
                self.stdout.write(
                    self.style.WARNING(
                        f"  No adapter registered for '{code}', skipping."
                    )
                )
                return 0, "skipped_no_adapter"

            station_list = self._fetch_station_list(adapter, boundary, code, use_mock)
            if station_list is None:
                return 0, "skipped_no_key"

            self.stdout.write(
                f"  {code.upper()}: found {len(station_list)} station(s)."
            )

            created_count = self._save_discovered_stations(ds, station_list, dry_run)

            if dry_run:
                self.stdout.write(
                    f"  {code.upper()}: would create {created_count} station(s)."
                )
            else:
                self.stdout.write(
                    f"  {code.upper()}: {created_count} station(s) created."
                )
            return created_count, "created"

        except requests.Timeout as exc:
            self.stdout.write(
                self.style.ERROR(f"  {code.upper()} station discovery timed out.")
            )
            logger.warning("Station discovery timed out for %s: %s", code, exc)
            return 0, "timed_out"
        except Exception as exc:
            self.stdout.write(
                self.style.ERROR(
                    f"  {code.upper()} station discovery failed: {exc}"
                )
            )
            logger.exception("Station discovery failed for %s", code)
            return 0, "failed"

    def _fetch_station_list(
        self, adapter, boundary: Boundary, code: str, use_mock: bool
    ) -> list[dict] | None:
        """The provider's stations for the boundary, or None when a key-gated provider has no key."""
        if use_mock:
            station_list = self._load_mock_stations(code)
        else:
            # Skip key-gated providers cleanly when no credential is set, so a
            # missing key reads as a labeled skip rather than an opaque empty
            # result. Key-free providers return None here.
            missing_credential = adapter.missing_required_credential()
            if missing_credential:
                self.stdout.write(
                    self.style.WARNING(
                        f"  {code.upper()}: skipped (no API key "
                        f"configured ({missing_credential})."
                    )
                )
                logger.info(
                    "Station discovery skipped for %s: %s",
                    code, missing_credential,
                )
                return None
            station_list = adapter.discover_stations(boundary.geometry)
        return station_list

    @staticmethod
    def _save_discovered_stations(
        ds: DataSource, station_list: list[dict], dry_run: bool
    ) -> int:
        """Create a MonitoredStation for each new discovered station; returns how many are new."""
        created_count = 0
        counted = set()
        for stn in station_list:
            ext_id = str(stn.get("station_id", "")).strip()
            if not ext_id:
                continue

            lat = stn.get("latitude")
            lon = stn.get("longitude")
            if lat is None or lon is None:
                continue

            # Built first in both runs, so a location a real run cannot store stops a
            # dry run the same way.
            location = Point(float(lon), float(lat), srid=4326)
            if dry_run:
                exists = ext_id in counted or MonitoredStation.objects.filter(
                    data_source=ds, external_station_id=ext_id
                ).exists()
                if not exists:
                    counted.add(ext_id)
                    created_count += 1
                continue

            _, created = MonitoredStation.objects.get_or_create(
                data_source=ds,
                external_station_id=ext_id,
                defaults={
                    "station_name": stn.get("name", ""),
                    "location": location,
                    "parameters": stn.get("parameters", []),
                    "is_active": False,
                },
            )
            if created:
                created_count += 1
        return created_count

    def _load_mock_stations(self, source_code):
        """Load station list from fixture file for mock mode."""
        fixture_path = (
            Path(__file__).resolve().parent.parent.parent.parent
            / "datasync"
            / "fixtures"
            / f"{source_code}.json"
        )
        if not fixture_path.exists():
            logger.warning("Mock fixture not found: %s", fixture_path)
            return []
        with open(fixture_path) as f:
            data = json.load(f)
        return data.get("stations", [])
