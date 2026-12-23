# The demonstration's five surface districts become surface water service areas.
#
# seed_merced_ledgers built each district's zone as an "Other area" (zone_type
# "custom"), the only type there was for land whose use areas share a surface-water
# allocation. 0018 adds that type; this migration moves the rows an earlier seed
# wrote, so a re-seed finds them by name with the type it now writes.
#
# Only a demonstration district is touched: an "Other area" whose name starts with
# the seed's prefix and ends with a "-DEMO)" right id. A zone an agency named for
# itself is left alone. The strings are COPIED here on purpose (the accounting 0028
# rule): a migration keeps meaning what it meant on the day it ran and never imports
# the live constants. The zone's history triggers stay on, so each zone's history
# shows the change of type like any other edit. No figure reads the type: the ledger
# only ever asks whether a zone is a management area.
from django.db import migrations

PREFIX = "MER Surface Service Area: "
SUFFIX = "-DEMO)"


def _move(apps, old, new):
    Zone = apps.get_model("geography", "Zone")
    for zone in Zone.objects.filter(zone_type=old, name__startswith=PREFIX, name__endswith=SUFFIX):
        zone.zone_type = new
        # updated_at too, so the zones' cached map layer (keyed on the last edit) is built again.
        zone.save(update_fields=["zone_type", "updated_at"])


def forward(apps, schema_editor):
    _move(apps, "custom", "service_area")


def backward(apps, schema_editor):
    _move(apps, "service_area", "custom")


class Migration(migrations.Migration):

    dependencies = [
        ("geography", "0018_zone_type_service_area"),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
