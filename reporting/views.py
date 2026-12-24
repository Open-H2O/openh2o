# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Reporting views.

The report-generation surfaces. report_list and report_detail browse generated
ReportSubmissions; report_generate builds the GEARS (extraction) and CalWATRS
(diversion) CSVs, validate_report and report_transition gate their workflow,
and report_download serves the file. shared_supply_check compares district
deliveries against diversion records, and calwatrs_worksheet plus the prefill
views stage OpenET-derived values for human review before filing.
"""
import os
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounting.models import ReportingPeriod
from core.access import admin_required
from core.models import SiteConfig
from parcels.models import ParcelLedger
from reporting.forms import ReportGenerateForm, ReportingSettingsForm
from reporting.generators import (
    SHARED_SUPPLY_DIVERGENCE_THRESHOLD,
    build_shared_supply_comparison,
    generate_calwatrs_csv,
    generate_gears_csv,
)
from reporting.models import ReportingProfile, ReportSubmission
from reporting.report_types import (
    REPORT_FAMILY_OWNER,
    report_family_is_available,
    report_type_is_available,
)
from reporting.services import PREFILL_METHOD_BY_REPORT_TYPE, build_openet_prefill
from reporting.validators import validate_report

#: Display name for each filing family, for the one sentence on the reports page
#: that names them. Ordered, because the sentence reads them in order.
FILING_FAMILY_LABELS = (
    ("gears", "GEARS"),
    ("calwatrs", "CalWATRS"),
)


def _available_filing_families():
    """The filing families this deployment can honestly produce.

    Returns ``[(key, label), ...]``. Both entries on a full deployment, which is
    what keeps the reports page byte-identical there.
    """
    return [
        (key, label)
        for key, label in FILING_FAMILY_LABELS
        if report_family_is_available(key)
    ]


@login_required
def report_list(request):
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()

    queryset = ReportSubmission.objects.select_related(
        "report_template", "reporting_period",
    ).order_by("-created_at")

    if q:
        queryset = queryset.filter(
            Q(report_template__name__icontains=q)
            | Q(reporting_period__name__icontains=q)
        )
    if status:
        queryset = queryset.filter(status=status)

    paginator = Paginator(queryset, 25)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # Counted only for a family this deployment can actually file. A
    # count is a claim that the thing exists here; a wells-less or surface-less
    # deployment should neither name nor tally a filing family it cannot
    # produce. `families` drives both the action cards and the one sentence in
    # the page description that names them.
    families = _available_filing_families()
    available_keys = {key for key, _ in families}

    counts = {
        key: ReportSubmission.objects.filter(
            report_template__report_type__startswith=key,
        ).count()
        for key in available_keys
    }

    context = {
        "page_obj": page_obj,
        "total_count": paginator.count,
        # Every submission, unfiltered, so the toolbar (a search box)
        # can hide itself when there is nothing in the whole table to search.
        "all_count": ReportSubmission.objects.count(),
        "q": q,
        "status": status,
        "status_display": (
            dict(ReportSubmission.STATUS_CHOICES).get(status, status) if status else ""
        ),
        "filing_families": families,
        "gears_available": "gears" in available_keys,
        "calwatrs_available": "calwatrs" in available_keys,
        "gears_count": counts.get("gears", 0),
        "calwatrs_count": counts.get("calwatrs", 0),
        "status_choices": ReportSubmission.STATUS_CHOICES,
    }

    # A search / filter / pagination swap re-renders just the history table (the
    # #results target); the action cards above persist. Rows link out to each
    # submission's own detail page, so there is no in-page detail pane to preload.
    if request.headers.get("HX-Request"):
        return render(request, "reporting/partials/_report_history.html", context)

    return render(request, "reporting/report_list.html", context)


def _family_unavailable_response(request: HttpRequest, report_type_filter: str) -> HttpResponse | None:
    """The handled-error page when the filter names a report family whose module is off, else None."""
    # The route-level half. This URL once returned 200 with
    # `surface` dropped: a Generate page for a filing the deployment cannot
    # make. With the seed gate in place the dropdown would now merely be empty,
    # and an empty select that cannot be submitted is a worse answer than a
    # clear one — so answer in the shape the unknown-report-type branch below
    # already uses. Both GET and POST, because the form is what the POST reads
    # and it has nothing valid to offer either way.
    if report_type_filter and not report_family_is_available(report_type_filter):
        owner = REPORT_FAMILY_OWNER.get(report_type_filter, "")
        return render(request, "reporting/report_generate.html", {
            "report_type_filter": report_type_filter,
            # No quotes around the module name: `{{ error }}` is autoescaped, so
            # an apostrophe would reach the page as `&#x27;` and read as noise.
            "error": (
                f"This deployment does not run the {owner} module, so "
                f"{report_type_filter.upper()} reports cannot be generated here."
            ),
            "family_unavailable": True,
        })
    return None


def _demo_filename_prefix() -> str:
    """The filename prefix that marks a demonstration deployment's file, or an empty string."""
    # Demo framing on the FILE itself. A leading "#" row
    # could corrupt the strict GEARS/CalWATRS parsers, so the disclaimer
    # rides the filename instead: it's format-safe and survives download
    # (report_download reuses the stored name). Flag-gated so a real
    # agency deployment ships clean filenames.
    site_config = SiteConfig.objects.first()
    return (
        "DEMONSTRATION-NOT-SUBMITTABLE_"
        if site_config and site_config.demonstration_mode
        else ""
    )


def _write_report_file(
    report_type: str,
    period: ReportingPeriod,
    demo_prefix: str,
    timestamp: str,
    media_dir: str,
) -> str | None:
    """Generate the CSV for a known report type into media_dir and return its filename, or None for an unknown type."""
    if report_type in ("gears_by_well", "gears_by_et"):
        method = "by_well" if report_type == "gears_by_well" else "by_et"
        csv_output = generate_gears_csv(period, method=method)
    elif report_type in ("calwatrs_a1", "calwatrs_a2"):
        ttype = "a1" if report_type == "calwatrs_a1" else "a2"
        csv_output = generate_calwatrs_csv(period, template_type=ttype)
    else:
        return None
    filename = f"{demo_prefix}{report_type}_{period.name}_{timestamp}.csv"
    filepath = os.path.join(media_dir, filename)
    with open(filepath, "w") as f:
        f.write(csv_output.getvalue())
    return filename


@login_required
def report_generate(request):
    report_type_filter = request.GET.get("type", "").strip()

    unavailable = _family_unavailable_response(request, report_type_filter)
    if unavailable is not None:
        return unavailable

    if request.method == "POST":
        form = ReportGenerateForm(request.POST, report_type_filter=report_type_filter)
        if form.is_valid():
            template = form.cleaned_data["report_template"]
            period = form.cleaned_data["reporting_period"]
            report_type = template.report_type

            warnings = validate_report(period, report_type)
            errors = [w for w in warnings if w["level"] == "error"]

            if errors and not request.POST.get("force"):
                # Errors first, then warnings, then notes: the report page's order.
                context = {
                    "form": form,
                    "warnings": sorted(
                        warnings,
                        key=lambda w: {"error": 0, "warning": 1}.get(w.get("level"), 2),
                    ),
                    "has_errors": True,
                    "error_count": len(errors),
                    "chosen_template": template,
                    "chosen_period": period,
                    "report_type_filter": report_type_filter,
                }
                return render(request, "reporting/report_generate.html", context)

            media_dir = os.path.join(settings.MEDIA_ROOT, "reports")
            os.makedirs(media_dir, exist_ok=True)
            timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")

            filename = _write_report_file(
                report_type, period, _demo_filename_prefix(), timestamp, media_dir
            )
            if filename is None:
                # report_type is none of the four known kinds — without this guard
                # `filename` is never assigned and line below raises
                # UnboundLocalError → 500. Return a handled error instead.
                context = {
                    "form": form,
                    "report_type_filter": report_type_filter,
                    "error": (
                        f"Unknown report type '{report_type}'. This report template "
                        "can't be generated — check its configuration."
                    ),
                }
                return render(request, "reporting/report_generate.html", context)

            rel_path = os.path.join("reports", filename)

            submission = ReportSubmission(
                report_template=template,
                reporting_period=period,
                status="draft",
                generated_file=rel_path,
                generated_at=timezone.now(),
                validation_warnings=warnings,
            )
            submission.record_method()
            submission.save()

            return redirect("reporting:report_detail", pk=submission.pk)
    else:
        form = ReportGenerateForm(report_type_filter=report_type_filter)

    return render(request, "reporting/report_generate.html", {
        "form": form,
        "report_type_filter": report_type_filter,
    })


#: The columns a generated file is read by, per family: the volume, the place
#: each line is for, and (CalWATRS) the water right.
_FILE_COLUMNS = {
    "gears": {"volume": "Extraction Volume (AF)", "place": "Well Registration ID", "right": None},
    "calwatrs": {"volume": "Volume (AF)", "place": "POD Name", "right": "Water Right ID"},
}


def report_file_figures(submission):
    """What the report's own file holds, read from the file itself.

    ``None`` when there is no file or it cannot be read. Otherwise a dict:
    ``lines`` (lines below the header), ``total`` (acre-feet, the volume
    column summed), ``places`` (distinct wells or points of diversion),
    ``rights`` (CalWATRS: distinct water rights), ``months`` (distinct months)
    and ``by_month`` (``[(first day of the month, acre-feet)]`` in order).
    A line before the header (the demonstration's notice) is skipped.
    """
    import csv

    if not submission.generated_file:
        return None
    family = "gears" if submission.report_template.report_type.startswith("gears") else "calwatrs"
    columns = _FILE_COLUMNS[family]
    path = os.path.join(settings.MEDIA_ROOT, submission.generated_file)
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError:
        return None
    header_at = next(
        (i for i, row in enumerate(rows) if columns["volume"] in row and "Month" in row), None
    )
    if header_at is None:
        return None
    header = rows[header_at]
    volume_at, month_at = header.index(columns["volume"]), header.index("Month")
    place_at = header.index(columns["place"]) if columns["place"] in header else None
    right_at = header.index(columns["right"]) if columns["right"] in header else None
    total = Decimal("0")
    by_month, places, rights, lines = {}, set(), set(), 0
    for row in rows[header_at + 1:]:
        if len(row) < len(header):
            continue
        lines += 1
        try:
            volume = Decimal(row[volume_at] or "0")
        except InvalidOperation:
            volume = Decimal("0")
        total += volume
        by_month[row[month_at]] = by_month.get(row[month_at], Decimal("0")) + volume
        if place_at is not None:
            places.add(row[place_at])
        if right_at is not None:
            rights.add(row[right_at])
    months = []
    for key in sorted(by_month):
        try:
            year, month = (int(part) for part in key.split("-")[:2])
            months.append((date(year, month, 1), by_month[key]))
        except ValueError:
            continue
    return {
        "family": family,
        "lines": lines,
        "total": total,
        "places": len(places),
        "rights": len(rights) if right_at is not None else None,
        "months": len(months),
        "by_month": months,
    }


def _report_detail_context(submission):
    """Per-submission detail context, shared by the standalone report_detail
    page and its in-pane HTMX render, so both render identically and never drift
    (Bucket 3, DESIGN.md "Kinds of page")."""
    report_type = submission.report_template.report_type
    profile = ReportingProfile.objects.first()
    has_correspondence_id = bool(profile and profile.gears_correspondence_id)
    return {
        "submission": submission,
        "report_type": report_type,
        "is_gears": report_type.startswith("gears"),
        "is_calwatrs": report_type.startswith("calwatrs"),
        # Single-tenant: one agency profile carries the GEARS Correspondence ID.
        "profile": profile,
        # The metadata card's File field shows the file itself, not its
        # storage path (submission.generated_file carries the "reports/" prefix).
        "generated_filename": (
            os.path.basename(submission.generated_file)
            if submission.generated_file else ""
        ),
        "figures": report_file_figures(submission),
        # What to settle before filing, errors first; a note (level "info")
        # after them. The message restating the file's size and total is left
        # out: the page prints those figures from the file itself. The checks are
        # stored when the report is made, so the missing correspondence ID check is
        # dropped once Reporting Settings has the ID.
        "checks": sorted(
            (
                w for w in (submission.validation_warnings or [])
                if not w.get("figures")
                and not (has_correspondence_id and w.get("settings"))
            ),
            key=lambda w: {"error": 0, "warning": 1}.get(w.get("level"), 2),
        ),
    }


@login_required
def report_detail(request, pk):
    """A single report submission's detail.

    Two render paths off the one shared context:
      * HX-Request → the ``_report_detail_pane`` body (for any in-page HTMX
        caller that swaps the pane into place).
      * No HX-Request → the standalone ``report_detail`` page (the reports-history
        rows link here directly; also deep links and no-HTMX clients).
    """
    submission = get_object_or_404(
        ReportSubmission.objects.select_related("report_template", "reporting_period"),
        pk=pk,
    )
    context = _report_detail_context(submission)
    if request.headers.get("HX-Request"):
        return render(request, "reporting/partials/_report_detail_pane.html", context)
    return render(request, "reporting/report_detail.html", context)


@login_required
def shared_supply_check(request):
    """Stored split vs. ET-implied split reasonableness check.

    Lists every hand-set shared well / point of diversion with the human split
    beside the split estimated ET demand would imply, flagging large divergences
    as a likely data-entry tell. Display only — never writes a fraction back.
    Defaults to the most recent period carrying real activity (where the ET
    signal lives), with a period selector; ``?period=`` overrides.

    ``?show=flagged`` narrows the TABLE to the flagged groups;
    any other value (including absent) shows all of them. The "Flagged this
    period" panel's three counts (``flagged_count``, ``source_count``,
    ``flagged_rows``) are always computed over EVERY group of the period,
    the check's own result, never over the filtered set: the panel counts
    the period, the table shows the filter.
    """
    periods = ReportingPeriod.objects.order_by("-start_date")
    period_id = request.GET.get("period", "").strip()
    selected_period = None
    if period_id:
        selected_period = ReportingPeriod.objects.filter(pk=period_id).first()
    if selected_period is None:
        activity_period_id = (
            ParcelLedger.objects.filter(reporting_period__isnull=False)
            .exclude(source_type="allocation")
            .order_by("-reporting_period__start_date")
            .values_list("reporting_period_id", flat=True)
            .first()
        )
        if activity_period_id:
            selected_period = ReportingPeriod.objects.filter(
                pk=activity_period_id
            ).first()
        elif periods.exists():
            selected_period = periods.first()

    groups = build_shared_supply_comparison(selected_period)
    show = request.GET.get("show", "").strip()
    groups_shown = [g for g in groups if g["any_flag"]] if show == "flagged" else groups
    context = {
        "periods": periods,
        "selected_period": selected_period,
        "groups": groups,
        "groups_shown": groups_shown,
        "rows_shown": sum(len(g["rows"]) for g in groups_shown),
        "show": show,
        "flagged_count": sum(1 for g in groups if g["any_flag"]),
        "source_count": len(groups),
        "flagged_rows": sum(
            1 for g in groups for row in g["rows"] if row["flag"]
        ),
        "divergence_points": int(SHARED_SUPPLY_DIVERGENCE_THRESHOLD * 100),
    }
    return render(request, "reporting/shared_supply_check.html", context)


@login_required
def report_download(request, pk):
    submission = get_object_or_404(ReportSubmission, pk=pk)
    if not submission.generated_file:
        raise Http404("No generated file.")

    filepath = os.path.join(settings.MEDIA_ROOT, submission.generated_file)
    if not os.path.exists(filepath):
        raise Http404("File not found on disk.")

    return FileResponse(open(filepath, "rb"), as_attachment=True, filename=os.path.basename(filepath))


@login_required
@require_POST
def report_transition(request, pk):
    submission = get_object_or_404(
        ReportSubmission.objects.select_related("report_template", "reporting_period"),
        pk=pk,
    )

    action = request.POST.get("action", "")
    filing_error = ""

    if action == "approve_internal" and submission.status == "draft":
        # Internal GSA/agency sign-off. This is NOT a Water Board review —
        # the state never sees this status.
        submission.status = "internally_approved"
        submission.internal_notes = request.POST.get("internal_notes", "")
        submission.save(update_fields=["status", "internal_notes", "updated_at"])

    elif action == "mark_exported" and submission.status == "internally_approved":
        # The user has downloaded the GEARS file / opened the CalWATRS worksheet
        # and is taking it to the state portal. Still nothing sent by OpenH2O.
        submission.status = "exported"
        submission.save(update_fields=["status", "updated_at"])

    elif action == "mark_filed" and submission.status == "exported":
        # The user records that THEY filed and certified this in the state
        # portal. OpenH2O did not submit anything — this is self-reported.
        # A confirmation number is required: it is the only proof a filing
        # actually happened, so we won't record "filed" without it.
        confirmation = request.POST.get("state_confirmation_number", "").strip()
        if not confirmation:
            filing_error = (
                "Enter the confirmation number the state portal gave you "
                "before recording this as filed."
            )
        else:
            submission.status = "filed"
            submission.filed_at = timezone.now()
            submission.certified_by = request.user
            submission.state_confirmation_number = confirmation
            submission.save(update_fields=[
                "status", "filed_at", "certified_by",
                "state_confirmation_number", "updated_at",
            ])

    if request.headers.get("HX-Request"):
        return render(
            request,
            "reporting/partials/_status_section.html",
            {"submission": submission, "filing_error": filing_error},
        )

    return redirect("reporting:report_detail", pk=submission.pk)


@login_required
def calwatrs_worksheet(request, pk):
    """A per-POD transcription worksheet for CalWATRS.

    OpenH2O does not submit reports to the state (CLAUDE.md, 2026-08-05),
    so the user enters each Point of Diversion's monthly values in CalWATRS
    themselves. This view lays the same numbers the CSV generator produces out
    as one block per POD (the right's CalWATRS PIN was removed 2026-10-12). It makes no
    claim about what CalWATRS accepts or in what order it asks (the old
    "CalWATRS has no upload" line made such a claim and was removed).
    """
    submission = get_object_or_404(
        ReportSubmission.objects.select_related("report_template", "reporting_period"),
        pk=pk,
    )
    report_type = submission.report_template.report_type
    if report_type not in ("calwatrs_a1", "calwatrs_a2"):
        raise Http404("The transcription worksheet is only for CalWATRS reports.")

    # The check above gates on report TYPE, not on module availability,
    # and those are different questions. A CalWATRS submission ROW outlives the
    # module — an agency that filed CalWATRS and later switched `surface` off
    # still has its filing history, and every row in it reaches this view. The
    # type check does not make the view "unreachable without the module":
    # measured on staging against a copy of the real demo
    # database it was reachable, and the local import below raised
    # `RuntimeError: ... doesn't declare an explicit app_label` — a 500, on the
    # deployment's own report history. Gate on the module, like the generate
    # view already does.
    if not report_type_is_available(report_type):
        raise Http404(
            "This deployment does not run the surface module, so a CalWATRS "
            "transcription worksheet cannot be built here."
        )

    # Local import: `surface` is an optional module, so this must not
    # run at module scope. Safe to reach only because of the guard above.
    from surface.models import DiversionRecord

    period = submission.reporting_period
    diversion_type = "direct_use" if report_type == "calwatrs_a1" else "to_storage"

    records = (
        DiversionRecord.objects.current().filter(
            reporting_period=period,
            diversion_type=diversion_type,
        )
        .select_related("point_of_diversion__water_right__right_type")
        .order_by("point_of_diversion__name", "month")
    )

    blocks = {}
    for rec in records:
        pod = rec.point_of_diversion
        wr = pod.water_right
        if pod.pk not in blocks:
            blocks[pod.pk] = {
                "pod_id": pod.pk,
                "pod_name": pod.name,
                "stream_name": pod.stream_name,
                "has_water_right": wr is not None,
                "water_right_id": wr.pk if wr else None,
                "right_id": wr.right_id if wr else "",
                "holder_name": wr.holder_name if wr else "",
                "right_type": wr.right_type.name if wr else "",
                "rows": [],
            }
        blocks[pod.pk]["rows"].append({
            "month": rec.month,
            "volume_af": rec.volume_acre_feet,
            "max_rate_cfs": rec.max_flow_rate_cfs,
        })

    context = {
        "submission": submission,
        "blocks": list(blocks.values()),
        "diversion_type_display": (
            "Direct Use" if diversion_type == "direct_use" else "To Storage"
        ),
    }
    return render(request, "reporting/calwatrs_worksheet.html", context)


_CENTS = Decimal("0.01")


def _two_dp(value):
    """Quantize to 2 dp the same way on display and on save, so an unedited value
    submitted back never looks 'modified' due to a rounding mismatch."""
    return Decimal(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


def _field_key(entity, mv):
    return f"{entity['entity_type']}:{entity['entity_id']}:{mv['month']}"


def _apply_prefill_overrides(prefill, overrides):
    """Overlay saved edits onto computed OpenET values and tag each one.

    Adds to every month-value object:
      - field_key:     the prefill_overrides key ("entity_type:entity_id:month")
      - openet_value:  the raw OpenET figure, rounded for display (always shown)
      - display_value: the saved edit if present, else the OpenET figure
      - modified:      True only when the user saved a value that differs from OpenET

    `overrides` only ever holds genuine edits (see report_prefill POST), so a
    "Modified" pill marks a value the user actually changed — not merely one that
    was re-submitted unchanged when the whole form saved.
    """
    for entity in prefill["entities"]:
        for mv in entity["months"]:
            field_key = _field_key(entity, mv)
            openet_display = _two_dp(mv["value_af"])
            mv["field_key"] = field_key
            mv["openet_value"] = openet_display
            if field_key in overrides:
                mv["display_value"] = _two_dp(overrides[field_key])
                mv["modified"] = True
            else:
                mv["display_value"] = openet_display
                mv["modified"] = False
    return prefill


# Rows a page on Prepare with OpenET: a full page of twelve months is 300 boxes, well
# under Django's 1,000-field limit on one Save (DATA_UPLOAD_MAX_NUMBER_FIELDS, not raised).
PREFILL_PAGE_SIZE = 25

# What each kind of row is called, and what the search box matches.
_PREFILL_KINDS = {
    "by_parcel": ("use area", "use areas", "Use area", "Use area number", "a use area number"),
    "by_well": ("well", "wells", "Well", "Well name or registration number",
                "a well name or registration number"),
    "calwatrs": ("point of diversion", "points of diversion", "Point of diversion",
                 "Point of diversion or water right", "a point of diversion or water right"),
}


def _prefill_rows(entities, q, changed_only, overrides):
    """The entities a search and the changed filter leave, in the page's order."""
    if q:
        needle = q.lower()
        entities = [
            e for e in entities
            if needle in e["entity_label"].lower() or needle in (e["entity_sublabel"] or "").lower()
        ]
    if changed_only:
        changed = {key.rsplit(":", 1)[0] for key in overrides}
        entities = [e for e in entities if f"{e['entity_type']}:{e['entity_id']}" in changed]
    return entities


def _merge_prefill_post(post, prefill, overrides):
    """Overlay the boxes one page posted onto the saved changes, and return the result.

    Only the boxes posted are judged: a box whose figure differs from the one shown (same
    2 dp rounding) is a change; a box at OpenET's figure, or left blank, is not, and drops
    any change saved for it. A change saved for a box on another page is kept, because
    that box was not posted. A key the page did not show, or junk, is ignored.
    """
    baseline = {
        _field_key(entity, mv): _two_dp(mv["value_af"])
        for entity in prefill["entities"]
        for mv in entity["months"]
    }
    merged = dict(overrides)
    for key, value in post.items():
        if not key.startswith("val:"):
            continue
        field_key = key[len("val:"):]
        base = baseline.get(field_key)
        if base is None:
            continue
        raw = value.strip()
        if not raw:
            merged.pop(field_key, None)
            continue
        try:
            entered = Decimal(raw)
        except (InvalidOperation, ValueError):
            continue
        if _two_dp(entered) != base:
            merged[field_key] = str(entered)
        else:
            merged.pop(field_key, None)
    return merged


@login_required
def report_prefill(request, pk):
    """Prepare a filing's monthly numbers from OpenET satellite ET, a page at a time.

    GET shows one page of entities (use areas, wells or points of diversion), 25 rows of
    twelve month boxes, narrowed by a search (``q``) or to the rows with a saved change
    (``changed``). POST saves the boxes of the page in view onto
    ReportSubmission.prefill_overrides (never the ledger, and no report file reads them),
    keeping changes saved on other pages, then shows the page asked for: ``goto`` (a page
    turn), ``show`` (the changed filter on or off) or the same page.
    """
    submission = get_object_or_404(
        ReportSubmission.objects.select_related("report_template", "reporting_period"),
        pk=pk,
    )
    report_type = submission.report_template.report_type
    method = PREFILL_METHOD_BY_REPORT_TYPE.get(report_type)
    if method is None:
        raise Http404("OpenET pre-fill is not available for this report type.")

    # Same defect, same cause as `calwatrs_worksheet` above — a surviving
    # submission row reaches the CalWATRS pre-fill builder, whose local
    # `surface.models` import 500s with the module dropped.
    if not report_type_is_available(report_type):
        raise Http404(
            "This deployment does not run the module that owns this filing, so "
            "its OpenET pre-fill cannot be built here."
        )

    prefill = build_openet_prefill(submission.reporting_period, method)
    params = request.POST if request.method == "POST" else request.GET
    q = params.get("q", "").strip()
    changed_only = params.get("changed") == "1"
    page_number = params.get("page", 1)

    saved = False
    if request.method == "POST":
        overrides = _merge_prefill_post(request.POST, prefill, submission.prefill_overrides or {})
        if overrides != (submission.prefill_overrides or {}):
            submission.prefill_overrides = overrides
            submission.save(update_fields=["prefill_overrides", "updated_at"])
        if "show" in request.POST:
            changed_only = request.POST["show"] == "changed"
            page_number = 1
        elif "goto" in request.POST:
            page_number = request.POST["goto"]
        elif q != request.POST.get("shown_q", "").strip():
            page_number = 1
        else:
            saved = True

    overrides = submission.prefill_overrides or {}
    if changed_only and not overrides:
        changed_only = False
    rows = _prefill_rows(prefill["entities"], q, changed_only, overrides)
    page_obj = Paginator(rows, PREFILL_PAGE_SIZE).get_page(page_number)
    shown = {"entities": list(page_obj.object_list)}
    _apply_prefill_overrides(shown, overrides)

    months = sorted({mv["month"] for e in prefill["entities"] for mv in e["months"]})
    changed_entities = {key.rsplit(":", 1)[0] for key in overrides}
    kind = _PREFILL_KINDS[method]
    context = {
        "submission": submission,
        "prefill": prefill,
        "page_obj": page_obj,
        "rows": [
            {
                "entity": entity,
                "cells": [
                    next((mv for mv in entity["months"] if mv["month"] == month), None)
                    for month in months
                ],
            }
            for entity in page_obj.object_list
        ],
        "months": [date(int(m[:4]), int(m[5:]), 1) for m in months],
        "total_count": len(prefill["entities"]),
        "shown_count": len(rows),
        "q": q,
        "changed_only": changed_only,
        "changed_figures": len(overrides),
        "changed_entities": len(changed_entities),
        "kind_one": kind[0],
        "kind_many": kind[1],
        "kind_column": kind[2],
        "kind_hint": kind[3],
        "kind_search": kind[4],
        "report_type": report_type,
        "is_gears": report_type.startswith("gears"),
        "is_calwatrs": report_type.startswith("calwatrs"),
        "method": method,
        "saved": saved,
    }
    if request.headers.get("HX-Request"):
        return render(request, "reporting/partials/_openet_prefill.html", context)
    return render(request, "reporting/report_prefill.html", context)


@login_required
@admin_required
def reporting_settings(request):
    """The Reporting Settings page: the GEARS correspondence ID, kept on the site's one
    ReportingProfile.

    A site with no profile yet gets one on the first save, named after the site's
    agency, so the page never needs the administration site. A site that makes no
    GEARS file (no wells) has no use for the ID, so the page is not there.
    """
    if not report_family_is_available("gears"):
        raise Http404
    profile = ReportingProfile.objects.first()
    if profile is None:
        config = SiteConfig.objects.first()
        profile = ReportingProfile(
            legal_entity_name=(config.agency_name if config else "") or "OpenH2O"
        )

    if request.method == "POST":
        form = ReportingSettingsForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Reporting settings saved.")
            return redirect("reporting:reporting_settings")
    else:
        form = ReportingSettingsForm(instance=profile)
    return render(request, "reporting/reporting_settings.html", {"form": form})
