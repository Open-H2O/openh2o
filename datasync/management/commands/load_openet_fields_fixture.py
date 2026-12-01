# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Load the demonstration's figures from OpenET's field list into an empty database.

The file (``data/merced/openet_fields.json``) holds what OpenET's field list sent for the
OpenET fields that overlap the demonstration's use areas: each field's number and acres,
each field's outline, each use area's acres inside each field, and each field's monthly crop
ET and rain in millimetres, exactly as sent, with the day they were received. An outline is
stored as the field's geometry (a polygon is kept as a one-part multipolygon); a field the
file gives no outline keeps none. The shares are stored as the file states them and are not
worked out again from the outlines.

A second file (``data/merced/openet_fields_whole_area.json.gz``, gzipped) holds every other
OpenET field inside the demonstration's boundary, the Map page's crop ET layer: no shares, and
each field marked ``whole_area_only`` as a ``--whole-area`` lookup listed it. A file is read as
gzip when its first bytes say so.

**Every row must say when it was received.** A field or month without a received day, a
month received before it ended, an overlap naming a use area this database does not have,
or an overlap or month naming a field the file does not list, is refused with nothing
written, and the command says which and how to fix it.

After loading, each use area's months are recorded from its fields
(``datasync.crop_et.record_received_months``): a month with no record yet is recorded at the
use area's share of its fields' crop ET; a recorded month keeps its figure.

Usage:
    python manage.py load_openet_fields_fixture
    python manage.py load_openet_fields_fixture --fixture /path/to/openet_fields.json
"""

import datetime as dt
import gzip
import json
from decimal import Decimal
from pathlib import Path

from django.contrib.gis.geos import GEOSGeometry, MultiPolygon
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from datasync import crop_et
from datasync.models import OpenETField, OpenETFieldMonth, OpenETFieldShare
from parcels.models import Parcel

DEFAULT_FIXTURE = "data/merced/openet_fields.json"


def _day(text):
    try:
        return dt.date.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def _problems(payload):
    """Why the file cannot be loaded as what OpenET's field list sent, as a list of sentences."""
    problems = []
    listed = set()
    for row in payload.get("fields", []):
        listed.add(row.get("field_id"))
        if _day(row.get("received_on")) is None:
            problems.append(f"field {row.get('field_id')}: no received day")
    for row in payload.get("months", []):
        label = f"field {row.get('field_id')} {row.get('month')}"
        received = _day(row.get("received_on"))
        if received is None:
            problems.append(f"{label}: no received day")
            continue
        try:
            first = crop_et.month_first(str(row.get("month")))
        except (TypeError, ValueError):
            problems.append(f"{label}: the month is not a month")
            continue
        if received <= crop_et.last_day(first):
            problems.append(f"{label}: received {received} before the month ended")
        if row.get("field_id") not in listed:
            problems.append(f"{label}: the field is not listed in the file")
    for row in payload.get("shares", []):
        if row.get("field_id") not in listed:
            problems.append(
                f"{row.get('parcel_number')} overlap with field {row.get('field_id')}: "
                "the field is not listed in the file"
            )
    return problems


def _outline(value):
    """A field's outline from the file as a multipolygon in longitude and latitude, or None."""
    if not value:
        return None
    geometry = GEOSGeometry(json.dumps(value), srid=4326)
    if geometry.geom_type == "Polygon":
        geometry = MultiPolygon(geometry, srid=4326)
    return geometry


def _depth(value):
    return None if value in (None, "") else Decimal(str(value))


class Command(BaseCommand):
    help = (
        "Load data/merced/openet_fields.json: OpenET's fields, each use area's acres inside "
        "them, and their monthly crop ET and rain. Refuses before writing anything if a row "
        "has no received day or names a use area this database does not have."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--fixture", default=DEFAULT_FIXTURE, help=f"File to load (default: {DEFAULT_FIXTURE})"
        )

    def handle(self, *args, **options):
        fixture = Path(options["fixture"])
        if not fixture.exists():
            raise CommandError(f"File not found: {fixture}")
        raw = fixture.read_bytes()
        # The whole area's file is gzipped (it is tens of megabytes as text); read by its first bytes.
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        payload = json.loads(raw)

        # --- Every row checked first. Nothing below this block writes. ---
        problems = _problems(payload)
        if problems:
            raise CommandError(
                f"{len(problems)} row(s) in {fixture} cannot be loaded: "
                + "; ".join(problems[:5])
                + (" …" if len(problems) > 5 else "")
                + "\n  Nothing was written."
            )
        wanted = {row["parcel_number"] for row in payload["shares"]}
        parcels = Parcel.objects.in_bulk(wanted, field_name="parcel_number")
        missing = sorted(wanted - set(parcels))
        if missing:
            raise CommandError(
                f"{len(missing)} use area(s) in {fixture} are not in this database: "
                + ", ".join(missing[:5])
                + (" …" if len(missing) > 5 else "")
                + "\n  Nothing was written. Seed the use areas first:\n"
                "    python manage.py seed_merced --skip-auto-populate"
            )

        with transaction.atomic():
            # A row the database holds already is updated; the rest are written in bulk, since the
            # whole area's file holds thousands of fields and hundreds of thousands of months.
            held = OpenETField.objects.in_bulk([row["field_id"] for row in payload["fields"]], field_name="field_id")
            fields, new_fields = {}, []
            for row in payload["fields"]:
                values = {
                    "area_acres": _depth(row.get("area_acres")),
                    "geometry": _outline(row.get("outline")),
                    "received_on": _day(row["received_on"]),
                    "whole_area_only": row.get("whole_area_only") is True,
                }
                field = held.get(row["field_id"])
                if field is None:
                    field = OpenETField(field_id=row["field_id"], **values)
                    new_fields.append(field)
                else:
                    for name, value in values.items():
                        setattr(field, name, value)
                    field.save()
                fields[row["field_id"]] = field
            OpenETField.objects.bulk_create(new_fields, batch_size=1000)
            for row in payload["shares"]:
                OpenETFieldShare.objects.update_or_create(
                    parcel=parcels[row["parcel_number"]],
                    field=fields[row["field_id"]],
                    defaults={"overlap_acres": Decimal(str(row["overlap_acres"]))},
                )
            months = set()
            held_months = {
                (stored.field_id, stored.month): stored
                for stored in OpenETFieldMonth.objects.filter(field__in=[f.pk for f in held.values()])
            }
            new_months = []
            for row in payload["months"]:
                first = crop_et.month_first(str(row["month"]))
                field = fields[row["field_id"]]
                values = {
                    "et_mm": _depth(row.get("et_mm")),
                    "pr_mm": _depth(row.get("pr_mm")),
                    "received_on": _day(row["received_on"]),
                }
                stored = held_months.get((field.pk, first))
                if stored is None:
                    new_months.append(OpenETFieldMonth(field=field, month=first, **values))
                else:
                    for name, value in values.items():
                        setattr(stored, name, value)
                    stored.save()
                months.add(crop_et.month_text(first))
            OpenETFieldMonth.objects.bulk_create(new_months, batch_size=2000)
            recorded = 0
            for parcel in sorted(parcels.values(), key=lambda p: p.parcel_number):
                recorded += len(crop_et.record_received_months(parcel, months))

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(fields)} OpenET fields, {len(payload['shares'])} overlaps with "
                f"{len(parcels)} use areas and {len(payload['months'])} field months from {fixture}; "
                f"{recorded} use area months recorded."
            )
        )
