# SPDX-License-Identifier: AGPL-3.0-or-later
"""Add Domestic to the well types of a site that already has some.

``seed_well_types`` writes the list when a site is set up, and an upgrade does
not run it again, so a site set up earlier would never get the new type. An
empty list stays empty: it belongs to a new site, whose seed writes Domestic
with the rest, or to a site with the wells module off, whose tables hold nothing.
"""
from django.db import migrations


def add_domestic(apps, schema_editor):
    WellType = apps.get_model("wells", "WellType")
    if WellType.objects.exists() and not WellType.objects.filter(name__iexact="Domestic").exists():
        WellType.objects.create(name="Domestic", description="Household supply well")


class Migration(migrations.Migration):

    dependencies = [
        ("wells", "0010_well_record_source"),
    ]

    operations = [
        migrations.RunPython(add_domestic, migrations.RunPython.noop),
    ]
