# SPDX-License-Identifier: AGPL-3.0-or-later
"""The water system overview: identity card, published aggregates and links to the lists."""
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Min
from django.shortcuts import render
from django.utils import timezone
from drinking.models import (
    ACTIVITY_STATUS_CHOICES,
    FACILITY_TYPE_CHOICES,
    SampleResult,
    SystemFacility,
    SamplingPoint,
    SamplingSchedule,
    WaterSystem,
)


_POPULATION_SPLIT_FIELDS = (
    "population_residential",
    "population_non_transient",
    "population_transient",
)


_CONNECTION_SPLIT_FIELDS = (
    "connections_agricultural",
    "connections_combined",
    "connections_commercial",
    "connections_industrial",
    "connections_residential",
)


@login_required
def overview(request):
    """The water system's front door: who it is, what EPA publishes, where to go.

    Not an inventory. The 61-row facility table that used to live at the bottom
    of this page moved to :func:`facilities`, where it can be searched; what is
    left is the identity card, EPA's two published aggregates, and three counts
    that route to the three lists.

    Usually one system row, like SiteConfig — but a table, so a wholesaler or a
    consecutive system can be carried alongside.
    """
    systems = list(
        WaterSystem.objects
        .annotate(facility_count=Count("facilities", distinct=True))
        .order_by("pwsid")
    )

    # Two aggregate queries keyed by system id, zipped on in Python. NOT a
    # per-system .count() inside the loop (which grows with the row count), and
    # NOT a second Count() annotation on the queryset above: multiple joins on
    # one queryset multiply each other's counts, which is the exact bug the
    # sampling-points view's own comment warns about. Three queries total, at
    # one system or at thirty.
    point_counts = {
        row["facility__system"]: row["n"]
        for row in SamplingPoint.objects
        .values("facility__system")
        .annotate(n=Count("id"))
    }
    result_counts = {
        row["event__sampling_point__facility__system"]: row["n"]
        for row in SampleResult.objects.current()
        .values("event__sampling_point__facility__system")
        .annotate(n=Count("id"))
    }

    # The one "next due" line. One query for every
    # system's dated rows, earliest first, and the first per system kept in
    # Python -- the same no-per-system-query rule as the two aggregates above.
    next_due = {}
    for row in (
        SamplingSchedule.objects.filter(next_due__isnull=False)
        .select_related("analyte")
        .order_by("next_due", "pk")
    ):
        next_due.setdefault(row.system_id, row)

    # The summary panel's breakdowns, one query each for every system, keyed by
    # system id: facilities by status and by type, points with a result, and the
    # span of sample dates and the analytes measured.
    status_words, type_words = dict(ACTIVITY_STATUS_CHOICES), dict(FACILITY_TYPE_CHOICES)
    by_status, by_type = {}, {}
    for row in SystemFacility.objects.values("system", "activity_status", "facility_type"):
        word = status_words.get(row["activity_status"], row["activity_status"])
        by_status.setdefault(row["system"], {}).setdefault(word, 0)
        by_status[row["system"]][word] += 1
        kind = type_words.get(row["facility_type"], "No type")
        by_type.setdefault(row["system"], {}).setdefault(kind, 0)
        by_type[row["system"]][kind] += 1
    points_with_results = {
        row["facility__system"]: row["n"]
        for row in SamplingPoint.objects.filter(
            events__results__isnull=False,
            events__results__voided_at__isnull=True,
            events__results__replaced_by__isnull=True,
        )
        .values("facility__system")
        .annotate(n=Count("id", distinct=True))
    }
    spans = {
        row["event__sampling_point__facility__system"]: row
        for row in SampleResult.objects.current()
        .values("event__sampling_point__facility__system")
        .annotate(
            first=Min("event__sample_date"),
            last=Max("event__sample_date"),
            analytes=Count("analyte", distinct=True),
        )
    }

    today = timezone.localdate()
    for system in systems:
        system.facility_statuses = sorted(by_status.get(system.pk, {}).items())
        system.facility_types = sorted(by_type.get(system.pk, {}).items(), key=lambda kv: (-kv[1], kv[0]))
        system.points_with_results = points_with_results.get(system.pk, 0)
        span = spans.get(system.pk, {})
        system.first_sample = span.get("first")
        system.last_sample = span.get("last")
        system.analyte_count = span.get("analytes", 0)
        system.next_due_row = next_due.get(system.pk)
        # Worded the way the schedule page words it: the operator's date,
        # passed, and never a verdict on it.
        # A date given as a month has passed only after that month's last day.
        due = system.next_due_row
        system.next_due_passed = bool(
            due and due.next_due < (today.replace(day=1) if due.next_due_is_month else today)
        )
        system.sampling_point_count = point_counts.get(system.pk, 0)
        system.result_count = result_counts.get(system.pk, 0)
        # One boolean each, computed here rather than as eight chained {% if %}s
        # in the template. The splits render only when the deployment actually
        # holds one; otherwise the page says where they come from, because a
        # sentence naming the missing source is information and a column of
        # em-dashes is not.
        system.has_population_splits = any(
            getattr(system, name) is not None for name in _POPULATION_SPLIT_FIELDS
        )
        system.has_connection_splits = any(
            getattr(system, name) is not None for name in _CONNECTION_SPLIT_FIELDS
        )
        # The state each step of the sequence is in, computed here and
        # NEVER written into the template. The demonstration happens to hold 61
        # facilities, 27 points and 22,367 results; an onboarded system holds
        # none of those, and a numeral typed into the eyebrow would be a
        # sentence that is right on exactly one deployment.
        #
        # Derived from the three counts already gathered above — no fourth
        # aggregate query. Step 1 has no flag: inside the loop this system
        # exists, so it was onboarded (or admin-created, which is the same
        # evidence).
        system.step_points_done = system.sampling_point_count > 0
        system.step_results_done = system.result_count > 0

    return render(request, "drinking/overview.html", {"systems": systems})
