# SPDX-License-Identifier: AGPL-3.0-or-later
"""Load the demonstration's domestic wells, which are real published records.

Reads ``data/merced/domestic_wells.json``, chosen from the well completion
reports of the California Department of Water Resources (DWR) by
``fetch_merced_domestic_wells``. Needs no network.

A field the published index does not give (owner, state well number, pump,
capacity, year pumping began) stays blank: an invented value beside a real
report number would read as part of the record. ``seed_merced_details`` leaves
these wells alone for the same reason.

They have no use area and no meter, so no calculation reads them. Idempotent,
and safe to run by itself on a site that already holds the demonstration.
"""
import json
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from wells.models import Well, WellType

FIXTURE = Path(settings.BASE_DIR) / "data" / "merced" / "domestic_wells.json"

RECORD_SOURCE = "DWR Well Completion Reports; map point is the center of its section"

NOTE = (
    "DWR records this well as finished on {completed}. Its point on the map is the "
    "center of the one-mile section DWR recorded for it, and the well itself can be "
    "anywhere in that section. DWR's record does not say whether the well is still in "
    "use, so the demonstration sets the status Active."
)


class Command(BaseCommand):
    help = "Load the Merced demonstration's domestic wells from DWR's well completion reports."

    @transaction.atomic
    def handle(self, *args, **options):
        well_type = WellType.objects.filter(name__iexact="Domestic").first()
        if well_type is None:
            raise CommandError("WellType 'Domestic' not found. Run seed_well_types first.")

        rows = json.loads(FIXTURE.read_text())["wells"]
        created = 0
        for row in rows:
            completed = date.fromisoformat(row["completed"])
            # The IDs start MER-DOM-, never MER-W-: the seeds that rebuild the
            # invented wells delete every well whose ID starts that way.
            _, was_created = Well.objects.update_or_create(
                well_registration_id=row["registration_id"],
                defaults={
                    "name": row["wcr_number"],
                    "wcr_number": row["wcr_number"],
                    "well_type": well_type,
                    "record_source": RECORD_SOURCE,
                    "location": Point(row["longitude"], row["latitude"], srid=4326),
                    "status": "active",
                    "depth_ft": row["depth_ft"],
                    "screen_top_ft": row["screen_top_ft"],
                    "screen_bottom_ft": row["screen_bottom_ft"],
                    "casing_diameter_in": row["casing_diameter_in"],
                    "tested_yield_gpm": row.get("tested_yield_gpm"),
                    "notes": NOTE.format(
                        completed=f"{completed:%B} {completed.day}, {completed.year}"
                    ),
                },
            )
            created += was_created
        self.stdout.write(self.style.SUCCESS(
            f"Domestic wells: {created} created, {len(rows) - created} updated."
        ))
