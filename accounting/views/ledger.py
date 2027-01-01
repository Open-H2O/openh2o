# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parcel ledger: the filtered list, adding a row by hand, CSV upload, the CSV template and the export."""
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

import csv as csv_module

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, QuerySet, Sum
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core import corrections, pending_imports
from core.corrections_views import mark_actions
from core.as_of_views import as_of_box, reads_as_of
from core.csv_safe import safe_row
from accounting.engine_run import recalculation_sentence, request_for_months
from accounting.locks import (
    PeriodFinalized,
    period_for,
    refuse_if_finalized,
    refuse_if_period_finalized,
)
from accounting.forms import CsvUploadForm, ParcelLedgerForm
from accounting.models import CalculationRun, ReportingPeriod, WaterType
from accounting.ledger_words import DEMONSTRATION_FILE_LINE, as_of_file_line
from core.import_screens import LEDGER_COLUMNS
from core.models import SiteConfig
from core.modules import is_enabled
from accounting.services import (
    current_period_id as compute_current_period_id,
    parse_ledger_csv,
)
from geography.models import Zone
from parcels.models import Parcel, ParcelLedger


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

# Whitelist of sortable columns → ORM fields. An unbounded order_by() fed from a
# GET param is a 500 / injection vector, so we map a small set of safe keys and
# fail closed to the newest-first default for anything else.
LEDGER_SORTABLE = {
    "date": "effective_date",
    "parcel": "parcel__parcel_number",
    "amount": "amount_acre_feet",
    "source": "source_type",
    "water_type": "water_type__name",
}


# Page-size options offered in the ledger toolbar. 100 is the at-scale default
# (replaces the historic hardcoded 50); anything outside the set falls back to 100.
LEDGER_PAGE_SIZES = (25, 100, 500)


#: Which module owns each ledger source type, for the Source FILTER only.
#:
#: ``ParcelLedger.SOURCE_TYPE_CHOICES`` is the full historical vocabulary and has
#: to stay that way. A ``surface_diversion`` row written before the module was
#: switched off is still a real row, ``accounting/ledger_words.py::
#: ledger_row_words`` still names it, and hiding it would be lying about the
#: ledger. What this table gates is the OFFER: on a
#: deployment with no Surface module, a "Surface Diversion" option in the filter
#: invites an operator to filter for a row type this deployment can never
#: produce.
#:
#: **Declared, never derived.** A source type absent from this table is offered
#: in every configuration, which is the safe direction to fail;
#: ``tests/test_module_template_guards.py::
#: test_ledger_source_owners_still_describe_real_source_types`` fails if a row
#: outlives the choice it names.
LEDGER_SOURCE_TYPE_OWNERS = {
    "surface_diversion": "surface",
    "recharge": "recharge",
}


#: The Source FILTER's option words.
#: The filter still narrows on the stored ``source_type`` value; only the
#: option LABELS changed, to the shortest true words
#: (a filter option is one word or a short phrase, not the fuller
#: "{Water type}, metered" sentence the merged Water column prints per row:
#: that sentence needs the row's own water type, which no single filter
#: option can name). Keep this table in sync with
#: ``accounting/ledger_words.py`` by hand; a value missing here falls back to
#: the model's own label below.
LEDGER_SOURCE_TYPE_LABELS = {
    "meter_reading": "Metered",
    "calculated": "Estimated",
    "surface_diversion": "Diverted",
    "manual_entry": "Entered by hand",
    "csv_import": "Imported from CSV",
    "adjustment": "Adjusted",
    "allocation": "Allocation credit",
    "recharge": "Recharge credit",
}


def ledger_source_type_choices():
    """``SOURCE_TYPE_CHOICES`` minus the ones whose module this deployment lacks,
    with the Source filter's own sentence-case words (``LEDGER_SOURCE_TYPE_LABELS``)."""
    return [
        (value, LEDGER_SOURCE_TYPE_LABELS.get(value, label))
        for value, label in ParcelLedger.SOURCE_TYPE_CHOICES
        if value not in LEDGER_SOURCE_TYPE_OWNERS
        or is_enabled(LEDGER_SOURCE_TYPE_OWNERS[value])
    ]


def _ledger_filters(request: HttpRequest, params=None) -> dict[str, str]:
    """The ledger's text filters and sort, read from the query string.

    Keys: q, period_id, source_type, water_type_id, start_date, end_date,
    active_areas, sort, direction, zone_id. They are also the context keys.
    ``params`` is where they are read from; a void sends the filters in its
    POST body, so the table it returns keeps the page's filters.
    """
    if params is None:
        params = request.GET
    q = params.get("q", "").strip()
    period_id = params.get("period", "").strip()
    source_type = params.get("source_type", "").strip()
    water_type_id = params.get("water_type", "").strip()
    start_date = params.get("start_date", "").strip()
    end_date = params.get("end_date", "").strip()
    # "Active Use Areas" preset chip: restrict to ledger rows on a parcel whose
    # status is active (an inactive use area is not a live water user). Any
    # truthy value means "on"; the chip sends "1".
    active_areas = params.get("active_areas", "").strip()

    # Navigation params: sort column + direction, Zone facet, page size.
    sort = params.get("sort", "").strip()
    direction = params.get("dir", "desc").strip()
    if direction not in ("asc", "desc"):
        direction = "desc"
    zone_id = params.get("zone", "").strip()
    return {
        "q": q,
        "period_id": period_id,
        "source_type": source_type,
        "water_type_id": water_type_id,
        "start_date": start_date,
        "end_date": end_date,
        "active_areas": active_areas,
        "sort": sort,
        "direction": direction,
        "zone_id": zone_id,
        # The date of a reading ("" otherwise): the Download CSV link carries it.
        "as_of": _as_of_text(request),
    }


def _as_of_text(request) -> str:
    day = getattr(request, "as_of_day", None)
    return day.isoformat() if day else ""


def _ledger_page_size(request: HttpRequest, params=None) -> int:
    """The requested page size, or 100 when it is missing or not one of the offered sizes."""
    if params is None:
        params = request.GET
    try:
        page_size = int(params.get("page_size", 100))
    except (TypeError, ValueError):
        page_size = 100
    if page_size not in LEDGER_PAGE_SIZES:
        page_size = 100
    return page_size


def _ledger_default_period(
    filters: dict[str, str], period_present: bool, periods: QuerySet[ReportingPeriod]
) -> tuple[str, bool, str, bool, int | None]:
    """Resolve the period filter, defaulting a bare landing to the current period.

    Returns (period_id, auto_defaulted, auto_default_period_name,
    auto_default_calculated, default_period_id).
    """
    # Landing on the ledger with no filters at all should not bury the
    # audit trail. The "How was this calculated?" links only render on
    # calculated rows, so default to the most recent period that HAS calculated
    # rows (falling back to the most recent period with any rows, then to no
    # filter on an empty table). An explicit "All Periods" (period=) is honored.
    # The "current" period: the most recent period with calculated records, then
    # any activity, then simply the most recent period. This single value is both
    # the auto-default target on a bare landing AND the destination of the "This
    # Period" preset chip, so the two always point at the same period.
    #
    # The three-fallback derivation itself lives in
    # accounting.services.current_period_id(), which the allocations view (and
    # the zone view) call too, so "current period" cannot mean two things
    # on two screens. calculated_period_id stays a query of its own here only
    # because auto_default_calculated below needs to know which fallback rung
    # produced the default, a distinction the shared helper has no reason to
    # expose.
    calculated_period_id = (
        ParcelLedger.objects.filter(
            source_type="calculated", reporting_period__isnull=False
        )
        .order_by("-reporting_period__start_date")
        .values_list("reporting_period_id", flat=True)
        .first()
    )
    default_period_id = compute_current_period_id()

    period_id = filters["period_id"]
    period_auto_defaulted = False
    auto_default_period_name = ""
    auto_default_calculated = calculated_period_id is not None
    no_other_filters = not (
        filters["q"] or filters["source_type"] or filters["water_type_id"]
        or filters["start_date"] or filters["end_date"] or filters["zone_id"]
        or filters["active_areas"]
    )
    if not period_present and no_other_filters and default_period_id is not None:
        period_id = str(default_period_id)
        period_auto_defaulted = True
        default_period = next(
            (p for p in periods if p.pk == default_period_id), None
        )
        auto_default_period_name = default_period.name if default_period else ""
    return (
        period_id,
        period_auto_defaulted,
        auto_default_period_name,
        auto_default_calculated,
        default_period_id,
    )


def _apply_ledger_filters(
    queryset: QuerySet[ParcelLedger], filters: dict[str, str]
) -> QuerySet[ParcelLedger]:
    """Narrow the ledger rows by search text, period, source, water type, dates, status and zone."""
    q = filters["q"]
    if q:
        queryset = queryset.filter(
            Q(parcel__parcel_number__icontains=q) | Q(description__icontains=q)
        )
    if filters["period_id"]:
        queryset = queryset.filter(reporting_period_id=filters["period_id"])
    if filters["source_type"]:
        queryset = queryset.filter(source_type=filters["source_type"])
    if filters["water_type_id"]:
        queryset = queryset.filter(water_type_id=filters["water_type_id"])
    if filters["start_date"]:
        queryset = queryset.filter(effective_date__gte=filters["start_date"])
    if filters["end_date"]:
        queryset = queryset.filter(effective_date__lte=filters["end_date"])
    if filters["active_areas"]:
        queryset = queryset.filter(parcel__status="active")
    if filters["zone_id"]:
        # A field is in a zone for a span of dates, so the filter asks who was
        # a member in the span the screen is looking at: the chosen water year,
        # else the dates typed, else all time. zone_parcel_ids is the reader the
        # zone page uses, so the two screens agree on who belonged.
        from accounting.services import zone_parcel_ids

        def _day(text, fallback):
            try:
                return date.fromisoformat(text)
            except ValueError:
                return fallback

        zone = Zone.objects.filter(pk=filters["zone_id"]).first()
        period = (
            ReportingPeriod.objects.filter(pk=filters["period_id"]).first()
            if filters["period_id"]
            else None
        )
        members = (
            []
            if zone is None
            else zone_parcel_ids(
                zone,
                period,
                date_start=_day(filters["start_date"], date.min),
                date_end=_day(filters["end_date"], date.max),
            )
        )
        queryset = queryset.filter(parcel_id__in=members)
    return queryset


def _apply_ledger_sort(
    queryset: QuerySet[ParcelLedger], sort: str, direction: str
) -> QuerySet[ParcelLedger]:
    """Re-order by a whitelisted sort key, with a stable tiebreak."""
    # Sort: only a whitelisted key re-orders; everything else keeps the
    # newest-first default set on the queryset above. A stable
    # parcel__parcel_number, -created_at tiebreak keeps pagination
    # deterministic when the sort field ties, and reproduces the same
    # use-area ordering the default view carries; skipped for the "parcel"
    # key itself, which already sorts by that field.
    if sort in LEDGER_SORTABLE:
        field = LEDGER_SORTABLE[sort]
        prefix = "-" if direction == "desc" else ""
        order_fields = [f"{prefix}{field}"]
        if field != "parcel__parcel_number":
            order_fields.append("parcel__parcel_number")
        order_fields.append("-created_at")
        queryset = queryset.order_by(*order_fields)
    return queryset


def _ledger_footer_totals(queryset: QuerySet[ParcelLedger]) -> dict[str, Decimal | None]:
    """The credits and water subtotals over the whole filtered set."""
    # Two subtotals over the WHOLE filtered set (every matching row, not just the
    # visible page), named by kind and never netted. Credits
    # are the allocation and recharge rows, paper or banked water (WRITING.md
    # copy rule 12, "Credit"). The water figure is every other source type: canal
    # deliveries, pumping and the corrections an operator makes to them,
    # stored negative by the ledger's convention and handed to the template as
    # a positive magnitude. The two are told apart by SOURCE TYPE,
    # never by sign. Splitting on the sign put a positive manual correction
    # under Credits; manual entries, CSV imports and adjustments are
    # deliberately unconstrained in sign (parcels/models.py), so a sign says
    # nothing about which kind a row is. The two are not addable, so there is
    # no net: a net would disagree with the dashboard, which calls a
    # delivery a supply where this footer would call it a debit (WRITING.md
    # copy rule 12, review question 3). Re-filter by PK to drop
    # the zone M2M join, whose row duplication (a parcel in N zones) would
    # otherwise multiply amounts in SUM.
    #
    # The water figure is what was delivered and pumped, so an estimated row
    # counts at the pumping its run stamped (the water lifted), not at the
    # consumption it was made from. A row from a run that stamped no pumping
    # (a run from before the stamp existed) counts as recorded.
    from django.db.models import Case, DecimalField, F, OuterRef, Subquery, When

    from accounting.models import CalculationRun

    credit_rows = Q(source_type__in=ParcelLedger.POSITIVE_SOURCE_TYPES)
    rows = ParcelLedger.objects.current().filter(pk__in=queryset.values("pk")).annotate(
        run_pumped_af=Subquery(
            CalculationRun.objects.filter(
                parcel_id=OuterRef("parcel_id"),
                period_start=OuterRef("effective_date"),
            )
            .order_by("-created_at")
            .values("gw_extracted_af")[:1]
        )
    )
    water_amount = Case(
        When(
            Q(source_type="calculated") & Q(run_pumped_af__isnull=False),
            then=F("run_pumped_af") * -1,
        ),
        default=F("amount_acre_feet"),
        output_field=DecimalField(max_digits=12, decimal_places=4),
    )
    return rows.aggregate(
        credits=Sum("amount_acre_feet", filter=credit_rows),
        water=Sum(water_amount, filter=~credit_rows),
    )


#: The query-string keys the Download CSV link carries, in the order the filter
#: bar shows them. ``ledger_export`` reads them through ``_ledger_filters``.
_DOWNLOAD_KEYS = (
    ("period", "period_id"),
    ("zone", "zone_id"),
    ("q", "q"),
    ("source_type", "source_type"),
    ("water_type", "water_type_id"),
    ("start_date", "start_date"),
    ("end_date", "end_date"),
    ("active_areas", "active_areas"),
)


def _ledger_download_query(filters: dict[str, str]) -> str:
    """The query string that makes the export match the screen's filters."""
    pairs = [(key, filters[name]) for key, name in _DOWNLOAD_KEYS]
    if filters.get("as_of"):
        pairs.append(("as_of", filters["as_of"]))  # only on a reading: today's link is unchanged
    return urlencode(pairs)


def _ledger_active_filter_labels(
    filters: dict[str, str],
    zones: QuerySet[Zone],
    water_types: QuerySet[WaterType],
    source_type_choices: list[tuple[str, str]],
) -> list[str]:
    """Labels for every facet currently narrowing the set, in filter-bar order."""
    q = filters["q"]
    zone_id = filters["zone_id"]
    source_type = filters["source_type"]
    water_type_id = filters["water_type_id"]
    start_date = filters["start_date"]
    end_date = filters["end_date"]
    active_filter_labels = []
    if q:
        active_filter_labels.append('Search "{}"'.format(q))
    if zone_id:
        zone_name = next((z.name for z in zones if str(z.pk) == zone_id), None)
        if zone_name:
            active_filter_labels.append(f"Zone {zone_name}")
    if source_type:
        source_type_label = next(
            (label for val, label in source_type_choices if val == source_type),
            source_type,
        )
        active_filter_labels.append(source_type_label)
    if water_type_id:
        water_type_name = next(
            (wt.name for wt in water_types if str(wt.pk) == water_type_id), None
        )
        if water_type_name:
            active_filter_labels.append(water_type_name)
    if start_date and end_date:
        active_filter_labels.append(f"{start_date} to {end_date}")
    elif start_date:
        active_filter_labels.append(f"From {start_date}")
    elif end_date:
        active_filter_labels.append(f"Through {end_date}")
    if filters["active_areas"]:
        active_filter_labels.append("Active use areas")
    return active_filter_labels


def _ledger_box_fields(filters, params, page_size):
    """The page's parameters the As of box keeps. The water year is kept even when empty (All periods)."""
    fields = [("period", filters["period_id"])]
    for name, key in (
        ("q", "q"), ("zone", "zone_id"), ("source_type", "source_type"), ("water_type", "water_type_id"),
        ("start_date", "start_date"), ("end_date", "end_date"), ("active_areas", "active_areas"),
    ):
        if filters[key]:
            fields.append((name, filters[key]))
    if filters["sort"]:
        fields += [("sort", filters["sort"]), ("dir", filters["direction"])]
    if "page_size" in params and page_size != 100:
        fields.append(("page_size", page_size))
    return fields


def _ledger_as_of_scope(request, reading):
    """The records behind the page, for the count in the as-of line.

    The shown water year's dates and typed dates; every use area unless a search or a zone
    filter narrows the rows, then the use areas of the filtered rows. The source and water
    type filters do not narrow it.
    """
    filters = _ledger_filters(request)
    periods = ReportingPeriod.objects.order_by("-start_date")
    period_id = _ledger_default_period(filters, "period" in request.GET, periods)[0]
    period = ReportingPeriod.objects.filter(pk=period_id).first() if period_id.isdigit() else None
    start = period.start_date if period else None
    end = period.end_date if period else None

    def typed(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None

    typed_start, typed_end = typed(filters["start_date"]), typed(filters["end_date"])
    if typed_start and (start is None or typed_start > start):
        start = typed_start
    if typed_end and (end is None or typed_end < end):
        end = typed_end
    parcel_ids = None
    if filters["q"] or filters["zone_id"]:
        narrowed = dict(filters, period_id=period_id, source_type="", water_type_id="")
        rows = _apply_ledger_filters(ParcelLedger.objects.all(), narrowed)
        parcel_ids = list(rows.values_list("parcel_id", flat=True).distinct())
    return {"parcel_ids": parcel_ids, "start": start, "end": end}


@login_required
@reads_as_of(_ledger_as_of_scope)
def ledger_list(request):
    """Paginated list of ledger entries with HTMX search and filters."""
    return _ledger_response(request, request.GET)


def render_ledger_results(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The results table with the page's filters kept (core.corrections_views.TABLES).

    A void sends the filter form with it (``hx-include``): in the query string
    for opening or cancelling the reason row, in the body for the void itself.
    """
    params = request.POST if request.method == "POST" else request.GET
    return _ledger_response(
        request, params, void_key=void_key, void_reason=void_reason,
        void_error=void_error, notice=notice, warning=warning, force_fragment=True,
    )


def _ledger_response(
    request, params, *, void_key=None, void_reason="", void_error="", notice="",
    warning="", force_fragment=False,
):
    filters = _ledger_filters(request, params)
    # "period" absent entirely (bare landing) is distinct from "period="
    # (the "All Periods" choice, which the HTMX filters always send). Only the
    # former gets an auto-default applied below.
    period_present = "period" in params
    page_size = _ledger_page_size(request, params)

    # The tiebreak orders by use-area number ascending, not
    # just -created_at, so within one date a reader sees a field's meter
    # reading beside its delivery instead of raw seed-insertion order.
    queryset = ParcelLedger.objects.select_related(
        "parcel", "water_type", "reporting_period"
    ).order_by("-effective_date", "parcel__parcel_number", "-created_at")

    periods = ReportingPeriod.objects.order_by("-start_date")
    water_types = WaterType.objects.order_by("name")
    zones = Zone.objects.order_by("name")

    (
        period_id,
        period_auto_defaulted,
        auto_default_period_name,
        auto_default_calculated,
        default_period_id,
    ) = _ledger_default_period(filters, period_present, periods)
    filters["period_id"] = period_id

    queryset = _apply_ledger_filters(queryset, filters)
    queryset = _apply_ledger_sort(queryset, filters["sort"], filters["direction"])
    ledger_totals = _ledger_footer_totals(queryset)

    paginator = Paginator(queryset, page_size)
    page_number = params.get("page", 1)
    page_obj = paginator.get_page(page_number)
    # Voided entries stay listed (struck, in place) but are in no count. Each row on
    # the page is marked for its menu from the page's one finalized_ranges().
    page_obj.object_list = list(page_obj.object_list)
    mark_actions(
        page_obj.object_list, can_write=getattr(request, "as_of_reading", None) is None,
        finalized=corrections.finalized_ranges(), void_key=void_key,
    )
    current_count = queryset.current().count()

    # The subtitle line names the period and the active filters
    # instead of the template re-deriving them from raw ids. period_name is
    # "All periods" on an explicit ?period= (or no period at all); on a bare
    # auto-defaulted landing the template folds in the separate auto-default
    # sentence instead of using this value. active_filter_labels lists every
    # OTHER facet currently narrowing the set, in filter-bar order, so
    # "filtered: Zone Halvern, Active use areas" always names what changed.
    source_type_choices = ledger_source_type_choices()
    period_name = "All water years"
    if period_id:
        period_name = next(
            (p.name for p in periods if str(p.pk) == period_id), period_name
        )
    active_filter_labels = _ledger_active_filter_labels(
        filters, zones, water_types, source_type_choices
    )

    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        "current_count": current_count,
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
        "notice": notice,
        "warning": warning,
        "ledger_total_credits": ledger_totals["credits"] or Decimal("0"),
        "ledger_total_water": abs(ledger_totals["water"] or Decimal("0")),
        **filters,
        "period_name": period_name,
        "active_filter_labels": active_filter_labels,
        "periods": periods,
        "water_types": water_types,
        "zones": zones,
        "page_size": page_size,
        "page_sizes": LEDGER_PAGE_SIZES,
        "source_type_choices": source_type_choices,
        "period_auto_defaulted": period_auto_defaulted,
        "auto_default_period_name": auto_default_period_name,
        "auto_default_calculated": auto_default_calculated,
        "current_period_id": default_period_id,
        "download_query": _ledger_download_query(filters),
        "as_of_box": as_of_box(reverse("accounting:ledger_list"), _ledger_box_fields(filters, params, page_size)),
        # The page description names "recharge" (copy rule 11's settled
        # sentence); a deployment without the recharge module must not see
        # that noun (tests/droppability/checks.py::
        # test_kept_pages_never_name_a_dropped_module), so the template
        # drops the clause rather than the view rewriting the whole sentence.
        "recharge_enabled": is_enabled("recharge"),
    }

    if force_fragment or request.headers.get("HX-Request"):
        # The Download CSV link sits above the results, so the fragment carries
        # a fresh copy that HTMX swaps in beside the table.
        context["download_oob"] = True
        return render(
            request, "accounting/partials/_ledger_list_results.html", context
        )

    return render(request, "accounting/ledger_list.html", context)


def _recalculate_ledger_months(request, months):
    """Start the calculation for the months a saved delivery row touches.

    A field's own delivery record changes what is left of the canal total for
    its neighbours, so the month is recalculated. Adds the one line beneath
    the success message; a month inside a finalized water year is left alone.
    """
    started = request_for_months("ledger_saved", months, requested_by=request.user)
    covered = sorted({m for r in started for m in r.months})
    if covered:
        messages.success(request, recalculation_sentence(covered))


@login_required
def ledger_create(request):
    """Create a single ParcelLedger entry."""
    if request.method == "POST":
        form = ParcelLedgerForm(request.POST)
        if form.is_valid():
            entry = form.save(commit=False)
            entry.created_by = request.user
            # The row counts in the water year its date falls in; a date no
            # water year covers is kept with none, and joins one when it is created.
            entry.reporting_period = period_for(entry.effective_date)
            try:
                refuse_if_finalized(entry.effective_date)
                refuse_if_period_finalized(entry.reporting_period)
            except PeriodFinalized as exc:
                form.add_error("effective_date", str(exc))
            else:
                entry.save()
                if entry.reporting_period is None:
                    messages.success(
                        request,
                        "Entry saved. Its date is outside every water year on file. "
                        "Adding a water year that covers the date attaches the entry to it.",
                    )
                else:
                    messages.success(request, "Entry saved.")
                if entry.source_type == "surface_diversion" and is_enabled("surface"):
                    _recalculate_ledger_months(
                        request, [f"{entry.effective_date:%Y-%m}"]
                    )
                return redirect("accounting:ledger_list")
    else:
        form = ParcelLedgerForm()
        # Pre-fill parcel if provided via query string
        parcel_pk = request.GET.get("parcel", "").strip()
        if parcel_pk:
            try:
                parcel = Parcel.objects.get(pk=parcel_pk)
                form.initial["parcel"] = parcel.pk
            except Parcel.DoesNotExist:
                pass

    return render(request, "accounting/ledger_create.html", {"form": form})


@login_required
def csv_upload(request):
    """Upload a CSV file to bulk-import ledger entries."""
    if request.method == "POST":
        form = CsvUploadForm(request.POST, request.FILES)
        if form.is_valid():
            csv_file = request.FILES["file"]
            dry_run = form.cleaned_data.get("dry_run", False)
            # A tick carries the token of the list it was made on, so a first
            # upload, which has none, never saves a change.
            results = parse_ledger_csv(
                csv_file,
                dry_run=dry_run,
                accept_token=form.cleaned_data.get("accept_changes") or None,
                file_name=csv_file.name,
                user=request.user,
            )
            comparison = results["comparison"]
            context = {
                "form": form,
                "results": results,
                "dry_run": dry_run,
                "compared": pending_imports.comparison_for_screen(comparison),
                "accept_value": comparison.token if comparison.waiting and not dry_run else "",
            }
            surface_months = results["surface_diversion_months"] if is_enabled("surface") else []
            # The months of the new deliveries and the corrections together, asked for once.
            months = sorted(set(surface_months) | set(results["corrected_months"]))
            if months and not dry_run:
                started = request_for_months(
                    "ledger_saved" if surface_months else "record_corrected",
                    months,
                    requested_by=request.user,
                )
                covered = sorted({m for r in started for m in r.months})
                if covered:
                    context["recalculation_line"] = recalculation_sentence(covered)
            if request.headers.get("HX-Request"):
                return render(request, "accounting/partials/_csv_upload_results.html", context)
            return render(request, "accounting/csv_upload.html", {**context, "column_groups": LEDGER_COLUMNS})
        else:
            context = {"form": form}
            # An HTMX submit targets #upload-results: return just the results
            # partial (carrying the form errors), never the full page — grafting
            # the whole document in would nest a <form> and duplicate IDs.
            if request.headers.get("HX-Request"):
                return render(request, "accounting/partials/_csv_upload_results.html", context)
            return render(request, "accounting/csv_upload.html", {**context, "column_groups": LEDGER_COLUMNS})

    form = CsvUploadForm()
    return render(request, "accounting/csv_upload.html", {"form": form, "column_groups": LEDGER_COLUMNS})


@login_required
def csv_template(request):
    """Download a blank CSV template with the required column headers."""
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="ledger_import_template.csv"'
    writer = csv_module.writer(response)
    # A blank template holds no figures, so it carries no demonstration line
    # (2026-10-18).
    writer.writerow([
        "parcel_number",
        "effective_date",
        "amount_acre_feet",
        "source_type",
        "water_type_code",
        "description",
        "transaction_date",
    ])
    return response


def _calculation_methods(queryset: QuerySet[ParcelLedger]) -> dict[tuple[int, date], str]:
    """The method and settings code of each calculated row's run, in ONE query.

    A ledger row has no link to its run; a calculated row's run is the one for
    its parcel and month (``period_start`` is the first of the month, as is the
    row's ``effective_date``). Keyed that way so the export never asks the
    database once per row. A month with more than one run takes the newest.
    A row whose run is gone is simply absent, and its cell stays blank.
    """
    runs = (
        CalculationRun.objects.filter(
            parcel_id__in=queryset.filter(source_type="calculated").values("parcel_id")
        )
        .order_by("created_at")
        .values_list("parcel_id", "period_start", "methodology_plan_name", "config_hash")
    )
    methods = {}
    for parcel_id, month, plan_name, config_hash in runs:
        if not plan_name and not config_hash:
            continue
        methods[(parcel_id, month)] = (
            f"{plan_name}, settings {config_hash[:12]}" if plan_name and config_hash
            else plan_name or f"settings {config_hash[:12]}"
        )
    return methods


@login_required
@reads_as_of()
def ledger_export(request):
    """Export the ledger entries the screen's own filters match, as CSV.

    On a reading (``?as_of=``) the file is the rows as they were at the end of that day: its
    name carries the date and its first row says so (after the demonstration line, where that
    exists). Today's file is unchanged.
    """
    filters = _ledger_filters(request)
    queryset = ParcelLedger.objects.current().select_related(
        "parcel", "water_type", "reporting_period"
    ).order_by("-effective_date", "-created_at")
    queryset = _apply_ledger_filters(queryset, filters)

    response = HttpResponse(content_type="text/csv")
    reading_day = getattr(getattr(request, "as_of_reading", None), "day", None)
    name = f"ledger_export_as_of_{reading_day.isoformat()}.csv" if reading_day else "ledger_export.csv"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    writer = csv_module.writer(response)
    if getattr(SiteConfig.objects.first(), "demonstration_mode", False):
        writer.writerow([DEMONSTRATION_FILE_LINE])
    if reading_day:
        writer.writerow([as_of_file_line(reading_day)])
    # Round-trip contract: emit EXACTLY the columns the importer reads
    # (import_ledger_csv / parse_ledger_csv), in their order, and then the one
    # it ignores (calculation_method, below), so a downloaded
    # export re-imports losslessly. Previously this wrote a water_type *name* and a
    # reporting_period the importer ignores, and omitted transaction_date — so the
    # app's own export could not be fed back into its own import.
    # calculation_method is last and informational: the plan name and settings code of
    # the run behind a calculated row, so a file handed to someone else says
    # which rules made those rows. The import skips it (the template does not carry it).
    writer.writerow([
        "parcel_number", "effective_date", "amount_acre_feet", "source_type",
        "water_type_code", "description", "transaction_date", "calculation_method",
    ])
    methods = _calculation_methods(queryset)
    for entry in queryset.iterator():
        # safe_row neutralizes CSV formula injection in the free-text cells
        # (parcel_number, water_type code, description) without touching the
        # numeric/date cells. See core.csv_safe.
        writer.writerow(safe_row([
            entry.parcel.parcel_number,
            entry.effective_date,
            entry.amount_acre_feet,
            entry.source_type,
            entry.water_type.code if entry.water_type else "",
            entry.description,
            entry.transaction_date,
            methods.get((entry.parcel_id, entry.effective_date), "")
            if entry.source_type == "calculated" else "",
        ]))
    return response
