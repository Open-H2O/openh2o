# SPDX-License-Identifier: AGPL-3.0-or-later
"""Flood recharge records from a JSON file, compared with the records on file.

One record object, a list of them, or ``{"records": [...]}``. The keys are the
model's field names, with ``recharge_site`` (a site's name), ``points``,
``parcels`` and ``estimates``.

A record is the one on file with the same diverter name and waterbody (capital
letters and runs of spaces aside) and the same start to the minute. Times
are stored to the minute, as the edit form keeps them. The record, its points
(by name) and its APNs follow the list rules of ``core.import_compare``; its
estimates (by ``as_of``) follow the figure rules and are corrected through
:func:`core.corrections.correct`. A point, an APN or a record that a person
removed or renamed on the site is kept as the site has it: the change history
says what each was called, and a file with the old name adds nothing. ``rows`` in every entry is the record's
position in the file, from 1.

The six sent times and the files are never written. An import credits nothing:
no ledger row, account credit, carryover or pool deposit.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.contrib.gis.geos import Point
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from core.import_compare import (
    TWO_RECORDS,
    TWO_ROWS,
    Change,
    Comparison,
    ListChange,
    ListRow,
    apply_changes,
    as_stored,
    cell,
    corrected_by_a_person,
    entry,
    fitted_reason,
    moved_from,
    one_row_a_record,
    past_states,
    plain,
)
from parcels.models import Parcel
from recharge import flood
from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeParcel,
    FloodRechargePoint,
    RechargeSite,
)
from surface.models import PointOfDiversion
from wells.well_compare import SAME_PLACE_METRES, metres_between, place_text

TEXT_KEYS = (
    "diverter_name", "facility_name", "waterbody", "county", "notice_agency",
    "flood_threshold", "notice_method", "notice_link", "gsas", "notes",
)
RECORD_KEYS = TEXT_KEYS + (
    "started_at", "ended_at", "max_inundated_acres", "no_applicable_gsa", "recharge_site",
    "points", "parcels", "estimates",
)
POINT_KEYS = ("name", "latitude", "longitude", "point_of_diversion")
PARCEL_KEYS = ("apn", "parcel")
ESTIMATE_KEYS = ("as_of", "acre_feet", "note")
SENT_KEYS = tuple(f"{r}_sent_{to}_at" for r in flood.REPORTS for to in flood.RECIPIENTS)

#: The name each record value has in a list of changes, and its unit.
WORDS = {
    "facility_name": ("facility name", ""),
    "county": ("county", ""),
    "ended_at": ("diversion ended", ""),
    "notice_agency": ("agency identifying risk of flooding", ""),
    "flood_threshold": ("flood threshold or indicator", ""),
    "notice_method": ("how and where the flood notice was given", ""),
    "notice_link": ("link to the flood notice", ""),
    "max_inundated_acres": ("maximum area under water", "acres"),
    "gsas": ("GSAs", ""),
    "no_applicable_gsa": ("no GSA applies", ""),
    "recharge_site": ("recharge site", ""),
    "notes": ("notes", ""),
}
POINT_WORDS = {
    "name": ("name", ""),
    "location": ("location", ""),
    "point_of_diversion": ("point of diversion", ""),
}
PARCEL_WORDS = {"apn": ("APN", ""), "parcel": ("parcel in OpenH2O", "")}
ESTIMATE_WORDS = {"acre_feet": ("acre-feet", ""), "note": ("note", "")}

POSITIVE_LONGITUDE = (
    "This longitude is positive, and longitudes west of 0 degrees are negative. The sheet "
    "prints the value as saved, so correct it on the record's page if the minus sign is missing."
)
AFTER_2029 = (
    "Section 1242.1 applies only to diversions begun before January 1, 2029. OpenH2O keeps "
    "this record and shows its due dates and sheets as for any other record."
)
NOTHING_UNDER_IT = " Its points, APNs and estimates were not saved."
VOIDED = "This flood recharge record was voided."
POINT_REMOVED = "This point was removed from the record in OpenH2O."
APN_REMOVED = "This APN was removed from the record in OpenH2O."
POINT_RENAMED = "A person renamed this point in OpenH2O to '{}'."
APN_RENAMED = "A person changed this APN in OpenH2O to '{}'."
RECORD_RENAMED = (
    "A person changed the diverter, waterbody or start time of this record in OpenH2O. "
    "It now reads: {}. If this is another diversion, add it on the Flood Diversions page."
)
POINT_SHARED = (
    "The point now named '{}' once had this name, and another row of the file is matched "
    "to it. If this is another point, add it on the record's page."
)
APN_SHARED = (
    "The APN now written '{}' was once written this way, and another row of the file is "
    "matched to it. If this is another parcel, add it on the record's page."
)
RECORD_SHARED = (
    "The record that now reads {} once had this diverter, waterbody and start time, and "
    "another record of the file is matched to it. If this is another diversion, add it on "
    "the Flood Diversions page."
)
OVERLAPS = (
    "The record on file {} has the same diverter and waterbody, and its dates overlap "
    "the dates of this one. The start time in the file differs, so check that the two are "
    "not one diversion."
)
GSA_BOTH = "The file gives GSAs and also gives no_applicable_gsa as true. Give one of the two."
UNSAVABLE = "{} holds a character that cannot be saved."
KEY_TWICE = 'The file gives the key "{}" twice in one object. Give each key once.'
NO_RECORDS = "The file does not hold a flood recharge record."
NOT_RECORDS = "The file must hold one record, a list of records or an object with a records list."


# -- reading the file ------------------------------------------------------------------


def _printable(value):
    """``value`` as text that can be printed and saved, whatever the file holds."""
    return str(value).encode("utf-8", "backslashreplace").decode().replace("\x00", "\\x00")


def _composed(value):
    """Text in its composed form, so one spelling compares equal however it was typed."""
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def _fold(name):
    """A name as it is matched: composed, single spaced, capital letters aside."""
    return " ".join(_composed(name).split()).casefold()


class _Unreadable(str):
    """A number too large to read. Neither text nor a number where one is wanted."""


def _read_number(text):
    try:
        return Decimal(text)
    except InvalidOperation:
        return _Unreadable(text)


def _once_each(pairs):
    found = dict(pairs)
    if len(found) < len(pairs):
        key = next(k for k, n in Counter(k for k, _ in pairs).items() if n > 1)
        raise ValueError(KEY_TWICE.format(_printable(key)))
    return found


def read_file(text: str):
    """``(records, keys beside "records")``. Raises ValueError with a sentence."""
    try:
        # A figure is read as written; NaN and Infinity become Decimals that are refused.
        data = json.loads(
            text, parse_float=_read_number, parse_int=_read_number,
            parse_constant=Decimal, object_pairs_hook=_once_each,
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"OpenH2O cannot read the file as JSON: {exc}") from None
    extra = []
    if isinstance(data, dict) and "records" in data:
        extra = [key for key in data if key != "records"]
        data = data["records"]
    elif isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError(NOT_RECORDS)
    if not data:
        raise ValueError(NO_RECORDS)
    return data, extra


def _text(item, key, refuse):
    value = item.get(key)
    if value is None:
        return ""
    if not isinstance(value, str) or isinstance(value, _Unreadable):
        refuse.append(f"{key} must be text.")
        return ""
    if "\x00" in value or _printable(value) != value:
        refuse.append(UNSAVABLE.format(key))
        return ""
    return cell(value.replace("\r\n", "\n"))


def _number(item, key, refuse):
    """A finite Decimal, or None for a value not given."""
    value = item.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    number = None
    # Decimal reads "1_000" as a thousand; a file's number has no underscore.
    if isinstance(value, (Decimal, str)) and not isinstance(value, _Unreadable) \
            and "_" not in str(value):
        try:
            number = Decimal(value)
        except InvalidOperation:
            pass
    if number is None or not number.is_finite():
        shown = json.dumps(value) if isinstance(value, bool) else value
        refuse.append(f"{key} '{_printable(shown)}' is not a number.")
        return None
    return number


def _offset(moment):
    text = moment.strftime("%z")
    return f"{text[:3]}:{text[3:5]}"


_DATE_MARGIN = dt.timedelta(days=60)


def _moment(item, key, refuse):
    """An aware time cut to the minute, or None."""
    value = item.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    shown = _printable(value)
    wrong = f"{key} '{shown}' is not a date and time. Write it such as 2026-01-03T19:53."
    if not isinstance(value, str) or shown != value:
        refuse.append(wrong)
        return None
    text = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        refuse.append(f"{key} '{text}' has no time of day. Write it such as {text}T19:53.")
        return None
    if not re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", text):
        refuse.append(wrong)
        return None
    try:
        moment = dt.datetime.fromisoformat(text)
        if moment.tzinfo is None:
            zone = timezone.get_default_timezone()
            early, late = (moment.replace(tzinfo=zone, fold=fold) for fold in (0, 1))
            if early.utcoffset() != late.utcoffset():
                refuse.append(
                    f"{key} '{text}' is skipped or repeated by the daylight saving change. "
                    f"Add the offset, {_offset(early)} or {_offset(late)}."
                )
                return None
            moment = early
        moment = moment.astimezone(dt.timezone.utc).replace(second=0, microsecond=0)
        # The due dates and the pages count days on either side, so both must exist.
        for margin in (-_DATE_MARGIN, _DATE_MARGIN):
            timezone.localtime(moment + margin)
        return moment
    except (ValueError, OverflowError):
        refuse.append(wrong)
        return None


def _rounded(model, name, number, word, refuse):
    if number is None:
        return None
    try:
        return as_stored(model, name, number, word)
    except ValueError as exc:
        refuse.append(str(exc))
        return None


@dataclass
class Part:
    """One point, APN or estimate of a record in the file."""

    values: dict
    label: str
    refuse: list = field(default_factory=list)
    #: A point that gives no name, and so takes its point of diversion's.
    named_by_pod: bool = False

    @property
    def same(self):
        return _composed(repr(sorted(self.values.items())))


@dataclass
class Incoming:
    """One record of the file, read."""

    line: int
    label: str
    values: dict
    refuse: list
    points: list = field(default_factory=list)
    parcels: list = field(default_factory=list)
    estimates: list = field(default_factory=list)
    #: A list that is not a list: its sentence.
    bad_lists: list = field(default_factory=list)
    unread: list = field(default_factory=list)
    #: Whether an estimate row's date cannot be read, so none can be called missing.
    undated: bool = False

    @property
    def key(self):
        return (
            _fold(self.values["diverter_name"]), _fold(self.values["waterbody"]),
            self.values["started_at"],
        )

    @property
    def nothing_under_it(self):
        """The sentence that follows a reason when the record has parts, else ""."""
        parts = self.points or self.parcels or self.estimates or self.bad_lists
        return NOTHING_UNDER_IT if parts else ""

    @property
    def same(self):
        return _composed(repr((
            sorted(self.values.items()),
            [p.same for p in self.points + self.parcels + self.estimates],
            self.bad_lists,
            sorted(self.unread),
        )))


def _items(raw, key, incoming):
    value = raw.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        incoming.bad_lists.append(f"{key} must be a list.")
        return []
    return value


def _unread(item, known, incoming, prefix=""):
    incoming.unread.extend(_printable(f"{prefix}{key}") for key in item if key not in known)


def _read_point(item, incoming, position):
    if not isinstance(item, dict):
        return Part({}, f"{incoming.label}: point {position}",
                    ["Each item in points must be an object."])
    _unread(item, POINT_KEYS, incoming, "points.")
    refuse = []
    def coordinate(key):
        number = _number(item, key, refuse)
        return None if number is None else float(number)

    values = {
        "name": _text(item, "name", refuse),
        "latitude": coordinate("latitude"),
        "longitude": coordinate("longitude"),
        "point_of_diversion": _text(item, "point_of_diversion", refuse),
    }
    named_by_pod = not values["name"] and bool(values["point_of_diversion"])
    if named_by_pod:
        values["name"] = values["point_of_diversion"]
    elif not values["name"]:
        refuse.append("name is blank.")
    return Part(
        values, f"{incoming.label}: point {values['name'] or position}", refuse,
        named_by_pod=named_by_pod,
    )


def _read_parcel(item, incoming, position):
    if isinstance(item, str):
        item = {"apn": item}
    if not isinstance(item, dict):
        return Part({}, f"{incoming.label}: APN {position}",
                    ["Each item in parcels must be an APN as text or an object."])
    _unread(item, PARCEL_KEYS, incoming, "parcels.")
    refuse = []
    values = {"apn": _text(item, "apn", refuse), "parcel": _text(item, "parcel", refuse)}
    if not values["apn"] and not refuse:
        refuse.append("apn is blank.")
    return Part(values, f"{incoming.label}: APN {values['apn'] or position}", refuse)


def _read_estimate(item, incoming, position):
    if not isinstance(item, dict):
        incoming.undated = True
        return Part({}, f"{incoming.label}: estimate {position}",
                    ["Each item in estimates must be an object."])
    _unread(item, ESTIMATE_KEYS, incoming, "estimates.")
    refuse = []
    written = _text(item, "as_of", refuse)
    as_of = None
    if written:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", written):
                raise ValueError
            as_of = dt.date.fromisoformat(written)
        except ValueError:
            refuse.append(f"as_of '{written}' is not a date. Write it as YYYY-MM-DD.")
    elif not refuse:
        refuse.append("as_of is blank.")
    if as_of is None:
        incoming.undated = True
    number = _number(item, "acre_feet", refuse)
    if number is None and item.get("acre_feet") in (None, ""):
        refuse.append("acre_feet is blank.")
    values = {
        "as_of": as_of,
        "acre_feet": _rounded(FloodRechargeEstimate, "acre_feet", number, "acre_feet", refuse),
        "note": _text(item, "note", refuse),
    }
    return Part(values, f"{incoming.label}: estimate as of {as_of or written or position}", refuse)


def _record_label(diverter, waterbody, started_at):
    label = f"{diverter}, {waterbody}"
    if started_at:
        label += f", began {timezone.localtime(started_at):%Y-%m-%d %H:%M}"
    return label


def _read_record(raw, line):
    if not isinstance(raw, dict):
        return Incoming(line, f"Record {line}", {}, ["Each record must be an object."])
    refuse: list = []
    values = {key: _text(raw, key, refuse) for key in TEXT_KEYS}
    for key in ("diverter_name", "waterbody"):
        # A value that is not text has its sentence already.
        if not values[key] and not any(r.startswith(f"{key} ") for r in refuse):
            refuse.append(f"{key} is blank.")
    for key in ("started_at", "ended_at"):
        values[key] = _moment(raw, key, refuse)
    if raw.get("started_at") in (None, ""):
        refuse.append("started_at is blank.")
    values["max_inundated_acres"] = _rounded(
        FloodRechargeDiversion, "max_inundated_acres",
        _number(raw, "max_inundated_acres", refuse), "maximum area under water", refuse,
    )
    none_applies = raw.get("no_applicable_gsa")
    if none_applies not in (None, "") and not isinstance(none_applies, bool):
        refuse.append("no_applicable_gsa must be true or false.")
    values["no_applicable_gsa"] = none_applies if isinstance(none_applies, bool) else None
    values["recharge_site"] = _text(raw, "recharge_site", refuse)
    if values["no_applicable_gsa"] and values["gsas"]:
        refuse.append(GSA_BOTH)

    if values["diverter_name"] and values["waterbody"]:
        label = _record_label(
            values["diverter_name"], values["waterbody"], values["started_at"]
        )
    else:
        label = f"Record {line}"
    incoming = Incoming(line, label, values, refuse)
    _unread(raw, RECORD_KEYS, incoming)
    for key, read, found in (
        ("points", _read_point, incoming.points),
        ("parcels", _read_parcel, incoming.parcels),
        ("estimates", _read_estimate, incoming.estimates),
    ):
        for position, item in enumerate(_items(raw, key, incoming), 1):
            found.append(read(item, incoming, position))
    return incoming


def _unread_note(key):
    shown = _printable(key)
    note = f'OpenH2O does not read the key "{shown}" from this file, so its value was not saved.'
    if key in SENT_KEYS:
        note += " Enter sent times on the record's page."
    elif key == "files":
        note += " Add files on the record's page."
    return note


# -- what is on file -------------------------------------------------------------------


@dataclass
class Names:
    """The records on file that the file names, looked up together."""

    sites: dict
    pods: dict
    parcels: dict


def _by_name(queryset, attribute, wanted):
    """``{name as matched: [records]}`` for the names the file gives."""
    found: dict = {}
    if wanted:
        for row in queryset.order_by("pk"):
            key = _fold(getattr(row, attribute))
            if key in wanted:
                found.setdefault(key, []).append(row)
    return found


def _names(incoming):
    sites = {_fold(i.values["recharge_site"]) for i in incoming if i.values.get("recharge_site")}
    pods = {
        _fold(p.values["point_of_diversion"])
        for i in incoming for p in i.points if p.values.get("point_of_diversion")
    }
    parcels = {
        p.values["parcel"] for i in incoming for p in i.parcels if p.values.get("parcel")
    }
    return Names(
        _by_name(RechargeSite.objects.all(), "name", sites),
        _by_name(PointOfDiversion.objects.all(), "name", pods),
        {
            p.parcel_number: p
            for p in Parcel.objects.current().filter(parcel_number__in=parcels)
        } if parcels else {},
    )


def _one_named(found, written, thing, refuse):
    """The one record on file of that name, or None with a sentence."""
    rows = found.get(_fold(written), [])
    if len(rows) == 1:
        return rows[0]
    if rows:
        refuse.append(f"More than one {thing} on file is named '{written}'.")
    else:
        refuse.append(
            f"No {thing} on file is named '{written}'. "
            f"Add the {thing} first, or correct the name in the file."
        )
    return None


def _key(diverter_name, waterbody, started_at):
    """A record's key, from a row on file or from a change history entry."""
    return (
        _fold(diverter_name), _fold(waterbody), started_at.replace(second=0, microsecond=0)
    )


def _on_file(incoming):
    """``{key: [records]}`` for the records that start in the file's span of time."""
    starts = [i.values["started_at"] for i in incoming]
    if not starts:
        return {}
    records = (
        FloodRechargeDiversion.objects.filter(
            started_at__gte=min(starts), started_at__lt=max(starts) + dt.timedelta(minutes=1)
        )
        .select_related("recharge_site")
        .prefetch_related(
            "points__point_of_diversion", "parcels__parcel", "estimates",
        )
        .order_by("pk")
    )
    found: dict = {}
    for record in records:
        key = _key(record.diverter_name, record.waterbody, record.started_at)
        found.setdefault(key, []).append(record)
    return found


def _once_keyed(keys):
    """``{key: [records]}`` for each of ``keys`` that a record held before a person changed it.

    The records as they now stand, those that count before voided ones.
    """
    if not keys:
        return {}
    starts = [key[2] for key in keys]
    states = past_states(
        FloodRechargeDiversion,
        {
            "started_at__gte": min(starts),
            "started_at__lt": max(starts) + dt.timedelta(minutes=1),
        },
        ("diverter_name", "waterbody", "started_at"),
    )
    records = FloodRechargeDiversion.objects.in_bulk(list(states))
    found: dict = {}
    for record in sorted(records.values(), key=lambda r: (r.is_struck, r.pk)):
        held = {
            _key(state["diverter_name"], state["waterbody"], state["started_at"])
            for state in states[record.pk]
        }
        for key in held & keys:
            found.setdefault(key, []).append(record)
    return found


def _overlapping(record, others):
    """The label of a record on file with this diverter and waterbody whose span meets
    ``record``'s, else "". A record with no end is still running; one that starts at
    the minute another ends does not meet it.
    """
    end = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
    mine = _key(record.diverter_name, record.waterbody, record.started_at)
    for other in others:
        theirs = _key(other.diverter_name, other.waterbody, other.started_at)
        if mine[:2] == theirs[:2] and mine[2] != theirs[2] \
                and record.started_at < (other.ended_at or end) \
                and other.started_at < (record.ended_at or end):
            return _record_label(other.diverter_name, other.waterbody, other.started_at)
    return ""


def _held_names(model, name, records):
    """``{record pk: {row pk: every value of name the row has held}}``, removed rows too."""
    if not records:
        return {}
    wanted = {record.pk for record in records}
    found: dict = {}
    states = past_states(model, {"diversion__in": wanted}, ("diversion", name))
    for pk, history in states.items():
        for state in history:
            if state["diversion"] in wanted:
                found.setdefault(state["diversion"], {}).setdefault(pk, set()).add(state[name])
    return found


def _changed_on_the_site(written, rows, held, fold, claimed):
    """What became of the name ``written`` when no current row holds it.

    ``(True, row)`` a row that once held it and is now called something else,
    ``claimed`` when another row of the file is matched to it; ``(True, None)``
    it was removed; ``(False, None)`` no row held it.
    """
    once = {pk for pk, names in held.items() if written in {fold(n) for n in names}}
    current = sorted((row for row in rows if row.pk in once), key=lambda r: r.pk in claimed)
    return bool(once), current[0] if current else None


def _problems(exc, words):
    """A ValidationError in one line, each message after the name of its value."""
    if not hasattr(exc, "error_dict"):
        return " ".join(exc.messages)
    parts = []
    for name, messages in exc.message_dict.items():
        word = words.get(name, (name.replace("_", " "), ""))[0]
        said = " ".join(messages)
        parts.append(said if name == "__all__" else f"{word[0].upper()}{word[1:]}: {said}")
    return " ".join(parts)


def _invalid(instance, words, exclude):
    """The sentence when the model refuses ``instance``, else ""."""
    try:
        instance.full_clean(exclude=exclude)
    except ValidationError as exc:
        return _problems(exc, words)
    return ""


def _changed_copy(record, values):
    candidate = copy.copy(record)
    for name, value in values.items():
        setattr(candidate, name, value)
    return candidate


# -- the record ------------------------------------------------------------------------

_RECORD_SKIP = ["recharge_site", "voided_by", "replaces"]


def _record_values(incoming, names, refuse):
    """The values the file gives, as the model holds them."""
    values = {
        key: value for key, value in incoming.values.items()
        if value not in ("", None) and key != "recharge_site"
    }
    written = incoming.values["recharge_site"]
    if written:
        site = _one_named(names.sites, written, "recharge site", refuse)
        if site is not None:
            values["recharge_site"] = site
    return values


def _new_record(values):
    record = FloodRechargeDiversion(**values)
    refused = _invalid(record, WORDS, _RECORD_SKIP)
    return record, refused


def _record_change(incoming, record, values):
    """``(change or None, the sentence that refuses the record)``."""
    old, new, sets = {}, {}, {}
    for name, value in values.items():
        if name in ("diverter_name", "waterbody", "started_at"):
            continue
        held = getattr(record, name)
        if name == "recharge_site":
            if record.recharge_site_id == value.pk:
                continue
            old[name], new[name], sets[name] = (held.name if held else ""), value.name, value
            continue
        if isinstance(held, str):
            held = held.replace("\r\n", "\n").strip()
        if name == "ended_at" and held is not None:
            held = held.replace(second=0, microsecond=0)
        if _composed(held) == _composed(value):
            continue
        sets[name] = value
        if name == "ended_at":
            old[name] = timezone.localtime(held).isoformat() if held else ""
            new[name] = timezone.localtime(value).isoformat()
        elif name == "no_applicable_gsa":
            old[name], new[name] = ("yes" if held else "no"), ("yes" if value else "no")
        else:
            old[name], new[name] = held, value
    # A record never says both that no GSA applies and which GSAs do.
    if values.get("no_applicable_gsa") and record.gsas:
        old["gsas"], new["gsas"], sets["gsas"] = record.gsas, "", ""
    elif values.get("gsas") and values.get("no_applicable_gsa") is None \
            and record.no_applicable_gsa:
        old["no_applicable_gsa"], new["no_applicable_gsa"] = "yes", "no"
        sets["no_applicable_gsa"] = False
    if not new:
        return None, ""
    refused = _invalid(_changed_copy(record, sets), WORDS, _RECORD_SKIP)
    if refused:
        return None, refused
    change = ListChange(
        [incoming.line], incoming.label, record, old, new, words=WORDS, values=sets
    )
    return change, ""


# -- points and APNs: the list rules ---------------------------------------------------


def _list_rows(parts, incoming, group, comparison):
    """The parts that go on, one for each name or APN."""
    rows = [
        ListRow(
            incoming.line, part.label, part.same, group(part) if not part.refuse else None,
            refuse=part.refuse, data=part,
        )
        for part in parts
    ]
    # Refused rows go to the list the command prints as not saved.
    for row in rows:
        if row.refuse:
            comparison.refuse_at_saving(entry([row.line], row.label, reason=" ".join(row.refuse)))
    return [r.data for r in one_row_a_record([r for r in rows if not r.refuse], comparison)]


def _location(values, held=None):
    """The point the file gives, taking a coordinate left out from ``held``."""
    latitude, longitude = values["latitude"], values["longitude"]
    if latitude is None and longitude is None:
        return None
    return Point(
        longitude if longitude is not None else held.x,
        latitude if latitude is not None else held.y,
        srid=4326,
    )


def _points(parts, incoming, record, held_names, names, comparison, new_rows):
    """Pair each point of the file with a point of the record, then compare them.

    By name first, then by what the change history says a point was called. A
    row that gives no name and finds neither takes the one point linked to its
    point of diversion. When another row of the file is matched to that point,
    both rows are unclear; so is the row when several points share the link.
    """
    on_record = list(record.points.all()) if record.pk else []
    pairs = []
    for part in _list_rows(parts, incoming, lambda p: _fold(p.values["name"]), comparison):
        refuse: list = []
        written = part.values["point_of_diversion"]
        pod = _one_named(names.pods, written, "point of diversion", refuse) if written else None
        name = _fold(part.values["name"])
        found = [p for p in on_record if _fold(p.name) == name]
        once = None if found else _changed_on_the_site(name, on_record, held_names, _fold, ())
        pairs.append((part, found, pod, refuse, once))
    named = {_fold(p.values["name"]) for p in parts if not p.refuse}
    claimed = {p.pk for p in on_record if _fold(p.name) in named}
    shared, contested = set(), set()
    for part, found, pod, refuse, once in pairs:
        if found or once[0] or not part.named_by_pod or pod is None:
            continue
        linked = [p for p in on_record if p.point_of_diversion_id == pod.pk]
        if len(linked) == 1:
            if linked[0].pk in claimed:
                shared.add(part.label)
                contested.add(linked[0].pk)
            else:
                found.append(linked[0])
                claimed.add(linked[0].pk)
        else:
            # Two or more could be it, which _point says; none leaves the row new.
            found.extend(linked)
    for part, found, pod, refuse, once in pairs:
        if part.label in shared or (len(found) == 1 and found[0].pk in contested):
            comparison.unclear.append(entry([incoming.line], part.label, reason=TWO_ROWS))
            continue
        if not found and once[0]:
            name = _fold(part.values["name"])
            _, now = _changed_on_the_site(name, on_record, held_names, _fold, claimed)
            if now is not None and now.pk in claimed:
                comparison.unclear.append(entry(
                    [incoming.line], part.label, reason=POINT_SHARED.format(now.name)
                ))
            else:
                reason = POINT_REMOVED if now is None else POINT_RENAMED.format(now.name)
                comparison.kept.append(entry([incoming.line], part.label, reason=reason))
            continue
        _point(part, incoming, found, pod, refuse, comparison, new_rows)


def _point(part, incoming, found, pod, refuse, comparison, new_rows):
    values = part.values
    if len(found) > 1:
        comparison.unclear.append(entry([incoming.line], part.label, reason=TWO_RECORDS))
        return
    exclude = ["diversion", "point_of_diversion"]
    held = found[0] if found else None
    # With neither coordinate, a new point stands where its point of diversion does.
    from_pod = (
        held is None and pod is not None
        and values["latitude"] is None and values["longitude"] is None
    )
    if held is None and not from_pod:
        for key in ("latitude", "longitude"):
            if values[key] is None:
                refuse.append(f"{key} is blank.")
    if refuse:
        comparison.refuse_at_saving(entry([incoming.line], part.label, reason=" ".join(refuse)))
        return
    location = (
        pod.location.clone() if from_pod
        else _location(values, held.location if held else None)
    )
    if held is None:
        name = pod.name if part.named_by_pod else values["name"]
        point = FloodRechargePoint(name=name, location=location, point_of_diversion=pod)
        refused = _invalid(point, POINT_WORDS, exclude)
        if refused:
            comparison.refuse_at_saving(entry([incoming.line], part.label, reason=refused))
            return
        new_rows.append((part, point))
        stands = location
    else:
        old, new, sets = {}, {}, {}
        if location is not None and metres_between(location, held.location) > SAME_PLACE_METRES:
            old["location"] = place_text(held.location)
            new["location"] = f"{location.y:.6f}, {location.x:.6f}"
            sets["location"] = location
        if pod is not None and held.point_of_diversion_id != pod.pk:
            before = held.point_of_diversion
            old["point_of_diversion"] = before.name if before else ""
            new["point_of_diversion"], sets["point_of_diversion"] = pod.name, pod
        if new:
            refused = _invalid(_changed_copy(held, sets), POINT_WORDS, exclude)
            if refused:
                comparison.refuse_at_saving(
                    entry([incoming.line], part.label, reason=refused)
                )
                return
            comparison.changed.append(ListChange(
                [incoming.line], part.label, held, old, new, words=POINT_WORDS, values=sets
            ))
        else:
            comparison.unchanged += 1
        stands = sets.get("location", held.location)
    # The longitude the point has, or would have once a listed change is accepted.
    if stands.x > 0:
        comparison.note([incoming.line], f"Point {values['name']}: {POSITIVE_LONGITUDE}")


def _parcel(part, incoming, record, held_names, claimed, names, comparison, new_rows):
    values = part.values
    refuse: list = []
    on_record = list(record.parcels.all()) if record.pk else []
    held = next((p for p in on_record if p.apn.strip() == values["apn"]), None)
    if held is None:
        once, now = _changed_on_the_site(
            values["apn"], on_record, held_names, str.strip, claimed
        )
        if now is not None and now.pk in claimed:
            comparison.unclear.append(entry(
                [incoming.line], part.label, reason=APN_SHARED.format(now.apn)
            ))
            return
        if once:
            reason = APN_REMOVED if now is None else APN_RENAMED.format(now.apn)
            comparison.kept.append(entry([incoming.line], part.label, reason=reason))
            return
    parcel = None
    if values["parcel"]:
        parcel = names.parcels.get(values["parcel"])
        if parcel is None:
            refuse.append(
                f"No parcel on file has the number '{values['parcel']}'. "
                "Add the parcel first, or correct the number in the file."
            )
    row = FloodRechargeParcel(apn=values["apn"], parcel=parcel)
    if not refuse and held is None:
        refused = _invalid(row, PARCEL_WORDS, ["diversion", "parcel"])
        if refused:
            refuse.append(refused)
    if refuse:
        comparison.refuse_at_saving(entry([incoming.line], part.label, reason=" ".join(refuse)))
    elif held is None:
        new_rows.append((part, row))
    elif parcel is not None and held.parcel_id != parcel.pk:
        before = held.parcel.parcel_number if held.parcel else ""
        comparison.changed.append(ListChange(
            [incoming.line], part.label, held, {"parcel": before},
            {"parcel": parcel.parcel_number}, words=PARCEL_WORDS, values={"parcel": parcel},
        ))
    else:
        comparison.unchanged += 1


# -- estimates: the figure rules -------------------------------------------------------


def _figures(values):
    return {"acre_feet": values["acre_feet"], **({"note": values["note"]} if values["note"] else {})}


def _same_figures(record, figures):
    return all(_composed(getattr(record, n)) == _composed(v) for n, v in figures.items())


def _shown(name, value):
    return f"{plain(value)} AF" if name == "acre_feet" else f"note {value or 'none'}"


@dataclass(eq=False)
class EstimateChange(Change):
    """A revised estimate, printed with its unit."""

    def differing(self):
        return [n for n in self.new if _composed(self.new[n]) != _composed(self.old.get(n))]

    @property
    def old_text(self):
        return ", ".join(_shown(n, self.old[n]) for n in self.differing())

    @property
    def new_text(self):
        return ", ".join(_shown(n, self.new[n]) for n in self.differing())

    def reason_for(self, file_name):
        return fitted_reason(file_name, [
            f"{_shown(n, self.old[n])} became {_shown(n, self.new[n])}" for n in self.differing()
        ])

    def as_entry(self):
        return {**super().as_entry(), "old_text": self.old_text, "new_text": self.new_text}


def _estimate_entry(rows, label, record, figures, reason=None):
    """A kept or missing estimate: the record's figures beside the file's."""
    old = {name: getattr(record, name) for name in figures or ["acre_feet"]} if record else {}
    new = figures or {}
    # Beside each other, only the values that differ are printed.
    differ = [n for n in new if n in old and _composed(old[n]) != _composed(new[n])]
    words = {
        f"{side}_text": ", ".join(
            _shown(n, v) for n, v in values.items() if not differ or n in differ
        )
        for side, values in (("old", old), ("new", new)) if values
    }
    return entry(rows, label, old, new, reason, **words)


def _parcels(parts, incoming, record, held_names, names, comparison, new_rows):
    named = {p.values["apn"] for p in parts if not p.refuse}
    claimed = {
        p.pk for p in (record.parcels.all() if record.pk else []) if p.apn.strip() in named
    }
    for part in _list_rows(parts, incoming, lambda p: p.values["apn"], comparison):
        _parcel(part, incoming, record, held_names, claimed, names, comparison, new_rows)


def _estimates(incoming, record, comparison, new_rows):
    held = list(record.estimates.all()) if record.pk else []
    current = [e for e in held if not e.is_struck]
    successors = {e.replaces_id: e for e in held if e.replaces_id}
    counting = {e.pk for e in current}

    rows: dict = {}
    for part in incoming.estimates:
        if part.refuse:
            comparison.refuse_at_saving(
                entry([incoming.line], part.label, reason=" ".join(part.refuse))
            )
            continue
        rows.setdefault(part.values["as_of"], []).append(part)

    matched: set = set()
    for as_of, parts in rows.items():
        if len({p.same for p in parts}) > 1:
            comparison.unclear.extend(
                entry([incoming.line], p.label, reason=TWO_ROWS) for p in parts
            )
            continue
        comparison.repeated += len(parts) - 1
        part = parts[0]
        figures = _figures(part.values)
        found = [e for e in current if e.as_of == as_of]
        matched.update(e.pk for e in found)
        if any(_same_figures(e, figures) for e in found):
            comparison.unchanged += 1
            continue
        one = found[-1] if found else None
        label, lines = part.label, [incoming.line]
        if len(found) > 1:
            comparison.unclear.append(entry(lines, label, reason=TWO_RECORDS))
            continue
        # A note is not a figure: a struck amount stays struck under any note.
        amount = figures["acre_feet"]
        if all(e.acre_feet != amount for e in found) and any(
            e.is_struck and e.as_of == as_of and e.acre_feet == amount for e in held
        ):
            comparison.kept.append(_estimate_entry(
                lines, label, one, figures,
                "A record with this figure was voided, replaced or edited in OpenH2O.",
            ))
            continue
        if one is None:
            ends = (
                moved_from(e, successors, counting)
                for e in held if e.as_of == as_of and e.replaced_at is not None
            )
            if any(end is not None and end.as_of != as_of for end in ends):
                comparison.kept.append(_estimate_entry(
                    lines, label, one, figures,
                    "A person moved this record in OpenH2O; saving it would count the water twice.",
                ))
                continue
        elif corrected_by_a_person(one):
            comparison.kept.append(_estimate_entry(
                lines, label, one, figures, "A person corrected this record in OpenH2O.",
            ))
            continue
        row = FloodRechargeEstimate(
            as_of=as_of, acre_feet=part.values["acre_feet"], note=part.values["note"]
        )
        if one is not None:
            row.note = part.values["note"] or one.note
        refused = _invalid(row, ESTIMATE_WORDS, ["diversion", "voided_by", "replaces"])
        if refused:
            comparison.refuse_at_saving(entry(lines, label, reason=refused))
        elif one is None:
            new_rows.append((part, row))
        else:
            old = {name: getattr(one, name) for name in figures}
            comparison.changed.append(EstimateChange(lines, label, one, old, figures))

    dates = [p.values["as_of"] for p in incoming.estimates if p.values.get("as_of")]
    if dates and not incoming.undated:
        named = set(dates)
        comparison.missing.extend(
            _estimate_entry([], f"{incoming.label}: estimate as of {e.as_of}", e, None)
            for e in current
            if e.pk not in matched and e.as_of not in named and min(dates) <= e.as_of <= max(dates)
        )


# -- the import ------------------------------------------------------------------------


def _save_new(row, part, record, incoming, comparison):
    row.diversion = record
    try:
        with transaction.atomic():
            row.save()
    except DatabaseError as exc:
        comparison.refuse_at_saving(entry(
            [incoming.line], part.label,
            reason=f"The database refused this record. Details: {type(exc).__name__}: {exc}",
        ))
        return False
    comparison.new += 1
    return True


def import_flood_records(records, extra_keys, *, file_name, accept_changes, user=None):
    """Compare the file's records with those on file, save what is new and what was accepted.

    Returns ``(comparison, made, same)``: ``made`` and ``same`` count records,
    points, APNs and estimates by kind. The caller owns the transaction.
    """
    comparison = Comparison(
        "flood_recharge", file_name, dry_run=False, accept_changes=accept_changes, lists=True
    )
    made = {"records": 0, "points": 0, "parcels": 0, "estimates": 0}
    same = dict(made)
    for key in extra_keys:
        comparison.note([], _unread_note(key))

    incoming = [_read_record(raw, line) for line, raw in enumerate(records, 1)]
    rows = []
    for one in incoming:
        for key in dict.fromkeys(one.unread):
            comparison.note([one.line], _unread_note(key))
        if one.refuse:
            reason = " ".join(one.refuse) + one.nothing_under_it
            comparison.refuse_at_saving(entry([one.line], one.label, reason=reason))
            continue
        rows.append(ListRow(one.line, one.label, one.same, one.key, data=one))
    going = [row.data for row in one_row_a_record(rows, comparison)]
    names = _names(going)
    on_file = _on_file(going)
    once = _once_keyed({one.key for one in going if one.key not in on_file})
    # The keys the file gives: a record on file that holds one is matched by it.
    given = {one.key for one in going}
    created = []  # (line, record) for each new record, checked for overlaps at the end
    # What each point and APN of the records being compared has been called.
    compared = [
        record for one in going for record in on_file.get(one.key, []) if not record.is_struck
    ]
    point_names = _held_names(FloodRechargePoint, "name", compared)
    apns = _held_names(FloodRechargeParcel, "apn", compared)

    for one in going:
        found = on_file.get(one.key, [])
        current = [r for r in found if not r.is_struck]
        if len(current) > 1:
            comparison.unclear.append(entry([one.line], one.label, reason=TWO_RECORDS))
            continue
        if found and not current:
            comparison.kept.append(entry(
                [one.line], one.label, reason=VOIDED + one.nothing_under_it
            ))
            continue
        if not found and one.key in once:
            # Kept, unless every record that held this key is matched by another row.
            free = [
                r for r in once[one.key]
                if r.is_struck or _key(r.diverter_name, r.waterbody, r.started_at) not in given
            ]
            now = (free or once[one.key])[0]
            label = _record_label(now.diverter_name, now.waterbody, now.started_at)
            reason = (RECORD_RENAMED if free else RECORD_SHARED).format(label)
            if now.is_struck:
                reason += f" {VOIDED}"
            (comparison.kept if free else comparison.unclear).append(entry(
                [one.line], one.label, reason=reason + one.nothing_under_it
            ))
            continue
        refuse: list = []
        values = _record_values(one, names, refuse)
        record = current[0] if current else None
        change, refused = None, ""
        if not refuse:
            if record is None:
                record, refused = _new_record(values)
            else:
                change, refused = _record_change(one, record, values)
        if refused:
            refuse.append(refused)
        if refuse:
            reason = " ".join(refuse) + one.nothing_under_it
            comparison.refuse_at_saving(entry([one.line], one.label, reason=reason))
            continue

        for sentence in one.bad_lists:
            comparison.refuse_at_saving(entry([one.line], one.label, reason=sentence))

        is_new = record.pk is None
        points: list = []
        parcels: list = []
        estimates: list = []
        before = comparison.unchanged
        _points(
            one.points, one, record, point_names.get(record.pk, {}), names, comparison, points
        )
        same["points"] += comparison.unchanged - before
        before = comparison.unchanged
        _parcels(one.parcels, one, record, apns.get(record.pk, {}), names, comparison, parcels)
        same["parcels"] += comparison.unchanged - before
        before = comparison.unchanged
        _estimates(one, record, comparison, estimates)
        same["estimates"] += comparison.unchanged - before

        if is_new:
            try:
                with transaction.atomic():
                    record.save()
            except DatabaseError as exc:
                comparison.refuse_at_saving(entry(
                    [one.line], one.label,
                    reason="The database refused this record. Details: "
                    f"{type(exc).__name__}: {exc}{NOTHING_UNDER_IT}",
                ))
                continue
            comparison.new += 1
            made["records"] += 1
            created.append((one.line, record))
        elif change is not None:
            comparison.changed.append(change)
        else:
            comparison.unchanged += 1
            same["records"] += 1
        for kind, new_rows in (
            ("points", points), ("parcels", parcels), ("estimates", estimates)
        ):
            for part, row in new_rows:
                made[kind] += _save_new(row, part, record, one, comparison)

        if not flood.applies_before_2029(record.started_at):
            comparison.note([one.line], AFTER_2029)

    apply_changes(comparison, user=user)
    if created:
        # Read after the changes, so an accepted end counts.
        standing = list(FloodRechargeDiversion.objects.current().exclude(
            pk__in=[record.pk for _, record in created]
        ))
        for line, record in created:
            overlap = _overlapping(record, standing)
            if overlap:
                comparison.note([line], OVERLAPS.format(overlap))
    return comparison, made, same

#: One and many of each kind the import counts.
KIND_WORDS = {
    "records": ("flood recharge record", "flood recharge records"),
    "points": ("point", "points"),
    "parcels": ("APN", "APNs"),
    "estimates": ("estimate", "estimates"),
}
