# SPDX-License-Identifier: AGPL-3.0-or-later
"""One orchestrator for the calculation: every month in order, with a record.

The calculation is one sequence: crop
water use for a month, then the canal division, then the groundwater / no-supply
residual against what the canal division left. A screen, the nightly schedule,
a saved diversion record and the command line all now run the SAME sequence
through this module, one month at a time, oldest first:

  1. ``run_calculations`` for the month (never ``--force``);
  2. only when the ``surface`` module is on, ``allocate_district_delivery`` for
     every active point of diversion that has a record in the month or serves
     fields (canal losses come off the top, and seepage goes to the district's
     pool; a point whose loss shares leave nothing for the fields stops the
     month with a sentence naming it). A point with no measuring device in
     service and no volume a person typed for the month has no record, so it
     delivers nothing: OpenH2O does not make up a canal delivery from crop
     need. A record of the old estimate left in an open month is deleted at
     the start of this step;
  3. ``run_calculations`` again, against the canal rows step 2 wrote.

Each month is ONE ``transaction.atomic()`` block, so a month that raises changes
nothing and the months before it stay. A run stops at the first month that
raises; later months are not attempted.

Every run is a :class:`accounting.models.CalculationRequest`. It carries who
asked, the months, a status (queued, running, succeeded, finished_with_notes,
failed) and an outcome written for a person. ``months_done`` counts the months
committed so far so a screen can say "month 3 of 12".

**One run at a time.** The worker holds a session-level Postgres advisory lock
(:data:`ADVISORY_LOCK_KEY`). A worker that cannot take it exits and leaves its
request queued; the worker that holds it runs every queued request, oldest
first, releases the lock, then looks at the queue again and takes the lock
again if anything arrived in the meantime (the release race). Two queued
requests whose months overlap are merged before running: the oldest is kept,
the months are united, and the other one is given the kept one's result when it
finishes, so a screen still polling it sees how it ended.

**A worker that dies.** The lock goes with a dead worker's database session;
its request row would read ``running`` for good. So wherever a running row is
read (the status block, a new press, the queue), a running row with no lock
held is ended as failed with :func:`interrupted_sentence`, naming the month
it stopped at (:func:`end_interrupted`).

**Never ``--force``.** A finalized period is refused up front, naming the
period, and the database lock refuses anything that gets past that. The one
request that is not refused carries an ``override_reason``: an administrator's
correction or void in a finalized year starts it (``request_for_months(...,
reason=)``), and :func:`_run` runs its months inside
:func:`accounting.locks.override` with that reason, so every change it writes
is recorded. The nightly run, "Run the calculation" and a plain request stay
refused. A technician who deliberately means to overwrite a filed figure uses
``run_calculations --force``.

**Who did it.** The change history records the person through pghistory's
context, the way the web request does (``pghistory.middleware.HistoryMiddleware``
records the key ``user``). ``manage.py`` already wraps the subprocess in
``core.history.command_context``, so the command name is there too; this module
adds ``user`` around each request's run.

Words a person reads (``outcome``, ``notes``) are plain sentences. The
traceback and the exception text go in ``error_detail`` for an administrator.
"""

from __future__ import annotations

import datetime as dt
import io
import logging
import re
import traceback
from collections import defaultdict
from decimal import Decimal
from typing import Any

import pghistory
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DEFAULT_DB_ALIAS, connections, transaction
from django.utils import dateformat, timezone

from accounting.locks import finalized_message, lock_error_message, override
from accounting.models import CalculationPlan, CalculationRequest, ReportingPeriod
from core.modules import is_enabled

logger = logging.getLogger(__name__)

#: The fixed key of the advisory lock that makes the calculation one-at-a-time
#: (the seven bytes "OH:CALC"; any constant would do, this one is greppable).
ADVISORY_LOCK_KEY = int.from_bytes(b"OH:CALC", "big")

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

#: How many lines of the traceback are kept in ``error_detail``.
TRACEBACK_TAIL_LINES = 20


# --------------------------------------------------------------------------
# Month helpers
# --------------------------------------------------------------------------


def month_label(month):
    """``"2026-08"`` (or a date) as ``"August 2026"``."""
    first = month_date(month)
    return f"{first:%B %Y}"


def month_date(month):
    """``"YYYY-MM"`` as the first day of that month; a date passes through."""
    if isinstance(month, dt.date):
        return month.replace(day=1)
    year, mon = month.split("-")
    return dt.date(int(year), int(mon), 1)


def month_text(first):
    return f"{first.year:04d}-{first.month:02d}"


def months_in_span(start, end):
    """Every ``"YYYY-MM"`` from ``start`` to ``end`` inclusive, ascending."""
    out = []
    year, mon = start.year, start.month
    while (year, mon) <= (end.year, end.month):
        out.append(f"{year:04d}-{mon:02d}")
        year, mon = (year + 1, 1) if mon == 12 else (year, mon + 1)
    return out


# --------------------------------------------------------------------------
# Which months have crop water use data
# --------------------------------------------------------------------------


def _gross_et_source():
    """The (variable, model) the plan's gross-ET step reads, as ``run_calculations`` does."""
    plan = CalculationPlan.active()
    config = {}
    if plan is not None:
        step = (
            plan.steps.filter(step_type="et_gross", enabled=True)
            .order_by("order")
            .first()
        )
        config = (step.config if step else None) or {}
    return config.get("variable", "ET"), config.get("model", "Ensemble")


def months_with_et_data(first, last):
    """The ``"YYYY-MM"`` months in ``first..last`` that any parcel has gross ET for.

    Reads the months' recorded crop ET (``datasync.CropETFigure``), the figure
    the plan's ``et_gross`` step reads, for the plan's variable and model. A
    month cached but never recorded (written into the cache by hand) has no
    figure the calculation can use, so it does not count.
    """
    from datasync.models import CropETFigure

    variable, model = _gross_et_source()
    wanted = set(months_in_span(first, last))
    days = (
        CropETFigure.objects.current()
        .filter(
            variable=variable,
            model_name=model,
            month__gte=month_date(min(wanted)) if wanted else first,
            month__lte=last,
        )
        .values_list("month", flat=True)
        .distinct()
    )
    return {month_text(day) for day in days} & wanted


def months_to_run(reporting_period=None, months=None):
    """The months to calculate, ascending, and the note about the ones waiting for OpenET.

    Pass a ``reporting_period`` (its whole span) or an explicit ``months`` list
    of ``"YYYY-MM"``. Every month that has ended runs, with crop ET or without:
    a month OpenET has not sent yet still writes its wells' meter
    shares and its canal water split by shares, and each use area with no
    recorded crop ET is skipped (no calculated row). A month still in progress
    runs only if some use area already has crop ET for it or a later month.
    The ended months with crop ET for no use area become ONE note; a month that
    has not ended is never named. Returns ``(months, notes)``.
    """
    from datasync import crop_et

    if months is None:
        if reporting_period is None:
            return [], []
        months = months_in_span(reporting_period.start_date, reporting_period.end_date)
    months = sorted(set(months))
    if not months:
        return [], []

    have = months_with_et_data(month_date(months[0]), month_date(months[-1]))
    current = crop_et.this_month()
    ended = {m for m in months if month_date(m) < current}
    reached = {m for m in months if have and m <= max(have)}
    to_run = sorted(ended | reached)
    waiting = [m for m in to_run if m not in have and m in ended]
    notes = [waiting_note(waiting)] if waiting else []
    return to_run, notes


def waiting_note(months):
    """The run's note for ended months OpenET has sent no crop ET for (approved wording)."""
    from datasync.crop_et import month_list

    named = month_list([month_date(m) for m in months])
    if len(months) == 1:
        return (
            f"OpenET has not sent crop ET for {named} yet. The month is left out of the "
            "balance until it arrives. Its meter readings and canal water split by shares "
            "are on the ledger."
        )
    return (
        f"OpenET has not sent crop ET for {named} yet. Those months are left out of the "
        "balance until it arrives. Their meter readings and canal water split by shares "
        "are on the ledger."
    )


# --------------------------------------------------------------------------
# One month
# --------------------------------------------------------------------------


def _engine(month, out):
    """``run_calculations`` for one month, never forced, silent."""
    call_command("run_calculations", period=month, stdout=out, stderr=out)


def _points_of_diversion(first):
    """Active points of diversion with a record in the month or fields they serve."""
    from surface.models import DiversionRecord, PointOfDiversion, PointOfDiversionParcel

    # A record counts whatever day of the month it is dated (the seeds date
    # theirs the 15th, every product path the 1st).
    following = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    ids = set(
        DiversionRecord.objects.current().filter(
            month__gte=first, month__lt=following
        ).values_list("point_of_diversion_id", flat=True)
    )
    ids |= set(
        PointOfDiversionParcel.objects.values_list("point_of_diversion_id", flat=True)
    )
    return list(
        PointOfDiversion.objects.filter(pk__in=ids, status="active").order_by("pk")
    )


def run_month(month, *, request=None):
    """Calculate one month in ONE transaction. Returns the canal notes it raised.

    ``month`` is ``"YYYY-MM"``. Crop water use, then (surface module on) the
    canal division for each point of diversion, then crop water use again. Any
    exception rolls the whole month back and propagates. Returns the raw note
    dicts ``allocate_district_delivery`` filled in (empty when ``surface`` is
    off); :func:`_note_sentences` turns them into sentences.
    """
    first = month_date(month)
    text = month_text(first)
    out = io.StringIO()
    raw = []
    with transaction.atomic():
        _engine(text, out)
        if is_enabled("surface"):
            from surface.services import allocate_district_delivery

            for pod in _points_of_diversion(first):
                allocate_district_delivery(pod, None, months=[first], notes=raw)
            _engine(text, out)
    return raw


def _amount(value):
    return f"{Decimal(value):,.2f}"


def _own_over_headgate_sentence(note: dict[str, Any]) -> str:
    """The attention sentence for a field's own deliveries exceeding the headgate."""
    if Decimal(note.get("lost_af") or 0) > 0:
        where = (
            f"more than reached the use areas from the headgate after "
            f"canal losses in {month_label(note['month'])}."
        )
    else:
        where = (
            f"more than the headgate recorded for "
            f"{month_label(note['month'])}."
        )
    return (
        f"Use areas' own delivery records at {note['pod']} add up to "
        f"{_amount(note['excess_af'])} AF {where}"
    )


def _unexplained_sentence(unexplained: dict[str, Decimal]) -> str:
    """One sentence naming the canals with unexplained headgate water, largest first."""
    # The canals are named with their amounts, largest first, and what
    # happens to the water.
    total = sum(unexplained.values(), Decimal("0"))
    each = ", ".join(
        f"{pod} {_amount(af)}"
        for pod, af in sorted(unexplained.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    return (
        f"{_amount(total)} AF of headgate water was left after each use area "
        f"received its ETAW divided by its irrigation efficiency ({each}). "
        f"OpenH2O lists it on Site Health under Unallocated delivery."
    )


def _canal_losses_sentence(evaporation: Decimal, spill: Decimal, loss_points: set[str]) -> str:
    """One sentence for the evaporation and spill subtracted at the period's points."""
    # Only the losses that are above zero are
    # named. "Subtracted", not "wrote off": the losses come off the water
    # diverted (surface/services.py).
    parts = []
    if evaporation > 0:
        parts.append(f"{_amount(evaporation)} AF of canal evaporation")
    if spill > 0:
        parts.append(
            f"{_amount(spill)} AF of {'spill' if parts else 'canal spill'}"
        )
    count = len(loss_points)
    return (
        f"OpenH2O subtracted {' and '.join(parts)} from the water diverted "
        f"at {count} point{'s' if count != 1 else ''} of diversion in the "
        f"months calculated."
    )


def _seepage_no_zone_sentence(note: dict[str, Any]) -> str:
    """The sentence for canal seepage that had no zone to go to."""
    return (
        f"OpenH2O did not credit the {_amount(note['amount_af'])} AF of canal seepage "
        f"at {note['pod']} in {month_label(note['month'])} to a zone, because "
        f"no management area contains the point or the use area that received "
        f"the most of that month's delivery."
    )


def _note_sentences(raw, *, tabled=False):
    """Plain sentences for what the canal division raised: ``(attention, info)``.

    ``attention`` is what someone has to look at: fields' own delivery records
    adding up to more than the headgate recorded, a contradiction in the data.
    ``info`` is canal water no field's crop water use explains, summed into ONE
    sentence. It is information, not a fault: Site Health's Unallocated
    Delivery card already reports it, and on a district that diverts more than
    its crops use it is true every month, so it must not turn every run yellow.

    Two more information sentences cover canal losses: the
    evaporation and spill subtracted at every point this period, in ONE sentence,
    and one sentence for each point-month whose seepage had no zone to go to.

    ``tabled=True`` (2026-10-12: the notes as one table) leaves out the
    two kinds ``_note_table`` sets out as rows instead: the headgate water left
    over, and canal evaporation and spill. A run stores those as table groups; the sentences stay the default
    so a caller reading one month's notes still gets plain sentences.
    """
    attention = []
    unexplained = defaultdict(lambda: Decimal("0"))
    evaporation = Decimal("0")
    spill = Decimal("0")
    loss_points = set()
    no_zone = []
    for note in raw:
        if note.get("kind") == "own_over_headgate":
            attention.append(_own_over_headgate_sentence(note))
        elif note.get("kind") == "unallocated":
            unexplained[note["pod"]] += Decimal(note["amount_af"])
        elif note.get("kind") == "canal_losses":
            evaporation += Decimal(note["evaporation_af"])
            spill += Decimal(note["spill_af"])
            loss_points.add(note["pod"])
        elif note.get("kind") == "seepage_no_zone":
            no_zone.append(note)
    info = []
    if unexplained and not tabled:
        info.append(_unexplained_sentence(unexplained))
    if loss_points and not tabled:
        info.append(_canal_losses_sentence(evaporation, spill, loss_points))
    for note in sorted(no_zone, key=lambda n: (n["month"], n["pod"])):
        info.append(_seepage_no_zone_sentence(note))
    return attention, info


# The run's notes as one table (bullet narrative was too clunky for this much
# detail). Each group is stored on the run as a dict: its lead words (bold on the page), the rest of its label, one
# row per point of diversion with the acre-feet already formatted, and a total
# when a group has more than one point. The words are the sentences
# above, cut to a label. A run stores these after its sentences, so
# Site Health's first note is still a sentence.
_TABLE_LABELS = {
    "unallocated": (
        "Headgate water left after each use area received its ETAW divided by its "
        "irrigation efficiency.",
        " Listed on Site Health under Unallocated delivery.",
    ),
    "evaporation": ("Canal evaporation subtracted from the water diverted", ""),
    "spill": ("Canal spill subtracted from the water diverted", ""),
}


def _table_group(key, rows):
    lead, rest = _TABLE_LABELS[key]
    amounts = [Decimal(af) for _where, af in rows if af is not None]
    total = (
        _amount(sum(amounts, Decimal("0")))
        if len(rows) > 1 and len(amounts) == len(rows)
        else None
    )
    return {
        "table": key,
        "lead": lead,
        "rest": rest,
        "rows": [
            {"af": _amount(af) if af is not None else None, "where": where}
            for where, af in rows
        ],
        "total": total,
    }


def _note_table(raw):
    """The kinds of note a run sets out as a table, one group per kind.

    Groups come in a fixed order (left over, evaporation, spill);
    rows with an amount run largest first, the others by name. A
    kind with nothing to say has no group.
    """
    unexplained = defaultdict(lambda: Decimal("0"))
    evaporation = defaultdict(lambda: Decimal("0"))
    spill = defaultdict(lambda: Decimal("0"))
    for note in raw:
        kind = note.get("kind")
        if kind == "unallocated":
            unexplained[note["pod"]] += Decimal(note["amount_af"])
        elif kind == "canal_losses":
            evaporation[note["pod"]] += Decimal(note["evaporation_af"])
            spill[note["pod"]] += Decimal(note["spill_af"])

    def largest_first(amounts):
        return [
            (pod, af)
            for pod, af in sorted(amounts.items(), key=lambda kv: (-kv[1], kv[0]))
            if af > 0
        ]

    groups = []
    for key, amounts in (
        ("unallocated", unexplained),
        ("evaporation", evaporation),
        ("spill", spill),
    ):
        rows = largest_first(amounts)
        if rows:
            groups.append(_table_group(key, rows))
    return groups


def note_lines(note):
    """A stored note as plain lines: a sentence as itself, a table group as
    its label and one line per point (the command line and anything else that
    prints text)."""
    if not isinstance(note, dict):
        return [str(note)]
    lines = [f"{note['lead']}{note['rest']}"]
    for row in note["rows"]:
        amount = f"{row['af']} AF" if row["af"] is not None else "no amount"
        lines.append(f"    {row['where']}: {amount}")
    if note.get("total"):
        lines.append(f"    Total: {note['total']} AF")
    return lines


# --------------------------------------------------------------------------
# A request
# --------------------------------------------------------------------------


def create_request(
    trigger="command", *, reporting_period=None, months=None, requested_by=None,
    override_reason="",
):
    """Create a queued request for a period's whole span, or for explicit months.

    ``override_reason`` is for an administrator's correction in a finalized
    year; see :func:`request_for_months`.
    """
    if months is None:
        if reporting_period is None:
            raise ValueError("a request needs a reporting period or months")
        months = months_in_span(reporting_period.start_date, reporting_period.end_date)
    months = sorted(set(months))
    return CalculationRequest.objects.create(
        trigger=trigger,
        requested_by=requested_by,
        reporting_period=reporting_period,
        months=months,
        override_reason=override_reason,
    )


def _finalized_period_among(months):
    """A finalized reporting period that any of ``months`` falls in, or None."""
    finalized = list(ReportingPeriod.objects.filter(is_finalized=True))
    for month in months:
        first = month_date(month)
        for period in finalized:
            if period.start_date <= first <= period.end_date:
                return period
    return None


class _Stopped(Exception):
    """The run ends here, with this plain sentence and this operator detail."""

    def __init__(self, sentence, detail=""):
        super().__init__(sentence)
        self.sentence = sentence
        self.detail = detail


def _unexpected(exc, month):
    label = month_label(month)
    tail = "".join(traceback.format_exc().splitlines(keepends=True)[-TRACEBACK_TAIL_LINES:])
    detail = f"{type(exc).__name__}: {exc}\nMonth: {month}\n{tail}"
    return _Stopped(
        f"The calculation stopped at {label} on an unexpected error. OpenH2O "
        f"changed nothing in {label}. An administrator can read the details on "
        f"Site Health.",
        detail,
    )


def _explain_failure(exc, month):
    """Map what a month raised to a plain sentence (and operator detail)."""
    locked = lock_error_message(exc)
    if locked is not None:
        return _Stopped(locked, f"{type(exc).__name__}: {exc}\nMonth: {month}")
    text = str(exc)
    if is_enabled("surface"):
        from surface.services import CanalLossesTooLarge

        if isinstance(exc, CanalLossesTooLarge):
            label = month_label(month)
            return _Stopped(
                f"{exc.sentence} OpenH2O changed nothing in {label}.",
                f"{type(exc).__name__}: {exc}\nMonth: {month}",
            )
    if isinstance(exc, ValueError) and "no calculation plan is active" in text:
        return _Stopped(_NO_PLAN, f"{type(exc).__name__}: {exc}\nMonth: {month}")
    if isinstance(exc, CommandError) and "is finalized" in text:
        period = _finalized_period_among([month])
        if period is not None:
            return _Stopped(finalized_message(period.name), f"CommandError: {exc}")
    return _unexpected(exc, month)


_NO_PLAN = (
    "No calculation plan is set up on this site yet. An administrator can "
    "set one up."
)


def _finish(request_obj, status, outcome, notes, *, detail=""):
    request_obj.status = status
    request_obj.outcome = outcome
    request_obj.notes = notes
    request_obj.error_detail = detail
    request_obj.finished_at = timezone.now()
    request_obj.save(
        update_fields=[
            "status", "outcome", "notes", "error_detail", "finished_at", "months",
            "months_done",
        ]
    )


def execute(request_obj):
    """Run one request and write down how it went. Never raises for a calculation fault.

    The caller holds the advisory lock (:func:`run_queue`). Marks the request
    running, refuses a finalized period up front, trims the months to those with
    crop water use data, runs each month atomically and in order, stops at the
    first month that raises, and always writes ``finished_at`` and a Site Health
    record. A failure to write the Site Health record never changes the status.
    """
    request_obj.status = "running"
    request_obj.started_at = timezone.now()
    request_obj.months_done = 0
    request_obj.save(update_fields=["status", "started_at", "months_done"])

    notes = []
    try:
        with pghistory.context(**_attribution(request_obj)):
            _run(request_obj, notes)
    except _Stopped as stop:
        _finish(request_obj, "failed", stop.sentence, notes, detail=stop.detail)
    except Exception as exc:  # the record must say what happened, whatever it was
        logger.exception("calculation request %s stopped", request_obj.pk)
        tail = "".join(
            traceback.format_exc().splitlines(keepends=True)[-TRACEBACK_TAIL_LINES:]
        )
        _finish(
            request_obj,
            "failed",
            "The calculation stopped on an unexpected error. An administrator "
            "can read the details on Site Health.",
            notes,
            detail=f"{type(exc).__name__}: {exc}\n{tail}",
        )
    _record_health()
    return request_obj


def _attribution(request_obj):
    """The change-history context for this run: the person who asked, when known."""
    return {"user": request_obj.requested_by_id} if request_obj.requested_by_id else {}


def _run(request_obj, notes):
    if CalculationPlan.active() is None:
        raise _Stopped(_NO_PLAN)

    requested = list(request_obj.months or [])
    reason = request_obj.override_reason
    if not reason:
        if request_obj.reporting_period_id and request_obj.reporting_period.is_finalized:
            raise _Stopped(finalized_message(request_obj.reporting_period.name))
        period = _finalized_period_among(requested)
        if period is not None:
            raise _Stopped(finalized_message(period.name))

    to_run, skipped = months_to_run(months=requested) if requested else ([], [])
    request_obj.months = to_run
    request_obj.save(update_fields=["months"])

    raw = []
    for index, month in enumerate(to_run):
        try:
            if reason:
                with override(reason):
                    raw.extend(run_month(month, request=request_obj))
            else:
                raw.extend(run_month(month, request=request_obj))
        except Exception as exc:
            stop = _explain_failure(exc, month)
            if index == 1:
                stop.sentence += (
                    f" The month before, {month_label(to_run[0])}, stays as calculated."
                )
            elif index > 1:
                stop.sentence += (
                    f" The months before, {month_label(to_run[0])} through "
                    f"{month_label(to_run[index - 1])}, stay as calculated."
                )
            raise stop from exc
        request_obj.months_done = index + 1
        request_obj.save(update_fields=["months_done"])

    # Months waiting for OpenET are the normal state of a year in progress (the
    # crop ET arrives a week or more behind), so they are a note, never a reason
    # for the run to read as needing attention.
    attention, info = _note_sentences(raw, tabled=True)
    notes.extend(attention + skipped + info + _note_table(raw))
    if not to_run:
        outcome = "No month was calculated."
    elif len(to_run) == 1:
        outcome = f"Calculated {month_label(to_run[0])}."
    else:
        outcome = (
            f"Calculated {len(to_run)} months, {month_label(to_run[0])} to "
            f"{month_label(to_run[-1])}."
        )
    _finish(
        request_obj,
        "finished_with_notes" if attention else "succeeded",
        outcome,
        notes,
    )


def _record_health():
    """Store the Site Health calculation card's result, so it is current at once.

    Skipped when the health module is off or its check is not there yet; a
    failure here is logged and never touches the request's status.
    """
    try:
        if not is_enabled("health"):
            return
        from health.checks import check_calculation
        from health.models import HealthCheckResult
    except ImportError:
        return
    try:
        result = check_calculation()
        with transaction.atomic():
            HealthCheckResult.objects.create(**result)
    except Exception:
        logger.exception("could not record the calculation's Site Health result")


# --------------------------------------------------------------------------
# The worker: one at a time
# --------------------------------------------------------------------------


def _try_lock():
    with connections[DEFAULT_DB_ALIAS].cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [ADVISORY_LOCK_KEY])
        return bool(cursor.fetchone()[0])


def _unlock():
    with connections[DEFAULT_DB_ALIAS].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_unlock(%s)", [ADVISORY_LOCK_KEY])


def _queued():
    return CalculationRequest.objects.filter(status="queued").order_by("requested_at", "pk")


def worker_running():
    """Whether some database session holds the calculation's lock: a worker is alive.

    Read from ``pg_locks`` rather than by taking the lock, so a page that asks
    never holds it for an instant and turns away a worker starting up at that
    moment. A bigint advisory key shows there as its high and low 32 bits, with
    ``objsubid`` 1.
    """
    high, low = ADVISORY_LOCK_KEY >> 32, ADVISORY_LOCK_KEY & 0xFFFFFFFF
    with connections[DEFAULT_DB_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_locks l JOIN pg_database d "
            "ON d.oid = l.database WHERE d.datname = current_database() "
            "AND l.locktype = 'advisory' AND l.granted AND l.objsubid = 1 "
            "AND l.classid::bigint = %s AND l.objid::bigint = %s)",
            [high, low],
        )
        return bool(cursor.fetchone()[0])


def interrupted_sentence(request_obj):
    """The outcome of a run whose worker died before it finished (a restart, an upgrade).

    Names the month it stopped at (the first one not committed) and the months
    before it, which committed one by one and stay.
    """
    months = list(request_obj.months or [])
    done = request_obj.months_done or 0
    again = "Run the calculation again."
    cause = "without finishing, probably because the server restarted."
    if done >= len(months):
        return f"The calculation stopped {cause} {again}"
    sentence = f"The calculation stopped at {month_label(months[done])} {cause}"
    if done == 1:
        sentence += f" The month before, {month_label(months[0])}, stays as calculated."
    elif done > 1:
        sentence += (
            f" The months before, {month_label(months[0])} through "
            f"{month_label(months[done - 1])}, stay as calculated."
        )
    return f"{sentence} {again}"


def _end_interrupted(pks):
    """End the ``running`` rows among ``pks`` as failed. Only a row still running is touched."""
    ended = []
    now = timezone.now()
    for row in CalculationRequest.objects.filter(pk__in=pks, status="running"):
        detail = (
            f"No calculation was running for this request at "
            f"{dateformat.format(timezone.localtime(now), 'M j, Y, g:i A')}; the run "
            f"had saved {row.months_done or 0} of {len(row.months or [])} "
            f"months. Its process ended without writing how the run went "
            f"(a restart or an upgrade of the web container stops it)."
        )
        changed = CalculationRequest.objects.filter(pk=row.pk, status="running").update(
            status="failed",
            outcome=interrupted_sentence(row),
            error_detail=detail,
            finished_at=now,
        )
        if changed:
            ended.append(row.pk)
    if ended:
        _record_health()
    return ended


def end_interrupted():
    """End every run no worker is running; returns the pks ended.

    Called wherever a ``running`` row is read: the status block, a new press,
    and :func:`_drain`. The running rows are listed BEFORE the lock is looked
    at: a worker that takes the lock afterwards only ever starts ``queued``
    rows, so a row that was running while nobody held the lock is dead, and
    a run that finished in between is no longer ``running`` and is skipped.
    """
    pks = list(
        CalculationRequest.objects.filter(status="running").values_list("pk", flat=True)
    )
    if not pks or worker_running():
        return []
    return _end_interrupted(pks)


def restart_if_stranded():
    """Start a worker for requests left waiting when no worker is running.

    A worker that died mid-run also leaves the requests that arrived during it
    queued. A press for a water year that has one starts no new request (the
    second-press rule) but does start a worker; when a worker is in fact
    alive, the extra one finds the lock taken and exits.
    """
    head = _queued().first()
    if head is not None and not worker_running():
        start_calculation(head)


def _merge_overlapping(head, queued):
    """Fold queued requests whose months overlap ``head``'s into it.

    Returns the folded-in requests. ``head`` keeps its own trigger and person
    (the oldest's); its months become the union. The folded ones are marked
    running with ``head``'s start, and are given its result by
    :func:`_mirror` when it ends.
    """
    months = set(head.months or [])
    absorbed = []
    # A request that carries an override reason is merged only with one that
    # carries the same reason: a plain request must never ride through the door,
    # and a reason must never be swapped for another.
    remaining = [
        r for r in queued
        if r.pk != head.pk and r.override_reason == head.override_reason
    ]
    changed = True
    while changed:
        changed = False
        for other in list(remaining):
            if months & set(other.months or []):
                months |= set(other.months or [])
                absorbed.append(other)
                remaining.remove(other)
                changed = True
    if absorbed:
        head.months = sorted(months)
        head.save(update_fields=["months"])
        now = timezone.now()
        for other in absorbed:
            other.status = "running"
            other.started_at = now
            other.save(update_fields=["status", "started_at"])
    return absorbed


def _mirror(head, absorbed):
    """Give each folded-in request the result of the one that ran for it."""
    head.refresh_from_db()
    for other in absorbed:
        other.status = head.status
        other.outcome = head.outcome
        other.notes = head.notes
        other.error_detail = head.error_detail
        other.finished_at = head.finished_at
        other.months = head.months
        other.months_done = head.months_done
        other.save()


def _drain():
    """Run every queued request, oldest first. The caller holds the lock.

    A row still ``running`` when the lock is taken was left by a worker that
    died, so it is ended first.
    """
    _end_interrupted(
        list(CalculationRequest.objects.filter(status="running").values_list("pk", flat=True))
    )
    handled = []
    while True:
        queued = list(_queued())
        if not queued:
            return handled
        head = queued[0]
        absorbed = _merge_overlapping(head, queued)
        execute(head)
        _mirror(head, absorbed)
        handled.append(head.pk)
        handled.extend(r.pk for r in absorbed)


def run_queue():
    """Process the queue under the one-at-a-time lock. Returns the pks it ran.

    A worker that cannot take the lock returns ``[]`` and leaves its request
    queued: the worker holding the lock will run it. After releasing, the
    queue is looked at again and the lock taken again if anything arrived.
    """
    ran = []
    while True:
        if not _try_lock():
            return ran
        try:
            handled = _drain()
        finally:
            _unlock()
        ran.extend(handled)
        if not handled or not _queued().exists():
            return ran


# --------------------------------------------------------------------------
# Starting a run from a screen or a saved record
# --------------------------------------------------------------------------


def start_calculation(request_obj):
    """Start the worker for ``request_obj`` without making the page wait.

    The worker is ``manage.py run_accounting --request <pk>`` in its own
    process and session, so it outlives the web worker that started it (a
    thread inside gunicorn would die with the worker's recycling). The only
    argument derived from input is an integer primary key. It is launched
    after the surrounding transaction commits, so the new process can see the
    request row.

    With ``settings.OPENH2O_CALCULATION_INLINE`` true (the test suite) the
    queue is run in this process instead, so a test never spawns a process.
    """
    import os
    import subprocess
    import sys

    from django.conf import settings

    if getattr(settings, "OPENH2O_CALCULATION_INLINE", False):
        run_queue()
        return

    pk = int(request_obj.pk)

    def _launch():
        subprocess.Popen(
            [sys.executable, "manage.py", "run_accounting", "--request", str(pk)],
            cwd=settings.BASE_DIR,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ,
        )

    transaction.on_commit(_launch)


def request_for_months(trigger, months, *, requested_by=None, reason=""):
    """Request and start the calculation of the months a saved record touches.

    Months inside a finalized reporting period are dropped (a finalized year
    is never recalculated), unless ``reason`` is given: an administrator's
    correction or void in a finalized year keeps those months, and the
    requests carry the reason as ``override_reason``, so they run through the
    recorded override. The rest are grouped by the reporting period that
    contains them (or none), one request per group, each started. Returns the
    requests created, each carrying the months it will calculate; an empty
    list when nothing was left to calculate.
    """
    periods = list(ReportingPeriod.objects.order_by("start_date"))
    groups = {}
    for month in sorted({month_text(month_date(m)) for m in months}):
        first = month_date(month)
        period = next(
            (p for p in periods if p.start_date <= first <= p.end_date), None
        )
        if period is not None and period.is_finalized and not reason:
            continue
        groups.setdefault(period.pk if period else None, (period, []))[1].append(month)

    created = [
        create_request(
            trigger,
            reporting_period=period,
            months=group,
            requested_by=requested_by,
            override_reason=reason,
        )
        for period, group in groups.values()
    ]
    for request_obj in created:
        start_calculation(request_obj)
    return created


def _months_where(months):
    """The months in words: one month, "A through B" for a run, or a list ("A, B and C")."""
    months = sorted({month_text(month_date(m)) for m in months})
    consecutive = len(months) > 1 and months == months_in_span(
        month_date(months[0]), month_date(months[-1])
    )
    if len(months) == 1:
        return month_label(months[0])
    if consecutive:
        return f"{month_label(months[0])} through {month_label(months[-1])}"
    labels = [month_label(m) for m in months]
    return ", ".join(labels[:-1]) + f" and {labels[-1]}"


def recalculation_sentence(months):
    """The line a saving page shows beneath its success message."""
    return f"OpenH2O is recalculating the use areas this water serves for {_months_where(months)}."


def recalculating_months_sentence(months):
    """The line a page shows after a save, correction or void that recalculates months.

    Present tense: the save has only asked for the months' run, which starts
    after the page answers.
    """
    return f"OpenH2O is recalculating {_months_where(months)}."
