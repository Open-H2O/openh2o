#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fail when a security fix exists that this repository does not have.

Three parts, each run on its own with ``--part``, all three when none is named:

``advisories``  every version pinned in ``requirements.lock`` is asked of OSV
                (api.osv.dev). An advisory with a fixed version that the lock
                lacks fails. An advisory with no fix yet is listed and passes.
``postgresql``  builds the database image through Docker Compose, asks it for its
                PostgreSQL version and compares that with the newest release of
                the same major version on postgresql.org. It fails when the image
                is behind. This part needs Docker.
``support``     the end of security support of the Django, PostgreSQL and Python
                versions this tree runs, from ``SUPPORT_ENDS`` below. It fails
                from 180 days before the date, and after it.

The 180-day warning is a failure because GitHub sends mail about a scheduled run
that fails and nobody opens one that passes. An entry in ``EXCEPTIONS`` can
accept the warning until a date, so the weekly run is green again for other
findings. Nothing accepts a date that has passed.

A source that cannot be reached, or answers with something this script cannot
read, fails the run and is named. Exit status: 0 passes, 1 fails.

    python3 scripts/security_check.py                    # all three parts
    python3 scripts/security_check.py --part advisories --part support
    python3 scripts/security_check.py --root /path/to/another/checkout

It needs ``packaging`` (pinned in ``requirements.lock``) and nothing else outside
the standard library. With uv:

    uv run --no-project --with packaging python scripts/security_check.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).resolve().parent.parent

OSV_QUERY_URL = "https://api.osv.dev/v1/query"
POSTGRESQL_VERSIONS_URL = "https://www.postgresql.org/versions.json"

#: A version with published advisories. OSV answers "nothing known" with an empty
#: object, so a clean lock and a source that has stopped answering look the same.
#: This one question must come back with at least one advisory.
CANARY = ("django", "3.0")

#: The last day of security support of each version, with the page that says so.
#: Django's and Python's pages name a month, so the date here is its last day.
#: Add a line when the tree moves to another version: a version with no line fails.
SUPPORT_ENDS = {
    ("Django", "5.2"): (date(2028, 4, 30), "https://www.djangoproject.com/download/"),
    ("PostgreSQL", "16"): (date(2028, 11, 9), "https://www.postgresql.org/support/versioning/"),
    ("Python", "3.12"): (date(2028, 10, 31), "https://devguide.python.org/versions/"),
}
WARNING_PERIOD = timedelta(days=180)

#: Findings knowingly accepted, until a date. Past that date a finding fails
#: again. Each entry is a dict:
#:     {"package": "pyjwt", "advisory": "CVE-2026-0000",
#:      "reason": "why it is accepted", "until": date(2027, 6, 30)}
#: To accept a 180-day support warning, name the product ("Django") as the
#: package and "support-ends" as the advisory.
EXCEPTIONS: tuple = ()

FAIL, NO_FIX, ACCEPTED, OK = "FAIL", "no fix yet", "accepted", "ok"

PIN = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;\\]+)")


class SourceError(Exception):
    """A source this check depends on could not be read."""

    def __init__(self, source: str, detail: str):
        super().__init__(f"{source}: {detail}")


def _name(package: str) -> str:
    return re.sub(r"[-_.]+", "-", package).lower()


def _read(root: Path, relative: str) -> str:
    try:
        return (root / relative).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise SourceError(relative, str(error)) from error


def _exception(package: str, ids: set, exceptions) -> dict | None:
    """The entry for this finding with the latest end date, ended or not."""
    matching = [e for e in exceptions if _name(e["package"]) == _name(package) and e["advisory"] in ids]
    return max(matching, key=lambda e: e["until"], default=None)


def fetch_json(url: str, payload: dict | None = None):
    """The JSON at ``url``; ``payload`` makes it a POST. Tried three times."""
    body = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        url, data=body, headers={"User-Agent": "openh2o-security-check", "Content-Type": "application/json"}
    )
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
                return json.loads(answer.read())
        except (OSError, ValueError) as error:
            if attempt == 3:
                raise SourceError(url, str(error)) from error
            time.sleep(5 * attempt)


# -- Advisories ---------------------------------------------------------------


def read_lock(root: Path) -> dict:
    """``{package: version}`` for every requirement line of ``requirements.lock``."""
    packages = {}
    for line in _read(root, "requirements.lock").splitlines():
        if not line.strip() or line[0] in " \t#-":
            continue
        pin = PIN.match(line)
        if not pin:
            raise SourceError("requirements.lock", f"cannot read the line {line!r}")
        packages[_name(pin.group(1))] = pin.group(2)
    if not packages:
        raise SourceError("requirements.lock", "no pinned package was read from it")
    return packages


def advisories_of(package: str, version: str, fetch) -> list:
    """Every OSV record about this version, over every page of the answer."""
    query = {"package": {"name": package, "ecosystem": "PyPI"}, "version": version}
    records, token = [], None
    while True:
        answer = fetch(OSV_QUERY_URL, {**query, "page_token": token} if token else query)
        # A version with nothing known answers {}; an error answers "code" and "message".
        if not isinstance(answer, dict) or set(answer) - {"vulns", "next_page_token"}:
            raise SourceError(OSV_QUERY_URL, f"unexpected answer about {package}: {str(answer)[:200]}")
        found = answer.get("vulns", [])
        if not isinstance(found, list) or not all(isinstance(r, dict) and r.get("id") for r in found):
            raise SourceError(OSV_QUERY_URL, f"unexpected list of advisories about {package}")
        records += found
        token = answer.get("next_page_token")
        if not token:
            return records


#: The order of two range events that name the same version.
_EVENT_ORDER = {"fixed": 0, "introduced": 1, "last_affected": 2}


def fixes_for(record: dict, package: str, version: str) -> tuple:
    """``(affected, closing, later)`` for one advisory and the locked version.

    ``closing`` holds the fixed versions that end a range the locked version is
    in, and ``later`` every fixed version above the locked one.
    """
    locked = Version(version)
    entries = [
        a for a in record["affected"]
        if a.get("package", {}).get("ecosystem") == "PyPI" and _name(a["package"].get("name", "")) == package
    ]
    if not entries:
        raise ValueError(f"{record['id']} does not say which versions of {package} it affects")
    affected, ranged, closing, later = False, False, set(), set()
    for entry in entries:
        affected = affected or version in entry.get("versions", [])
        for span in entry.get("ranges", []):
            if span.get("type") != "ECOSYSTEM":
                continue
            ranged = True
            events = [(Version(value), kind) for event in span["events"] for kind, value in event.items()
                      if kind in _EVENT_ORDER]
            start = None
            for at, kind in sorted(events, key=lambda e: (e[0], _EVENT_ORDER[e[1]])):
                if kind == "introduced":
                    start = at
                    continue
                inside = start is not None and start <= locked and (locked < at if kind == "fixed" else locked <= at)
                affected = affected or inside
                if kind == "fixed" and at > locked:
                    later.add(at)
                    if inside:
                        closing.add(at)
                start = None
            affected = affected or (start is not None and start <= locked)
    # A record with no range of versions (commits only) is taken at OSV's word.
    return affected or not ranged, closing, later


def _same_flaw(records: list) -> list:
    """The records grouped so that ids and aliases of one flaw are counted once."""
    groups = []
    for record in records:
        ids = {record["id"], *record.get("aliases", [])}
        members = [record]
        for group in [g for g in groups if g[0] & ids]:
            groups.remove(group)
            ids |= group[0]
            members += group[1]
        groups.append((ids, members))
    return groups


def check_advisories(packages: dict, today: date, fetch, exceptions=EXCEPTIONS) -> list:
    """``[(status, text), ...]`` for every advisory that touches a locked version."""
    if not advisories_of(*CANARY, fetch):
        raise SourceError(OSV_QUERY_URL, f"it knows nothing about {CANARY[0]} {CANARY[1]}, which has advisories")
    findings = []
    for package, version in sorted(packages.items()):
        records = [r for r in advisories_of(package, version, fetch) if not r.get("withdrawn")]
        for ids, members in _same_flaw(records):
            affected, closing, later = False, set(), set()
            for record in members:
                try:
                    one = fixes_for(record, package, version)
                except (KeyError, TypeError, AttributeError, ValueError, InvalidVersion) as error:
                    raise SourceError(OSV_QUERY_URL, f"cannot read {record['id']} about {package}: {error}") from error
                if one[0]:
                    affected, closing, later = True, closing | one[1], later | one[2]
            if not affected:
                continue
            first, *others = sorted(ids, key=lambda i: (not i.startswith("GHSA"), i))
            label = f"{package} {version}: {first}" + (f" (also {', '.join(others)})" if others else "")
            if not closing and not later:
                findings.append((NO_FIX, label))
                continue
            label += f": fixed in {max(closing) if closing else min(later)}"
            accepted = _exception(package, ids, exceptions)
            if accepted and today <= accepted["until"]:
                findings.append((ACCEPTED, f"{label}. Accepted until {accepted['until']}: {accepted['reason']}"))
            else:
                ended = f". The exception ended {accepted['until']}" if accepted else ""
                findings.append((FAIL, label + ended))
    return findings


# -- PostgreSQL ---------------------------------------------------------------


def ask_database_image(root: Path) -> str:
    """The version the tree's ``db`` service reports, in a Compose project of its own.

    The project's name is new each run and it is removed afterwards, so a site
    running from the same folder is not touched.
    """
    project = f"openh2o-security-check-{os.getpid()}"

    def run(*arguments):
        try:
            done = subprocess.run(
                ["docker", *arguments], cwd=root, capture_output=True, text=True, timeout=1200
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SourceError("the database image", str(error)) from error
        if done.returncode:
            tail = "\n".join(done.stderr.strip().splitlines()[-15:])
            raise SourceError("the database image", f"docker {' '.join(arguments)} failed:\n{tail}")
        return done.stdout

    def compose(*arguments):
        return run("compose", "-p", project, *arguments)

    try:
        # A published image is pulled and a built one is built on the newest base,
        # so an old copy on this computer does not answer for the repository.
        compose("pull", "--ignore-buildable", "db")
        compose("build", "--pull", "db")
        said = compose("run", "--rm", "--no-deps", "-T", "--entrypoint", "postgres", "db", "--version")
    finally:
        try:
            compose("down", "--volumes")
            # The image built above, which "down" leaves behind. A published image has
            # another name, is not listed here and stays.
            if built := run("image", "ls", "--quiet", f"{project}-db").split():
                run("image", "rm", *built)
        except SourceError as error:
            print(f"  could not remove the temporary Compose project: {error}", file=sys.stderr)
    version = re.search(r"\(PostgreSQL\) (\d+\.\d+)", said)
    if not version:
        raise SourceError("the database image", f"no PostgreSQL version in {said!r}")
    return version.group(1)


def check_postgresql(reported: str, fetch) -> list:
    major = reported.split(".")[0]
    releases = fetch(POSTGRESQL_VERSIONS_URL)
    try:
        minor = next(r["latestMinor"] for r in releases if r["major"] == major)
        newest = f"{major}.{int(minor)}"
    except (StopIteration, KeyError, TypeError, ValueError) as error:
        raise SourceError(POSTGRESQL_VERSIONS_URL, f"no newest release of PostgreSQL {major} in it") from error
    text = f"PostgreSQL {reported} in the database image; the newest {major} release is {newest}"
    return [(FAIL if Version(reported) < Version(newest) else OK, text)]


# -- Support dates ------------------------------------------------------------


def series_in_use(root: Path) -> dict:
    """The Django, PostgreSQL and Python release series this tree runs."""
    django = read_lock(root).get("django", "")
    if (root / "docker/db/Dockerfile").exists():
        database, postgres = "docker/db/Dockerfile", r"^FROM postgres:(\d+)"
    else:
        database, postgres = "docker-compose.yml", r"^\s*image:\s*postg[\w/]*:(\d+)"
    found = {
        "Django": (re.match(r"\d+\.\d+", django), "requirements.lock"),
        "PostgreSQL": (re.search(postgres, _read(root, database), re.M), database),
        "Python": (re.search(r"^FROM python:(\d+\.\d+)", _read(root, "Dockerfile"), re.M), "Dockerfile"),
    }
    for product, (match, source) in found.items():
        if not match:
            raise SourceError(source, f"the {product} version was not found in it")
    return {product: match.group(match.lastindex or 0) for product, (match, _) in found.items()}


def check_support(series: dict, today: date, exceptions=EXCEPTIONS, table=SUPPORT_ENDS) -> list:
    findings = []
    for product, number in series.items():
        name = f"{product} {number}"
        if (product, number) not in table:
            findings.append((FAIL, f"{name}: add its end of support date to SUPPORT_ENDS"))
            continue
        end, page = table[product, number]
        text = f"{name}: support ends {end} ({page})"
        accepted = _exception(product, {"support-ends"}, exceptions)
        if today > end:
            findings.append((FAIL, f"{name}: support ended {end} ({page})"))
        elif today < end - WARNING_PERIOD:
            findings.append((OK, text))
        elif accepted and today <= accepted["until"]:
            findings.append((ACCEPTED, f"{text}. Accepted until {accepted['until']}: {accepted['reason']}"))
        else:
            findings.append((FAIL, f"{text}, {(end - today).days} days from today"))
    return findings


# -- The run ------------------------------------------------------------------

PARTS = ("advisories", "postgresql", "support")


def main(argv=None, fetch=fetch_json, database_version=None, today=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the checkout to check (default: this one)")
    parser.add_argument("--part", action="append", choices=PARTS, help="run this part; may be given more than once")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    today = today or date.today()
    database_version = database_version or ask_database_image
    failed = 0

    for part in args.part or PARTS:
        print(f"\n{part} ({today})", flush=True)
        try:
            if part == "advisories":
                packages = read_lock(root)
                findings = check_advisories(packages, today, fetch)
                print(f"  asked OSV about {len(packages)} packages in requirements.lock")
            elif part == "postgresql":
                findings = check_postgresql(database_version(root), fetch)
            else:
                findings = check_support(series_in_use(root), today)
        except SourceError as error:
            findings = [(FAIL, f"could not read {error}")]
        for status, text in findings:
            print(f"  {status}: {text}", flush=True)
        failed += sum(status == FAIL for status, _ in findings)

    print(f"\nFAILED: {failed} finding(s)" if failed else "\nPASSED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
