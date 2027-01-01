# SPDX-License-Identifier: AGPL-3.0-or-later
"""An existing database is brought up to the database image before the site starts.

``prepare_database`` runs in ``entrypoint.sh`` just before ``migrate``. The cases
here need a real PostgreSQL server and a superuser, which the test stack has.

Each test makes databases of its own and drops them, so neither the test database
nor ``template1`` is touched: every other worker creates its test database from
``template1``, and a test that marked it out of date would stop them. An old
state is made by writing the old value into the catalog (an older C library
version, an older PostGIS version), because this image cannot create the old
state itself. The move of a real database from the old image was checked by hand
on 2027-01-01, with a copy of a site's records.
"""
import io
import os
import re
import threading
import time
from pathlib import Path

import psycopg
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from psycopg import sql

from core.management.commands import prepare_database as command

ROOT = Path(__file__).resolve().parent.parent
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
SITE = f"prepare_site_{WORKER}"
TEMPLATE = f"prepare_template_{WORKER}"
COPY = f"prepare_copy_{WORKER}"
ROLE = f"prepare_role_{WORKER}"
OLD_COLLATION = "2.31"


def _server():
    settings = connections["default"].settings_dict
    return {
        "host": settings["HOST"],
        "port": settings["PORT"] or 5432,
        "user": settings["USER"],
        "password": settings["PASSWORD"],
    }


def _connect(dbname, **other):
    return psycopg.connect(**{**_server(), **other}, dbname=dbname, autocommit=True)


def _one(dbname, query, *params):
    with _connect(dbname) as conn:
        row = conn.execute(query, params).fetchone()
    return row[0] if row else None


def _run(dbname, *statements):
    with _connect(dbname) as conn:
        for statement in statements:
            conn.execute(statement)


def _make(name):
    with _connect("postgres") as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))


def _drop(name):
    with _connect("postgres") as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def _age_collation(name):
    with _connect("postgres") as conn:
        conn.execute(
            "UPDATE pg_database SET datcollversion = %s WHERE datname = %s", (OLD_COLLATION, name)
        )


def _collation(name):
    """(recorded, actual) versions of the library that sorts text in this database."""
    with _connect("postgres") as conn:
        return conn.execute(
            "SELECT datcollversion, pg_database_collation_actual_version(oid)"
            " FROM pg_database WHERE datname = %s",
            (name,),
        ).fetchone()


def _extensions(name):
    with _connect(name) as conn:
        return {row[0] for row in conn.execute("SELECT extname FROM pg_extension")}


def _prepare(dbname=SITE, server_databases=(), **other):
    out = io.StringIO()
    command.prepare({**_server(), **other, "dbname": dbname}, server_databases, out.write)
    return out.getvalue()


@pytest.fixture
def site():
    _make(SITE)
    yield SITE
    _drop(SITE)


@pytest.fixture
def template():
    _make(TEMPLATE)
    yield TEMPLATE
    _drop(COPY)
    _drop(TEMPLATE)


def test_a_new_empty_database_needs_nothing(site):
    started = time.monotonic()
    assert _prepare() == ""
    assert time.monotonic() - started < 1


def test_the_two_unused_add_ons_are_dropped(site):
    # This image no longer carries the address add-on, so a small one stands in under its name.
    _run(
        site,
        "CREATE EXTENSION postgis",
        "CREATE EXTENSION postgis_topology",
        "CREATE EXTENSION pg_trgm",
        "UPDATE pg_extension SET extname = 'postgis_tiger_geocoder' WHERE extname = 'pg_trgm'",
    )

    said = _prepare()

    assert _extensions(site) == {"plpgsql", "postgis"}
    assert said.count("\n") == 2
    assert "postgis_tiger_geocoder" in said and "postgis_topology" in said


def test_an_add_on_something_depends_on_stays_and_is_named(site):
    _run(
        site,
        "CREATE EXTENSION pg_trgm",
        "UPDATE pg_extension SET extname = 'postgis_tiger_geocoder' WHERE extname = 'pg_trgm'",
        "CREATE VIEW uses_it AS SELECT similarity('a', 'b') AS s",
    )

    said = _prepare()

    assert "postgis_tiger_geocoder" in _extensions(site)
    assert _one(site, "SELECT s FROM uses_it") == 0
    assert "postgis_tiger_geocoder" in said and "kept" in said


def test_a_topology_the_site_made_is_kept(site):
    """Its own tables do not depend on the add-on, so PostgreSQL alone would let it go."""
    _run(
        site,
        "CREATE EXTENSION postgis",
        "CREATE EXTENSION postgis_topology",
        "SELECT topology.CreateTopology('canals', 4326)",
    )

    said = _prepare()

    assert _one(site, "SELECT name FROM topology.topology") == "canals"
    assert "postgis_topology" in said and "kept" in said


def test_an_older_postgis_is_updated(site):
    _run(site, "CREATE EXTENSION postgis")
    current = _one(site, "SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
    _run(site, "UPDATE pg_extension SET extversion = '3.4.3' WHERE extname = 'postgis'")

    said = _prepare()

    assert _one(site, "SELECT extversion FROM pg_extension WHERE extname = 'postgis'") == current
    assert "3.4.3" in said and current in said
    assert _prepare() == ""


def test_a_postgis_newer_than_the_image_is_left_alone(site):
    _run(
        site,
        "CREATE EXTENSION postgis",
        "UPDATE pg_extension SET extversion = '99.0.0' WHERE extname = 'postgis'",
    )

    _prepare()

    assert _one(site, "SELECT extversion FROM pg_extension WHERE extname = 'postgis'") == "99.0.0"


def test_a_changed_sorting_version_rebuilds_the_indexes_and_is_recorded(site):
    _run(
        site,
        "CREATE TABLE names (name text)",
        "INSERT INTO names VALUES ('a-b'), ('ab')",
        "CREATE INDEX names_name ON names (name)",
    )
    before = _one(site, "SELECT relfilenode FROM pg_class WHERE relname = 'names_name'")
    _age_collation(site)

    said = _prepare()

    recorded, actual = _collation(site)
    assert recorded == actual != OLD_COLLATION
    assert _one(site, "SELECT relfilenode FROM pg_class WHERE relname = 'names_name'") != before
    assert OLD_COLLATION in said and actual in said
    assert _prepare() == ""


def test_an_index_that_cannot_be_rebuilt_stops_the_start(site):
    """The old version stays recorded, so the next start tries the rebuild again."""
    _run(
        site,
        "CREATE FUNCTION f(text) RETURNS text IMMUTABLE LANGUAGE plpgsql AS 'BEGIN RETURN $1; END'",
        "CREATE TABLE names (name text)",
        "INSERT INTO names VALUES ('ab')",
        "CREATE INDEX names_f ON names (f(name))",
        "CREATE OR REPLACE FUNCTION f(text) RETURNS text IMMUTABLE LANGUAGE plpgsql"
        " AS 'BEGIN RAISE EXCEPTION ''broken on purpose''; END'",
    )
    _age_collation(site)

    with pytest.raises(CommandError, match="broken on purpose"):
        _prepare()

    assert _collation(site)[0] == OLD_COLLATION


def test_a_database_can_be_created_from_the_template_again(site, template):
    _age_collation(template)
    create = sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
        sql.Identifier(COPY), sql.Identifier(template)
    )
    with _connect("postgres") as conn, pytest.raises(psycopg.errors.InternalError_, match="collation"):
        conn.execute(create)

    said = _prepare(server_databases=(template, "no_such_database"))

    with _connect("postgres") as conn:
        conn.execute(create)
    assert said.count("\n") == 1 and template in said
    assert _prepare(server_databases=(template,)) == ""


def test_the_servers_own_databases_are_covered():
    assert set(command.SERVER_DATABASES) == {"template1", "postgres", "template_postgis"}


def test_without_superuser_rights_it_reports_and_carries_on(site):
    with _connect("postgres") as conn:
        conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(ROLE)))
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD 'not-a-secret'").format(sql.Identifier(ROLE))
        )
    try:
        quiet = _prepare(user=ROLE, password="not-a-secret")
        _run(
            site,
            "CREATE EXTENSION postgis",
            "UPDATE pg_extension SET extversion = '3.4.3' WHERE extname = 'postgis'",
        )
        _age_collation(site)
        said = _prepare(user=ROLE, password="not-a-secret")
    finally:
        with _connect("postgres") as conn:
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(ROLE)))

    assert quiet == ""
    assert "3.4.3" in said and OLD_COLLATION in said
    assert _one(site, "SELECT extversion FROM pg_extension WHERE extname = 'postgis'") == "3.4.3"
    assert _collation(site)[0] == OLD_COLLATION


def test_two_starts_at_once_take_turns(site):
    _age_collation(site)
    said = []
    worker = threading.Thread(target=lambda: said.append(_prepare()))
    with _connect(site) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (command.LOCK_KEY,))
        worker.start()
        worker.join(timeout=1.5)
        assert worker.is_alive()
        assert _collation(site)[0] == OLD_COLLATION
    worker.join(timeout=20)

    assert not worker.is_alive()
    assert _collation(site)[0] != OLD_COLLATION
    assert "waiting" in said[0]


def test_the_command_prepares_the_database_in_the_settings(site, monkeypatch):
    monkeypatch.setitem(connections["default"].settings_dict, "NAME", site)
    monkeypatch.setattr(command, "SERVER_DATABASES", ())
    _age_collation(site)
    out = io.StringIO()

    call_command("prepare_database", stdout=out)

    assert _collation(site)[0] != OLD_COLLATION
    assert OLD_COLLATION in out.getvalue()


def test_the_start_runs_it_just_before_migrate():
    steps = re.findall(r"^python manage\.py (\w+)", (ROOT / "entrypoint.sh").read_text(), re.M)
    assert steps.index("prepare_database") + 1 == steps.index("migrate")


@pytest.mark.parametrize("script", ["reset-demo.sh", "verify-candidate.sh", "restore.sh"])
def test_a_script_that_recreates_a_database_uses_template0(script):
    """template0 carries no sorting version, so a server that has just moved cannot refuse it."""
    lines = [
        line
        for line in (ROOT / "scripts" / script).read_text().splitlines()
        if not line.lstrip().startswith("#") and re.search(r"CREATE DATABASE|\bcreatedb\b", line)
    ]
    assert lines
    assert all("template0" in line for line in lines), lines
