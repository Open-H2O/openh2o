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

A meter reading file has one more place. A new reading that looks wrong
(``measurements.readings``) is listed in **check** and saved only when the
changes are accepted. A changed reading that looks wrong stays in **changed**
and carries the same sentence as its ``reason`` until it is saved.

**missing** lists current records inside what the file covers that no row matched.
Only the figures the file carries are compared and changed.

Lists (wells, use areas, accounts, water rights, points and zones) differ in three
ways. A record is updated on its own row under a change history note, so nothing
is struck. A person's edit holds no row back, and the change history keeps the
old value. ``missing`` is always empty, because a list file does not say it is the
whole list.

Each import decides its own keys and matching; this module holds the result, the
reason a saved change carries, what the change history says about a record, and
the ways the accepted changes are saved. Nothing here imports a project model
at module scope.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction

from core import corrections
from core.history import change_note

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
LISTS = ("changed", "check", "kept", "finalized", "unclear", "refused", "missing")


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


#: Cells that say there is no value, compared in any capitals.
BLANK_WORDS = {"", "na", "n/a", "nan", "none", "null", "-"}


def cell(value) -> str:
    """A list file's cell as text, "" for an empty cell or a blank word."""
    text = "" if value is None else str(value).strip()
    return "" if text.casefold() in BLANK_WORDS else text


#: How much of a file name a reason keeps before a value is left out for it.
_NAME_KEPT = 60


def change_reason_for(file_name: str, old_text: str, new_text: str) -> str:
    """The reason a correction from a file carries. A long file name is clipped, never a figure."""
    return fitted_reason(file_name, [f"{old_text} became {new_text}"])


def fitted_reason(file_name: str, parts: list[str]) -> str:
    """``From the file <name>: <part>, <part>.`` within the reason's length.

    Each part is one value's change. A part that does not fit is left out whole and
    counted, never cut, so put the part that must be kept first.
    """
    name = file_name or "uploaded"
    room = corrections.REASON_MAX_LENGTH - len(IMPORT_REASON_PREFIX) - len(": .")
    what = ", ".join(parts)
    if len(what) > room:
        kept: list[str] = []
        what = _counted(kept, len(parts))
        for part in parts:
            trial = _counted([*kept, part], len(parts))
            if len(trial) <= room - min(len(name), _NAME_KEPT):
                kept, what = [*kept, part], trial
    return f"{IMPORT_REASON_PREFIX}{name[:max(room - len(what), 0)]}: {what}."


def _counted(kept: list[str], total: int) -> str:
    left = total - len(kept)
    values = "value" if left == 1 else "values"
    if not kept:
        return f"{left} {values} changed"
    return ", ".join(kept) + (f", and {left} more {values}" if left else "")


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


def entry(rows=(), record="", old=None, new=None, reason=None, **words) -> dict[str, Any]:
    """One line of a list: the file rows, the record in words, both sides and why.

    A list record also gives ``old_text`` and ``new_text``, the two sides as a
    screen prints them.
    """
    return {
        "rows": list(rows),
        "record": record,
        "old": old or {},
        "new": new or {},
        "reason": reason,
        **words,
    }


@dataclass(eq=False)
class Change:
    """A record the file gives a different figure for.

    ``old`` and ``new`` map field name to value, holding only the figures the
    file carries. ``saved`` and ``reason`` are set by :func:`save_changes`.
    Before that, ``reason`` is None or what an import asks about the change.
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

    def reason_for(self, file_name: str) -> str:
        return change_reason_for(file_name, self.old_text, self.new_text)

    @property
    def old_text(self) -> str:
        return figures_text(self.old, self.differing())

    @property
    def new_text(self) -> str:
        return figures_text(self.new, self.differing())

    def as_entry(self) -> dict[str, Any]:
        return entry(self.rows, self.label, self.old, self.new, self.reason)


@dataclass(eq=False)
class ListChange(Change):
    """A list record the file gives another value for, updated on its own row.

    ``old`` and ``new`` hold only the fields that differ, as figures or words.
    ``words`` gives each field the name a person knows and its unit.
    ``values`` gives what to set when that differs from ``new``: a point, a related
    record, or a function that makes one when the change is saved.
    """

    words: dict[str, tuple[str, str]] = field(default_factory=dict)
    values: dict[str, Any] = field(default_factory=dict)

    def differing(self) -> list[str]:
        # A location goes first: the change history keeps no shape, and only a
        # flood point's keeps its latitude and longitude.
        return sorted(self.new, key=lambda name: name != "location")

    def shown(self, name: str, value) -> str:
        unit = self.words[name][1]
        text = plain(value)
        if not text:
            return "none"
        return f"{text} {unit}".rstrip()

    def side(self, values: dict[str, Any]) -> str:
        return ", ".join(
            f"{self.words[name][0]} {self.shown(name, values[name])}" for name in self.differing()
        )

    @property
    def old_text(self) -> str:
        return self.side(self.old)

    @property
    def new_text(self) -> str:
        return self.side(self.new)

    def reason_for(self, file_name: str) -> str:
        return fitted_reason(file_name, [
            f"{self.words[name][0]} {self.shown(name, self.old[name])} became "
            f"{self.shown(name, self.new[name])}"
            for name in self.differing()
        ])

    def as_entry(self) -> dict[str, Any]:
        return entry(
            self.rows, self.label, self.old, self.new, self.reason,
            old_text=self.old_text, new_text=self.new_text,
        )


#: Why a list row cannot be paired with one record.
TWO_ROWS = "Two or more rows of the file give different values for one record."
TWO_RECORDS = "More than one record on file could be this row."


@dataclass(eq=False)
class ListRow:
    """One row of a list file, before it is compared with its record.

    ``same`` is equal for two rows that say exactly the same thing. ``group`` is
    equal for two rows that are about one record. ``record`` is the record on
    file, or None for a new one. ``data`` is the import's own.
    """

    line: int
    label: str
    same: Any
    group: Any
    record: Any = None
    refuse: list[str] = field(default_factory=list)
    unclear: str = ""
    data: Any = None


def one_row_a_record(rows: list[ListRow], comparison) -> list[ListRow]:
    """The rows that go on, one for each record.

    A row with a reason to refuse it is refused, an unclear one is unclear, a
    row identical to an earlier one is repeated, and two different rows for one
    record are both unclear.
    """
    seen: set = set()
    groups: dict[Any, list[ListRow]] = {}
    for row in rows:
        if row.refuse:
            comparison.refused.append(
                entry([row.line], row.label, reason=" ".join(row.refuse))
            )
        elif row.unclear:
            comparison.unclear.append(entry([row.line], row.label, reason=row.unclear))
        elif row.same in seen:
            comparison.repeated += 1
        else:
            seen.add(row.same)
            groups.setdefault(row.group, []).append(row)
    going = []
    for group in groups.values():
        if len(group) == 1:
            going.append(group[0])
            continue
        comparison.unclear.extend(
            entry([row.line], row.label, reason=TWO_ROWS) for row in group
        )
    return sorted(going, key=lambda row: row.line)


def as_stored(model, name: str, value, word: str):
    """``value`` as ``model``'s column would hold it, so a saved file is unchanged next time.

    A number is rounded to the column's decimal places. Raises ValueError with a
    sentence that names ``word`` when saving would refuse the value.
    """
    column = model._meta.get_field(name)
    kind = column.get_internal_type()
    if kind == "DecimalField":
        try:
            number = Decimal(str(value)).quantize(
                Decimal(1).scaleb(-column.decimal_places), rounding=ROUND_HALF_UP
            )
        except InvalidOperation:
            raise ValueError(f"The {word} {value} is too large or is not a number.") from None
        if not number.is_finite() or (
            number and number.adjusted() >= column.max_digits - column.decimal_places
        ):
            raise ValueError(f"The {word} {value} is too large or is not a number.")
        return number
    if kind in ("IntegerField", "PositiveSmallIntegerField"):
        low = 0 if kind == "PositiveSmallIntegerField" else -(2**31)
        high = 32767 if kind == "PositiveSmallIntegerField" else 2**31 - 1
        if not low <= int(value) <= high:
            raise ValueError(f"The {word} {value} is too large or too small.")
        return int(value)
    if column.max_length and isinstance(value, str) and len(value) > column.max_length:
        raise ValueError(f"The {word} is over {column.max_length} characters.")
    return value


def _plain_entry(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "rows": item["rows"],
        "record": item["record"],
        "old": {name: plain(value) for name, value in item["old"].items()},
        "new": {name: plain(value) for name, value in item["new"].items()},
        "reason": item["reason"],
        **{name: item[name] for name in ("old_text", "new_text") if name in item},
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
    #: New readings that look wrong: ``rows``, ``record``, ``new`` and ``reason``.
    check: list[dict[str, Any]] = field(default_factory=list)
    #: How many of ``check`` the accepted run saved (they are counted in ``new``).
    checks_saved: int = 0
    #: What a command calls ``check``'s rows, one and many, and its three headings:
    #: not saved, would be saved, saved.
    check_noun: tuple[str, str] = (
        "reading that looks too high", "readings that look too high",
    )
    check_headings: tuple[str, str, str] = (
        "Readings that look too high, not saved:",
        "Readings that look too high and would be saved:",
        "Readings that look too high, saved:",
    )
    kept: list[dict[str, Any]] = field(default_factory=list)
    finalized: list[dict[str, Any]] = field(default_factory=list)
    unclear: list[dict[str, Any]] = field(default_factory=list)
    refused: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)
    #: The meter readings of rows that gave no serial number, each with ``well``,
    #: ``date`` and ``meter`` beside the usual keys; None for every other import.
    no_serial: list[dict[str, Any]] | None = None
    #: The sentence when the whole file could not be read, else "".
    error: str = ""
    #: A tick was sent for a list that is no longer the list: no change was saved.
    tick_stale: bool = False
    #: The months ("YYYY-MM") the saved rows and corrections touch.
    months: set[str] = field(default_factory=set)
    #: Rows saved or compared without one of their values: ``rows`` and ``reason``.
    notes: list[dict[str, Any]] = field(default_factory=list)
    #: A list comparison: an accepted change updates the record itself.
    lists: bool = False
    #: The file lines of the rows counted in ``unchanged``, where an import keeps them.
    unchanged_lines: set[int] = field(default_factory=set)
    #: The refused entries the database or a check refused at saving.
    not_saved: list[dict[str, Any]] = field(default_factory=list)
    #: The notes the import does not list among its own row warnings.
    unlisted_notes: list[dict[str, Any]] = field(default_factory=list)

    def note(self, rows, reason: str, *, page_lists_it: bool = False) -> None:
        note = {"rows": list(rows), "reason": reason}
        self.notes.append(note)
        if not page_lists_it:
            self.unlisted_notes.append(note)

    def refuse_at_saving(self, item: dict[str, Any]) -> None:
        """A record that was not saved, to be named wherever the result is shown."""
        self.refused.append(item)
        self.not_saved.append(item)

    @property
    def waiting(self) -> int:
        """How many changed figures and held readings are listed and not saved."""
        return len(self.changed) - self.changes_saved + len(self.check) - self.checks_saved

    @property
    def token(self) -> str:
        """A digest of the changes listed (each record, its old and new figures and
        what is asked about it) and of the held readings, or ""."""
        if not self.changed and not self.check:
            return ""
        listed = sorted(
            (
                change.record.pk,
                sorted((name, plain(value)) for name, value in change.old.items()),
                sorted((name, plain(value)) for name, value in change.new.items()),
                # The question, as for a held reading. A saved change's reason is not one.
                *([change.reason] if change.reason and not change.saved else []),
            )
            for change in self.changed
        )
        if self.check:
            listed.append(sorted(
                # The reason too: a yes answers the question that was put.
                (
                    item["record"],
                    sorted((name, plain(value)) for name, value in item["new"].items()),
                    item["reason"],
                )
                for item in self.check
            ))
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
        extra = {}
        if self.no_serial is not None:
            counts["no_serial"] = len(self.no_serial)
            extra["no_serial"] = self.no_serial
        return {
            "import": self.import_name,
            "file": self.file_name,
            "dry_run": self.dry_run,
            "accept_changes": self.accept_changes,
            "counts": counts,
            **{name: self.entries(name) for name in LISTS},
            **extra,
            "notes": self.notes,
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
        reason = change.reason_for(file_name)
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


def save_list_changes(changes: list[ListChange], *, file_name: str, user=None):
    """Update each record in its own savepoint; returns ``(saved, months, refused)``.

    Only the changed fields are validated and written, under a change history note
    that carries the reason. ``months`` is always empty: a list record has none.
    """
    saved = 0
    refused: list[dict[str, Any]] = []
    for change in changes:
        reason = change.reason_for(file_name)
        record = change.record
        meta = record._meta
        names = [meta.get_field(name).name for name in change.new]
        try:
            with transaction.atomic():
                for name, value in change.new.items():
                    value = change.values.get(name, value)
                    setattr(record, name, value() if callable(value) else value)
                record.full_clean(
                    exclude=[f.name for f in meta.fields if f.name not in names]
                )
                stamps = [f.name for f in meta.fields if getattr(f, "auto_now", False)]
                with change_note(reason):
                    record.save(update_fields=names + stamps)
        except ValidationError as exc:
            words = {meta.get_field(n).name: w[0] for n, w in change.words.items()}
            message = " ".join(
                f"The {words.get(name, name)} was refused: {' '.join(messages)}"
                for name, messages in exc.message_dict.items()
            )
        except (DatabaseError, ValueError) as exc:
            message = (
                "The database refused this change. Details: "
                f"{type(exc).__name__}: {exc}"
            )
        else:
            change.reason = reason
            change.saved = True
            saved += 1
            continue
        refused.append(entry(
            change.rows, change.label, change.old, change.new, message,
            old_text=change.old_text, new_text=change.new_text,
        ))
    return saved, set(), refused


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
        # Odd readings in ``check`` are saved by the import that listed them.
        return
    if comparison.dry_run:
        comparison.changes_saved = len(comparison.changed)
        return
    # One file may hold both: list records updated on their rows and figures corrected.
    listed = [change for change in comparison.changed if isinstance(change, ListChange)]
    figures = [change for change in comparison.changed if not isinstance(change, ListChange)]
    saved = 0
    for save, changes in ((save_list_changes, listed), (save_changes, figures)):
        if not changes:
            continue
        count, months, refused = save(changes, user=user, file_name=comparison.file_name)
        saved += count
        comparison.months |= months
        comparison.refused.extend(refused)
        if comparison.lists:
            comparison.not_saved.extend(refused)
    comparison.changes_saved = saved
    comparison.changed = [change for change in comparison.changed if change.saved]


@contextmanager
def rolled_back(dry_run: bool):
    """One transaction for a list command's writes, undone when ``dry_run``.

    A dry run takes the path a real run takes, so the two cannot end differently.
    Nothing outside the database happens on that path.
    """
    with transaction.atomic():
        yield
        if dry_run:
            transaction.set_rollback(True)
