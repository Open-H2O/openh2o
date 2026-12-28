# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keep one calculation run for each use area and month, before the database requires it.

The calculation has always kept one run for each use area and month by comparing with
the stored run, but the table had no rule against a second, and two calculations started
by hand at once could each save one. The next migration adds that rule. This step first
removes any repeats: it keeps the newest run of each repeated pair, the one the ledger's
charged groundwater already reads (``accounting.services.with_charged_extraction``, the
row's latest run), and deletes the older ones.

A calculation saves its groundwater row on the ledger in the same step as its run, so a
repeated run left a repeated row too. An open month is put right by its next calculation.
A finalized month is not calculated again, and would count its pumping twice beside one
run, so the older rows the calculation wrote for a repeated month go with their runs.
A person can enter or upload a row of the type Calculated too, so the type alone does not
say who wrote it. The calculation's own rows have no author, are dated the first of the
month and carry one of its two sentences; a row that differs in any of the three stays.

Each deletion goes through the recorded override with a reason, so the change history
records it and a finalized water year does not stop the upgrade. It prints how many runs
and ledger rows it removed, and prints nothing when there were no repeated runs.
"""

import datetime as dt
import sys

from django.db import migrations
from django.db.models import Count

# The two sentences the calculation writes, as accounting/ledger_words.py has them today.
CALCULATION_SENTENCES = (
    "ETAW met by groundwater (estimated): ETAW \u2212 ETAW met by surface water.",
    "Groundwater did not meet any of this month's ETAW, so the estimated groundwater "
    "extraction is zero.",
)

REMOVED_AT_UPGRADE = "Repeated calculation run removed at upgrade; the newest is kept"


def keep_newest_runs(apps, out=None):
    """Delete all but the newest run of each repeated (use area, month); return how many."""
    from accounting.locks import override

    out = out if out is not None else sys.stdout
    runs = apps.get_model("accounting", "CalculationRun")
    ledger = apps.get_model("parcels", "ParcelLedger")
    repeated = (
        runs.objects.values("parcel_id", "period")
        .annotate(n=Count("id"))
        .filter(n__gt=1)
    )
    older, older_rows = [], []
    for pair in repeated:
        ids = list(
            runs.objects.filter(parcel_id=pair["parcel_id"], period=pair["period"])
            .order_by("-created_at", "-id")
            .values_list("id", flat=True)
        )
        older.extend(ids[1:])
        year, month = pair["period"].split("-")
        rows = list(
            ledger.objects.filter(
                parcel_id=pair["parcel_id"], source_type="calculated",
                effective_date=dt.date(int(year), int(month), 1),
                created_by__isnull=True, description__in=CALCULATION_SENTENCES,
            ).order_by("-created_at", "-id").values_list("id", flat=True)
        )
        older_rows.extend(rows[1:])
    if not older:
        return 0
    with override(REMOVED_AT_UPGRADE):
        runs.objects.filter(id__in=older).delete()
        ledger.objects.filter(id__in=older_rows).delete()
    out.write(f"\n  Repeated calculation runs removed: {len(older)} (the newest of each kept). "
              f"Calculated ledger rows removed with them: {len(older_rows)}.\n")
    return len(older)


def forwards(apps, schema_editor):
    keep_newest_runs(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0057_over_delivery_help_text"),
        ("parcels", "0031_alter_parcel_options_alter_parcelledger_options_and_more"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
