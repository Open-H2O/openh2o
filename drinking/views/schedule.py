# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sampling schedule: the operator's checklist and its add and edit forms."""
from collections import Counter
from datetime import date

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from drinking.forms import SamplingScheduleForm
from drinking.models import (
    SCHEDULE_FREQUENCY_CHOICES,
    SamplingPoint,
    SamplingSchedule,
    WaterSystem,
)


# ---------------------------------------------------------------------------
# The sampling schedule
# ---------------------------------------------------------------------------


def _visit_key(row):
    """Rows sampled at one visit share a point, a group, a frequency and dates.

    A row with no group is a visit of its own: nothing says it is taken with
    any other row.
    """
    group = " ".join(row.sample_group.split()).lower()
    if not group:
        return ("row", row.pk)
    return (
        row.sampling_point_id, group, row.frequency,
        row.last_done, row.next_due, row.next_due_is_month,
    )


def schedule_visits(rows):
    """The rows as visits, in the rows' own order (earliest date first).

    Each visit carries the first row's point, group, frequency and dates,
    ``rows`` (its rows, by name) and ``date_passed``.
    """
    visits = {}
    for row in rows:
        visit = visits.get(_visit_key(row))
        if visit is None:
            visit = visits[_visit_key(row)] = {
                "first": row,
                "sampling_point": row.sampling_point,
                "group": row.sample_group.strip(),
                "frequency": row.get_frequency_display(),
                "last_done": row.last_done,
                "next_due": row.next_due,
                "next_due_is_month": row.next_due_is_month,
                "date_passed": row.date_passed,
                "rows": [],
            }
        visit["rows"].append(row)
    for visit in visits.values():
        visit["rows"].sort(key=lambda r: r.label.lower())
    # Earliest date first, undated last; then by point and group.
    return sorted(
        visits.values(),
        key=lambda v: (
            v["next_due"] is None,
            v["next_due"] or date.min,
            v["sampling_point"].ps_code if v["sampling_point"] else "~",
            v["group"].lower(),
        ),
    )


def schedule_summary(rows, visits):
    """The figures over the Schedule list, for every row the filters select.

    What the schedule holds: visits, analytes and sampling points, the rows
    in each group and at each frequency, and the span of the dates. It lists
    no gaps and judges no date.
    """
    groups, frequencies = Counter(), Counter()
    order = {key: i for i, (key, _) in enumerate(SCHEDULE_FREQUENCY_CHOICES)}
    labels = dict(SCHEDULE_FREQUENCY_CHOICES)
    for row in rows:
        groups[row.sample_group.strip() or "No group"] += 1
        frequencies[row.frequency] += 1
    due = [row for row in rows if row.next_due]
    done = [row.last_done for row in rows if row.last_done]
    earliest = min(due, key=lambda r: r.next_due) if due else None
    latest = max(due, key=lambda r: r.next_due) if due else None
    return {
        "visits": len(visits),
        "rows": len(rows),
        "points": len({row.sampling_point_id for row in rows if row.sampling_point_id}),
        "groups": sorted(groups.items(), key=lambda item: (item[0] == "No group", -item[1], item[0])),
        "frequencies": [
            (labels[key], count)
            for key, count in sorted(frequencies.items(), key=lambda item: order.get(item[0], 99))
        ],
        "earliest": earliest,
        "latest": latest,
        "last_done": max(done) if done else None,
    }


@login_required
def schedule(request):
    """The operator's sampling checklist, by the date they set, one row per visit.

    Earliest date first (the model's ordering), so a date that has passed
    leads the list; rows with no date last. A passed date is worded as the
    operator's own ("past the date you set") and never as a verdict: the
    platform holds the schedule and does not judge it.

    The filters are plain GET params (sampling point, group, frequency, the
    year a row is next due), so a filtered view is a shareable URL; the
    summary panel counts what they select.
    """
    system = WaterSystem.objects.order_by("pwsid").first()
    every = (
        SamplingSchedule.objects.filter(system=system)
        .select_related("analyte", "sampling_point")
        if system is not None
        else SamplingSchedule.objects.none()
    )
    point_id = request.GET.get("sampling_point", "").strip()
    group = request.GET.get("group", "").strip()
    frequency = request.GET.get("frequency", "").strip()
    due_year = request.GET.get("due", "").strip()

    queryset = every
    if point_id.isdigit():
        queryset = queryset.filter(sampling_point_id=point_id)
    if group:
        queryset = queryset.filter(sample_group__iexact=group)
    if frequency in dict(SCHEDULE_FREQUENCY_CHOICES):
        queryset = queryset.filter(frequency=frequency)
    if due_year.isdigit():
        queryset = queryset.filter(next_due__year=int(due_year))

    rows = list(queryset)
    today = timezone.localdate()
    first_of_month = today.replace(day=1)
    for row in rows:
        # A date given as a month has passed only after that month's last day.
        row.date_passed = bool(row.next_due) and row.next_due < (
            first_of_month if row.next_due_is_month else today
        )
    visits = schedule_visits(rows)

    present = dict(SCHEDULE_FREQUENCY_CHOICES)
    held = set(every.values_list("frequency", flat=True))
    return render(
        request,
        "drinking/schedule.html",
        {
            "system": system,
            "has_any": every.exists(),
            "rows": rows,
            "visits": visits,
            "summary": schedule_summary(rows, visits),
            "today": today,
            "filtered": bool(point_id or group or frequency or due_year),
            "point_id": point_id,
            "group": group,
            "frequency": frequency,
            "due_year": due_year,
            "sampling_points": SamplingPoint.objects.filter(
                schedule_rows__in=every
            ).distinct().order_by("ps_code"),
            "groups": sorted(
                {g.strip() for g in every.values_list("sample_group", flat=True) if g.strip()},
                key=str.lower,
            ),
            "frequencies": [(k, present[k]) for k, _ in SCHEDULE_FREQUENCY_CHOICES if k in held],
            "due_years": sorted(
                {d.year for d in every.exclude(next_due=None).values_list("next_due", flat=True)}
            ),
        },
    )


@login_required
def schedule_add(request):
    """Add one row to the schedule; no system yet says Onboard first."""
    system = WaterSystem.objects.order_by("pwsid").first()
    if system is None:
        return render(request, "drinking/schedule_form.html", {"system": None})

    if request.method == "POST":
        form = SamplingScheduleForm(request.POST, system=system)
        if form.is_valid():
            form.save()
            return redirect("drinking:schedule")
    else:
        form = SamplingScheduleForm(system=system)
    return render(
        request,
        "drinking/schedule_form.html",
        {"form": form, "system": system, "row": None},
    )


@login_required
def schedule_edit(request, pk):
    """Edit one schedule row: typically the two dates, after a sample is taken."""
    row = get_object_or_404(SamplingSchedule.objects.select_related("system"), pk=pk)
    if request.method == "POST":
        form = SamplingScheduleForm(request.POST, instance=row, system=row.system)
        if form.is_valid():
            form.save()
            return redirect("drinking:schedule")
    else:
        form = SamplingScheduleForm(instance=row, system=row.system)
    return render(
        request,
        "drinking/schedule_form.html",
        {"form": form, "system": row.system, "row": row},
    )
