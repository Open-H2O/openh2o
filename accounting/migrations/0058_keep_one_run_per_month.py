# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keep one calculation run for each use area and month, before the database requires it.

The calculation has always kept one run for each use area and month by comparing with
the stored run, but the table had no rule against a second, and two calculations started
by hand at once could each save one. The next migration adds that rule. This step first
removes any repeats: it keeps the newest run of each repeated pair, the one the ledger's
charged groundwater already reads (``accounting.services.with_charged_extraction``, the
row's latest run), and deletes the older ones.

Each deletion goes through the recorded override with a reason, so the change history
records it and a finalized water year does not stop the upgrade. It prints how many runs
it removed, and prints nothing when there were none.
"""

import sys

from django.db import migrations
from django.db.models import Count

REMOVED_AT_UPGRADE = "Repeated calculation run removed at upgrade; the newest is kept"


def keep_newest_runs(apps, out=None):
    """Delete all but the newest run of each repeated (use area, month); return how many."""
    from accounting.locks import override

    out = out if out is not None else sys.stdout
    runs = apps.get_model("accounting", "CalculationRun")
    repeated = (
        runs.objects.values("parcel_id", "period")
        .annotate(n=Count("id"))
        .filter(n__gt=1)
    )
    older = []
    for pair in repeated:
        ids = list(
            runs.objects.filter(parcel_id=pair["parcel_id"], period=pair["period"])
            .order_by("-created_at", "-id")
            .values_list("id", flat=True)
        )
        older.extend(ids[1:])
    if not older:
        return 0
    with override(REMOVED_AT_UPGRADE):
        runs.objects.filter(id__in=older).delete()
    out.write(f"\n  Repeated calculation runs removed: {len(older)} (the newest of each kept).\n")
    return len(older)


def forwards(apps, schema_editor):
    keep_newest_runs(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0057_over_delivery_help_text"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
