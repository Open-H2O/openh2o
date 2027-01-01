# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly security check fails when a fix exists that the repository does not have.

``scripts/security_check.py`` asks OSV about every package in ``requirements.lock``,
compares the database image's PostgreSQL with the newest release of its major
version, and watches the end of support of Django, PostgreSQL and Python. Every
answer here is a saved one, cut down to the fields the script reads: nothing goes
to the network and Docker is never started.
"""

from __future__ import annotations

import importlib.util
import urllib.error
from datetime import date, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "security_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("security_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load()

TODAY = date(2027, 1, 1)


def _advisory(ident, package, events, aliases=(), **extra):
    return {
        "id": ident,
        "aliases": list(aliases),
        "affected": [{
            "package": {"name": package, "ecosystem": "PyPI"},
            "ranges": [{"type": "ECOSYSTEM", "events": events}],
        }],
        **extra,
    }


#: PyJWT 2.14.0 with a fix in 2.15.0, published twice under two ids.
FIXED = [
    _advisory("GHSA-aaaa", "PyJWT", [{"introduced": "0"}, {"fixed": "2.15.0"}], ["CVE-2026-1"]),
    _advisory("PYSEC-2026-9", "pyjwt", [{"introduced": "0"}, {"fixed": "2.15.0"}], ["CVE-2026-1"]),
]
#: Pillow's flaw as OSV recorded it on 2027-01-01: affected up to 13.0.0, nothing newer.
NO_FIX = _advisory(
    "GHSA-rr9w-vmjp-9cg9", "pillow", [{"introduced": "0"}, {"last_affected": "13.0.0"}],
    ["CVE-2026-137940"],
)
#: What OSV answers about the version the script uses to prove it is answering.
CANARY = [_advisory("GHSA-cccc", "django", [{"introduced": "3.0"}, {"fixed": "3.0.7"}])]


def _osv(answers):
    """A stand-in for OSV: ``answers`` maps a package name to its advisories."""

    def fetch(url, payload=None):
        name, version = payload["package"]["name"], payload["version"]
        if (name, version) == check.CANARY:
            return {"vulns": CANARY}
        found = answers.get(name, [])
        return {"vulns": found} if found else {}

    return fetch


def _run(packages, answers, exceptions=()):
    return check.check_advisories(packages, TODAY, _osv(answers), exceptions)


def _of(findings, status):
    return [text for found, text in findings if found == status]


# -- Advisories ---------------------------------------------------------------


def test_a_fix_the_lock_lacks_fails_once_however_many_ids_it_has():
    failed = _of(_run({"pyjwt": "2.14.0"}, {"pyjwt": FIXED}), check.FAIL)

    assert len(failed) == 1
    for part in ("pyjwt 2.14.0", "GHSA-aaaa", "PYSEC-2026-9", "CVE-2026-1", "2.15.0"):
        assert part in failed[0]


def test_a_fix_already_locked_passes_and_is_not_listed():
    findings = _run({"pyjwt": "2.15.1"}, {"pyjwt": FIXED})

    assert _of(findings, check.FAIL) == []
    assert _of(findings, check.NO_FIX) == []


def test_a_fix_on_the_locked_release_line_is_the_one_named():
    two_lines = _advisory("GHSA-dddd", "django", [
        {"introduced": "5.2"}, {"fixed": "5.2.21"}, {"introduced": "6.0"}, {"fixed": "6.0.12"},
    ])

    (failed,) = _of(_run({"django": "5.2.20"}, {"django": [two_lines]}), check.FAIL)

    assert "5.2.21" in failed and "6.0.12" not in failed


def test_an_advisory_with_no_fix_is_listed_and_passes():
    findings = _run({"pillow": "13.0.0"}, {"pillow": [NO_FIX]})

    assert _of(findings, check.FAIL) == []
    (listed,) = _of(findings, check.NO_FIX)
    assert "CVE-2026-137940" in listed


def test_a_withdrawn_advisory_is_ignored():
    gone = [{**record, "withdrawn": "2026-12-01T00:00:00Z"} for record in FIXED]

    findings = _run({"pyjwt": "2.14.0"}, {"pyjwt": gone})

    assert _of(findings, check.FAIL) == []
    assert _of(findings, check.NO_FIX) == []


def _accepted(until):
    return ({"package": "PyJWT", "advisory": "CVE-2026-1", "reason": "planted", "until": until},)


def test_a_live_exception_passes_and_says_until_when():
    findings = _run({"pyjwt": "2.14.0"}, {"pyjwt": FIXED}, _accepted(TODAY))

    assert _of(findings, check.FAIL) == []
    (accepted,) = _of(findings, check.ACCEPTED)
    assert "planted" in accepted and "2027-01-01" in accepted


def test_an_exception_past_its_end_date_fails_again():
    findings = _run({"pyjwt": "2.14.0"}, {"pyjwt": FIXED}, _accepted(TODAY - timedelta(days=1)))

    assert len(_of(findings, check.FAIL)) == 1
    assert "2026-12-31" in _of(findings, check.FAIL)[0]


def test_an_exception_for_another_package_excuses_nothing():
    other = ({"package": "django", "advisory": "CVE-2026-1", "reason": "x", "until": TODAY},)

    assert len(_of(_run({"pyjwt": "2.14.0"}, {"pyjwt": FIXED}, other), check.FAIL)) == 1


def test_every_page_of_an_answer_is_read():
    def fetch(url, payload=None):
        if payload["package"]["name"] == "django":
            return {"vulns": CANARY}
        if "page_token" not in payload:
            return {"next_page_token": "two"}
        return {"vulns": FIXED}

    assert len(_of(check.check_advisories({"pyjwt": "2.14.0"}, TODAY, fetch, ()), check.FAIL)) == 1


def test_a_source_that_answers_nothing_about_a_known_flaw_is_not_believed():
    with pytest.raises(check.SourceError) as refused:
        check.check_advisories({"pyjwt": "2.15.1"}, TODAY, lambda url, payload=None: {}, ())

    assert "api.osv.dev" in str(refused.value)


@pytest.mark.parametrize("answer", [
    [], {"vulns": "none"}, {"vulns": [{"summary": "no id"}]}, {"vulns": [{"id": "GHSA-x"}]},
    {"code": 3, "message": "bad request"},
])
def test_a_malformed_answer_fails_and_names_the_source(answer):
    def fetch(url, payload=None):
        return {"vulns": CANARY} if payload["package"]["name"] == "django" else answer

    with pytest.raises(check.SourceError) as refused:
        check.check_advisories({"pyjwt": "2.14.0"}, TODAY, fetch, ())

    assert "api.osv.dev" in str(refused.value)


def test_an_unreachable_source_is_a_source_error(monkeypatch):
    def down(*args, **kwargs):
        raise urllib.error.URLError("planted outage")

    monkeypatch.setattr(check.urllib.request, "urlopen", down)
    monkeypatch.setattr(check.time, "sleep", lambda seconds: None)

    with pytest.raises(check.SourceError) as refused:
        check.fetch_json(check.POSTGRESQL_VERSIONS_URL)

    assert "postgresql.org" in str(refused.value) and "planted outage" in str(refused.value)


def test_an_answer_that_is_not_json_is_a_source_error(monkeypatch):
    class Page:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"<html>maintenance</html>"

    monkeypatch.setattr(check.urllib.request, "urlopen", lambda *a, **k: Page())
    monkeypatch.setattr(check.time, "sleep", lambda seconds: None)

    with pytest.raises(check.SourceError):
        check.fetch_json(check.POSTGRESQL_VERSIONS_URL)


# -- The lock -----------------------------------------------------------------


def _lock(tmp_path, text):
    (tmp_path / "requirements.lock").write_text(text)
    return tmp_path


def test_the_lock_is_read_with_its_markers_and_hashes(tmp_path):
    root = _lock(tmp_path, "# header\nDjango==5.2.20 \\\n    --hash=sha256:ab\n    # via x\n"
                           "cffi==2.1.1 ; platform_python_implementation != 'PyPy' \\\n")

    assert check.read_lock(root) == {"django": "5.2.20", "cffi": "2.1.1"}


@pytest.mark.parametrize("text", ["", "# only a comment\n", "django>=5.2\n"])
def test_a_lock_with_no_package_or_an_unread_line_fails(tmp_path, text):
    with pytest.raises(check.SourceError) as refused:
        check.read_lock(_lock(tmp_path, text))

    assert "requirements.lock" in str(refused.value)


# -- PostgreSQL ---------------------------------------------------------------


def _releases(minor, major="16"):
    return lambda url, payload=None: [{"major": "15", "latestMinor": "20"},
                                      {"major": major, "latestMinor": minor}]


def test_a_postgresql_behind_its_newest_release_fails():
    (finding,) = check.check_postgresql("16.4", _releases("16"))

    assert finding[0] == check.FAIL
    assert "16.4" in finding[1] and "16.16" in finding[1]


def test_the_newest_postgresql_passes():
    (finding,) = check.check_postgresql("16.16", _releases("16"))

    assert finding[0] == check.OK


def test_postgresql_versions_are_compared_as_numbers():
    # As text "16.9" sorts after "16.16".
    assert check.check_postgresql("16.9", _releases("16"))[0][0] == check.FAIL
    assert check.check_postgresql("16.16", _releases("9"))[0][0] == check.OK


@pytest.mark.parametrize("answer", [
    [], {}, [{"major": "15", "latestMinor": "20"}], [{"major": "16"}],
    [{"major": "16", "latestMinor": "soon"}],
])
def test_a_release_list_without_the_major_version_fails(answer):
    with pytest.raises(check.SourceError) as refused:
        check.check_postgresql("16.4", lambda url, payload=None: answer)

    assert "postgresql.org" in str(refused.value)


# -- Support dates ------------------------------------------------------------

ENDS = date(2028, 4, 30)
TABLE = {("Django", "5.2"): (ENDS, "https://www.djangoproject.com/download/")}


def _support(today, exceptions=(), series=None):
    return check.check_support(series or {"Django": "5.2"}, today, exceptions, TABLE)


def test_support_passes_181_days_before_it_ends():
    assert _support(ENDS - timedelta(days=181))[0][0] == check.OK


def test_support_fails_from_180_days_before_it_ends():
    status, text = _support(ENDS - timedelta(days=180))[0]

    assert status == check.FAIL
    assert "2028-04-30" in text and "180 days" in text


def test_the_180_day_warning_can_be_accepted_with_an_end_date():
    accepted = ({"package": "Django", "advisory": "support-ends", "reason": "upgrade planned",
                 "until": ENDS},)

    assert _support(ENDS - timedelta(days=30), accepted)[0][0] == check.ACCEPTED
    assert _support(ENDS, accepted)[0][0] == check.ACCEPTED


def test_an_ended_date_fails_whatever_was_accepted():
    accepted = ({"package": "Django", "advisory": "support-ends", "reason": "late",
                 "until": date(2030, 1, 1)},)

    status, text = _support(ENDS + timedelta(days=1), accepted)[0]

    assert status == check.FAIL
    assert "ended" in text


def test_a_version_in_use_with_no_date_in_the_table_fails():
    status, text = _support(TODAY, series={"Django": "6.0"})[0]

    assert status == check.FAIL
    assert "Django 6.0" in text


def test_the_table_covers_the_versions_this_repository_runs():
    series = check.series_in_use(SCRIPT.parent.parent)

    assert set(series) == {"Django", "PostgreSQL", "Python"}
    assert all((name, number) in check.SUPPORT_ENDS for name, number in series.items())
    assert all(url.startswith("https://") for _end, url in check.SUPPORT_ENDS.values())


def test_a_tree_that_names_a_published_database_image_is_read_too(tmp_path):
    root = _lock(tmp_path, "django==5.2.20\n")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\n")
    (root / "docker-compose.yml").write_text(
        "services:\n  db:\n    image: postgis/postgis:16-3.4\n  web:\n    build: .\n")

    assert check.series_in_use(root) == {"Django": "5.2", "PostgreSQL": "16", "Python": "3.12"}


# -- The whole run ------------------------------------------------------------


def _tree(tmp_path, pyjwt):
    root = _lock(tmp_path, f"django==5.2.20\npyjwt=={pyjwt}\n")
    (root / "Dockerfile").write_text("FROM python:3.12-slim\n")
    (root / "docker-compose.yml").write_text("services:\n  db:\n    image: postgis/postgis:16-3.4\n")
    return root


def _fetch(url, payload=None):
    if payload is None:
        return _releases("16")(url)
    return _osv({"pyjwt": FIXED})(url, payload)


def _main(root, version, *argv, fetch=_fetch):
    return check.main(["--root", str(root), *argv], fetch=fetch, today=TODAY,
                      database_version=lambda tree: version)


def test_an_old_tree_fails_and_names_what_is_behind(tmp_path, capsys):
    assert _main(_tree(tmp_path, "2.14.0"), "16.4") == 1

    out = capsys.readouterr().out
    assert "pyjwt 2.14.0" in out and "PostgreSQL 16.4" in out


def test_a_current_tree_passes(tmp_path):
    assert _main(_tree(tmp_path, "2.15.1"), "16.16") == 0


def test_one_source_down_fails_the_run_and_the_other_parts_still_run(tmp_path, capsys):
    def no_osv(url, payload=None):
        if payload is not None:
            raise check.SourceError(url, "planted outage")
        return _releases("16")(url)

    assert _main(_tree(tmp_path, "2.15.1"), "16.16", fetch=no_osv) == 1

    out = capsys.readouterr().out
    assert "api.osv.dev" in out and "PostgreSQL 16.16" in out and "Django 5.2" in out


def test_one_part_can_be_run_alone(tmp_path):
    def unused(tree):
        raise AssertionError("the database image was started")

    root = _tree(tmp_path, "2.14.0")
    args = ["--root", str(root), "--part", "support"]

    assert check.main(args, fetch=_fetch, today=TODAY, database_version=unused) == 0


def test_a_database_image_that_cannot_be_asked_fails_the_run(tmp_path, monkeypatch, capsys):
    def no_docker(*args, **kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(check.subprocess, "run", no_docker)
    args = ["--root", str(_tree(tmp_path, "2.15.1")), "--part", "postgresql"]

    assert check.main(args, fetch=_fetch, today=TODAY) == 1
    assert "database image" in capsys.readouterr().out
