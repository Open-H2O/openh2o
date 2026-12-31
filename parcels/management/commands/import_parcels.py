# SPDX-License-Identifier: AGPL-3.0-or-later
"""Management command that imports parcels from a map file.

Reads a .geojson, .json, .zip (one shapefile), .kml or a bare .shp through
core/geofiles.py, the reader the Import use areas page uses. Features that
carry the same parcel number are joined into one parcel whose outline holds
all of them. Stages each parcel into ParcelStaging (normalising geometry to
SRID 4326 and flagging duplicates), then promotes this run's pending rows into
the Parcel table. Run it to load a county/agency parcel layer; use --dry-run to
preview without writing Parcel rows. The dry run counts what a real run does.

A use area already on file is compared with the file's: its owner is saved only
with ``--accept-changes``, and an outline of another size is listed and never
saved (``parcels/use_area_import.py``).
"""
from __future__ import annotations

import os
from typing import Any

from django.apps import apps as django_apps
from django.contrib.gis.gdal import GDALException
from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone

from core import geofiles, import_commands
from core.import_compare import apply_changes, cell, entry, rolled_back
from parcels import use_area_import
from parcels.models import Parcel, ParcelStaging


class _PromotionRefused(Exception):
    """Raised inside the promotion transaction to roll every row back."""


class Command(import_commands.ComparingImportCommand):
    takes_column_matches = False
    import_name = "use_areas"
    loads = "Use areas"
    help = "Import parcels from a GeoJSON, zipped shapefile, KML or shapefile into the staging table, then promote to Parcel."
    file_help = "Path to the input file (GeoJSON, zipped shapefile, KML or Shapefile)."
    dry_run_help = "Report what the import would do. The command does not save any record during a dry run."
    accept_changes_help = (
        "Save the owners that differ from the use areas on file. The command saves new use "
        "areas and only lists the differences when run without this option. It never changes "
        "an outline."
    )

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--format",
            choices=["geojson", "shapefile"],
            default=None,
            help="File format. Auto-detected from extension if not provided.",
        )
        parser.add_argument(
            "--parcel-number-field",
            default="APN",
            help="Field name in the source data containing the parcel number (default: APN).",
        )
        parser.add_argument(
            "--owner-field",
            default="OWNER",
            help="Field name in the source data containing the owner name (default: OWNER).",
        )
        parser.add_argument(
            "--headgate-field",
            default=None,
            help=(
                "The column that names each use area's headgate. The command reads the column "
                "HEADGATE unless you name another. Each value must be the local name of a point "
                "of diversion on the site. A point's name works too."
            ),
        )
    def import_file(self, options):
        file_path = options["file_path"]
        fmt = options["format"]
        parcel_number_field = options["parcel_number_field"]
        owner_field = options["owner_field"]
        dry_run = options["dry_run"]
        headgate_given = options["headgate_field"] is not None
        headgate_field = options["headgate_field"] or "HEADGATE"

        if not os.path.exists(file_path):
            raise CommandError(f"File not found: {file_path}")

        self._detect_format(file_path, fmt)

        if dry_run:
            self.stdout.write(self.style.WARNING("[DRY RUN] No records will be promoted."))

        comparison = use_area_import.new_comparison(
            os.path.basename(file_path), dry_run=False,
            accept_changes=options["accept_changes"],
        )
        self._comparison = comparison
        self._promotion_refused = False
        features = self._read_features(file_path)

        # Without the surface app the command ignores a headgate column, as it
        # ignores any other column; a column named on purpose is refused.
        headgates: dict[str, list[str]] = {}
        if django_apps.is_installed("surface"):
            # A column named on purpose that the file lacks is refused (row 33),
            # so a mistyped name never skips every link without a word.
            if headgate_given and not any(
                headgate_field in (feature.get("properties") or {}) for feature in features
            ):
                raise CommandError(
                    f"The file does not have a column named {headgate_field}. "
                    "Check the spelling against the file's first row."
                )
            headgates = self._headgates_in(features, parcel_number_field, headgate_field)
            if headgates:
                self._refuse_unknown_headgates(headgates)
        elif headgate_given:
            raise CommandError(
                "This site runs without OpenH2O's Surface Water pages. Add surface to "
                "OPENH2O_MODULES in .env to link use areas to headgates."
            )

        # A dry run takes this same path and is undone at the end.
        with rolled_back(dry_run):
            staged_ids, new_parcels, on_file_count, staged_error = self._stage_features(
                features, parcel_number_field, owner_field
            )
            staged_error_outline = self._outline_refusals

            # One unreadable outline stops the whole import: nothing is
            # promoted, and every refused feature has been named above.
            imported_count = 0
            if not staged_error_outline:
                imported_count, failed = self._promote_staged(staged_ids, new_parcels)
                staged_error += failed
            comparison.new = imported_count

            # A refused outline or a refused promotion saves no change either.
            if not staged_error_outline and not self._promotion_refused:
                apply_changes(comparison, user=None)

            # Clear this run's staging scratch so the table can't accumulate
            # across imports or bleed a leftover row into a later run.
            if staged_ids:
                ParcelStaging.objects.filter(id__in=staged_ids).delete()

            # A refused outline or a refused promotion imported nothing, so no
            # link is made and no linking line is printed.
            linking = (
                bool(headgates)
                and not staged_error_outline
                and not self._promotion_refused
            )
            linked = already = 0
            if linking:
                linked, already = self._link_headgates(headgates)
        comparison.dry_run = dry_run

        import_commands.write_comparison(self.stdout, comparison)
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {imported_count} parcels, {on_file_count} already on file, {staged_error} errors"
            )
        )
        if linking:
            self.stdout.write(self._linking_line(linked, already))
        return comparison

    def _detect_format(self, file_path: str, fmt: str | None) -> str:
        """Return the explicit format, or the one the file extension implies."""
        # Auto-detect format from extension
        if fmt is None:
            ext = os.path.splitext(file_path)[1].lower()
            if ext in (".geojson", ".json"):
                fmt = "geojson"
            elif ext in (".shp", ".zip"):
                fmt = "shapefile"
            elif ext == ".kml":
                fmt = "kml"
            else:
                raise CommandError(
                    f"Cannot detect format from extension '{ext}'. Use --format."
                )
        return fmt

    def _read_features(self, file_path: str) -> list[dict[str, Any]]:
        """Read the file's features through core/geofiles.py.

        Refuses, in the page's own words, a zip that holds several shapefiles
        and coordinates that are not longitude and latitude.
        """
        try:
            features = geofiles.features_from_path(file_path)
        except GDALException as exc:
            raise CommandError(f"Failed to open file with GDAL: {exc}")
        except (ValueError, ImportError) as exc:
            raise CommandError(str(exc))
        try:
            geofiles.check_longitude_latitude(features)
        except ValueError as exc:
            raise CommandError(str(exc))
        return features

    def _stage_features(
        self, features: list[dict[str, Any]], parcel_number_field: str, owner_field: str
    ) -> tuple[list[int], dict[str, dict[str, Any]], int, int]:
        """Stage every new parcel.

        Returns the staged ids, the new parcels by number, the count of parcels
        on file and the error count. Features that share a parcel number are one
        parcel whose outline holds all of them, so the counts are the ones a
        real run produces.
        """
        staged_error = 0
        self._outline_refusals = 0

        # parcel number -> the first feature's line and properties, and every outline
        parcels: dict[str, dict[str, Any]] = {}
        partly_read = set()
        for line, feature in enumerate(features, start=1):
            properties = feature.get("properties") or {}
            # A null value is a missing number, not the text "None".
            parcel_number = cell(properties.get(parcel_number_field))

            if not parcel_number:
                self.stdout.write(
                    self.style.WARNING(
                        f"  Skipping feature: missing or empty '{parcel_number_field}' field."
                    )
                )
                staged_error += 1
                self._refuse(line, "Feature", f"The '{parcel_number_field}' field is missing or empty.")
                continue

            outline = use_area_import.outline_of(feature.get("geometry"))
            if outline is None:
                self.stdout.write(
                    self.style.ERROR(
                        f"  Refused {parcel_number} (feature {line}): "
                        "its outline cannot be read."
                    )
                )
                staged_error += 1
                self._outline_refusals += 1
                partly_read.add(parcel_number)
                self._refuse(line, f"Use area {parcel_number}", "Its outline cannot be read.")
                continue

            if len(parcel_number) > use_area_import.NUMBER_MAX_LENGTH:
                reason = (
                    f"The parcel number is over {use_area_import.NUMBER_MAX_LENGTH} characters."
                )
                self.stdout.write(self.style.ERROR(f"  Refused {parcel_number}: {reason}"))
                staged_error += 1
                self._refuse(line, f"Use area {parcel_number}", reason)
                continue

            parcel = parcels.get(parcel_number)
            if parcel is None:
                parcel = parcels[parcel_number] = {
                    "properties": properties, "outlines": [], "owners": [], "rows": [], "cut": []
                }
            parcel["outlines"].append(outline)
            parcel["rows"].append(line)
            owner, cut = use_area_import.owner_of(properties.get(owner_field))
            if cut:
                parcel["cut"].append(line)
            if owner and owner not in parcel["owners"]:
                parcel["owners"].append(owner)

        for parcel in parcels.values():
            if parcel["cut"]:
                use_area_import.note_cut_owner(self._comparison, parcel["cut"])
        self._rows_of = {number: parcel["rows"] for number, parcel in parcels.items()}

        on_file = use_area_import.parcels_on_file(parcels)
        use_area_import.compare_on_file(
            {
                number: {
                    **parcel,
                    "outline": (
                        None if number in partly_read
                        else use_area_import.joined(parcel["outlines"])
                    ),
                }
                for number, parcel in parcels.items() if number in on_file
            },
            on_file,
            self._comparison,
        )

        new = {number: parcel for number, parcel in parcels.items() if number not in on_file}
        # The staging rows THIS run creates, so promotion is scoped to this run
        # (never a leftover `pending` row from an aborted earlier import).
        staged = ParcelStaging.objects.bulk_create(
            [
                ParcelStaging(
                    parcel_number=number,
                    raw_data=parcel["properties"],
                    geometry=use_area_import.joined(parcel["outlines"]),
                    status="pending",
                )
                for number, parcel in new.items()
            ],
            batch_size=2000,
        )
        return [row.pk for row in staged], new, len(on_file), staged_error

    def _refuse(self, line, label, reason):
        self._comparison.refused.append(
            entry([] if line is None else [line], label, reason=reason)
        )

    def _promote_staged(self, staged_ids: list[int], new_parcels) -> tuple[int, int]:
        """Create a Parcel for each pending row this run staged; return (imported, failed) counts."""
        imported_count = 0
        failed_count = 0
        # Promote ONLY the rows this invocation staged — not every
        # global `pending` row. A leftover `pending` row from an aborted
        # prior import must never be materialized by an unrelated later run.
        pending_qs = ParcelStaging.objects.filter(
            id__in=staged_ids, status="pending"
        )
        refused: list[str] = []
        try:
            with transaction.atomic():
                for staging in pending_qs:
                    try:
                        with transaction.atomic():
                            # The first owner that is not blank.
                            owners = new_parcels[staging.parcel_number]["owners"]
                            Parcel.objects.create(
                                parcel_number=staging.parcel_number,
                                owner_name=next(iter(owners), ""),
                                geometry=staging.geometry,
                                status="active",
                            )
                        imported_count += 1
                    except Exception as exc:
                        failed_count += 1
                        refused.append(staging.parcel_number)
                        self._refuse(None, f"Use area {staging.parcel_number}", str(exc))
                        self.stdout.write(
                            self.style.ERROR(
                                f"  Refused {staging.parcel_number}: {exc}"
                            )
                        )
                if failed_count:
                    raise _PromotionRefused
        except _PromotionRefused:
            self.stdout.write(
                self.style.ERROR(
                    "  Nothing was imported. Refused: " + ", ".join(refused) + "."
                )
            )
            self._promotion_refused = True
            return 0, failed_count
        now = timezone.now()
        pending_qs.update(status="imported", imported_at=now)
        return imported_count, failed_count

    def _headgates_in(
        self, features: list[dict[str, Any]], parcel_number_field: str, headgate_field: str
    ) -> dict[str, list[str]]:
        """Return {parcel number: its headgate values}; empty when the file has no such column.

        A blank cell adds no value, so a use area with only blank cells is absent.
        """
        has_column = any(
            headgate_field in (feature.get("properties") or {}) for feature in features
        )
        if not has_column:
            return {}
        found: dict[str, list[str]] = {}
        for feature in features:
            properties = feature.get("properties") or {}
            number = cell(properties.get(parcel_number_field))
            headgate = cell(properties.get(headgate_field))
            if not number or not headgate:
                continue
            values = found.setdefault(number, [])
            if headgate not in values:
                values.append(headgate)
        return found

    def _refuse_unknown_headgates(self, headgates: dict[str, list[str]]) -> None:
        """Name every value no point holds, then stop before anything is saved."""
        from surface.points import points_named

        missing = False
        self._points = points_named(v for values in headgates.values() for v in values)
        for number, values in headgates.items():
            for value in values:
                if value not in self._points:
                    missing = True
                    self.stdout.write(
                        self.style.ERROR(
                            f"Use area {number}: OpenH2O did not find a point of diversion named '{value}'."
                        )
                    )
        if missing:
            raise CommandError(
                "The command did not import any use area. Add the missing points of diversion "
                "or correct the names in the file. Then run the command again."
            )

    def _link_headgates(self, headgates: dict[str, list[str]]) -> tuple[int, int]:
        """Add the missing use area to headgate links; return (use areas linked, already linked).

        A link is made at the model's own default share, and an existing link
        is never touched. A voided use area gets none, and a link the change
        history shows was removed is listed and not made again.
        """
        from surface.models import PointOfDiversionParcel

        on_site = {
            p.parcel_number: p
            for p in Parcel.objects.current().filter(parcel_number__in=list(headgates))
        }
        ids = [p.pk for p in on_site.values()]
        links = set(
            PointOfDiversionParcel.objects.filter(parcel__in=ids)
            .values_list("point_of_diversion", "parcel")
        )
        events = django_apps.get_model("surface", "PointOfDiversionParcelEvent")
        ever = set(
            events.objects.filter(parcel__in=ids).values_list("point_of_diversion", "parcel")
        )
        made = []
        linked = already = 0
        for number, values in headgates.items():
            parcel = on_site.get(number)
            if parcel is None:
                continue
            added = held = False
            for value in values:
                pair = (self._points[value].pk, parcel.pk)
                if pair in links:
                    held = True
                elif pair in ever:
                    self._comparison.kept.append(entry(
                        self._rows_of.get(number, []), f"Use area {number}",
                        reason=(
                            f"Its link to the point of diversion {value} was removed. "
                            "OpenH2O does not make it again."
                        ),
                    ))
                else:
                    made.append(PointOfDiversionParcel(
                        point_of_diversion=self._points[value], parcel=parcel
                    ))
                    links.add(pair)
                    added = True
                    self._comparison.note(
                        self._rows_of.get(number, []),
                        f"Use area {number} is linked to the point of diversion {value}.",
                        page_lists_it=True,
                    )
            if added:
                linked += 1
            elif held:
                already += 1
        # The change history is written by the database, so one insert records each link.
        PointOfDiversionParcel.objects.bulk_create(made, batch_size=2000)
        return linked, already

    def _linking_line(self, linked: int, already: int) -> str:
        areas = "1 use area" if linked == 1 else f"{linked} use areas"
        line = f"OpenH2O linked {areas} to {'its headgate' if linked == 1 else 'their headgates'}."
        if already:
            if already == 1:
                line += " Another 1 use area in the file was already linked to its headgate."
            else:
                line += (
                    f" Another {already} use areas in the file were already linked to their headgates."
                )
        return line
