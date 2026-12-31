# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which well on file a row of a file is, and what the file says differently.

``import_wells``, the Import screen and ``import_infrastructure`` all call this,
so a well file goes the same way through either door.

A row is the well with its Local registration ID, else with its WCR number,
else with its name, capital letters aside. A row that names none of the three is
the well within a metre of its location.
"""
import math
from dataclasses import dataclass, field
from typing import Any

from core.import_compare import (
    TWO_RECORDS,
    ListChange,
    ListRow,
    as_stored,
    entry,
    one_row_a_record,
)
from wells.models import MEASUREMENT_METHOD_CHOICES, PUMP_TYPE_CHOICES, Well

#: Each field a file can carry: the name a person knows it by and its unit.
WORDS = {
    "name": ("name", ""),
    "well_registration_id": ("Local registration ID", ""),
    "wcr_number": ("WCR number", ""),
    "state_well_number": ("state well number", ""),
    "owner_name": ("owner", ""),
    "well_type": ("well type", ""),
    "depth_ft": ("depth", "ft"),
    "casing_diameter_in": ("casing diameter", "in"),
    "casing_material": ("casing material", ""),
    "screen_top_ft": ("screen top", "ft"),
    "screen_bottom_ft": ("screen bottom", "ft"),
    "capacity_gpm": ("capacity", "gpm"),
    "tested_yield_gpm": ("tested yield", "gpm"),
    "pump_type": ("pump type", ""),
    "year_pumping_began": ("year pumping began", ""),
    "measurement_method": ("measurement method", ""),
    "location": ("location", ""),
}

_CHOICE_WORDS = {
    "pump_type": dict(PUMP_TYPE_CHOICES),
    "measurement_method": dict(MEASUREMENT_METHOD_CHOICES),
}

#: A location within this distance of the one on file is the same location.
SAME_PLACE_METRES = 1.0


@dataclass
class WellRow:
    """One row of a well file.

    ``values`` holds only what the row gives. ``well_type`` is a WellType, and
    ``name`` is there only when the file gives one. ``refuse`` sentences stop the
    row; ``new_refuse`` ones stop it only when no well on file is its well.
    """

    line: int
    values: dict[str, Any]
    location: Any = None
    refuse: list[str] = field(default_factory=list)
    new_refuse: list[str] = field(default_factory=list)
    #: The name came from the WCR number's column, so it is not the file's name
    #: for the well and is not compared with the name on file.
    name_is_default: bool = False
    #: Set by :func:`compare_wells`: a well on file is this row's well.
    found: bool = False

    @property
    def label(self) -> str:
        v = self.values
        return (
            v.get("name") or v.get("well_registration_id") or v.get("wcr_number")
            or f"Well on row {self.line}"
        )


def on_earth(point) -> bool:
    """Whether ``point`` is a place: finite numbers inside longitude and latitude."""
    return (
        point is not None and not point.empty
        and math.isfinite(point.x) and math.isfinite(point.y)
        and -180 <= point.x <= 180 and -90 <= point.y <= 90
    )


def metres_between(a, b) -> float:
    """The distance on the ground between two longitude and latitude points.

    Infinite when either is not a place, so a bad location on file is never near
    a row's and a row's own location reads as another one.
    """
    if not (on_earth(a) and on_earth(b)):
        return math.inf
    lon1, lat1, lon2, lat2 = map(math.radians, (a.x, a.y, b.x, b.y))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_008.8 * math.asin(math.sqrt(h))


def place_text(point) -> str:
    if not on_earth(point):
        return "no location"
    return f"{point.y:.6f}, {point.x:.6f}"


class _OnFile:
    """Every well on file, looked up by each thing a row can name it by."""

    def __init__(self, with_places: bool):
        self.by_id, self.by_wcr, self.by_name, self.by_cell = {}, {}, {}, {}
        for well in Well.objects.select_related("well_type").order_by("pk"):
            if well.well_registration_id:
                self.by_id[well.well_registration_id] = well
            if well.wcr_number:
                self.by_wcr.setdefault(well.wcr_number, []).append(well)
            self.by_name.setdefault(well.name.casefold(), []).append(well)
            if with_places and on_earth(well.location):
                self.by_cell.setdefault(_cell(well.location), []).append((well.location, well))

    def near(self, point):
        return _near(self.by_cell, point)


def _cell(point):
    """A square about a metre tall, to find the wells near a point."""
    return math.floor(point.x * 1e5), math.floor(point.y * 1e5)


def _near(by_cell, point):
    """What is within a metre of ``point``, from ``{cell: [(its point, it)]}``."""
    x, y = _cell(point)
    return [
        item
        for dx in range(-3, 4)
        for dy in (-1, 0, 1)
        for other, item in by_cell.get((x + dx, y + dy), [])
        if metres_between(point, other) <= SAME_PLACE_METRES
    ]


def _differs(row_values, well, name):
    """Whether the row gives a ``name`` that ``well`` has another value of."""
    held = getattr(well, name)
    return bool(row_values.get(name) and held and row_values[name] != held)


def _find(row: WellRow, on_file: _OnFile, comparison):
    """``(well or None, unclear reason, the field the well was found by)``."""
    v = row.values
    reg, wcr, name = (v.get(k) for k in ("well_registration_id", "wcr_number", "name"))
    if reg and reg in on_file.by_id:
        return on_file.by_id[reg], "", "well_registration_id"
    if wcr and on_file.by_wcr.get(wcr):
        found = on_file.by_wcr[wcr]
        if len(found) > 1:
            return None, TWO_RECORDS, ""
        if _differs(v, found[0], "well_registration_id"):
            return None, (
                f"The saved well with WCR number {wcr} has registration ID "
                f"{found[0].well_registration_id}, but this row gives {reg}."
            ), ""
        return found[0], "", "wcr_number"
    if name:
        named = on_file.by_name.get(name.casefold(), [])
        same = [
            well for well in named
            if not _differs(v, well, "well_registration_id")
            and not _differs(v, well, "wcr_number")
        ]
        if len(same) > 1:
            return None, TWO_RECORDS, ""
        if same:
            return same[0], "", "name"
        if named:
            other = named[0]
            held = (
                f"registration ID {other.well_registration_id}"
                if _differs(v, other, "well_registration_id")
                else f"WCR number {other.wcr_number}"
            )
            comparison.note(
                [row.line],
                f"This row has the same name as the saved well {other.name} but a different "
                f"number. The saved well has {held}, so OpenH2O treats this row as a different well.",
            )
        return None, "", ""
    if not reg and not wcr and row.location is not None:
        near = on_file.near(row.location)
        if len(near) > 1:
            return None, TWO_RECORDS, ""
        if near:
            return near[0], "", "location"
    return None, "", ""


def _stored(row: WellRow) -> dict[str, Any]:
    """The row's values as the columns would hold them; a refused one stops the row."""
    values = {}
    for name, value in row.values.items():
        if name == "well_type":
            values[name] = value
            continue
        try:
            values[name] = as_stored(Well, name, value, WORDS[name][0])
        except ValueError as exc:
            row.refuse.append(str(exc))
    return values


def _new_key(row: WellRow):
    v = row.values
    if v.get("well_registration_id"):
        return ("new", "id", v["well_registration_id"])
    if v.get("wcr_number"):
        return ("new", "wcr", v["wcr_number"])
    if v.get("name"):
        return ("new", "name", v["name"].casefold())
    return ("new", "row", row.line)


def _place_key(row: WellRow, places: dict):
    """The key shared by new rows that name no well and lie within a metre."""
    near = _near(places, row.location)
    key = near[0] if near else ("new", "place", row.line)
    places.setdefault(_cell(row.location), []).append((row.location, key))
    return key


def compare_wells(rows: list[WellRow], comparison) -> list[WellRow]:
    """Sort each row into ``comparison`` and return the rows that are new wells.

    A returned row's ``values`` are as the columns would hold them. The caller
    saves them and counts them in ``comparison.new``.
    """
    comparison.lists = True
    on_file = _OnFile(with_places=True)
    listed = []
    #: The names that new rows carry with a registration ID or WCR number.
    numbered = set()
    places: dict = {}
    for row in rows:
        row.values = _stored(row)
        if row.location is not None and not on_earth(row.location):
            row.refuse.append("The coordinates cannot be read.")
            row.location = None
            row.new_refuse = []
        well, unclear, found_by = _find(row, on_file, comparison)
        row.found = well is not None
        refuse = row.refuse + ([] if well or unclear else row.new_refuse)
        group = ("record", well.pk) if well else _new_key(row)
        place = row.location.coords if row.location is not None else None
        # Within a metre is the same place, so it does not tell rows apart.
        if found_by == "location":
            place = group
        elif group[:2] == ("new", "row") and place is not None and not refuse:
            group = place = _place_key(row, places)
        same = (
            tuple(sorted((k, str(getattr(v, "pk", v))) for k, v in row.values.items())),
            place,
        )
        listed.append(ListRow(
            line=row.line, label=row.label, same=same, group=group,
            record=well, refuse=refuse, unclear=unclear, data=(row, found_by),
        ))
        if well is None and not refuse and listed[-1].group[1] in ("id", "wcr"):
            numbered.add(row.values.get("name", "").casefold())
    _doubt_the_nameless(listed)
    for item in listed:
        if item.group[:2] == ("new", "name") and item.group[2] in numbered:
            item.unclear = (
                "This row has no number, but another row with the same name has one. The two "
                "may be the same well, so this row is not saved. Delete the row if it is the "
                "same well, or add its own number if it is a different one, and import the file "
                "again."
            )
    new = []
    for item in _one_well_an_id(one_row_a_record(listed, comparison), comparison):
        row, found_by = item.data
        if item.record is None:
            new.append(row)
        else:
            _compare(item.record, row, found_by, comparison)
    return new


def _doubt_the_nameless(listed) -> None:
    """A nameless row where another row names a well may be that same well.

    It is unclear on a first import and on every later one, so a file read twice
    says the same thing twice.
    """
    def nameless(item):
        v = item.data[0].values
        return not (v.get("name") or v.get("well_registration_id") or v.get("wcr_number"))

    named_places: dict = {}
    named_wells = set()
    for item in listed:
        row = item.data[0]
        if nameless(item) or item.refuse:
            continue
        if item.record is not None:
            named_wells.add(item.record.pk)
        elif row.location is not None:
            named_places.setdefault(_cell(row.location), []).append((row.location, item))
    for item in listed:
        row = item.data[0]
        if item.refuse or not nameless(item) or row.location is None:
            continue
        on_named = item.record is not None and item.record.pk in named_wells
        if on_named or (item.record is None and _near(named_places, row.location)):
            item.unclear = (
                "This row has no name or number and is at the same place as a named well in "
                "another row. The two may be the same well, so this row is not saved. "
                "Delete the row if it is the same well, or add its own name or number if it is a "
                "different one, and import the file again."
            )


def _one_well_an_id(items, comparison):
    """The rows that go on: two that give two wells one registration ID are unclear.

    A registration ID belongs to one well, so saving would refuse the second.
    """
    taking: dict = {}
    for item in items:
        reg = item.data[0].values.get("well_registration_id")
        if reg and (item.record is None or item.record.well_registration_id != reg):
            taking.setdefault(reg, []).append(item)
    clash = set()
    for reg, group in taking.items():
        if len(group) < 2:
            continue
        for item in group:
            clash.add(item.line)
            comparison.unclear.append(entry(
                [item.line], item.label,
                reason=f"Two or more rows of the file give the registration ID {reg}.",
            ))
    return [item for item in items if item.line not in clash]


def _compare(well, row: WellRow, found_by: str, comparison) -> None:
    old, new, values = {}, {}, {}
    for name, value in row.values.items():
        # A name matched capital letters aside is the name on file.
        if name == "name" and (found_by == "name" or row.name_is_default):
            continue
        held = getattr(well, name)
        if name == "well_type":
            if well.well_type_id == value.pk:
                continue
            old[name], new[name], values[name] = (held.name if held else ""), value.name, value
        elif held != value and not (held in (None, "") and value in (None, "")):
            words = _CHOICE_WORDS.get(name, {})
            old[name], new[name] = words.get(held, held), words.get(value, value)
            values[name] = value
    if row.location is not None and metres_between(row.location, well.location) > SAME_PLACE_METRES:
        old["location"] = place_text(well.location)
        new["location"] = place_text(row.location)
        values["location"] = row.location
    if not new:
        comparison.unchanged += 1
        return
    comparison.changed.append(ListChange(
        [row.line], well.name, well, old, new, words=WORDS, values=values
    ))
