# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flood recharge pages: the list, one record, and the changes made from them.

Every change is a plain form post that comes back to the record's page; a refused
one draws the page again with the form and its sentence. A voided record takes no
change. The record itself and its estimates are voided or corrected on the shared
screens (``core.corrections_views``); a point or parcel row is edited or removed
here, with a reason.
"""
from __future__ import annotations

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.corrections_views import mark_actions
from core.history import change_note
from recharge import flood, flood_form
from recharge.flood_forms import (
    FloodEstimateForm,
    FloodFileForm,
    FloodParcelEditForm,
    FloodParcelForm,
    FloodPointEditForm,
    FloodPointForm,
    FloodRecordEditForm,
    FloodRecordForm,
    ReasonForm,
    SentForm,
)
from recharge.models import (
    FLOOD_FILE_EXTENSIONS,
    FloodRechargeDiversion,
    FloodRechargeFile,
)

#: The names of the three reports and the two recipients, as the pages print them.
REPORT_NAMES = {"notice": "Notice", "preliminary": "Preliminary report", "final": "Final report"}
RECIPIENT_NAMES = {"board": "State Water Board", "gsa": "GSA"}


# -- the list --------------------------------------------------------------------


def _next_due(record, now):
    """The first report not sent to someone and with a date: what the list shows."""
    for state in flood.report_states(record, now):
        if state.state in (flood.DUE, flood.PAST):
            return {"name": REPORT_NAMES[state.report], "due": state.due, "state": state.state}
    return None


def _latest_estimate(record):
    found = [e for e in record.estimates.all() if not e.is_struck]
    return max(found, key=lambda e: (e.as_of, e.pk), default=None)


@login_required
def flood_list(request):
    now = timezone.now()
    records = list(
        FloodRechargeDiversion.objects.prefetch_related("estimates").order_by("-started_at", "-pk")
    )
    for record in records:
        record.latest_estimate = _latest_estimate(record)
        record.next_due = None if record.is_struck else _next_due(record, now)
    return render(request, "recharge/flood/list.html", {"records": records})


# -- add and edit ----------------------------------------------------------------


def _record_form_page(request, form, record=None):
    return render(request, "recharge/flood/form.html", {"form": form, "record": record})


@login_required
def flood_add(request):
    if request.method == "POST":
        form = FloodRecordForm(request.POST)
        if form.is_valid():
            record = form.save()
            return redirect(record)
    else:
        form = FloodRecordForm()
    return _record_form_page(request, form)


def _open_record(pk):
    """A record that can still be changed: a voided one is a 404 to every write."""
    return get_object_or_404(FloodRechargeDiversion.objects.current(), pk=pk)


@login_required
def flood_edit(request, pk):
    record = _open_record(pk)
    if request.method == "POST":
        form = FloodRecordEditForm(request.POST, instance=_open_record(pk))
        if form.is_valid():
            with transaction.atomic(), change_note(form.cleaned_data["reason"]):
                form.save()
            return redirect(record)
    else:
        form = FloodRecordEditForm(instance=record)
    return _record_form_page(request, form, record)


# -- the record page -------------------------------------------------------------


def _report_rows(record, sent_form=None):
    """One row per report, with a cell per recipient and the notice's window."""
    states = flood.report_states(record)
    window = flood.notice_window(record.started_at)
    rows = []
    for report in flood.REPORTS:
        cells = []
        for state in states:
            if state.report != report:
                continue
            key = (report, state.recipient)
            bound = sent_form[1] if sent_form and sent_form[0] == key else None
            cells.append({
                "state": state,
                "recipient": state.recipient,
                "recipient_name": RECIPIENT_NAMES[state.recipient],
                "form": bound or SentForm(initial={"sent_at": state.sent_at}, stored=state.sent_at),
                "open": bound is not None,
            })
        rows.append({
            "report": report,
            "name": REPORT_NAMES[report],
            "cells": cells,
            "window_from": window[0],
            "window_to": window[1],
            "notice_open": report == "notice" and any(c["state"].state != flood.SENT for c in cells),
            "no_date": any(c["state"].state == flood.NO_DATE for c in cells),
        })
    return rows


def _point_rows(record, opened):
    points = list(record.points.select_related("point_of_diversion"))
    for point in points:
        point.positive_longitude = point.location.x > 0
        point.editing = opened == ("point_edit", point.pk)
        point.removing = opened == ("point_remove", point.pk)
    return points


def _parcel_rows(record, opened):
    parcels = list(record.parcels.select_related("parcel"))
    for row in parcels:
        row.editing = opened == ("parcel_edit", row.pk)
        row.removing = opened == ("parcel_remove", row.pk)
    return parcels


def _parcels_named_acres(parcels):
    """The acres of the linked parcels the map draws, each counted once, or None."""
    linked = {p.parcel.pk: p.parcel for p in parcels if p.parcel and not p.parcel.is_struck}
    acres = [parcel.area_acres for parcel in linked.values() if parcel.area_acres is not None]
    return sum(acres, Decimal("0")) if acres else None


def _estimate_rows(record, request, *, void_key=None):
    rows = list(record.estimates.select_related("diversion").order_by("-as_of", "-pk"))
    mark_actions(
        rows, can_write=request.user.can_write and not record.is_struck,
        finalized=(), void_key=void_key,
    )
    return rows


def _file_groups(record, request, *, void_key=None):
    """The record's files in the two kinds, each row marked for its menu."""
    rows = list(record.files.select_related("diversion"))
    mark_actions(
        rows, can_write=request.user.can_write and not record.is_struck,
        finalized=(), void_key=void_key,
    )
    return [
        {"kind": kind, "name": name, "files": [f for f in rows if f.kind == kind]}
        for kind, name in FloodRechargeFile.KIND_CHOICES
    ]


def _map_features(points, parcels):
    """The points and the linked parcels' outlines, as the page's map draws them."""
    def collection(features):
        return {"type": "FeatureCollection", "features": features} if features else None

    def feature(geometry, name):
        return {
            "type": "Feature",
            "geometry": {"type": geometry.geom_type, "coordinates": geometry.coords},
            "properties": {"name": name},
        }

    return (
        collection([feature(p.location, p.name) for p in points]),
        collection([
            feature(row.parcel.geometry, row.apn)
            for row in parcels
            if row.parcel and row.parcel.geometry and not row.parcel.is_struck
        ]),
    )


def _opened(request):
    """``("point_edit", 4)`` for ``?open=point_edit-4``, the row an Edit or Remove link opens."""
    kind, _, number = request.GET.get("open", "").partition("-")
    return (kind, int(number)) if number.isdigit() else ("", 0)


def _record_context(request, record, *, forms=None, opened=None, sent_form=None):
    """Everything the record page draws. ``forms`` holds the refused forms of this request."""
    forms = forms or {}
    opened = opened if opened is not None else _opened(request)
    points = _point_rows(record, opened)
    parcels = _parcel_rows(record, opened)
    editable = request.user.can_write and not record.is_struck
    context = {
        "record": record,
        "editable": editable,
        "reports": _report_rows(record, sent_form),
        "show_gsa": not record.no_applicable_gsa,
        "after_2029": not flood.applies_before_2029(record.started_at),
        "points": points,
        "parcels": parcels,
        "parcels_acres": _parcels_named_acres(parcels),
        "estimates": _estimate_rows(record, request),
        "file_groups": _file_groups(record, request),
        "file_error": forms.get("file", ("", ""))[1],
        "file_error_kind": forms.get("file", ("", ""))[0],
    }
    context["map_points"], context["map_parcels"] = _map_features(points, parcels)
    if editable:
        context["point_form"] = forms.get("point_add") or FloodPointForm(auto_id="point_%s")
        context["parcel_form"] = forms.get("parcel_add") or FloodParcelForm(
            record=record, auto_id="parcel_%s"
        )
        context["estimate_form"] = forms.get("estimate_add") or FloodEstimateForm(auto_id="estimate_%s")
        if opened[0] == "point_edit":
            row = next((p for p in points if p.pk == opened[1]), None)
            if row is not None:
                context["point_edit_form"] = forms.get("point_edit") or FloodPointEditForm(
                    instance=row, auto_id="point_edit_%s"
                )
        if opened[0] == "parcel_edit":
            row = next((p for p in parcels if p.pk == opened[1]), None)
            if row is not None:
                context["parcel_edit_form"] = forms.get("parcel_edit") or FloodParcelEditForm(
                    instance=row, record=record, auto_id="parcel_edit_%s"
                )
        if opened[0] in ("point_remove", "parcel_remove"):
            context["remove_form"] = forms.get("remove") or ReasonForm(auto_id="remove_%s")
        context["pod_coordinates"] = {
            str(pod.pk): [pod.location.y, pod.location.x]
            for pod in context["point_form"].fields["point_of_diversion"].queryset
        }
    return context


def _record_page(request, record, **more):
    return render(request, "recharge/flood/detail.html", _record_context(request, record, **more))


@login_required
def flood_detail(request, pk):
    record = get_object_or_404(FloodRechargeDiversion, pk=pk)
    return _record_page(request, record)


def _back(record, anchor):
    return redirect(f"{reverse('recharge:flood_detail', args=[record.pk])}#{anchor}")


# -- the sheet -------------------------------------------------------------------


@login_required
def flood_sheet(request, pk):
    """One report's figures in the order of the Board's form, to copy from.

    The sheet's date is the day it is opened, and its estimate the latest on or
    before that day. The notice prints sections 1 to 7; a preliminary or final
    report prints 1 to 14. Section 15, the signature, is left to the form.
    """
    record = _open_record(pk)
    report = request.GET.get("report") or "notice"
    if report not in flood.REPORTS:
        raise Http404
    today = timezone.localdate()
    parcels = list(record.parcels.all())
    return render(request, "recharge/flood/sheet.html", {
        "record": record,
        "report": report,
        "report_name": REPORT_NAMES[report],
        "sheet_title": f"{REPORT_NAMES[report]}: flood diversion under section 1242.1",
        "sheet_date": today,
        "estimate": flood.estimate_as_of(record.estimates.all(), today),
        "map_files": record.files.current().filter(kind="map"),
        "points": record.points.all(),
        "apns": ", ".join(p.apn for p in parcels),
        "gsa_sent_at": getattr(record, f"{report}_sent_gsa_at"),
        "statements": flood_form.SELF_CERTIFICATION,
    })


# -- sent times ------------------------------------------------------------------


@login_required
@require_POST
def flood_sent_edit(request, pk, report, recipient):
    record = _open_record(pk)
    if report not in flood.REPORTS or recipient not in flood.RECIPIENTS:
        raise Http404
    if recipient == "gsa" and record.no_applicable_gsa:
        raise Http404
    field = f"{report}_sent_{recipient}_at"
    form = SentForm(request.POST, stored=getattr(record, field))
    if not form.is_valid():
        return _record_page(request, record, sent_form=((report, recipient), form))
    setattr(record, field, form.cleaned_data["sent_at"])
    with transaction.atomic(), change_note(form.cleaned_data["reason"]):
        record.save(update_fields=[field, "updated_at"])
    return _back(record, "reports")


# -- points and parcels ----------------------------------------------------------


def _add_row(request, record, form, key, anchor):
    if not form.is_valid():
        return _record_page(request, record, forms={key: form})
    row = form.save(commit=False)
    row.diversion = record
    row.save()
    return _back(record, anchor)


def _edit_row(request, record, row, form, kind, anchor):
    if not form.is_valid():
        return _record_page(
            request, record, forms={f"{kind}_edit": form}, opened=(f"{kind}_edit", row.pk)
        )
    with transaction.atomic(), change_note(form.cleaned_data["reason"]):
        form.save()
    return _back(record, anchor)


def _remove_row(request, record, row, kind, anchor):
    """A real delete, as the other link rows: change history keeps the row and the reason."""
    form = ReasonForm(request.POST, auto_id="remove_%s")
    if not form.is_valid():
        return _record_page(
            request, record, forms={"remove": form}, opened=(f"{kind}_remove", row.pk)
        )
    with transaction.atomic(), change_note(form.cleaned_data["reason"]):
        row.delete()
    return _back(record, anchor)


@login_required
@require_POST
def flood_point_add(request, pk):
    record = _open_record(pk)
    form = FloodPointForm(request.POST, auto_id="point_%s")
    return _add_row(request, record, form, "point_add", "points")


@login_required
@require_POST
def flood_point_edit(request, pk, row_pk):
    record = _open_record(pk)
    row = get_object_or_404(record.points, pk=row_pk)
    form = FloodPointEditForm(request.POST, instance=record.points.get(pk=row_pk), auto_id="point_edit_%s")
    return _edit_row(request, record, row, form, "point", "points")


@login_required
@require_POST
def flood_point_remove(request, pk, row_pk):
    record = _open_record(pk)
    row = get_object_or_404(record.points, pk=row_pk)
    return _remove_row(request, record, row, "point", "points")


@login_required
@require_POST
def flood_parcel_add(request, pk):
    record = _open_record(pk)
    form = FloodParcelForm(request.POST, record=record, auto_id="parcel_%s")
    return _add_row(request, record, form, "parcel_add", "parcels")


@login_required
@require_POST
def flood_parcel_edit(request, pk, row_pk):
    record = _open_record(pk)
    row = get_object_or_404(record.parcels, pk=row_pk)
    form = FloodParcelEditForm(
        request.POST, instance=record.parcels.get(pk=row_pk), record=record, auto_id="parcel_edit_%s"
    )
    return _edit_row(request, record, row, form, "parcel", "parcels")


@login_required
@require_POST
def flood_parcel_remove(request, pk, row_pk):
    record = _open_record(pk)
    row = get_object_or_404(record.parcels, pk=row_pk)
    return _remove_row(request, record, row, "parcel", "parcels")


@login_required
@require_POST
def flood_estimate_add(request, pk):
    record = _open_record(pk)
    form = FloodEstimateForm(request.POST, auto_id="estimate_%s")
    return _add_row(request, record, form, "estimate_add", "flood-estimates")


# -- the map and notice files ------------------------------------------------------


@login_required
@require_POST
def flood_file_add(request, pk):
    record = _open_record(pk)
    form = FloodFileForm(request.POST, request.FILES)
    if not form.is_valid():
        errors = form.errors.get("file") or form.errors.get("kind")
        return _record_page(request, record, forms={"file": (request.POST.get("kind", ""), errors[0])})
    upload = form.cleaned_data["file"]
    FloodRechargeFile.objects.create(
        diversion=record,
        kind=form.cleaned_data["kind"],
        file=upload,
        original_name=upload.name[:255],
        content_type=form.content_type,
        size=upload.size,
    )
    return _back(record, "flood-files")


@login_required
def flood_file_download(request, pk, file_pk):
    """Stream one file as a download, never inline: there is no public address for it."""
    row = get_object_or_404(FloodRechargeFile, pk=file_pk, diversion_id=pk)
    try:
        handle = row.file.open("rb")
    except FileNotFoundError:
        raise Http404("The file is no longer stored.") from None
    # The name ends as the bytes are, whatever it ended in when it was uploaded.
    stem = row.original_name.rsplit(".", 1)[0] or f"flood-file-{row.pk}"
    response = FileResponse(
        handle,
        content_type=row.content_type,
        as_attachment=True,
        filename=f"{stem}.{FLOOD_FILE_EXTENSIONS[row.content_type]}",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


# -- the shared void and correct screens (core.corrections_views.TABLES) ---------


def render_record_menu(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    """The record's own controls, with the void question and reason box when open."""
    return render(request, "recharge/flood/partials/_record_menu.html", {
        "record": row,
        "editable": request.user.can_write and not row.is_struck,
        "void_key": void_key,
        "void_reason": void_reason,
        "void_error": void_error,
        "warning": warning,
    })


def render_estimates(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    record = row.diversion
    editable = request.user.can_write and not record.is_struck
    return render(request, "recharge/flood/partials/_estimates.html", {
        "record": record,
        "editable": editable,
        "estimates": _estimate_rows(record, request, void_key=void_key),
        "estimate_form": FloodEstimateForm(auto_id="estimate_%s"),
        "notice": notice or warning,
        "void_reason": void_reason,
        "void_error": void_error,
    })


def render_files(
    request, row, *, void_key=None, void_reason="", void_error="", notice="", warning=""
):
    record = row.diversion
    return render(request, "recharge/flood/partials/_files.html", {
        "record": record,
        "editable": request.user.can_write and not record.is_struck,
        "file_groups": _file_groups(record, request, void_key=void_key),
        "notice": notice or warning,
        "void_reason": void_reason,
        "void_error": void_error,
    })
