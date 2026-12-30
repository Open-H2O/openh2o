# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a second import of a file does with each row, for every import.

A row lands in one place, decided in this order:

1. **refused**: it cannot be read, names something not on file, or the record it
   would correct would not be valid.
2. **repeated**: an identical earlier row of the same file.
3. **unchanged**: a current record has the same key and the same figure.
4. **finalized**: it falls in a finalized year. Never saved.
5. **kept**: the site's own figure stands (a voided or replaced record has the
   file's figure, a person corrected or moved the record, or the key holds an
   entry OpenH2O works out). Never saved.
6. **unclear**: more than one row and record could pair up. Counts as refused.
7. **changed**: saved only when the changes are accepted, through
   :func:`core.corrections.correct`. A screen accepts them with the token of the
   list it showed, a command with ``--accept-changes``.
8. **new**: saved.

**missing** lists current records inside what the file covers that no row matched.
Only the figures the file carries are compared and changed.

Each import decides its own keys and matching; this module holds the result, the
reason a saved change carries, what the change history says about a record, and
the one way the accepted changes are saved. Nothing here imports a project model
at module scope.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction

from core import corrections

#: A correction an import saved carries a reason that starts with this. A current
#: record whose reason does not is a person's correction.
IMPORT_REASON_PREFIX = "From the file "

#: How each figure reads in a reason and in a list.
_FIGURE_WORDS = {
    "volume_acre_feet": "{} AF",
    "returned_af": "{} AF returned",
    "max_flow_rate_cfs": "{} cfs peak",
    "amount_acre_feet": "{} AF",
}

#: A production volume's unit is its record's own, so it prints with the figure.
_VOLUME_UNITS = {"G": "gal", "MG": "MG", "AF": "AF", "CCF": "CCF"}
_WITH_A_VOLUME = ("volume_as_reported", "unit_as_reported")
#: A lab result prints as one figure: its value or its bound, then its unit.
_LAB_FIELDS = ("result_value", "less_than_rl", "reporting_level", "unit")

#: The lists a :class:`Comparison` carries, in the order a report prints them.
LISTS = ("changed", "kept", "finalized", "unclear", "refused", "missing")


def plain(value: Any) -> str:
    """A figure or a date as a plain string: no exponent, no trailing zeros, ISO dates."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        text = f"{value:f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return str(value)


def figures_text(values: dict[str, Any], only: list[str] | None = None) -> str:
    """``values`` (field name to figure) in words; ``only`` names the fields to print."""
    parts = []
    if "volume_as_reported" in values and (only is None or set(_WITH_A_VOLUME) & set(only)):
        unit = values.get("unit_as_reported", "")
        parts.append(
            f"{plain(values['volume_as_reported'])} {_VOLUME_UNITS.get(unit, unit)}".strip()
        )
    handled = set(_WITH_A_VOLUME)
    if "result_value" in values:
        handled.update(_LAB_FIELDS)
        if only is None or {"result_value", "less_than_rl"} & set(only):
            if values.get("less_than_rl"):
                shown = f"less than {plain(values.get('reporting_level'))}"
            else:
                shown = plain(values["result_value"]) or "none"
            parts.append(f"{shown} {values.get('unit', '')}".strip())
    if "no_measurement_reason" in values:
        # A water level is a depth in feet or the reason none was read.
        handled.update(("value", "no_measurement_reason"))
        if only is None or {"value", "no_measurement_reason"} & set(only):
            depth = values.get("value")
            parts.append(
                values["no_measurement_reason"] if depth in (None, "") else
                depth if isinstance(depth, str) else f"{plain(depth)} ft"
            )
    for name, value in values.items():
        if name in handled or (only is not None and name not in only):
            continue
        shown = plain(value) or "none"
        parts.append(_FIGURE_WORDS.get(name, "{}").format(shown))
    return ", ".join(parts)


def change_reason_for(file_name: str, old_text: str, new_text: str) -> str:
    """The reason a correction from a file carries. A long file name is clipped, never a figure."""
    name = file_name or "uploaded"
    tail = f": {old_text} became {new_text}."
    room = corrections.REASON_MAX_LENGTH - len(IMPORT_REASON_PREFIX) - len(tail)
    return f"{IMPORT_REASON_PREFIX}{name[:max(room, 0)]}{tail}"


def corrected_by_a_person(record) -> bool:
    """Whether a person, not an import, corrected the record that counts now."""
    reason = record.change_reason or ""
    return bool(reason) and not reason.startswith(IMPORT_REASON_PREFIX)


def past_states(model, places: dict[str, Any], fields: tuple[str, ...]):
    """``{record pk: [what each history entry says of fields]}`` for every record that
    was ever in ``places`` (filters on the history, such as ``parcel__in``).

    An edit made on the record's own row (the Edit screen, the admin) leaves no
    ``change_reason``, so the change history is what shows it, a record since
    moved somewhere else included. A foreign key is read by its field name and
    holds the id.
    """
    events = apps.get_model(model._meta.app_label, f"{model.__name__}Event")
    ever = events.objects.filter(**places).values_list("pgh_obj_id", flat=True)
    found: dict[int, list[dict[str, Any]]] = {}
    for row in events.objects.filter(pgh_obj_id__in=ever).values("pgh_obj_id", *fields):
        found.setdefault(row.pop("pgh_obj_id"), []).append(row)
    return found


def moved_from(struck_record, successors: dict[int, Any], counting: set[int]):
    """The record that counts now at the end of ``struck_record``'s chain of corrections,
    when a person wrote one of them, else None.

    ``successors`` maps a replaced record's pk to the record that replaced it.
    The caller says whether the end of the chain holds another key.
    """
    record = struck_record
    by_a_person = False
    while record.pk in successors:
        record = successors[record.pk]
        by_a_person = by_a_person or corrected_by_a_person(record)
    return record if by_a_person and record.pk in counting else None


def edited_fields(record, states: list[dict[str, Any]], figures) -> set[str]:
    """The names in ``figures`` that ``record``'s own row has held another value of."""
    return {
        name
        for name in figures
        if any(state[name] != getattr(record, name) for state in states)
    }


def entry(rows=(), record="", old=None, new=None, reason=None) -> dict[str, Any]:
    """One line of a list: the file rows, the record in words, both sides and why."""
    return {
        "rows": list(rows),
        "record": record,
        "old": old or {},
        "new": new or {},
        "reason": reason,
    }


@dataclass(eq=False)
class Change:
    """A record the file gives a different figure for.

    ``old`` and ``new`` map field name to value, holding only the figures the
    file carries. ``saved`` and ``reason`` are set by :func:`save_changes`.
    """

    rows: list[int]
    label: str
    record: Any
    old: dict[str, Any]
    new: dict[str, Any]
    reason: str | None = None
    saved: bool = False

    def differing(self) -> list[str]:
        return [name for name in self.new if self.new[name] != self.old.get(name)]

    @property
    def old_text(self) -> str:
        return figures_text(self.old, self.differing())

    @property
    def new_text(self) -> str:
        return figures_text(self.new, self.differing())

    def as_entry(self) -> dict[str, Any]:
        return entry(self.rows, self.label, self.old, self.new, self.reason)


def _plain_entry(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "rows": item["rows"],
        "record": item["record"],
        "old": {name: plain(value) for name, value in item["old"].items()},
        "new": {name: plain(value) for name, value in item["new"].items()},
        "reason": item["reason"],
    }


@dataclass
class Comparison:
    """Where every row of one file went, and what the file does not have."""

    import_name: str
    file_name: str
    dry_run: bool
    accept_changes: bool
    new: int = 0
    changes_saved: int = 0
    unchanged: int = 0
    repeated: int = 0
    changed: list[Change] = field(default_factory=list)
    kept: list[dict[str, Any]] = field(default_factory=list)
    finalized: list[dict[str, Any]] = field(default_factory=list)
    unclear: list[dict[str, Any]] = field(default_factory=list)
    refused: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)
    #: The sentence when the whole file could not be read, else "".
    error: str = ""
    #: A tick was sent for a list that is no longer the list: no change was saved.
    tick_stale: bool = False
    #: The months ("YYYY-MM") the saved rows and corrections touch.
    months: set[str] = field(default_factory=set)

    @property
    def waiting(self) -> int:
        """How many changed figures are listed and not saved."""
        return len(self.changed) - self.changes_saved

    @property
    def token(self) -> str:
        """A digest of the changes listed (each record, its old and new figures), or ""."""
        if not self.changed:
            return ""
        listed = sorted(
            (
                change.record.pk,
                sorted((name, plain(value)) for name, value in change.old.items()),
                sorted((name, plain(value)) for name, value in change.new.items()),
            )
            for change in self.changed
        )
        return hashlib.sha256(json.dumps(listed).encode()).hexdigest()

    def exit_code(self) -> int:
        """1 some rows refused or unclear; else 3 changed figures wait; else 0."""
        if self.refused or self.unclear:
            return 1
        return 3 if self.waiting else 0

    def entries(self, name: str) -> list[dict[str, Any]]:
        """One of :data:`LISTS`, every figure a plain string."""
        items = [c.as_entry() for c in self.changed] if name == "changed" else getattr(self, name)
        return [_plain_entry(item) for item in items]

    def as_json(self) -> dict[str, Any]:
        counts = {
            "new": self.new,
            "changed": len(self.changed),
            "changes_saved": self.changes_saved,
            "unchanged": self.unchanged,
            "repeated": self.repeated,
        }
        counts.update({name: len(getattr(self, name)) for name in LISTS[1:]})
        return {
            "import": self.import_name,
            "file": self.file_name,
            "dry_run": self.dry_run,
            "accept_changes": self.accept_changes,
            "counts": counts,
            **{name: self.entries(name) for name in LISTS},
        }


def save_changes(changes: list[Change], *, user, file_name: str):
    """Correct each record in its own savepoint; returns ``(saved, months, refused)``.

    A change that cannot be saved becomes a refused entry in plain words and the
    others carry on. A saved one has ``saved`` set and carries its ``reason``.
    """
    from accounting.locks import PeriodFinalized, lock_error_message

    saved = 0
    months: set[str] = set()
    refused: list[dict[str, Any]] = []
    for change in changes:
        reason = change_reason_for(file_name, change.old_text, change.new_text)
        try:
            with transaction.atomic():
                touched = corrections.correct(
                    change.record, user=user, reason=reason, changes=change.new
                )
        except (
            corrections.AlreadyReplaced,
            corrections.AlreadyVoided,
            corrections.NotCorrectable,
            PeriodFinalized,
            ValueError,
        ) as exc:
            message = str(exc)
        except ValidationError as exc:
            message = "; ".join(exc.messages)
        except DatabaseError as exc:
            message = lock_error_message(exc) or (
                "The database refused this change. Details: "
                f"{type(exc).__name__}: {exc}"
            )
        else:
            change.reason = reason
            change.saved = True
            saved += 1
            months.update(touched)
            continue
        refused.append(entry(change.rows, change.label, change.old, change.new, message))
    return saved, months, refused


def apply_changes(comparison: Comparison, *, user, accept_token: str | None = None) -> None:
    """Save the comparison's changes when they were accepted.

    A command accepts with ``comparison.accept_changes``; a screen sends the
    token of the list it showed, which counts only while the list is the same.
    A dry run counts what would be saved and writes nothing. A refused change
    leaves ``changed`` for ``refused``.
    """
    if accept_token:
        if accept_token == comparison.token:
            comparison.accept_changes = True
        else:
            comparison.tick_stale = True
    if not comparison.accept_changes or not comparison.changed:
        return
    if comparison.dry_run:
        comparison.changes_saved = len(comparison.changed)
        return
    saved, months, refused = save_changes(
        comparison.changed, user=user, file_name=comparison.file_name
    )
    comparison.changes_saved = saved
    comparison.months |= months
    comparison.refused.extend(refused)
    comparison.changed = [change for change in comparison.changed if change.saved]
