# SPDX-License-Identifier: AGPL-3.0-or-later
# The two CalWATRS report template names, renamed on the rows already seeded (2026-12-07).
#
# seed_report_templates gets or creates each template by its report type, so a site seeded
# before the names changed keeps the old ones. This carries the new names onto such a site,
# once. Only a template still holding its exact old name moves; a name the site changed stays.
#
# The strings are COPIED here on purpose (the parcels 0009 rule): a migration keeps meaning
# what it meant on the day it ran and never imports live constants.
from django.db import migrations

#: report type -> (old name, new name)
RENAMES = {
    "calwatrs_a1": ("CalWATRS — Direct Use", "CalWATRS: Direct Use"),
    "calwatrs_a2": ("CalWATRS — To Storage", "CalWATRS: To Storage"),
}


def rename_templates(ReportTemplate):
    """Rename each template still carrying its old name. Returns the count."""
    moved = 0
    for report_type, (old, new) in RENAMES.items():
        moved += ReportTemplate.objects.filter(report_type=report_type, name=old).update(name=new)
    return moved


def rename(apps, schema_editor):
    rename_templates(apps.get_model("reporting", "ReportTemplate"))


class Migration(migrations.Migration):

    dependencies = [
        ("reporting", "0008_report_records_its_methodology"),
    ]

    operations = [
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
