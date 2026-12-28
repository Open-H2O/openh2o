# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choose the demonstration's domestic wells from DWR's well completion reports.

Writes ``data/merced/domestic_wells.json``, which ``seed_merced_domestic_wells``
loads. This is the only part that needs the network, and no build step runs it.

**What never leaves this command.** The state's index carries street addresses,
parcel numbers, owners' own well names, permit numbers, driller names and free
remarks. :func:`select` builds each row from named columns, so none of those can
reach the file. A record placed by GPS can sit on a house, so only wells DWR
placed at the center of their one-mile section are taken.

**The rule**, for each well in the subbasin: a new domestic well, finished in
2000 or later, whose depth, screen and casing are all given and agree with each
other, with no later or undated destruction report for a domestic or
unknown-use well in its section. The newest such well of each section is taken.
"""
import json
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.gis.geos import GEOSGeometry, Point
from django.core.management.base import BaseCommand, CommandError

MERCED = Path(settings.BASE_DIR) / "data" / "merced"
OUTPUT = MERCED / "domestic_wells.json"
DATASET = "https://data.cnra.ca.gov/dataset/well-completion-reports"
API = "https://data.cnra.ca.gov/api/3/action/datastore_search"
RESOURCE = "8da7b93b-4e69-495d-9caa-335691a1896b"
PAGE = 10_000

EARLIEST = "2000-01-01"
CASING_INCHES = (4, 16)
DESTRUCTION = {"Destruction", "Drill and Destroy"}
MAY_BE_DOMESTIC = {"Domestic", "Unknown", None, ""}


def _number(value):
    """The cell as a number, or None when it is blank or is not one."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _plain(number):
    return int(number) if number == int(number) else number


def _day(record):
    return (record["DATEWORKENDED"] or "")[:10]


def _section(record):
    return (record["TOWNSHIP"], record["RANGE"], record["SECTION"])


def _usable(record, basin):
    if record["B118WELLUSE"] != "Domestic" or record["RECORDTYPE"] != "New":
        return False
    if (record["METHODOFDETERMINATIONLL"], record["LLACCURACY"]) != (
        "Derived from TRS", "Centroid of Section",
    ):
        return False
    if _day(record) < EARLIEST:
        return False
    depth = _number(record["TOTALCOMPLETEDDEPTH"])
    top = _number(record["TOPOFPERFORATEDINTERVAL"])
    bottom = _number(record["BOTTOMOFPERFORATEDINTERVAL"])
    casing = _number(record["CASINGDIAMETER"])
    if None in (depth, top, bottom, casing):
        return False
    if not (0 < top < bottom <= depth and CASING_INCHES[0] <= casing <= CASING_INCHES[1]):
        return False
    longitude, latitude = _number(record["DECIMALLONGITUDE"]), _number(record["DECIMALLATITUDE"])
    if longitude is None or latitude is None:
        return False
    return basin.contains(Point(longitude, latitude, srid=4326))


def select(records, basin):
    """The rows for the file, chosen from the state's records by the rule above."""
    records = list(records)
    destroyed = defaultdict(list)
    for record in records:
        if record["RECORDTYPE"] in DESTRUCTION and record["B118WELLUSE"] in MAY_BE_DOMESTIC:
            destroyed[_section(record)].append(_day(record))

    newest = {}
    for record in records:
        if not _usable(record, basin):
            continue
        section, day = _section(record), _day(record)
        if any(not ended or ended >= day for ended in destroyed[section]):
            continue
        held = newest.get(section)
        if held is None or (day, record["WCRNUMBER"]) > (_day(held), held["WCRNUMBER"]):
            newest[section] = record

    rows = []
    chosen = sorted(newest.values(), key=lambda record: record["WCRNUMBER"])
    for number, record in enumerate(chosen, start=1):
        row = {
            "registration_id": f"MER-DOM-{number:03d}",
            "wcr_number": record["WCRNUMBER"],
            "completed": _day(record),
            "depth_ft": _plain(_number(record["TOTALCOMPLETEDDEPTH"])),
            "screen_top_ft": _plain(_number(record["TOPOFPERFORATEDINTERVAL"])),
            "screen_bottom_ft": _plain(_number(record["BOTTOMOFPERFORATEDINTERVAL"])),
            "casing_diameter_in": _plain(_number(record["CASINGDIAMETER"])),
            "latitude": _number(record["DECIMALLATITUDE"]),
            "longitude": _number(record["DECIMALLONGITUDE"]),
        }
        tested = _number(record["WELLYIELD"])
        if tested and record["WELLYIELDUNITOFMEASURE"] == "GPM":
            row["tested_yield_gpm"] = _plain(tested)
        rows.append(row)
    return rows


def _fetch():
    records = []
    while True:
        query = urllib.parse.urlencode({
            "resource_id": RESOURCE,
            "filters": json.dumps({"COUNTYNAME": "Merced"}),
            "sort": "_id",
            "limit": PAGE,
            "offset": len(records),
        })
        with urllib.request.urlopen(f"{API}?{query}", timeout=120) as answer:  # noqa: S310
            result = json.load(answer)["result"]
        records += result["records"]
        if len(records) >= result["total"]:
            return records
        if not result["records"]:
            raise CommandError(
                f"DWR's index stopped at {len(records)} of {result['total']} records. "
                "Nothing was written."
            )


class Command(BaseCommand):
    help = (
        "Choose the demonstration's domestic wells from DWR's well completion reports and "
        "write data/merced/domestic_wells.json. Needs the network."
    )

    def handle(self, *args, **options):
        outline = json.loads((MERCED / "lower_merced_subbasin.geojson").read_text())
        basin = GEOSGeometry(json.dumps(outline["features"][0]["geometry"])).prepared
        records = _fetch()
        rows = select(records, basin)
        if not rows:
            raise CommandError("No record in DWR's index passed the rule. Nothing was written.")
        document = {
            "meta": {
                "publisher": "California Department of Water Resources (DWR)",
                "dataset": DATASET,
                "retrieved": date.today().isoformat(),
            },
            "wells": rows,
        }
        OUTPUT.write_text(json.dumps(document, indent=1) + "\n")
        self.stdout.write(self.style.SUCCESS(
            f"{len(rows)} domestic wells chosen from {len(records):,} Merced County records."
        ))
