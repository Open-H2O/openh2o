# SPDX-License-Identifier: AGPL-3.0-or-later
"""Management command that imports wells from a CSV or Shapefile.

Reads each record (deriving a Point location from lat/lon columns or
geometry, in SRID 4326) and creates Well rows. Run it to load an agency's
well inventory; use --dry-run to preview without writing to the database.

**The alias table.** The first four fields below keep their own
override flags from this command's first version; the rest read one fixed
column name each, matching the state's and an agency's own well exports
(six-shapes-2026-09 shape-4 `wells.csv`, header read 2026-09-20). This is the
whole table; `docs/DATA-IMPORT.md`'s wells section names the same columns and
a test (`tests/test_data_import_doc_matches_commands.py`) keeps the two from
drifting apart again.

    Well field              Column read           Override flag
    ----------------------  --------------------  ------------------
    name                    WELL_NAME             --name-field
    location (lat/lon)      LATITUDE / LONGITUDE  --lat-field / --lon-field
    well_registration_id    WELL_REG_ID           --reg-id-field
    wcr_number              wcr_number            (none)
    owner_name              owner_name            (none)
    depth_ft                depth_ft              (none)
    casing_diameter_in      casing_diameter_in    (none)
    capacity_gpm            capacity_gpm          (none)
    year_pumping_began      year_pumping_began    (none)
    well_type               well_type             (none)

`WELL_REG_ID` is this agency's OWN local registration id
(`Well.well_registration_id` -- the well page's own help text calls it "this
agency's local registry identifier"). `wcr_number` is the STATE's identifier,
the DWR Well Completion Report number -- a different field, never read from
the same column as `WELL_REG_ID` even when a file happens to carry the same
value in both (the state's number is read from its own `wcr_number`
column).

`well_type` is matched case-insensitively against an existing `WellType`
name. `WellType` is seeded reference data, the same kind `WaterRightType` is
for the rights importer, so an unmatched value is never used to create a new
type: it is reported as a warning and the well imports with no type.

Any column in the file that is none of the above is read by the parser but
not written anywhere; each one is reported once as a warning ("column X not
read"), never an error -- the file still imports.

A row is compared with the well on file that has its registration ID, else its
WCR number, else its name (``wells/well_compare.py``, which also says what a row
with none of the three is). A value that differs is listed, and saved on the well
only with ``--accept-changes``. A blank cell changes nothing.
"""
from __future__ import annotations

import csv
import os
from decimal import Decimal, InvalidOperation

from django.contrib.gis.gdal import DataSource
from django.contrib.gis.geos import Point
from django.core.management.base import CommandError
from django.db import transaction

from core import import_commands
from core.import_compare import Comparison, apply_changes, entry
from wells import well_compare
from wells.models import Well, WellType

DEFAULT_NAME_FIELD = "WELL_NAME"
DEFAULT_LAT_FIELD = "LATITUDE"
DEFAULT_LON_FIELD = "LONGITUDE"
DEFAULT_REG_ID_FIELD = "WELL_REG_ID"

#: Extra Well fields read beyond the original four.
#: {Well field name: column name read}. Fixed spellings, no override flag --
#: see the module docstring's table.
EXTRA_COLUMNS = {
    "wcr_number": "wcr_number",
    "owner_name": "owner_name",
    "depth_ft": "depth_ft",
    "casing_diameter_in": "casing_diameter_in",
    "capacity_gpm": "capacity_gpm",
    "year_pumping_began": "year_pumping_began",
    "well_type": "well_type",
}

#: Which EXTRA_COLUMNS fields parse as Decimal (the rest are text, an int, or
#: the well_type lookup, each handled on its own below).
DECIMAL_EXTRA_FIELDS = {"depth_ft", "casing_diameter_in", "capacity_gpm"}

#: The `web` container carries no bind mount to the host filesystem (checked
#: against docker-compose.yml: no volume maps a host directory in) -- a bare
#: path the operator can see on their own machine only ever resolves inside
#: the container by accident. `docker compose cp` is the only way a file
#: gets from the host into it.
NO_BIND_MOUNT_MESSAGE = (
    "The web container has no bind mount to your host filesystem; a bare "
    "path only resolves inside the container. Copy the file in first: "
    "`docker compose cp {path} web:/tmp/`, then re-run this command with "
    "the path under /tmp/ (for example `/tmp/{name}`)."
)


class Command(import_commands.ComparingImportCommand):
    import_name = "wells"
    help = "Import wells from CSV or Shapefile."
    file_help = "Path to the input file (CSV or Shapefile)."
    dry_run_help = "Report what would be imported without writing to the database."
    accept_changes_help = (
        "Save the values that differ from the wells on file. The command saves new wells "
        "and only lists the differences when run without this option."
    )

    def add_import_arguments(self, parser):
        parser.add_argument(
            "--format",
            choices=["csv", "shapefile"],
            default=None,
            help="File format. Auto-detected from extension if not provided.",
        )
        parser.add_argument(
            "--name-field",
            default=DEFAULT_NAME_FIELD,
            help=f"Field name containing the well name (default: {DEFAULT_NAME_FIELD}).",
        )
        parser.add_argument(
            "--lat-field",
            default=DEFAULT_LAT_FIELD,
            help=f"Field name containing latitude (CSV only, default: {DEFAULT_LAT_FIELD}).",
        )
        parser.add_argument(
            "--lon-field",
            default=DEFAULT_LON_FIELD,
            help=f"Field name containing longitude (CSV only, default: {DEFAULT_LON_FIELD}).",
        )
        parser.add_argument(
            "--reg-id-field",
            default=DEFAULT_REG_ID_FIELD,
            help=(
                "Column holding each well's Local registration ID, the site's own "
                f"number for the well. Default: {DEFAULT_REG_ID_FIELD}. The DWR Well "
                "Completion Report number is a different field, read only from the "
                "column wcr_number."
            ),
        )
        parser.add_argument(
            "--skip-duplicates",
            action="store_true",
            help=(
                "Accepted and changes nothing. The command always compares a row with the "
                "well on file and never adds a second copy of it."
            ),
        )

    def import_file(self, options):
        file_path = options["file_path"]
        dry_run = options["dry_run"]
        names = {
            key: options[f"{key}_field"] for key in ("name", "lat", "lon", "reg_id")
        }

        if not os.path.exists(file_path):
            raise CommandError(
                f"File not found: {file_path}\n"
                + NO_BIND_MOUNT_MESSAGE.format(
                    path=file_path, name=os.path.basename(file_path)
                )
            )

        fmt = self._detect_format(file_path, options["format"])

        if dry_run:
            self.stdout.write(self.style.WARNING("[DRY RUN] No records will be written."))

        if fmt == "csv":
            self._refuse_unknown_headings(file_path, names)
        known_columns = {*names.values(), *EXTRA_COLUMNS.values()}
        self._report_columns(file_path, fmt, known_columns, dry_run)

        # WellType is seeded reference data (like WaterRightType for the
        # rights importer): looked up, never created here.
        type_by_name = {t.name.lower(): t for t in WellType.objects.all()}

        comparison = Comparison(
            "wells", os.path.basename(file_path), dry_run=dry_run,
            accept_changes=options["accept_changes"], lists=True,
        )
        records = self._load_records(
            file_path, fmt, names["name"], names["lat"], names["lon"], names["reg_id"]
        )
        # A CSV file's rows are numbered as a spreadsheet numbers them.
        first = 2 if fmt == "csv" else 1
        rows = [
            self._row(line, rec, type_by_name, comparison)
            for line, rec in enumerate(records, start=first)
        ]
        with transaction.atomic():
            new = well_compare.compare_wells(rows, comparison)
            self._save_new(new, first, comparison, dry_run)
            apply_changes(comparison, user=None)

        for note in comparison.notes:
            self.stdout.write(
                self.style.WARNING(f"  Row {note['rows'][0]}: {note['reason']}")
            )
        for refused in comparison.refused:
            self.stdout.write(
                self.style.ERROR(f"  Row {refused['rows'][0]}: {refused['reason']}")
            )
        import_commands.write_comparison(self.stdout, comparison)
        verb = "Would import" if dry_run else "Imported"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {comparison.new} wells, {comparison.unchanged} already on file "
                f"and unchanged, {len(comparison.refused)} errors"
            )
        )
        return comparison

    def _detect_format(self, file_path: str, fmt: str | None) -> str:
        """Return the explicit format, or the one the file extension implies."""
        # Auto-detect format from extension
        if fmt is None:
            ext = os.path.splitext(file_path)[1].lower()
            if ext == ".csv":
                fmt = "csv"
            elif ext == ".shp":
                fmt = "shapefile"
            else:
                raise CommandError(
                    f"Cannot detect format from extension '{ext}'. Use --format."
                )
        return fmt

    def _refuse_unknown_headings(self, file_path, names):
        """Stop on a file that names no well: none of the name or location headings."""
        with open(file_path, newline="", encoding="utf-8-sig") as f:
            header = list(csv.DictReader(f).fieldnames or [])
        wanted = [names["name"], names["lat"], names["lon"]]
        if not set(wanted) & set(header):
            raise CommandError(
                f"The file does not have any of the columns {', '.join(wanted)}. Its columns are: "
                f"{', '.join(header) or 'none'}. Rename them, or name your columns with "
                "--name-field, --lat-field and --lon-field."
            )

    def _row(self, line, rec, type_by_name, comparison):
        """One record of the file as a well row; an unreadable value is noted."""
        values = {}
        for field, key in (("name", "name"), ("well_registration_id", "reg_id"),
                           ("wcr_number", "wcr_number"), ("owner_name", "owner_name")):
            if rec.get(key):
                values[field] = rec[key]
        for field in DECIMAL_EXTRA_FIELDS:
            raw = rec.get(field)
            if raw:
                try:
                    number = Decimal(raw)
                except InvalidOperation:
                    number = None
                if number is None or not number.is_finite():
                    comparison.note(
                        [line], f"'{field}' value '{raw}' is not a number; left blank."
                    )
                else:
                    values[field] = number
        raw_year = rec.get("year_pumping_began")
        if raw_year:
            try:
                values["year_pumping_began"] = int(float(raw_year))
            except (ValueError, OverflowError):
                comparison.note(
                    [line],
                    f"'year_pumping_began' value '{raw_year}' is not a number; left blank.",
                )
        raw_type = (rec.get("well_type") or "").strip()
        if raw_type:
            well_type = type_by_name.get(raw_type.lower())
            if well_type is None:
                comparison.note(
                    [line], f"well type '{raw_type}' not found; no well type was read."
                )
            else:
                values["well_type"] = well_type
        location = rec.get("location")
        return well_compare.WellRow(
            line, values, location,
            refuse=["The coordinates cannot be read."] if rec.get("unreadable") else [],
            new_refuse=[] if location is not None else ["The coordinates are missing."],
        )

    def _save_new(self, rows, first, comparison, dry_run):
        """Create the new wells, one savepoint each."""
        for row in rows:
            values = dict(row.values)
            values.setdefault(
                "name",
                values.get("well_registration_id") or f"Well {row.line - first + 1}",
            )
            if dry_run:
                comparison.new += 1
                continue
            try:
                with transaction.atomic():
                    Well.objects.create(location=row.location, **values)
            except Exception as exc:
                comparison.refused.append(
                    entry([row.line], values["name"], reason=f"{type(exc).__name__}: {exc}")
                )
            else:
                comparison.new += 1

    def _report_columns(self, file_path, fmt, known_columns, dry_run):
        """Warn on every column the file carries that this command does not
        read, always; on --dry-run also print the full read/ignored split."""
        if fmt == "csv":
            with open(file_path, newline="", encoding="utf-8-sig") as f:
                header = list(csv.DictReader(f).fieldnames or [])
        elif fmt == "shapefile":
            try:
                ds = DataSource(file_path)
                header = list(ds[0].fields)
            except Exception:
                return
        else:
            return

        read_cols = [c for c in header if c in known_columns]
        ignored_cols = [c for c in header if c not in known_columns]

        for col in ignored_cols:
            self.stdout.write(self.style.WARNING(f"  column {col} not read"))

        if dry_run:
            self.stdout.write(f"Columns that will be read: {', '.join(read_cols)}")
            self.stdout.write(f"Columns that will be ignored: {', '.join(ignored_cols)}")

    def _load_records(self, file_path, fmt, name_field, lat_field, lon_field, reg_id_field):
        if fmt == "csv":
            with open(file_path, newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    name = row.get(name_field, "").strip()
                    reg_id = row.get(reg_id_field, "").strip() or None
                    location = None
                    unreadable = False
                    try:
                        lat_raw = (row.get(lat_field) or "").strip()
                        lon_raw = (row.get(lon_field) or "").strip()
                        if lat_raw and lon_raw:
                            location = Point(float(lon_raw), float(lat_raw), srid=4326)
                    except (ValueError, TypeError):
                        unreadable = True

                    rec = {
                        "name": name, "reg_id": reg_id, "location": location,
                        "unreadable": unreadable,
                    }
                    for well_field, column in EXTRA_COLUMNS.items():
                        raw = row.get(column, "")
                        rec[well_field] = raw.strip() if raw else ""
                    yield rec

        elif fmt == "shapefile":
            try:
                ds = DataSource(file_path)
            except Exception as exc:
                raise CommandError(f"Failed to open shapefile with GDAL: {exc}")

            layer = ds[0]
            for feature in layer:
                name_val = ""
                reg_id_val = None
                try:
                    name_val = str(feature[name_field].value).strip()
                except Exception:
                    pass
                try:
                    reg_id_val = str(feature[reg_id_field].value).strip() or None
                except Exception:
                    pass

                location = None
                try:
                    geom = feature.geom
                    if geom is not None:
                        # Use centroid if not already a point
                        if geom.geom_type.upper() == "POINT":
                            lon, lat = geom.coords[0], geom.coords[1]
                        else:
                            centroid = geom.centroid
                            lon, lat = centroid.coords[0], centroid.coords[1]
                        srid = geom.srid or 4326
                        pt = Point(lon, lat, srid=srid)
                        if srid != 4326:
                            pt.transform(4326)
                        location = pt
                except Exception:
                    pass

                rec = {"name": name_val, "reg_id": reg_id_val, "location": location}
                for well_field, column in EXTRA_COLUMNS.items():
                    try:
                        raw = str(feature[column].value).strip()
                    except Exception:
                        raw = ""
                    rec[well_field] = raw
                yield rec
