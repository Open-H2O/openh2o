# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Parcels views.

The parcel list and detail surfaces. The detail page is the per-parcel
water-balance view: it reconciles the parcel's estimated consumptive use (ET)
against its supplies for a reporting period (consumptive balance + mass
balance), lists the recent ledger rows, shows zone memberships and the wells
that irrigate it, and inline-edits the parcel's editable fields.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.core.serializers import serialize
from django.db.models import F, Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from accounting.locks import PeriodFinalized, refuse_if_finalized
from core import corrections, pending_imports
from core.access import public_in_open_demo
from core.as_of_views import as_of_box, day_words, reads_as_of
from core.corrections_views import mark_actions
from core.history import change_note
from core.import_screens import import_screen
from core.reasons import check_reason
from core.workspace import list_response, redirect_to_selected

from accounting.models import ReportingPeriod
from accounting.services import (
    parcel_consumptive_balance,
    parcel_over_delivery_shown,
    parcel_receipt_periods,
    parcel_run_periods,
    parcel_unmet_demand,
    parcel_water_use_months,
)
from core.map_labels import map_label
from core.modules import is_enabled
from core.validation import FieldValidationError, coerce_decimal, coerce_int
from parcels import use_area_import as use_area_file
from parcels.forms import FallowPeriodForm
from parcels.models import (
    IrrigationMethod,
    Parcel,
    ParcelIrrigationMethod,
    ParcelLedger,
)


EDITABLE_FIELDS = {
    "owner_name": {"label": "Owner", "type": "text", "max_length": 200},
    "area_acres": {
        "label": "Area (acres)", "type": "number", "step": "0.01",
        "min_value": 0, "min_exclusive": True,
    },
    "status": {"label": "Status", "type": "select", "choices": Parcel.STATUS_CHOICES},
    "address": {"label": "Address", "type": "textarea"},
    "notes": {"label": "Notes", "type": "textarea"},
}

#: Not a Parcel column, so not in EDITABLE_FIELDS: the
#: method is its own row (parcels.ParcelIrrigationMethod). Offered on every
#: deployment, because the row lives in `parcels`, not `surface`: a field
#: watered from a well has an irrigation method too.
IRRIGATION_METHOD = "irrigation_method"

#: The inline fields the engine reads (area for the crop's water, method for its
#: efficiency). Changing one asks for a reason, saved with the change. Owner,
#: address, status and notes do not ask.
REASON_FIELDS = frozenset({"area_acres", IRRIGATION_METHOD})


def _editable_fields():
    """EDITABLE_FIELDS, plus the irrigation method.

    The select's choices are read per call: the table is data, seeded by
    migration, and an agency may edit it.
    """
    fields = dict(EDITABLE_FIELDS)
    fields[IRRIGATION_METHOD] = {
        "label": "Irrigation method",
        "type": "select",
        "choices": [("", "Not set")]
        + [(str(m.pk), str(m)) for m in IrrigationMethod.objects.all()],
    }
    return fields


def _method_words(row):
    """A row's method as the page prints it: "Sprinkler, 80%", or "not set"."""
    return str(row.method) if row.method_id else "not set"


def irrigation_row_context(parcel):
    """What the Irrigation method row shows: the newest row in words, and the earlier ones.

    ``value`` is the newest row's method pk ("" when it is Not set or the use area has
    no row), ``display`` its words ("Drip, 90%, from August 2025"; "Sprinkler, 80%" when
    it holds from the start of the records), and ``earlier`` the older rows newest first,
    each as "Earlier: Sprinkler, 80%, until July 2025". ``has_rows`` says whether the
    use area has any row, which makes the starting month required on the edit form.
    """
    rows = list(
        ParcelIrrigationMethod.objects.filter(parcel=parcel)
        .select_related("method")
        .order_by(F("start_month").asc(nulls_first=True))
    )
    if not rows:
        return {"value": "", "display": "", "earlier": [], "has_rows": False}
    newest = rows[-1]
    if newest.start_month:
        start = f"{newest.start_month:%B %Y}"
        if newest.method_id:
            display = f"{newest.method}, from {start}"
        else:
            display = f"Not set from {start}"
    else:
        display = str(newest.method) if newest.method_id else ""
    earlier = []
    for i in range(len(rows) - 2, -1, -1):
        until = rows[i + 1].start_month - dt.timedelta(days=1)
        earlier.append(f"Earlier: {_method_words(rows[i])}, until {until:%B %Y}")
    return {
        "value": str(newest.method_id) if newest.method_id else "",
        "display": display,
        "earlier": earlier,
        "has_rows": True,
    }


def _field_value(parcel, field):
    """``(value, display)`` for one editable field.

    ``value`` is what the edit form's input holds; ``display`` is what the
    page shows. They differ only for the irrigation method, whose value is the
    method's pk and whose display is "<name>, <n>%" with the month it counts
    from (blank when not set).
    """
    if field == IRRIGATION_METHOD:
        context = irrigation_row_context(parcel)
        return context["value"], context["display"]
    value = getattr(parcel, field)
    return value, value


def _irrigation_form_context(parcel, body_params=None):
    """What the method form adds to the select: whether the starting month is required, and what was typed."""
    return {
        "start_month_required": ParcelIrrigationMethod.objects.filter(parcel=parcel).exists(),
        "start_month_value": (body_params or {}).get("start_month", [""])[0],
        "irrigation_earlier": irrigation_row_context(parcel)["earlier"],
    }


def _irrigation_start(parcel, raw):
    """``(first of the starting month or None, error)`` for what was typed on the method form.

    The month is required once the use area has a method row, and it may not fall in
    a finalized water year.
    """
    raw = (raw or "").strip()
    if not raw:
        if ParcelIrrigationMethod.objects.filter(parcel=parcel).exists():
            return None, "Choose a day in the starting month."
        return None, ""
    try:
        start = dt.date.fromisoformat(raw).replace(day=1)
    except ValueError:
        return None, "Choose a day in the starting month."
    try:
        refuse_if_finalized(start)
    except PeriodFinalized as exc:
        return None, str(exc)
    return start, ""


def _save_irrigation_method(parcel, method_pk, start_month=None):
    """Set the use area's method from ``start_month``; a blank ``method_pk`` is Not set from then.

    A month that already has a row has that row's method replaced. Without a
    starting month the method holds from the start of the records, which only a use
    area with no row yet may do.
    """
    exists = ParcelIrrigationMethod.objects.filter(parcel=parcel).exists()
    if method_pk or exists:
        ParcelIrrigationMethod.objects.update_or_create(
            parcel=parcel,
            start_month=start_month,
            defaults={"method_id": int(method_pk) if method_pk else None},
        )
    parcel.save(update_fields=["updated_at"])



#: Zone kinds the list names a use area by. A management area (a GSA) or a
#: subbasin is the groundwater zone a district answers to; a surface water service
#: area or an "Other area" shows only when the use area has neither.
_LIST_ZONE_KINDS = ("management_area", "subbasin")


def _use_area_zones(parcel_ids):
    """``{use area pk: [zone name, ...]}`` for the zones each use area is in now."""
    from geography.models import ParcelZone

    main, other = {}, {}
    for pid, name, kind in (
        ParcelZone.objects.filter(parcel_id__in=parcel_ids, end_date__isnull=True)
        .order_by("zone__name").values_list("parcel_id", "zone__name", "zone__zone_type")
    ):
        (main if kind in _LIST_ZONE_KINDS else other).setdefault(pid, []).append(name)
    return {pid: main.get(pid) or other.get(pid, []) for pid in set(main) | set(other)}


def _use_area_sources(parcel_ids):
    """``({use area pk: [canal name, ...]}, {use area pk: well count})`` where those modules are on."""
    canals, wells = {}, {}
    if is_enabled("surface"):
        from surface.models import PointOfDiversionParcel

        for pid, name in (
            PointOfDiversionParcel.objects.filter(parcel_id__in=parcel_ids)
            .order_by("point_of_diversion__name").values_list("parcel_id", "point_of_diversion__name")
        ):
            label = map_label(name)
            if label not in canals.setdefault(pid, []):
                canals[pid].append(label)
    if is_enabled("wells"):
        from wells.models import WellIrrigatedParcel

        for pid in WellIrrigatedParcel.objects.filter(parcel_id__in=parcel_ids).values_list("parcel_id", flat=True):
            wells[pid] = wells.get(pid, 0) + 1
    return canals, wells


def _cents(value):
    """A figure at the two decimals the page prints, so a count of short use areas agrees with the rows."""
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def use_area_summary(parcels, period):
    """The figures beside the Use Areas map, for every use area the list's filter selects.

    ``parcels`` is the filtered queryset (all pages); ``period`` the water year
    the figures are for, or None when there is none. Returns the panel's four
    groups and, per use area pk, the row figures the table adds (account,
    zones, water sources, crop ET, balance). The balance counts (below, at
    and above zero) go by the two decimals the rows print.
    """
    from accounting.models import WaterAccountParcel
    from accounting.year_reading import YearReading

    rows = list(parcels.values_list("pk", "area_acres", "status"))
    ids = [pk for pk, *_ in rows]
    zones = _use_area_zones(ids)
    canals, wells = _use_area_sources(ids)
    accounts = {}
    for pid, acct_pk, number in (
        WaterAccountParcel.objects.filter(parcel_id__in=ids, removed_date__isnull=True)
        .order_by("water_account__account_number")
        .values_list("parcel_id", "water_account_id", "water_account__account_number")
    ):
        accounts.setdefault(pid, (acct_pk, number))
    with_method = set(
        ParcelIrrigationMethod.objects.filter(parcel_id__in=ids, method__isnull=False)
        .values_list("parcel_id", flat=True)
    )

    status_words = dict(Parcel.STATUS_CHOICES)
    zone_counts, status_counts = {}, {}
    for pk, _acres, status in rows:
        status_counts[status_words.get(status, status)] = status_counts.get(status_words.get(status, status), 0) + 1
        for name in zones.get(pk, []):
            zone_counts[name] = zone_counts.get(name, 0) + 1
    on_canal = {pk for pk in ids if canals.get(pk)}
    on_well = {pk for pk in ids if wells.get(pk)}

    summary = {
        "count": len(ids),
        "acres": sum((acres or Decimal("0")) for _pk, acres, *_ in rows),
        "statuses": sorted(status_counts.items()),
        "zones": sorted(zone_counts.items(), key=lambda kv: (-kv[1], kv[0])),
        "canal_only": len(on_canal - on_well),
        "well_only": len(on_well - on_canal),
        "canal_and_well": len(on_canal & on_well),
        "neither": len(set(ids) - on_canal - on_well),
        "surface_on": is_enabled("surface"),
        "wells_on": is_enabled("wells"),
        "method_set": len(with_method & set(ids)),
        "period": period,
        "year": None,
    }
    per_row = {
        pk: {
            "account": accounts.get(pk),
            "zones": zones.get(pk, []),
            "canals": canals.get(pk, []),
            "wells": wells.get(pk, 0),
        }
        for pk in ids
    }
    if period is not None and ids:
        reading = YearReading(period)
        whole = reading.consumptive_use_balance(ids)
        short = balanced = surplus = 0
        short_af = Decimal("0")
        waiting = set()
        for pk in ids:
            one = reading.consumptive_use_balance([pk])
            balance = _cents(one["net_vs_supply"])
            per_row[pk]["crop_et"] = one["consumptive_use_gross"]
            per_row[pk]["balance"] = balance
            waiting.update(one["waiting"])
            if balance < 0:
                short += 1
                short_af -= balance
            elif balance > 0:
                surplus += 1
            else:
                balanced += 1
        summary["year"] = {
            "crop_et": whole["consumptive_use_gross"],
            "supplies": whole["supply_total"],
            "surface": whole["supplies"]["surface"],
            "groundwater": whole["supplies"]["groundwater"],
            "precip": whole["supplies"]["precip"],
            "short": short,
            "short_af": short_af,
            "balanced": balanced,
            "surplus": surplus,
            "waiting_months": len(waiting),
        }
    return summary, per_row


def _summary_label(q, status_label, count):
    """The panel's heading: "All use areas", or what the filter selected."""
    if not q and not status_label:
        return "All use areas"
    noun = "use area" if count == 1 else "use areas"
    parts = [f"{count} {noun}"]
    if status_label:
        parts.append(status_label.lower())
    if q:
        parts.append(f"matching \u201c{q}\u201d")
    return " ".join(parts)


@login_required
def parcels_list(request):
    """Use Areas overview: the list is the page.

    A Bucket-3 finder, the shape every other list on the platform now uses:
    the overview map card (count line + key, following the list) above
    a one-row toolbar above the table, a row opening the use area's own detail
    page. This list replaces the earlier master-detail workspace
    (`workspace.html`), which had a narrow rail and an empty resting pane.

    A `?selected=<pk>` query param (the old workspace's deep-link shape)
    redirects to the use area's own detail page so a bookmarked link still
    lands somewhere real.

    Returns the `_list_results` partial for an HTMX list refresh (search /
    filter / pagination, which target `#results`), and the full page
    otherwise.
    """
    selected_raw = request.GET.get("selected", "").strip()
    if selected_raw:
        return redirect_to_selected(request, "parcels:detail", selected_raw)

    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    queryset = Parcel.objects.order_by("parcel_number")

    if q:
        queryset = queryset.filter(
            Q(parcel_number__icontains=q) | Q(owner_name__icontains=q)
        )
    if status:
        queryset = queryset.filter(status=status)

    paginator = Paginator(queryset, 25)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # The summary beside the map and the table's added columns describe the
    # whole filtered set, for the current water year (?period= picks another).
    from accounting.views.accounts import _accounts_list_period

    period = _accounts_list_period(
        ReportingPeriod.objects.order_by("-start_date"), request.GET.get("period", "").strip()
    )
    summary, per_row = use_area_summary(queryset, period)
    for parcel in page_obj:
        parcel.list_figures = per_row.get(parcel.pk, {})

    # The overview map card's counts (see `_map_card_head.html`):
    # `located_count` is what the map can draw AT ALL (unfiltered), which is
    # what decides whether the page builds a map host at all; `result_pks` /
    # `result_located_count` are the CURRENT filter's, which is what the map
    # follows on every swap (OH2O.followResults, rule 19).
    status_label = dict(Parcel.STATUS_CHOICES).get(status, "")
    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        "all_count": Parcel.objects.count(),
        "located_count": Parcel.objects.filter(geometry__isnull=False).count(),
        "result_pks": list(queryset.values_list("pk", flat=True)),
        "result_located_count": queryset.filter(geometry__isnull=False).count(),
        "filter_words": f"with status “{status_label}”" if status_label else "",
        "hx_request": bool(request.headers.get("HX-Request")),
        "q": q,
        "status": status,
        "status_choices": Parcel.STATUS_CHOICES,
        "summary": summary,
        "summary_label": _summary_label(q, status_label, paginator.count),
    }

    return list_response(
        request,
        page_template="parcels/list.html",
        results_template="parcels/partials/_list_results.html",
        context=context,
    )


#: The month table's figure columns, in the order of its `All N months` row.

def water_use_for(parcel, balance_period, related_wells=None, reading=None):
    """``(water_use, has_well)`` for the Water use card: the card's figures, or None when it is not shown.

    Months this parcel was engine-run: none means ET was never computed, which the
    card says in a sentence rather than printing a table of zeros. The detail page
    and the filed figures (``accounting.statements``) both read the card through
    here, so a statement keeps exactly the figures the card prints. ``reading`` is
    a ``YearReading`` of ``balance_period`` that holds this use area, when the
    caller has one (the filed figures read every use area from one).
    """
    if reading is not None:
        has_well = is_enabled("wells") and parcel.pk in reading.well_parcels
        water_use = None
        if reading.has_runs(parcel.pk) and balance_period is not None:
            water_use = parcel_water_use_months(
                parcel, balance_period, with_groundwater=has_well, reading=reading
            )
        return water_use, has_well
    if related_wells is None:
        related_wells = parcel.wellirrigatedparcel_set.all()
    run_periods = parcel_run_periods(parcel, balance_period)
    has_well = is_enabled("wells") and related_wells.exists()
    water_use = None
    if run_periods and balance_period is not None:
        water_use = parcel_water_use_months(parcel, balance_period, with_groundwater=has_well)
    return water_use, has_well


def _parcel_detail_context(parcel, period_id=None, can_write=True):
    """Build the per-parcel water-balance context.

    Shared by the standalone detail page, the in-pane HTMX render, and the
    workspace's pre-loaded `?selected=` pane so all three are identical —
    including the period, which is why ``period_id`` is an argument here rather
    than a lookup inside one of the three.

    ``period_id`` is the raw ``?period=`` string, or None. ``can_write`` is False on a past
    reading (core.as_of_views), which has no writing controls.
    """
    zone_memberships = parcel.parcel_zones.select_related("zone").all()
    related_wells = parcel.wellirrigatedparcel_set.select_related("well").all()

    all_periods = list(ReportingPeriod.objects.order_by("-start_date"))
    balance_period = _balance_period(parcel, all_periods, period_id)

    # The account page's balance: the card's Water balance line and the no-run branch's recorded supplies.
    consumptive_balance = parcel_consumptive_balance(parcel, balance_period)
    # The months that link to a calculation receipt are only those
    # with a well and no meter; a field with none shows no link block at all.
    receipt_periods = parcel_receipt_periods(parcel, balance_period)
    # Canal water beyond what the crop could use, on a run stamped
    # to show it as its own named line rather than a credit.
    over_delivery_shown_af = parcel_over_delivery_shown(parcel, balance_period)

    water_use, has_well = water_use_for(parcel, balance_period, related_wells=related_wells)
    water_use_lines = _water_use_lines(parcel, balance_period, water_use, has_well)

    recent_ledger = _recent_ledger(parcel, balance_period)
    # A voided use area is not drawn on the map; the page says so under its name.
    geojson = None if parcel.voided_at is not None else _parcel_geojson(parcel)
    editable_fields = _editable_fields()
    editable_fields_with_values = _editable_fields_with_values(parcel, editable_fields)
    mark_actions([parcel], can_write=can_write, finalized=corrections.finalized_ranges())
    # A finalized year is never asked for or calculated again: its missing months read as
    # finalized without them (approved wording), not as waiting.
    finalized = bool(balance_period and balance_period.is_finalized)
    balance_line = _balance_line(consumptive_balance, water_use, has_well, finalized)

    context = {
        "parcel": parcel,
        "zone_memberships": zone_memberships,
        "related_wells": related_wells,
        "recent_ledger": recent_ledger,
        "balance_period": balance_period,
        # The As of box leads to this use area's own page, keeping the water year it shows.
        "as_of_box": as_of_box(
            reverse("parcels:detail", args=[parcel.pk]),
            [("period", balance_period.pk)] if balance_period else [],
        ),
        # Every period, newest first — the options of the pane's period control.
        "all_periods": all_periods,
        "consumptive_balance": consumptive_balance,
        "water_use": water_use,
        "water_use_lines": water_use_lines,
        "balance_line": balance_line,
        # With nothing counted yet, the warning says the balance starts with OpenET's first month.
        "balance_starts": coverage_sentence(consumptive_balance, finalized) if water_use is None else "",
        "filed_line": _filed_line(balance_period, parcel, balance_line),
        "serving_points": _serving_points(parcel),
        "receipt_periods": receipt_periods,
        "over_delivery_shown_af": over_delivery_shown_af,
        "editable_fields": editable_fields,
        "editable_fields_with_values": editable_fields_with_values,
        "irrigation_earlier": irrigation_row_context(parcel)["earlier"],
        "fallow": fallow_row_context(parcel),
        # Pass the Python object (or None); the template escapes it via
        # json_script so operator free-text can't break out of <script>.
        "geojson": geojson,
        **_openet_context(parcel),
    }
    return context


_NUMBER_WORDS = (
    "one", "two", "three", "four", "five", "six",
    "seven", "eight", "nine", "ten", "eleven", "twelve",
)


def _in_words(n):
    """``n`` as a word from one to twelve, as digits above that."""
    return _NUMBER_WORDS[n - 1] if 1 <= n <= len(_NUMBER_WORDS) else str(n)


def _acre_feet(value):
    """``value`` to two places, half up, with thousands separators."""
    return f"{Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def _serving_points(parcel):
    """The points of diversion that serve ``parcel``, by name, as ``(pk, label)``; none where surface is off."""
    if not is_enabled("surface"):
        return []
    from surface.models import PointOfDiversionParcel

    links = PointOfDiversionParcel.objects.filter(parcel=parcel).select_related(
        "point_of_diversion"
    ).order_by("point_of_diversion__name", "point_of_diversion__pk")
    return [
        (link.point_of_diversion.pk, map_label(link.point_of_diversion.name)) for link in links
    ]


def _a_floor_is_set():
    """Whether the active plan's Lowest remainder is above 0 (0 unless someone changed it)."""
    from accounting.models import CalculationStep

    configs = CalculationStep.objects.filter(
        plan__is_active=True, enabled=True, step_type="clamp_floor"
    ).values_list("config", flat=True)
    return any(Decimal(str((config or {}).get("floor") or 0)) > 0 for config in configs)


def _unmet_sentence(parcel, balance_period, unmet_months):
    """The line saying how much of the period's crop ET no supply on record met, or "".

    ``unmet_months`` are the first days of the months whose run recorded unmet demand above 0.
    """
    total = parcel_unmet_demand(parcel, balance_period)
    if total <= 0 or not unmet_months:
        return ""
    ending = (
        "No well was linked when it was calculated, so the amount counts as water use "
        "recorded, no supply reported."
    )
    if _a_floor_is_set():
        ending += " Each month's figure includes the Lowest remainder set on Methodology Settings."
    amount = f"{_acre_feet(total)} AF of this use area's ETAW was not met by recorded surface water."
    if len(unmet_months) == 1:
        return f"In {unmet_months[0]:%B %Y}, {amount} {ending}"
    return f"In {_in_words(len(unmet_months))} months of this water year, {amount} {ending}"


def _points_that_divided(parcel, fallow_months):
    """The labels of the points of diversion whose water was divided among other fields in ``fallow_months``."""
    from surface.models import PointOfDiversionParcel
    from surface.services import fallow_fields_left_out

    links = PointOfDiversionParcel.objects.filter(parcel=parcel).select_related(
        "point_of_diversion"
    ).order_by("point_of_diversion__name", "point_of_diversion__pk")
    labels = []
    for link in links:
        left_out = fallow_fields_left_out(link.point_of_diversion, fallow_months)
        if any(parcel in fields for fields in left_out.values()):
            labels.append(map_label(link.point_of_diversion.name))
    return labels


def _fallow_sentence(parcel, fallow_months):
    """The line saying what OpenH2O did in the period's fallow months, or "".

    Names each point of diversion whose water was divided among the other use areas
    in those months (any month, whether or not the months are next to each other).
    """
    if not fallow_months:
        return ""
    noun = "fallow month" if len(fallow_months) == 1 else "fallow months"
    sentence = f"In the {noun} OpenH2O counted crop ET as 0"
    if is_enabled("surface"):
        from surface.services import fallow_months_without_share

        if fallow_months_without_share(parcel, fallow_months):
            labels = _points_that_divided(parcel, fallow_months)
            if len(labels) == 1:
                return (
                    f"{sentence} and divided {labels[0]}'s water among the other use areas on it."
                )
            if labels:
                possessive = [f"{label}'s" for label in labels]
                named = ", ".join(possessive[:-1]) + f" and {possessive[-1]}"
                return f"{sentence} and divided {named} water among the other use areas on them."
    return f"{sentence}."


def _estimate_sentence(water_use, has_well):
    """The line saying the groundwater extraction includes OpenH2O's estimate, or ""."""
    if not has_well or not water_use["gw_is_estimated"]:
        return ""
    if water_use["gw_is_metered"]:
        return (
            "OpenH2O estimated the groundwater extraction in the months with no meter "
            "reading on record."
        )
    return (
        "OpenH2O estimated the groundwater extraction, because no meter readings are on "
        "record for the water year."
    )


def _efficiency_sentence(parcel, water_use):
    """The foot's sentence on the efficiency delivered water counts at, or "" where none was delivered."""
    efficiencies = water_use["efficiencies"]
    if not is_enabled("surface") or not efficiencies:
        return ""
    if len(efficiencies) > 1:
        return "Surface water counts toward crop ET at each month's irrigation efficiency."
    (efficiency,) = efficiencies
    if efficiency is None:
        return ""
    percent = format((efficiency * 100).normalize(), "f")
    from parcels.services import irrigation_row_in_force

    months = [m["month"] for m in water_use["months"]]
    if any(
        (row := irrigation_row_in_force(parcel, month)) is not None and row.method_id
        for month in months
    ):
        return f"Surface water counts toward crop ET at this use area's {percent}% irrigation efficiency."
    return (
        f"Surface water counts toward crop ET at the {percent}% irrigation efficiency "
        "on Delivery Settings."
    )


def _water_use_lines(parcel, balance_period, water_use, has_well):
    """The sentences the Water use card prints under its figures and in its foot; empty without a run."""
    lines = {"unmet": "", "fallow": "", "estimate": "", "efficiency": ""}
    if water_use is None:
        return lines
    lines["unmet"] = _unmet_sentence(parcel, balance_period, water_use["unmet_months"])
    lines["fallow"] = _fallow_sentence(
        parcel, [m["month"] for m in water_use["months"] if m["fallow"]]
    )
    lines["estimate"] = _estimate_sentence(water_use, has_well)
    lines["efficiency"] = _efficiency_sentence(parcel, water_use)
    return lines


def _balance_line(consumptive_balance, water_use, has_well, finalized=False):
    """The Water use card's balance line: the account page's figures and one sentence naming each side."""
    if water_use is None:
        return None
    supplies = ["effective precipitation"]
    if has_well:
        supplies.insert(0, "groundwater extraction")
    if is_enabled("surface"):
        supplies.insert(0, "surface water delivered")
    named = supplies[0] if len(supplies) == 1 else f"{', '.join(supplies[:-1])} and {supplies[-1]}"
    not_consumed = consumptive_balance["water_not_consumed"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    uses = f"crop ET plus {not_consumed:,.2f} AF of infiltration of applied water"
    sentence = f"Supplies are {named}. Uses are {uses}."
    covers = coverage_sentence(consumptive_balance, finalized)
    return {
        "supplies": consumptive_balance["supply_total"],
        "uses": consumptive_balance["uses_total"],
        "balance": consumptive_balance["net_vs_supply"],
        "sentence": f"{sentence} {covers}" if covers else sentence,
    }


def coverage_sentence(consumptive_balance, finalized=False):
    """What the balance covers when a month waits for OpenET (approved wording); "" otherwise.

    The latest months waiting: "The balance runs through August 2026. September 2026 is
    waiting for OpenET and is left out." A month waiting before the last month counted:
    "August 2026 is waiting for OpenET and is left out of the balance." Nothing counted yet:
    "The balance starts with the first month OpenET sends. October 2026 is waiting for OpenET."

    ``finalized``: the year was finalized with the months missing (approved wording):
    "The balance runs through August 2026. OpenH2O had no crop ET for September 2026 when this
    water year was finalized. The month is left out of the balance."
    """
    from datasync.crop_et import month_list

    waiting = consumptive_balance.get("waiting") or []
    if not waiting:
        return ""
    last = consumptive_balance.get("last_counted")
    if finalized:
        return _finalized_coverage(waiting, last)
    if last is None:
        verb = "is" if len(waiting) == 1 else "are"
        return (
            "The balance starts with the first month OpenET sends. "
            f"{month_list(waiting)} {verb} waiting for OpenET."
        )
    parts = []
    later = [m for m in waiting if m > last]
    earlier = [m for m in waiting if m < last]
    if later:
        verb = "is" if len(later) == 1 else "are"
        parts.append(
            f"The balance runs through {last:%B %Y}. {month_list(later)} {verb} waiting for "
            f"OpenET and {verb} left out."
        )
    if earlier:
        verb = "is" if len(earlier) == 1 else "are"
        parts.append(
            f"{month_list(earlier)} {verb} waiting for OpenET and {verb} left out of the balance."
        )
    return " ".join(parts)


def _finalized_coverage(missing, last):
    """``coverage_sentence`` for a finalized year (approved wording)."""
    from datasync.crop_et import month_list

    if last is None:
        return (
            "OpenH2O had no crop ET for any month of this water year when it was finalized. "
            "This use area has no balance for the year."
        )

    def had_none(months):
        noun = "The month is" if len(months) == 1 else "The months are"
        return (
            f"OpenH2O had no crop ET for {month_list(months)} when this water year was finalized. "
            f"{noun} left out of the balance."
        )

    parts = []
    later = [m for m in missing if m > last]
    earlier = [m for m in missing if m < last]
    if later:
        parts.append(f"The balance runs through {last:%B %Y}. {had_none(later)}")
    if earlier:
        parts.append(had_none(earlier))
    return " ".join(parts)


def _filed_line(balance_period, parcel, balance_line):
    """The one line under the Water balance band when a figure differs from the year as filed, else None."""
    if balance_line is None or balance_period is None:
        return None
    from accounting.statements import filed_line_context

    return filed_line_context(balance_period, "use_area", parcel.pk, balance_line)


def _balance_period(
    parcel: Parcel, all_periods: list[ReportingPeriod], period_id: str | None
) -> ReportingPeriod | None:
    """The reporting period the parcel pane opens on, by the four steps below."""
    # Which period the pane opens on. Four steps, in order, and the
    # ORDER matters:
    #
    #   1. An explicit `?period=` the reader chose. An unknown or malformed pk
    #      falls through rather than 404ing — a stale bookmark should show the
    #      pane, not an error page.
    #   2. The most recent period this parcel has a CalculationRun for. A run
    #      with demand and no supply is exactly the state this pane should show:
    #      the six Merced fields on the El Nido canal have their finding in the
    #      open year, and step 3 could not see it because that year carries no
    #      delivery row of their own (the canal delivers nothing).
    #   3. The old default: the most recent period with REAL (non-allocation)
    #      ledger activity. Still right for a surface-only field the engine has
    #      never run.
    #   4. The most recent period overall.
    #
    # ⛔ Step 2 is NOT "the most recent period". Flipping the default outright
    # would hide the wet year with no way back;
    # the control below is the way back, and step 1 is what it drives.
    by_pk = {period.pk: period for period in all_periods}

    balance_period = None
    if period_id:
        try:
            balance_period = by_pk.get(int(period_id))
        except (TypeError, ValueError):
            balance_period = None

    if balance_period is None:
        # `parcel_run_periods` is THE selector for "which runs belong to this
        # period" (it wraps `runs_in_period`), so asking it per period keeps
        # this in step with the balance read instead of re-deriving month
        # membership here. At most a handful of periods exist.
        for period in all_periods:
            if parcel_run_periods(parcel, period):
                balance_period = period
                break

    if balance_period is None:
        activity_period_id = (
            ParcelLedger.objects.filter(parcel=parcel, reporting_period__isnull=False)
            .exclude(source_type="allocation")
            .order_by("-reporting_period__start_date")
            .values_list("reporting_period_id", flat=True)
            .first()
        )
        if activity_period_id:
            balance_period = by_pk.get(activity_period_id)

    if balance_period is None and all_periods:
        balance_period = all_periods[0]
    return balance_period


def _recent_ledger(parcel: Parcel, balance_period: ReportingPeriod | None) -> Any:
    """The parcel's ten most recent ledger rows in ``balance_period`` (its whole history when None)."""
    # Filtering on the parcel ONLY would let the water balance and the ledger
    # card beside it — two surfaces a hand's width apart on one screen —
    # answer for different years, and neither would say which.
    #
    # It is built HERE, after the four-step period resolution above, because the
    # period is the filter. `balance_period` is None only when no reporting
    # period exists at all, and then there is nothing to bound by and the card
    # falls back to the parcel's whole history — the same rows it would have
    # shown anyway, on a deployment that has not set a period up yet.
    # select_related("water_type"): the merged Water column
    # (ledger_row_words) reads entry.water_type on every row.
    recent_ledger = ParcelLedger.objects.filter(parcel=parcel).select_related(
        "water_type"
    )
    if balance_period is not None:
        recent_ledger = recent_ledger.filter(reporting_period=balance_period)
    recent_ledger = recent_ledger.order_by("-effective_date", "-created_at")[:10]
    return recent_ledger


#: How far past the use area's own box the map's OpenET fields reach, as a share of its width
#: and height: the drawing showed the use area's own fields and the neighbouring ones in frame.
OPENET_FRAME_MARGIN = 0.25


def _openet_context(parcel: Parcel) -> dict[str, Any]:
    """What the page says about OpenET's fields on this use area.

    ``openet_acres``: the acres of OpenET fields inside the use area (its overlaps, added),
    or None when it has none. ``openet_no_field``: True when the site keeps OpenET's fields
    and none is on record for this use area. ``openet_outlines``: the outlines of the OpenET
    fields that reach into the use area's box, widened by a quarter each way, for the map's
    layer; None when no outline is stored there.
    """
    found: dict[str, Any] = {"openet_acres": None, "openet_no_field": False, "openet_outlines": None}
    if not is_enabled("datasync"):
        return found
    from django.contrib.gis.geos import Polygon
    from django.db.models import Sum

    from datasync.models import OpenETField, OpenETFieldShare

    total = OpenETFieldShare.objects.filter(parcel=parcel).aggregate(acres=Sum("overlap_acres"))["acres"]
    if total is None:
        found["openet_no_field"] = True
    else:
        found["openet_acres"] = total
    if parcel.geometry is None or parcel.voided_at is not None:
        return found
    minx, miny, maxx, maxy = parcel.geometry.extent
    dx, dy = (maxx - minx) * OPENET_FRAME_MARGIN, (maxy - miny) * OPENET_FRAME_MARGIN
    frame = Polygon.from_bbox((minx - dx, miny - dy, maxx + dx, maxy + dy))
    frame.srid = 4326
    fields = OpenETField.objects.filter(geometry__isnull=False, geometry__intersects=frame).order_by("field_id")
    features = [
        {
            "type": "Feature",
            "properties": {"field_id": field.field_id},
            "geometry": json.loads(field.geometry.geojson),
        }
        for field in fields
    ]
    if features:
        found["openet_outlines"] = {"type": "FeatureCollection", "features": features}
    return found


def _parcel_geojson(parcel: Parcel) -> dict[str, Any] | None:
    """The parcel as a one-feature collection for the detail map, or None without geometry."""
    geojson = None
    if parcel.geometry:
        geojson = json.loads(
            serialize(
                "geojson",
                [parcel],
                geometry_field="geometry",
                fields=["parcel_number", "owner_name"],
            )
        )
    return geojson


def _editable_fields_with_values(
    parcel: Parcel, editable_fields: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each editable field's metadata with the parcel's current value and display text."""
    # Build editable field list with current values for the template
    editable_fields_with_values = []
    for fname, fmeta in editable_fields.items():
        value, display = _field_value(parcel, fname)
        editable_fields_with_values.append({
            "name": fname,
            "label": fmeta["label"],
            "type": fmeta["type"],
            "choices": fmeta.get("choices", []),
            "value": value,
            "display": display,
        })
    return editable_fields_with_values


def _parcel_as_of_scope(request, reading, pk):
    """The records behind the use area page: that use area, in the year shown."""
    parcel = get_object_or_404(Parcel, pk=pk)
    periods = list(ReportingPeriod.objects.order_by("-start_date"))
    period = _balance_period(parcel, periods, request.GET.get("period", "").strip())
    return {
        "parcel_ids": [parcel.pk],
        "start": period.start_date if period else None,
        "end": period.end_date if period else None,
        # Its own row and fallow periods move what this page prints too.
        "also": [("parcels.Parcel", {"id": parcel.pk}), ("parcels.FallowPeriod", {"parcel_id": parcel.pk})],
    }


def _use_area_on_record(pk):
    """Whether the use area exists today, for a date before it did (``reads_as_of``)."""
    return Parcel.objects.filter(pk=pk).exists()


@login_required
@reads_as_of(
    _parcel_as_of_scope,
    exists=_use_area_on_record,
    missing=lambda day: f"This use area was not on record on {day_words(day)}. This page shows today's records.",
)
def parcel_detail(request, pk):
    """A single parcel's water-balance detail.

    On an HTMX request it returns just the `_detail_pane` fragment (the
    workspace swaps this into `#detail-pane`); otherwise it returns the
    standalone page, which deep links and no-HTMX clients still reach.
    """
    parcel = get_object_or_404(Parcel, pk=pk)
    context = _parcel_detail_context(
        parcel, period_id=request.GET.get("period", "").strip(),
        can_write=getattr(request, "as_of_reading", None) is None,
    )
    if request.headers.get("HX-Request"):
        # The period control swaps this fragment into the standalone page too, which
        # carries its own head, so the fragment leaves out the pane's head there.
        current_path = urlsplit(request.headers.get("HX-Current-URL", "")).path
        context["on_full_page"] = current_path == reverse("parcels:detail", args=[parcel.pk])
        return render(request, "parcels/partials/_detail_pane.html", context)
    return render(request, "parcels/detail.html", context)


@login_required
@require_http_methods(["GET", "PATCH"])
def parcel_edit_field(request, pk):
    """Inline field editor: GET returns form, PATCH saves and returns updated value."""
    parcel = get_object_or_404(Parcel, pk=pk)
    editable_fields = _editable_fields()

    if request.method == "GET":
        field = request.GET.get("field", "")
        if field not in editable_fields:
            return HttpResponseBadRequest("Invalid field.")

        value, display = _field_value(parcel, field)
        context = {
            "parcel": parcel,
            "field": field,
            "field_meta": editable_fields[field],
            "value": value,
            "display": display,
            "needs_reason": field in REASON_FIELDS,
        }
        if field == IRRIGATION_METHOD:
            context.update(_irrigation_form_context(parcel))
        # Cancel action: return the value display instead of the edit form
        if request.GET.get("cancel"):
            return render(request, "parcels/partials/_field_value.html", context)
        return render(request, "parcels/partials/_field_edit.html", context)

    # PATCH: Django doesn't parse PATCH bodies into request.POST automatically.
    # Parse the URL-encoded body manually.
    body_params = parse_qs(request.body.decode("utf-8"))
    field = body_params.get("field", [""])[0]
    new_value = body_params.get("value", [""])[0].strip()

    if field not in editable_fields:
        return HttpResponseBadRequest("Invalid field.")

    field_meta = editable_fields[field]
    if field_meta["type"] == "select":
        valid_choices = [c[0] for c in field_meta["choices"]]
        if new_value not in valid_choices:
            return HttpResponseBadRequest("Invalid choice.")

    # A figure the engine reads asks why it changed; the others do not.
    needs_reason = field in REASON_FIELDS
    typed_reason = body_params.get("reason", [""])[0]
    reason, reason_error = check_reason(typed_reason) if needs_reason else ("", "")
    if reason_error:
        return render(request, "parcels/partials/_field_edit.html", {
            "parcel": parcel,
            "field": field,
            "field_meta": field_meta,
            "value": new_value,
            "needs_reason": True,
            "reason": typed_reason,
            "error": reason_error,
            **(_irrigation_form_context(parcel, body_params) if field == IRRIGATION_METHOD else {}),
        })

    if field == IRRIGATION_METHOD:
        start_month, start_error = _irrigation_start(
            parcel, body_params.get("start_month", [""])[0]
        )
        if start_error:
            return render(request, "parcels/partials/_field_edit.html", {
                "parcel": parcel,
                "field": field,
                "field_meta": field_meta,
                "value": new_value,
                "needs_reason": True,
                "reason": typed_reason,
                "error": start_error,
                **_irrigation_form_context(parcel, body_params),
            })
        with change_note(reason):
            _save_irrigation_method(parcel, new_value, start_month)
        value, display = _field_value(parcel, field)
        context = {
            "parcel": parcel,
            "field": field,
            "field_meta": field_meta,
            "value": value,
            "display": display,
            "irrigation_earlier": irrigation_row_context(parcel)["earlier"],
        }
        return render(request, "parcels/partials/_field_value.html", context)

    if field_meta["type"] == "number":
        try:
            if field_meta.get("integer"):
                save_value = coerce_int(
                    new_value, field_meta["label"],
                    min_value=field_meta.get("min_value"),
                    max_value=field_meta.get("max_value"),
                )
            else:
                save_value = coerce_decimal(
                    new_value, field_meta["label"],
                    min_value=field_meta.get("min_value"),
                    min_exclusive=field_meta.get("min_exclusive", False),
                )
        except FieldValidationError as exc:
            # Re-render the edit form (HTMX swaps it back into #field-X) with the
            # entered value preserved and a friendly error — never a 500.
            context = {
                "parcel": parcel,
                "field": field,
                "field_meta": field_meta,
                "value": new_value,
                "needs_reason": needs_reason,
                "reason": typed_reason,
                "error": str(exc),
            }
            return render(request, "parcels/partials/_field_edit.html", context)
    else:
        save_value = new_value
    setattr(parcel, field, save_value)
    with change_note(reason):
        parcel.save(update_fields=[field, "updated_at"])

    context = {
        "parcel": parcel,
        "field": field,
        "field_meta": field_meta,
        "value": getattr(parcel, field),
    }
    return render(request, "parcels/partials/_field_value.html", context)





def _span_key(period):
    return (period.start_month or dt.date.min, period.end_month or dt.date.max)


def _months_text(period):
    """``(start, end)`` as month names; None for an empty side."""
    start = f"{period.start_month:%B %Y}" if period.start_month else None
    end = f"{period.end_month:%B %Y}" if period.end_month else None
    return start, end


def _period_words(period):
    """One period as the "Earlier" lines print it: ``Earlier: Mar 2026 to May 2026`` without the lead."""
    start, end = _months_text(period)
    if start and end and start == end:
        return start
    if start and end:
        return f"{start} to {end}"
    if end:
        return f"fallow until {end}"
    if start:
        return f"fallow from {start}"
    return "fallow, no dates"


def fallow_row_context(parcel, *, void_key=None):
    """What the Fallow row shows: the latest period in words, a note, and the earlier ones.

    Only periods that count are read: a voided period gives its months back and is
    listed apart (``voided``), struck, with its line. ``can_end`` is True when a
    counting period is still open; the row then offers to end it and not to add
    another (periods of one use area may not overlap). ``latest`` and each
    ``earlier`` entry's ``row`` carry the menu marks (``menu_ok``, ``void_ok``,
    ``void_open``), worked out from one ``finalized_ranges()``.
    """
    all_periods = list(parcel.fallow_periods.all())
    periods = sorted((p for p in all_periods if not p.is_struck), key=_span_key)
    voided = [
        {"row": p, "words": _period_words(p)}
        for p in sorted((p for p in all_periods if p.is_struck), key=_span_key, reverse=True)
    ]
    can_end = bool(periods) and periods[-1].end_month is None
    mark_actions(
        periods, can_write=True, finalized=corrections.finalized_ranges(),
        void_key=void_key, edit=can_end,
    )
    if not periods:
        return {
            "value": "Not fallow", "note": "", "earlier": [], "can_end": False,
            "latest": None, "voided": voided, "void_open": False,
        }
    latest = periods[-1]
    start, end = _months_text(latest)
    if start and end and start == end:
        value = f"Fallow in {start}"
        note = f"crop ET is counted as 0 in {start} in this use area's calculation"
    elif start and end:
        value = f"Fallow from {start} to {end}"
        note = f"crop ET is counted as 0 from {start} through {end} in this use area's calculation"
    elif start:
        value = f"Fallow from {start}"
        note = f"crop ET is counted as 0 from {start} in this use area's calculation"
    elif end:
        value = f"Fallow until {end}"
        note = f"crop ET is counted as 0 through {end} in this use area's calculation"
    else:
        value = "Fallow"
        note = "crop ET is counted as 0 in this use area's calculation"
    earlier = []
    for period in reversed(periods[:-1]):
        start, end = _months_text(period)
        if start and end and start == end:
            text = f"Earlier: {start}"
        elif start and end:
            text = f"Earlier: {start} to {end}"
        elif end:
            text = f"Earlier: fallow until {end}"
        else:
            text = f"Earlier: fallow from {start}"
        earlier.append({"text": text, "row": period})
    return {
        "value": value, "note": note, "earlier": earlier, "can_end": can_end,
        "latest": latest, "voided": voided,
        "void_open": any(p.void_open for p in periods),
    }


def _fallow_response(
    request, parcel, *, form=None, ending=False, status_line="", void_key=None,
    void_reason="", void_error="", warning="",
):
    """The Fallow row: the form when ``form`` is given, otherwise the row and its notes."""
    context = {
        "parcel": parcel,
        "fallow": fallow_row_context(parcel, void_key=void_key),
        "fallow_status_line": status_line,
        "fallow_warning": warning,
        "form": form,
        "ending": ending,
        "error": form.first_error() if form is not None and form.is_bound else "",
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
    }
    template = (
        "parcels/partials/_fallow_form.html" if form is not None
        else "parcels/partials/_fallow_row_swap.html"
    )
    return render(request, template, context)


def render_fallow_row(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The Fallow row for the use area ``row`` belongs to (core.corrections_views.TABLES)."""
    return _fallow_response(
        request, row.parcel, status_line=notice, warning=warning, void_key=void_key,
        void_reason=void_reason, void_error=void_error,
    )


def render_use_area_menu(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The ... menu in the use area's header, or its reason form (core.corrections_views.TABLES)."""
    mark_actions([row], can_write=True, finalized=corrections.finalized_ranges(), void_key=void_key)
    return render(request, "parcels/partials/_use_area_menu.html", {
        "parcel": row, "void_key": void_key, "void_reason": void_reason,
        "void_error": void_error, "warning": warning,
    })


def _open_fallow_period(parcel):
    return parcel.fallow_periods.current().filter(end_month__isnull=True).first()


def _save_fallow(request, parcel, ending):
    """Check, save and recalculate: the one path behind adding and ending a period."""
    form = FallowPeriodForm(request.POST, parcel=parcel, ending=ending)
    if not form.is_valid():
        return _fallow_response(request, parcel, form=form, ending=ending is not None)
    months = form.months_to_recalculate()
    with change_note(form.cleaned_data["reason"]):
        form.save(user=request.user)
    status_line = ""
    if months:
        from accounting.engine_run import recalculating_months_sentence, request_for_months

        started = request_for_months("ledger_saved", months, requested_by=request.user)
        covered = sorted({m for r in started for m in r.months})
        if covered:
            status_line = recalculating_months_sentence(covered)
    return _fallow_response(request, parcel, status_line=status_line)


@login_required
@require_http_methods(["GET", "POST"])
def fallow_period_add(request, pk):
    """Add a fallow period: GET returns the form (or the row, on cancel), POST saves it."""
    parcel = get_object_or_404(Parcel, pk=pk)
    if request.method == "POST":
        return _save_fallow(request, parcel, ending=None)
    if request.GET.get("cancel"):
        return _fallow_response(request, parcel)
    return _fallow_response(request, parcel, form=FallowPeriodForm(parcel=parcel))


@login_required
@require_http_methods(["GET", "POST"])
def fallow_period_end_edit(request, pk):
    """End the open fallow period: GET returns the end form (or the row, on cancel), POST saves it."""
    parcel = get_object_or_404(Parcel, pk=pk)
    ending = _open_fallow_period(parcel)
    if ending is None or request.GET.get("cancel"):
        return _fallow_response(request, parcel)
    if request.method == "POST":
        return _save_fallow(request, parcel, ending=ending)
    return _fallow_response(
        request, parcel, form=FallowPeriodForm(parcel=parcel, ending=ending), ending=True
    )


@public_in_open_demo
def parcels_geojson(request):
    """Return the located parcels as a GeoJSON FeatureCollection.

    With no parameter: every parcel that has a geometry (the overview map's one
    unfiltered source, filtered client-side by ``OH2O.followResults``).

    ``?account=<id>``: only the parcels that water account
    holds now, through its active ``accounting.WaterAccountParcel`` rows
    (``removed_date`` empty, the same rows the account page counts), in ONE
    query. An integer that names no account, or an account with no located
    parcel, gives the empty FeatureCollection with 200, the house answer on
    the map endpoints for "nothing matches". A value that is not an integer
    gives 400 with a one-line body: it is a malformed request, not an empty
    result. With the ``accounting`` module off the parameter is ignored and the
    response is the unfiltered one.
    """
    parcels = Parcel.objects.current().filter(geometry__isnull=False)
    account_param = request.GET.get("account")
    if account_param is not None and is_enabled("accounting"):
        try:
            account_id = int(account_param)
        except ValueError:
            return HttpResponseBadRequest("The account parameter must be an integer id.")
        # Function scope and guarded: `accounting` is schema-resident, so with it
        # off this module must not reach into it (CLAUDE.md, the composition rule).
        from accounting.models import WaterAccountParcel

        parcels = parcels.filter(
            pk__in=WaterAccountParcel.objects.filter(
                water_account_id=account_id, removed_date__isnull=True
            ).values("parcel_id")
        )
    raw = serialize(
        "geojson",
        parcels,
        geometry_field="geometry",
        fields=["parcel_number", "owner_name", "area_acres", "status"],
    )
    data = json.loads(raw)
    for f in data["features"]:
        f["properties"]["pk"] = f.get("id")
    return HttpResponse(json.dumps(data), content_type="application/json")


# ---------------------------------------------------------------------------
# Import use areas: page -> preview/match -> import
# ---------------------------------------------------------------------------

USE_AREA_RESULT_TEMPLATE = "parcels/partials/_use_area_import_result.html"
USE_AREA_PREVIEW_TEMPLATE = "parcels/partials/_use_area_import_preview.html"


@login_required
@require_GET
def use_area_import(request):
    """The page that takes a zipped shapefile, a KML or a GeoJSON of field outlines."""
    return render(request, "core/import_page.html", import_screen("use_areas"))


def _stored_use_areas(pending):
    """The stored file, read again: ``{"features", "columns"}``."""
    with pending_imports.stored_file(pending) as file:
        return use_area_file.read_file(file)


def _use_area_preview_context(pending, read, mapping, ticked=""):
    """What the matching step shows for a stored file and a set of column matches.

    The counts come from the same ``plan_features`` Import runs.
    """
    features = read["features"]
    columns = read["columns"]
    plan = use_area_file.plan_features(features, mapping, use_area_file.site_boundary())
    compared = pending_imports.comparison_for_screen(plan["comparison"])
    unreadable, not_listed = pending_imports.cap_error_rows(plan["unreadable_numbers"])
    return {
        "token": pending.token,
        "file_name": pending.original_name,
        "outline_count": len(features),
        "columns": columns,
        "field_rows": [
            {
                "field": "parcel_number",
                "label": "Parcel number",
                "required": True,
                "guess": mapping.get("parcel_number", ""),
                "sample": use_area_file.first_values(features, mapping.get("parcel_number", "")),
            },
            {
                "field": "owner_name",
                "label": "Owner",
                "required": False,
                "guess": mapping.get("owner_name", ""),
                "sample": use_area_file.first_values(features, mapping.get("owner_name", "")),
            },
        ],
        "new_count": len(plan["new"]),
        "acres": plan["acres"],
        "on_file_count": plan["on_file"],
        "outside_count": plan["outside"],
        "unreadable_count": plan["unreadable"],
        "unreadable_numbers": unreadable,
        "unreadable_not_listed": not_listed,
        "no_number_count": plan["no_number"],
        "too_long_count": plan["too_long"],
        "number_max_length": use_area_file.NUMBER_MAX_LENGTH,
        "compared": compared,
        "accept_changes": bool(ticked) and ticked == compared["token"],
    }


@login_required
@require_POST
def use_area_import_preview(request):
    """Read the upload (or the stored file again, with changed matches) and show what Import would do."""
    uploaded = request.FILES.get("file")
    if uploaded:
        try:
            pending, read = pending_imports.receive(
                request, "use_areas", uploaded, use_area_file.read_file
            )
        except ImportError as exc:
            return render(request, USE_AREA_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = use_area_file.auto_map(read["columns"])
    elif request.POST.get("token"):
        pending = pending_imports.previewed(request, "use_areas")
        if pending is None:
            return pending_imports.refused(request, "use_areas")
        try:
            read = _stored_use_areas(pending)
        except FileNotFoundError:
            return pending_imports.refused(request, "use_areas")
        except ImportError as exc:
            return render(request, USE_AREA_RESULT_TEMPLATE, {"error": str(exc)})
        mapping = use_area_file.posted_mapping(request.POST, read["columns"])
    else:
        return render(
            request, USE_AREA_RESULT_TEMPLATE, {"error": use_area_file.NO_FILE_MESSAGE}
        )
    context = _use_area_preview_context(
        pending, read, mapping, request.POST.get("accept_changes", "").strip()
    )
    return render(request, USE_AREA_PREVIEW_TEMPLATE, context)


@login_required
@require_POST
def use_area_import_commit(request):
    """Start writing the stored file with the confirmed column matches."""
    mapping = {
        "parcel_number": request.POST.get("map:parcel_number", ""),
        "owner_name": request.POST.get("map:owner_name", ""),
    }
    return pending_imports.start_import(
        request, "use_areas",
        {"mapping": mapping, "accept_changes": request.POST.get("accept_changes", "").strip()},
    )
