# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a wells, points or recharge sites file says about records already on file.

Points of diversion, storage ponds and recharge sites are found by name, capital
letters aside. Wells are found by ``wells/well_compare.py``, the same way
``import_wells`` finds them. ``infrastructure.importer.import_infrastructure``
calls this for the Import screen and the command.

``surface`` and ``recharge`` can be left out of a site, so their models are
imported inside the functions that need them.
"""
from core.import_compare import (
    TWO_RECORDS,
    ListChange,
    ListRow,
    as_stored,
    entry,
    one_row_a_record,
)
from parcels.models import Parcel
from wells import well_compare

#: Each field's name and unit, as a list of changes and a history note say it.
WORDS = {
    "location": ("location", ""),
    "stream_name": ("stream name", ""),
    "local_name": ("local name", ""),
    "max_rate_cfs": ("max rate", "cfs"),
    "water_right_id": ("water right", ""),
    "site_type": ("site type", ""),
    "capacity_acre_feet": ("capacity per fill", "AF"),
    "operator": ("operator", ""),
}

_FIELDS = {
    "diversion": ("stream_name", "local_name", "max_rate_cfs"),
    "recharge_site": ("site_type", "capacity_acre_feet", "operator"),
    "storage": ("site_type", "capacity_acre_feet", "operator"),
}


def compare_results(results, infra_type, comparison, first_line, *, name_is_default=False):
    """Sort each validated row into ``comparison``; return the rows that are new.

    A row's ``errors`` become the reasons it is refused: a blank name or location
    is none when the row's record is on file. A row for a record on file has its
    ``warnings`` worded for a comparison.
    """
    lines = {r["index"] + first_line: r for r in results}
    if infra_type == "well":
        new = _compare_wells(results, comparison, first_line, name_is_default)
    else:
        new = _compare_named(results, infra_type, comparison, first_line)
    new_lines = {r["index"] + first_line for r in new}
    unpaired = {line for item in comparison.unclear for line in item["rows"]}
    for line, result in lines.items():
        if result["errors"] or line in unpaired:
            result["warnings"] = []
        elif line not in new_lines:
            result["warnings"] = _warnings_on_file(result)
        for warning in result["warnings"]:
            comparison.note([line], warning, page_lists_it=True)
    return new


def _warnings_on_file(result):
    """The notes of a row whose record is on file: nothing was imported from them."""
    found = [
        f"OpenH2O did not compare the {label}, because the file gives '{value}'."
        for label, value in result["bad_choices"]
    ]
    if result["unmatched_parcel"]:
        found.append(f"No use area on file has the parcel number {result['unmatched_parcel']}.")
    return found


def _compare_wells(results, comparison, first_line, name_is_default):
    rows, by_line = [], {}
    for result in results:
        data = result["data"]
        line = result["index"] + first_line
        values = {
            name: data[name] for name in well_compare.WORDS
            if name != "location" and data.get(name) not in (None, "")
        }
        row = well_compare.WellRow(
            line, values, data.get("location"),
            refuse=[e for e in result["errors"] if e not in result["blank_errors"]],
            new_refuse=list(result["blank_errors"]),
            name_is_default=name_is_default,
        )
        rows.append(row)
        by_line[line] = result
    new = well_compare.compare_wells(rows, comparison)
    refused = {line for item in comparison.refused for line in item["rows"]}
    for row in rows:
        reasons = row.refuse + ([] if row.found else row.new_refuse)
        by_line[row.line]["errors"] = list(dict.fromkeys(reasons)) if row.line in refused else []
    return [by_line[row.line] for row in new]


def _records_by_name(infra_type):
    if infra_type == "diversion":
        from surface.models import PointOfDiversion

        records = PointOfDiversion.objects.select_related("water_right").order_by("pk")
    else:
        from recharge.models import RechargeSite

        records = RechargeSite.objects.order_by("pk")
    found = {}
    for record in records:
        found.setdefault(record.name.casefold(), []).append(record)
    return records.model, found


def _stored(model, infra_type, result):
    """The row's values as the columns would hold them, and why it cannot be saved."""
    data = result["data"]
    values, refused = {}, []
    for name in ("name", *_FIELDS[infra_type]):
        value = data.get(name)
        if value in (None, "") or (name == "site_type" and not result["given_type"]):
            continue
        try:
            values[name] = as_stored(model, name, value, WORDS.get(name, (name,))[0])
        except ValueError as exc:
            refused.append(str(exc))
    for name in ("water_right_id", "_pod_parcel_id", "location"):
        if data.get(name) is not None:
            values[name] = data[name]
    return values, refused


def _compare_named(results, infra_type, comparison, first_line):
    model, records = _records_by_name(infra_type)
    listed = []
    for result in results:
        line = result["index"] + first_line
        name = result["data"]["name"]
        found = records.get(name.casefold(), []) if name else []
        values, refused = _stored(model, infra_type, result)
        errors = result["errors"]
        if len(found) == 1:
            errors = [e for e in errors if e not in result["blank_errors"]]
        result["errors"] = errors + refused
        listed.append(ListRow(
            line=line,
            label=name or f"Row {line}",
            same=tuple(sorted(
                (k, str(v.coords if k == "location" else v)) for k, v in values.items()
            )),
            group=("record", found[0].pk) if found else ("new", name.casefold()),
            record=found[0] if len(found) == 1 else None,
            refuse=result["errors"],
            unclear=TWO_RECORDS if len(found) > 1 else "",
            data=(result, values),
        ))
    new, on_file = [], []
    for row in one_row_a_record(listed, comparison):
        if row.record is None:
            new.append(row.data[0])
        else:
            on_file.append(row)
    if on_file:
        _compare_on_file(on_file, infra_type, comparison)
    return new


def _compare_on_file(rows, infra_type, comparison):
    links, numbers, rights = set(), {}, {}
    if infra_type == "diversion":
        from surface.models import PointOfDiversionParcel, WaterRight

        links = set(
            PointOfDiversionParcel.objects.filter(
                point_of_diversion_id__in=[row.record.pk for row in rows]
            ).values_list("point_of_diversion_id", "parcel_id")
        )
        numbers = dict(
            Parcel.objects.filter(
                pk__in={row.data[1].get("_pod_parcel_id") for row in rows} - {None}
            ).values_list("pk", "parcel_number")
        )
        rights = dict(
            WaterRight.objects.filter(
                pk__in={row.data[1].get("water_right_id") for row in rows} - {None}
            ).values_list("pk", "right_id")
        )
    for row in rows:
        record, values = row.record, row.data[1]
        old, new, to_set, kept = {}, {}, {}, False
        for name, value in values.items():
            if name == "name":
                continue
            if name == "_pod_parcel_id":
                if (record.pk, value) not in links:
                    kept = True
                    comparison.kept.append(entry(
                        [row.line], record.name,
                        reason=(
                            f"The file links use area {numbers[value]} to this diversion point, but "
                            "OpenH2O has no such link. A file cannot add it because the link "
                            "changes how water is divided. An administrator can add the link in the admin site."
                        ),
                    ))
            elif name == "location":
                if well_compare.metres_between(value, record.location) > (
                    well_compare.SAME_PLACE_METRES
                ):
                    old[name] = well_compare.place_text(record.location)
                    new[name] = well_compare.place_text(value)
                    to_set[name] = value
            elif name == "water_right_id":
                if record.water_right_id != value:
                    old[name] = record.water_right.right_id if record.water_right else ""
                    new[name], to_set[name] = rights[value], value
            elif getattr(record, name) != value:
                words = dict(record.SITE_TYPE_CHOICES) if name == "site_type" else {}
                old[name] = words.get(getattr(record, name), getattr(record, name))
                new[name], to_set[name] = words.get(value, value), value
        if new:
            comparison.changed.append(ListChange(
                [row.line], record.name, record, old, new, words=WORDS, values=to_set
            ))
        elif not kept:
            comparison.unchanged += 1
