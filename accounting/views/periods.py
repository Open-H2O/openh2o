# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reporting periods: the list, a period's detail page, creating one, running its calculation and finalizing it."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.history import change_note
from accounting import finalize, fingerprints
from accounting.engine_run import (
    create_request,
    end_interrupted,
    restart_if_stranded,
    start_calculation,
)
from accounting.locks import finalized_message
from accounting.forms import PeriodFinalizeForm, ReportingPeriodForm
from accounting.models import AllocationPlan, CalculationRequest, CalculationRun, ReportingPeriod
from accounting.statements import (
    cached_comparison,
    card_context,
)
from core.access import admin_required
from accounting.services import create_water_year, water_year_created_sentence
from parcels.models import ParcelLedger


# ---------------------------------------------------------------------------
# Reporting Periods
# ---------------------------------------------------------------------------


def _period_row_figures(period: ReportingPeriod) -> dict:
    """Where one water year stands, for its row on the Water years list.

    How many of its months have a calculation and when the last was made (the
    calculation runs, one per use area and month), the latest calculation
    request when it is waiting, running or stopped, the current ledger
    entries, and its allocations against their use by water type (the
    Allocations list's own subtotals, so the two pages agree).
    """
    from accounting.views.allocations import _allocation_figures, _allocation_subtotals

    runs = CalculationRun.objects.filter(
        period_start__gte=period.start_date, period_start__lte=period.end_date
    )
    months_total = (
        (period.end_date.year - period.start_date.year) * 12
        + period.end_date.month - period.start_date.month + 1
    )
    latest = (
        CalculationRequest.objects.filter(reporting_period=period)
        .order_by("-requested_at", "-pk").first()
    )
    plans = AllocationPlan.objects.filter(reporting_period=period).select_related(
        "zone", "water_type", "reporting_period"
    )
    subtotals, _by_period = _allocation_subtotals(plans)
    figures = _allocation_figures(plans)
    for row in subtotals:
        row["used"] = sum(
            f["used"] for f in figures.values() if f["water_type"].name == row["water_type__name"]
        )
        row["is_groundwater"] = any(
            f.get("is_groundwater") for f in figures.values()
            if f["water_type"].name == row["water_type__name"]
        )
    return {
        "months_done": runs.values("period").distinct().count(),
        "months_total": months_total,
        "last_calculated": runs.aggregate(last=Max("created_at"))["last"],
        "request": latest if latest and latest.status in ("queued", "running", "failed") else None,
        "ledger_count": ParcelLedger.objects.current().filter(reporting_period=period).count(),
        "kinds": subtotals,
    }


@login_required
def periods_list(request):
    """The water years, newest first, each with where it stands.

    A site has a handful of water years, so there is no search: each row says
    whether the year is open, how much of it is calculated and when, how many
    ledger entries it holds, and its allocations against their use.
    """
    queryset = ReportingPeriod.objects.order_by("-start_date")

    paginator = Paginator(queryset, 25)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)
    for period in page_obj:
        period.row = _period_row_figures(period)

    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
    }

    if request.headers.get("HX-Request"):
        return render(
            request, "accounting/partials/_periods_list_results.html", context
        )

    return render(request, "accounting/periods_list.html", context)


#: Who a finished calculation is credited to when no person pressed the button.
_CALCULATION_WHO = {
    "schedule": "the nightly schedule",
    "diversion_saved": "a saved record",
    "ledger_saved": "a saved record",
    "record_voided": "a voided record",
    "record_corrected": "a corrected record",
    "command": "the command line",
}


#: What the card's badge says for each finished state (badge class, words).
_CALCULATION_BADGE = {
    "succeeded": ("badge-green", "Finished"),
    "finished_with_notes": ("badge-amber", "Finished, with notes"),
    "failed": ("badge-orange", "Stopped"),
}


def _calculation_card_context(period):
    """What the period page's Calculation card shows: the latest run for this period.

    ``error_detail`` is deliberately never put here: it is for an
    administrator on Site Health, not for the period page's readers.
    """
    latest = (
        CalculationRequest.objects.filter(reporting_period=period)
        .select_related("requested_by")
        .order_by("-requested_at", "-pk")
        .first()
    )
    if latest is None:
        return {"calculation": None, "calculation_active": False}
    if latest.status == "running" and end_interrupted():
        # Its worker died (a restart during the run): say how it ended.
        latest.refresh_from_db()
    active = latest.status in ("queued", "running")
    total = len(latest.months or [])
    context = {
        "calculation": latest,
        "calculation_active": active,
        "calculation_month_number": min(latest.months_done + 1, total) if total else 0,
        "calculation_month_total": total,
    }
    if latest.trigger == "screen":
        context["calculation_who"] = (
            str(latest.requested_by) if latest.requested_by else "a person"
        )
    else:
        context["calculation_who"] = _CALCULATION_WHO.get(latest.trigger, "")
    # The run's notes: sentences above, table groups in one table below them
    # (2026-10-12). A run from before stores sentences only.
    notes = latest.notes or []
    context["calculation_note_sentences"] = [n for n in notes if not isinstance(n, dict)]
    context["calculation_note_table"] = [n for n in notes if isinstance(n, dict)]
    badge = _CALCULATION_BADGE.get(latest.status)
    if badge:
        context["calculation_badge_class"], context["calculation_badge_text"] = badge
    return context


def months_without_rain(period):
    """The year's months calculated with no rain counted, oldest first, each with its use areas.

    Read from each use area month's latest calculation, whose rain step records whether the
    month had rain on record (``accounting.steps.subtract_effective_precip``). A month
    calculated before that record existed is not listed. Same shape as
    ``accounting.finalize.waiting``: ``[{"month", "period", "use_areas", "more"}]``.
    """
    from django.db.models import Subquery

    from accounting.models import CalculationRun

    in_year = CalculationRun.objects.filter(
        period_start__gte=period.start_date, period_start__lte=period.end_date
    )
    latest = in_year.order_by("parcel_id", "period", "-created_at", "-pk").distinct("parcel_id", "period")
    step = "subtract_effective_precip"
    runs = (
        CalculationRun.objects.filter(pk__in=Subquery(latest.values("pk")))
        .filter(
            Q(breakdown__contains=[{"step_type": step, "detail": {"rain_on_record": "none"}}])
            | Q(breakdown__contains=[{"step_type": step, "detail": {"rain_on_record": "some"}}])
        )
        .select_related("parcel")
    )
    by_month = {}
    for run in runs:
        by_month.setdefault((run.period_start, run.period), []).append(run.parcel)
    months = []
    for (first, text), parcels in sorted(by_month.items()):
        parcels.sort(key=lambda p: p.parcel_number)
        months.append({
            "month": first,
            "period": text,
            "use_areas": [{"pk": p.pk, "number": p.parcel_number} for p in parcels[:finalize.NAMED]],
            "more": max(len(parcels) - finalize.NAMED, 0),
        })
    return months


def _period_detail_context(period, finalize_form=None, comparison=None, fingerprint_answer=None,
                           finalize_waiting=None, finalize_refused=False):
    """The period page's context, shared by ``period_detail`` and by
    ``period_finalize`` re-rendering the same page on a rejected note.

    ``finalize_form`` lets ``period_finalize`` hand back the bound form
    carrying its validation error; a fresh unbound one is built otherwise.
    ``comparison`` is the figures-as-filed comparison when the page prints it in
    place (the figures route opened without scripts); otherwise the card loads it.
    ``fingerprint_answer`` is Check's answer when the page prints it in place (Check
    pressed without scripts). ``finalize_waiting`` is ``finalize.waiting`` when the caller
    has read it already; an open year reads it here, a finalized year never does.
    ``finalize_refused``: Finalize water year was pressed while a month waits (row B1).
    """
    if finalize_waiting is None and not period.is_finalized:
        finalize_waiting = finalize.waiting(period)
    allocations = AllocationPlan.objects.filter(
        reporting_period=period
    ).select_related("zone", "water_type").order_by("water_type__name", "zone__name")
    ledger_count = ParcelLedger.objects.current().filter(reporting_period=period).count()

    # Same shape as the allocations list's per-period subtotals (rule 5's
    # label: what makes a group of rows addable), so the lead panel's figures
    # and the table's footer are read from the one query, not recomputed twice.
    allocation_subtotals = list(
        allocations.values("water_type__name")
        .annotate(total=Sum("allocation_acre_feet"), plans=Count("pk"))
        .order_by("water_type__name")
    )

    return {
        "period": period,
        "allocations": allocations,
        "allocation_subtotals": allocation_subtotals,
        "ledger_count": ledger_count,
        "finalize_form": finalize_form
        or PeriodFinalizeForm(reopening=period.is_finalized),
        # The Figures as filed card: its first line now, the comparison after the page loads.
        "filed_card": card_context(period, comparison=comparison),
        "fingerprint_line": fingerprints.line_context(period),
        "fingerprint_answer": fingerprint_answer,
        **_calculation_card_context(period),
        "months_without_rain": months_without_rain(period),
        "finalizing": finalize.state(period),
        "finalize_waiting": finalize_waiting if not period.is_finalized else None,
        "finalize_refused": finalize_refused,
    }


@login_required
def period_detail(request, pk):
    """Detail view for a single reporting period.

    The period leads with what it IS (its dates, its
    finalized status) and the one figure it exists for — its allocations by
    water type, in the same ``.budget-panel`` shape and the same subtotal
    grouping the allocations list uses for one period, so the two screens
    never say this water year's totals two different ways. The Allocations
    table below is that list's own columns, link and footer, brought here
    rather than re-derived (zone as the link, no Name column).
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    return render(
        request, "accounting/period_detail.html", _period_detail_context(period)
    )


@login_required
@require_POST
def period_calculate(request, pk):
    """Start the calculation for an open reporting period.

    Operators and administrators may press it; a viewer's POST never gets here
    (``core.access.ReadOnlyMiddleware`` refuses every viewer write, whichever
    way ``ACCESS_CONTROL_ENFORCED`` is set). A finalized period is refused
    with the same sentence the other write screens use. While a calculation
    for this period is waiting or running, pressing it again starts nothing:
    the page shows the one already under way. A run whose worker died (no
    session holds the lock) is ended first, so it never blocks the press.
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    if period.is_finalized:
        messages.error(request, finalized_message(period.name))
        return redirect("accounting:period_detail", pk=period.pk)

    # A run whose worker died is ended first, so it never blocks the press; a
    # request left waiting by that worker gets a worker instead of a twin.
    end_interrupted()
    under_way = CalculationRequest.objects.filter(
        reporting_period=period, status__in=("queued", "running")
    ).exists()
    if under_way:
        restart_if_stranded()
    else:
        calculation = create_request(
            "screen", reporting_period=period, requested_by=request.user
        )
        start_calculation(calculation)
    return redirect("accounting:period_detail", pk=period.pk)


@login_required
@require_GET
def period_calculation_status(request, pk):
    """The Calculation card's status block, re-fetched every 3 seconds while it runs."""
    period = get_object_or_404(ReportingPeriod, pk=pk)
    return render(
        request,
        "accounting/partials/_calculation_status.html",
        {"period": period, "oob": True, **_calculation_card_context(period)},
    )


@login_required
def period_create(request):
    """Create a new reporting period.

    A record saved before this period existed can attach to it the moment
    the period is saved, with no separate edit step. The counts are shown once, in the
    success message on the period page this redirects to.
    """
    if request.method == "POST":
        period, counts, form = create_water_year(request.POST)
        if period is not None:
            messages.success(request, water_year_created_sentence(counts))
            return redirect("accounting:period_detail", pk=period.pk)
    else:
        form = ReportingPeriodForm()

    return render(request, "accounting/period_create.html", {"form": form})


@login_required
@admin_required
@require_POST
def period_finalize(request, pk):
    """Toggle finalized status on a reporting period, administrators only.

    Reopening keeps the history intact (the earlier finalizer stays on
    the change history; only the live ``finalized_by``/``finalized_at`` are
    nulled) and requires a reason, 10-500 characters, via
    ``PeriodFinalizeForm``; finalizing takes the same note, optional. Either
    way the note is attached with ``change_note`` so it lands on the period's
    change-history event. An invalid note re-renders the period page with the
    form's error and saves nothing (status 200) -- never a redirect, so the
    error survives to be shown.

    When ``ACCESS_CONTROL_ENFORCED`` is off, ``admin_required`` passes every
    signed-in user through by design (the hosted demo's documented posture);
    this view does not touch that switch.
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    reopening = period.is_finalized
    form = PeriodFinalizeForm(request.POST, reopening=reopening)

    if not form.is_valid():
        return render(
            request,
            "accounting/period_detail.html",
            _period_detail_context(period, finalize_form=form),
        )

    if not reopening:
        # While a month of the year waits for OpenET, Finalize water year
        # finalizes nothing (a page loaded before the month ended still shows it) and the
        # page comes back naming the months; Finalize anyway closes the year and the change
        # history records the months left out.
        waiting = finalize.waiting(period)
        note = form.cleaned_data.get("note")
        if waiting["months"]:
            if not form.cleaned_data.get("anyway"):
                return render(
                    request,
                    "accounting/period_detail.html",
                    _period_detail_context(period, finalize_waiting=waiting, finalize_refused=True),
                )
            note = finalize.note_for(waiting)
        # Finalizing runs as its own process (accounting/finalize.py): at 8,906 use
        # areas it takes over a minute. A press while a run is under way starts nothing.
        finalize.start(request, period, note)
        return redirect("accounting:period_detail", pk=period.pk)

    with change_note(form.cleaned_data.get("note")), transaction.atomic():
        # Held until the save commits; a finalize run that holds it finishes first.
        period = ReportingPeriod.objects.select_for_update().get(pk=period.pk)
        if not period.is_finalized:
            return redirect("accounting:period_detail", pk=period.pk)
        period.is_finalized = False
        period.finalized_at = None
        period.finalized_by = None
        period.save()

    return redirect("accounting:period_detail", pk=period.pk)


@login_required
@require_GET
def period_finalizing(request, pk):
    """The Finalize card's status, re-fetched every 3 seconds while a run is under way.

    Once the run has ended (finalized, or stopped) the answer asks the browser to
    reload the page, so the whole page shows the year as it now is.
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    finalizing = finalize.state(period)
    if finalizing["state"] != "running":
        response = HttpResponse("")
        response["HX-Refresh"] = "true"
        return response
    return render(
        request,
        "accounting/partials/_finalize_status.html",
        {"period": period, "finalizing": finalizing},
    )


@login_required
@require_GET
def period_figures(request, pk):
    """The Figures as filed comparison: the figures filed beside the figures now, and what moved them.

    Read-only, for every signed-in reader. The card on the water year page asks
    for it with HTMX once the page has loaded (the comparison reads every
    figure the pages print), and the answer is kept in the cache under the
    statement and a token of the records the figures read. Opened by address,
    without scripts, it is the water year page with the comparison printed in
    the card.
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    comparison = cached_comparison(period)
    if comparison is None:
        raise Http404("This water year has no figures on file.")
    if request.headers.get("HX-Request"):
        return render(
            request,
            "accounting/partials/_figures_moved.html",
            {"comparison": comparison, "oob": True, "period": period},
        )
    return render(
        request,
        "accounting/period_detail.html",
        _period_detail_context(period, comparison=comparison),
    )


@login_required
@require_GET
def period_fingerprint_file(request, pk):
    """The year's fingerprint as a one-page text file, for every signed-in reader."""
    period = get_object_or_404(ReportingPeriod, pk=pk)
    if not fingerprints.has_fingerprint(period):
        raise Http404("This water year has no fingerprint.")
    text = fingerprints.file_text(period).rstrip() + "\n"
    response = HttpResponse(text, content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{fingerprints.file_name(period)}"'
    return response


@login_required
@require_POST
def period_fingerprint_check(request, pk):
    """Recompute the year's fingerprint and answer in place. Changes no record.

    A viewer may press it (``core.access.VIEWER_ALLOWED_URL_NAMES``). With HTMX the
    answer replaces the line's empty answer; without scripts the water year page
    is printed with the answer in place, as ``period_finalize`` prints its error.
    """
    period = get_object_or_404(ReportingPeriod, pk=pk)
    if not fingerprints.has_fingerprint(period):
        raise Http404("This water year has no fingerprint.")
    answer = fingerprints.check_fingerprint(period)
    if request.headers.get("HX-Request"):
        return render(
            request, "accounting/partials/_fingerprint_answer.html", {"answer": answer}
        )
    return render(
        request,
        "accounting/period_detail.html",
        _period_detail_context(period, fingerprint_answer=answer),
    )
