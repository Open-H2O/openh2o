# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pre-flight data-quality checks for the state report filings.

Produces warning/error/info messages for a reporting period and report type,
covering GEARS (well registration, meter-reading and ET completeness, parcel
linkage) and CalWATRS (POD water-right linkage, PINs, return-flow passthrough).
Each message names the state outcome it predicts so an operator knows what will
happen at the portal before filing.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db.models import Count

from parcels.models import ParcelLedger
from reporting.generators import _gears_by_et_build, _gears_by_well_rows
from reporting.models import ReportingProfile
from wells.models import Well, WellIrrigatedParcel

if TYPE_CHECKING:
    from accounting.models import ReportingPeriod

#: One pre-flight message: {"level": "error" | "warning" | "info", "message": str}.
PreflightMessage = dict[str, str | bool]


def validate_report(reporting_period: ReportingPeriod, report_type: str) -> list[PreflightMessage]:
    """Pre-flight checks phrased as the state outcome they predict.

    Messages name the system (GEARS / CalWATRS) and what it will do — a hard
    reject, an empty filing, or enforcement exposure — rather than just naming a
    missing internal field. The goal is that the user reads a warning and knows
    what will happen at the portal.
    """
    warnings: list[PreflightMessage] = []

    if not reporting_period.is_finalized:
        warnings.append({
            "level": "warning",
            "message": (
                f"{reporting_period.name} is not finalized. Finalize it so its figures "
                "cannot change after you file."
            ),
        })

    if report_type in ("gears_by_well", "gears_by_et"):
        warnings.extend(_gears_filing_warnings(reporting_period))

        if report_type == "gears_by_well":
            warnings.extend(_gears_by_well_warnings(reporting_period))

        elif report_type == "gears_by_et":
            warnings.extend(_gears_by_et_warnings(reporting_period))

    elif report_type in ("calwatrs_a1", "calwatrs_a2"):
        warnings.extend(_calwatrs_warnings(reporting_period, report_type))

    return warnings


def _gears_filing_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """The check every GEARS filing needs: the Correspondence ID.

    Whether the file would be empty is each report's own check, from the lines it would
    hold: a by-well file can hold the wells' own readings, and a by-ET file the recorded
    crop ET, before the year has any ledger entry.
    """
    warnings: list[PreflightMessage] = []

    # GEARS login requires the Correspondence ID the state mailed the agency.
    profile = ReportingProfile.objects.first()
    if not profile or not profile.gears_correspondence_id:
        warnings.append({
            "level": "warning",
            "message": (
                "Add your GEARS correspondence ID in Settings, under Reporting Settings. "
                "You need it to sign in to GEARS."
            ),
            "settings": True,
        })
    return warnings


def _gears_by_well_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """Checks for the GEARS by-well filing, in the order the portal would trip on them."""
    warnings: list[PreflightMessage] = []

    rows = _gears_by_well_rows(reporting_period)
    source_count = len(rows)
    if source_count == 0:
        warnings.append({
            "level": "error",
            "message": (
                "This water year has no meter readings. The by-well file holds only "
                "metered volumes."
            ),
        })

    else:
        total = sum((r["volume"] for r in rows), Decimal("0"))
        warnings.append({
            "level": "info",
            # The file's own size and total: the report page prints them
            # from the file, so it leaves this message out.
            "figures": True,
            "message": (
                f"The by-well file will hold {source_count} "
                f"{'row' if source_count == 1 else 'rows'}, {total:.2f} AF in all."
            ),
        })

    warnings.extend(_missing_registration_warnings())
    warnings.extend(_duplicate_reading_warnings(reporting_period))
    warnings.extend(_well_split_warnings())
    warnings.extend(_well_coverage_warnings(reporting_period, rows))
    warnings.extend(_unlinked_parcel_warnings(reporting_period))
    return warnings


def _missing_registration_warnings() -> list[PreflightMessage]:
    """Error when an active well has no registration ID."""
    missing_reg = Well.objects.filter(
        status="active",
        well_registration_id__isnull=True,
    ).count()
    missing_reg += Well.objects.filter(
        status="active",
        well_registration_id="",
    ).count()
    if missing_reg > 0:
        return [{
            "level": "error",
            "message": (
                (
                    "1 active well does not have a well registration ID. "
                    if missing_reg == 1
                    else f"{missing_reg} active wells do not have a well registration ID. "
                )
                + "GEARS requires a registration ID for every well. "
                "Record each well's registration ID."
            ),
        }]
    return []


def _duplicate_reading_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """Error when a parcel has more than one meter reading in a month."""
    dupes = (
        ParcelLedger.objects.current().filter(
            source_type="meter_reading",
            effective_date__gte=reporting_period.start_date,
            effective_date__lte=reporting_period.end_date,
        )
        .values("parcel_id", "effective_date__month", "effective_date__year")
        .annotate(cnt=Count("id"))
        .filter(cnt__gt=1)
    )
    dupe_count = dupes.count()
    if dupe_count > 0:
        return [{
            "level": "error",
            "message": (
                "In 1 case, a use area has more than one meter reading entry for the "
                "same month."
                if dupe_count == 1 else
                f"In {dupe_count} cases, a use area has more than one meter reading entry "
                "for the same month."
            ),
        }]
    return []


def _well_split_warnings() -> list[PreflightMessage]:
    """Warn on wells whose hand-set parcel split does not add up to 100%."""
    # Warn ONLY on a genuine hand-set inconsistency. Under derive-at-read-
    # time, an untouched well leaves every parcel at the default
    # 1.0 sentinel and the kernel splits it correctly — that is NOT an error,
    # so it must stay silent (else every shared well warns noisily). A well is
    # "hand-set" once any parcel's fraction is nudged off 1.0; only then does a
    # split that doesn't add up to 100% mean a real data-entry mistake.
    well_fractions = defaultdict(list)
    for wip in WellIrrigatedParcel.objects.all():
        well_fractions[wip.well_id].append(wip.fraction)
    bad_wells = [
        wid for wid, fracs in well_fractions.items()
        if any(f != Decimal("1.0") for f in fracs)
        and abs(sum(fracs) - Decimal("1")) > Decimal("0.01")
    ]
    if bad_wells:
        return [{
            "level": "warning",
            "message": (
                (
                    "1 well has a hand-set split across use areas that does not add up "
                    "to 100%. "
                    if len(bad_wells) == 1 else
                    f"{len(bad_wells)} wells have a hand-set split across use areas that "
                    "does not add up to 100%. "
                )
                + "The file scales each split to 100%; check the entries."
            ),
        }]
    return []


def _well_coverage_warnings(reporting_period: ReportingPeriod, rows: list[dict]) -> list[PreflightMessage]:
    """Warn when under 80% of active wells have a meter reading in the period."""
    active_wells = Well.objects.filter(status="active").count()
    if active_wells > 0 and rows:
        wells_with_data = len({r["well_id"] for r in rows if r["well_id"] is not None})
        coverage = (wells_with_data / active_wells) * 100
        if coverage < 80:
            return [{
                "level": "warning",
                "message": (
                    f"{wells_with_data} of {active_wells} active wells have a meter "
                    "reading this water year. The file holds only those wells."
                ),
            }]
    return []


def _unlinked_parcel_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """Warn about metered parcels with no well link."""
    # A metered parcel with no well link can't be attributed to a
    # well row. The generator surfaces it as an unallocated [INCOMPLETE]
    # row rather than dropping the volume — warn so the operator links it.
    metered_parcel_ids = set(
        ParcelLedger.objects.current().filter(
            source_type="meter_reading",
            effective_date__gte=reporting_period.start_date,
            effective_date__lte=reporting_period.end_date,
        ).values_list("parcel_id", flat=True)
    )
    linked_parcel_ids = set(
        WellIrrigatedParcel.objects.values_list("parcel_id", flat=True)
    )
    unlinked = metered_parcel_ids - linked_parcel_ids
    if unlinked:
        return [{
            "level": "warning",
            "message": (
                (
                    "1 metered use area is not linked to a well. Its extraction goes "
                    if len(unlinked) == 1 else
                    f"{len(unlinked)} metered use areas are not linked to a well. Their "
                    "extraction goes "
                )
                + "in the GEARS file as an unallocated line marked [INCOMPLETE], with no "
                "registration ID. Link each use area to its well."
            ),
        }]
    return []


def _months_by_count(by_month: dict) -> list[tuple[str, int]]:
    """``[(month list, use area count)]``: the months left out, grouped by the use areas each is left out for.

    Oldest first; months left out for the same use areas are named together ("August 2026
    and September 2026"), so a line's count is true of every month it names.
    """
    from datasync.crop_et import month_list

    groups: dict[frozenset, list] = {}
    for first in sorted(by_month):
        groups.setdefault(frozenset(by_month[first]), []).append(first)
    return [(month_list(firsts), len(ids)) for ids, firsts in sorted(groups.items(), key=lambda g: g[1][0])]


def _gears_by_et_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """Checks for the GEARS by-ET filing: its size, what it leaves out, acreage recorded."""
    warnings: list[PreflightMessage] = []

    rows, left_out = _gears_by_et_build(reporting_period)
    if not rows:
        warnings.append({
            "level": "error",
            "message": (
                "The by-ET file for this water year would hold only its header. For this "
                "water year, no use area linked to a well has a calculated month that the "
                "by-well file does not report."
            ),
        })
    else:
        total = sum((r["volume"] for r in rows), Decimal("0"))
        warnings.append({
            "level": "info",
            # The file's own size and total: the report page prints them
            # from the file, so it leaves this message out.
            "figures": True,
            "message": (
                f"Lines below the by-ET file's header: {len(rows)}. "
                f"Total in the file: {total:.2f} acre-feet."
            ),
        })

    if left_out.no_well:
        count = len(left_out.no_well)
        warnings.append({
            "level": "warning",
            "message": (
                "1 use area not linked to a well has crop ET for a month with no meter "
                "reading. The by-ET file leaves it out."
                if count == 1 else
                f"{count} use areas not linked to a well have crop ET for months with no "
                "meter reading. The by-ET file leaves them out."
            ),
        })
    for months, count in _months_by_count(left_out.waiting):
        warnings.append({
            "level": "warning",
            "message": (
                f"The by-ET file leaves out {months} for 1 use area, because OpenET has not "
                "yet sent its crop ET."
                if count == 1 else
                f"The by-ET file leaves out {months} for {count} use areas, because OpenET "
                "has not yet sent their crop ET."
            ),
        })
    for months, count in _months_by_count(left_out.not_calculated):
        warnings.append({
            "level": "warning",
            "message": (
                f"The by-ET file leaves out {months} for 1 use area, because OpenH2O has "
                "recorded each month's crop ET from OpenET and has not yet calculated the month."
                if count == 1 else
                f"The by-ET file leaves out {months} for {count} use areas, because OpenH2O "
                "has recorded each month's crop ET from OpenET and has not yet calculated the month."
            ),
        })

    # Without acres there is no acre-foot figure: a recorded month has no line,
    # and a calculated month's line leaves its Area blank (never a misleading 0).
    # Name them so they get fixed.
    from datasync.crop_et import recorded_without_acres

    null_area_parcels = sorted(
        set(
            ParcelLedger.objects.current().filter(
                source_type="calculated",
                effective_date__gte=reporting_period.start_date,
                effective_date__lte=reporting_period.end_date,
                parcel__area_acres__isnull=True,
            ).values_list("parcel__parcel_number", flat=True)
        )
        | recorded_without_acres(reporting_period.start_date, reporting_period.end_date)
    )
    if null_area_parcels:
        if len(null_area_parcels) == 1:
            names, whose = null_area_parcels[0], "its"
        else:
            names = f"{', '.join(null_area_parcels[:-1])} and {null_area_parcels[-1]}"
            whose = "their"
        warnings.append({
            "level": "warning",
            "message": (
                f"Record the acreage of {names}. Until then, OpenH2O cannot "
                f"calculate {whose} crop ET in acre-feet for the by-ET file."
            ),
        })
    return warnings


def _calwatrs_warnings(reporting_period: ReportingPeriod, report_type: str) -> list[PreflightMessage]:
    """Checks for a CalWATRS A-1 or A-2 filing, in the order the portal would trip on them."""
    # Local import: `surface` is an optional module, so this must
    # not run at module scope. Every surface reference in this function lives
    # inside this branch, and CalWATRS is a surface-water filing — the branch
    # is unreachable on a deployment without the module.
    from surface.models import DiversionRecord

    warnings: list[PreflightMessage] = []

    diversion_type = "direct_use" if report_type == "calwatrs_a1" else "to_storage"
    div_count = DiversionRecord.objects.current().filter(
        reporting_period=reporting_period,
        diversion_type=diversion_type,
    ).count()

    if div_count == 0:
        warnings.append({
            "level": "error",
            "message": (
                f"This water year has no {diversion_type.replace('_', ' ')} diversion "
                "records, so the CalWATRS file would have no lines."
            ),
        })

    warnings.extend(_orphan_diversion_warnings(reporting_period, diversion_type))
    warnings.extend(_duplicate_pod_month_warnings(reporting_period, diversion_type))
    warnings.extend(_pods_without_right_warnings(reporting_period))
    warnings.extend(_pod_coverage_warnings(reporting_period, diversion_type, div_count))
    warnings.extend(_pod_split_warnings())
    warnings.extend(_return_flow_passthrough_warnings(reporting_period, diversion_type))
    return warnings


def _orphan_diversion_warnings(reporting_period: ReportingPeriod, diversion_type: str) -> list[PreflightMessage]:
    """Diversion records attached to no water year, inside and outside this period."""
    from surface.models import DiversionRecord

    warnings: list[PreflightMessage] = []

    # A record saved while no reporting period covered its month carries
    # reporting_period=None and is invisible to every period-scoped filing —
    # it exists on the POD page but would silently never reach CalWATRS.
    orphans_in_range = DiversionRecord.objects.current().filter(
        reporting_period__isnull=True,
        diversion_type=diversion_type,
        month__gte=reporting_period.start_date,
        month__lte=reporting_period.end_date,
    ).count()
    if orphans_in_range > 0:
        warnings.append({
            "level": "error",
            "message": (
                f"{orphans_in_range} diversion record dated inside this period is not "
                "attached to a water year, so the CalWATRS file leaves it out. Add the "
                "water year that covers its month, or open the record and save it."
                if orphans_in_range == 1
                else f"{orphans_in_range} diversion records dated inside this period are not "
                "attached to a water year, so the CalWATRS file leaves them out. Add the "
                "water year that covers these months, or open each record and save it."
            ),
        })

    orphans_elsewhere = DiversionRecord.objects.current().filter(
        reporting_period__isnull=True,
        diversion_type=diversion_type,
    ).exclude(
        month__gte=reporting_period.start_date,
        month__lte=reporting_period.end_date,
    ).count()
    if orphans_elsewhere > 0:
        warnings.append({
            "level": "warning",
            "message": (
                f"{orphans_elsewhere} diversion record outside this period is not "
                "attached to a water year, so no CalWATRS file includes it."
                if orphans_elsewhere == 1
                else f"{orphans_elsewhere} diversion records outside this period are not "
                "attached to a water year, so no CalWATRS file includes them."
            ),
        })
    return warnings


def _duplicate_pod_month_warnings(reporting_period: ReportingPeriod, diversion_type: str) -> list[PreflightMessage]:
    """Error when a point of diversion has more than one record in a month."""
    from surface.models import DiversionRecord

    dupes = (
        DiversionRecord.objects.current().filter(
            reporting_period=reporting_period,
            diversion_type=diversion_type,
        )
        .values("point_of_diversion_id", "month")
        .annotate(cnt=Count("id"))
        .filter(cnt__gt=1)
    )
    dupe_count = dupes.count()
    if dupe_count > 0:
        return [{
            "level": "error",
            "message": (
                "In 1 case, a point of diversion has more than one diversion record for "
                "the same month."
                if dupe_count == 1 else
                f"In {dupe_count} cases, a point of diversion has more than one diversion "
                "record for the same month."
            ),
        }]
    return []


def _pods_without_right_warnings(reporting_period: ReportingPeriod) -> list[PreflightMessage]:
    """Warn about points of diversion with no linked water right."""
    from surface.models import PointOfDiversion

    # PODs with no linked right produce a blank Water Right ID. The
    # generator WITHHOLDS those rows (a blank key is rejected/orphaned by the
    # portal); name the PODs here so the withheld volume is never lost from
    # view and the operator knows exactly what to link before filing.
    pods_no_wr_names = sorted(
        PointOfDiversion.objects.filter(
            water_right__isnull=True,
            diversionrecord__reporting_period=reporting_period,
        ).distinct().values_list("name", flat=True)
    )
    if pods_no_wr_names:
        names = ", ".join(pods_no_wr_names)
        return [{
            "level": "warning",
            "message": (
                (
                    f"1 point of diversion has no linked water right ({names}). The "
                    "CalWATRS file leaves out its lines. Link it to its water right."
                )
                if len(pods_no_wr_names) == 1 else
                (
                    f"{len(pods_no_wr_names)} points of diversion have no linked water "
                    f"right ({names}). The CalWATRS file leaves out their lines. Link "
                    "each one to its water right."
                )
            ),
        }]
    return []


def _pod_coverage_warnings(
    reporting_period: ReportingPeriod, diversion_type: str, div_count: int
) -> list[PreflightMessage]:
    """Warn when under 80% of active points of diversion have a record in the period."""
    from surface.models import DiversionRecord, PointOfDiversion

    active_pods = PointOfDiversion.objects.filter(status="active").count()
    if active_pods > 0 and div_count > 0:
        pods_with_data = (
            DiversionRecord.objects.current().filter(
                reporting_period=reporting_period,
                diversion_type=diversion_type,
            )
            .values("point_of_diversion_id")
            .distinct()
            .count()
        )
        coverage = (pods_with_data / active_pods) * 100
        if coverage < 80:
            return [{
                "level": "warning",
                "message": (
                    f"{pods_with_data} of {active_pods} active points of diversion have "
                    "a diversion record this water year. The file holds only those."
                ),
            }]
    return []


def _pod_split_warnings() -> list[PreflightMessage]:
    """Warn on points of diversion whose hand-set parcel split does not add up to 100%."""
    from surface.models import PointOfDiversionParcel

    # Warn ONLY on a genuine hand-set
    # inconsistency. An untouched POD leaves every parcel at the 1.0 sentinel and
    # the kernel splits it correctly at read time — silent. A POD is "hand-set"
    # once any parcel's fraction is nudged off 1.0; only then does a deliberate
    # split that doesn't add up to 100% signal a real data-entry mistake. The
    # mirror of the by-well fraction-sum warning above.
    pod_fractions = defaultdict(list)
    for podp in PointOfDiversionParcel.objects.all():
        pod_fractions[podp.point_of_diversion_id].append(podp.fraction)
    bad_pods = [
        pid for pid, fracs in pod_fractions.items()
        if any(f != Decimal("1.0") for f in fracs)
        and abs(sum(fracs) - Decimal("1")) > Decimal("0.01")
    ]
    if bad_pods:
        return [{
            "level": "warning",
            "message": (
                (
                    "1 point of diversion has a hand-set split across use areas that "
                    "does not add up to 100%. "
                    if len(bad_pods) == 1 else
                    f"{len(bad_pods)} points of diversion have a hand-set split across "
                    "use areas that does not add up to 100%. "
                )
                + "The file scales each split to 100%; check the entries."
            ),
        }]
    return []


def _return_flow_passthrough_warnings(reporting_period: ReportingPeriod, diversion_type: str) -> list[PreflightMessage]:
    """Inform about points of diversion that return their full volume to the stream."""
    from surface.models import DiversionRecord

    # Return flow is INFORMATIONAL, never a volume discrepancy.
    # CalWATRS reports the GROSS diverted volume the state requires; the
    # returned portion rides in its own Return Flow (AF) column, never netted.
    # A POD that returns its FULL volume (hydropower / non-consumptive
    # passthrough) is intentional, not an error — name it so the operator sees
    # the gross figure is expected. Mirrors the pod-fraction informational note;
    # NEVER error-level.
    passthrough_pods = sorted(
        {
            rec.point_of_diversion.name
            for rec in DiversionRecord.objects.current().filter(
                reporting_period=reporting_period,
                diversion_type=diversion_type,
            ).select_related("point_of_diversion")
            if rec.returned_af > 0
            and rec.returned_af == abs(rec.volume_acre_feet)
        }
    )
    if passthrough_pods:
        names = ", ".join(passthrough_pods)
        return [{
            "level": "info",
            "message": (
                f"1 point of diversion sends all it diverts back to the stream ({names}). "
                "The state takes its full volume in Volume (AF), with the amount returned "
                "in Return Flow (AF)."
                if len(passthrough_pods) == 1 else
                f"{len(passthrough_pods)} points of diversion send all they divert back "
                f"to the stream ({names}). The state takes their full volume in Volume "
                "(AF), with the amount returned in Return Flow (AF)."
            ),
        }]
    return []
