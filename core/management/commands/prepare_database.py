# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bring an existing database up to the database image the site now runs on.

Runs at every container start (``entrypoint.sh``), just before ``migrate``. The
database image is rebuilt with current PostgreSQL and PostGIS at every upgrade,
but the records live in a volume the new image only opens. What the old image
left inside that volume has to be brought along, and this does it. Each step runs
only when it is needed, so a start with nothing to do prints nothing:

1. Drop ``postgis_tiger_geocoder`` and ``postgis_topology``. The image used until
   2027-01 installed both in every site and OpenH2O uses neither. Current PostGIS
   no longer ships the first, so a backup that names it cannot be restored. One
   that something depends on is kept, and named. The empty schemas they leave
   behind stay, because a site may have put something there.
2. Update PostGIS inside the database to the version the image carries.
3. Rebuild the indexes when the C library's text sorting has changed, and only
   then record the new version. In that order, a rebuild that is cut off runs
   again at the next start.
4. The same for the server's own databases. PostgreSQL refuses CREATE DATABASE
   from a template with an old sorting version, so a demonstration reset or a test
   run would otherwise drop a database and fail to make it again.

A step that fails stops the start: a site that does not start is safer than one
serving from a half-moved database, and ``scripts/upgrade.sh`` then prints this
log and names the backup it took. Without superuser rights (a site without
Docker, whose PostgreSQL comes from the operating system) nothing is changed: the
command says what is out of date and the start goes on.
"""

import re
import time

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from psycopg import sql

UNUSED_ADD_ONS = ("postgis_tiger_geocoder", "postgis_topology")
SERVER_DATABASES = ("template1", "postgres", "template_postgis")

# Any fixed number, the same in every container, so two starting at once take turns.
LOCK_KEY = 7204116


def _connect(params):
    return psycopg.connect(**params, autocommit=True)


def _version(text):
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def _installed_add_ons(conn):
    rows = conn.execute(
        "SELECT extname FROM pg_extension WHERE extname = ANY(%s) ORDER BY extname",
        (list(UNUSED_ADD_ONS),),
    )
    return [row[0] for row in rows]


def _postgis(conn):
    """(installed, available) when the installed PostGIS is the older one, else None."""
    row = conn.execute(
        "SELECT e.extversion, a.default_version FROM pg_extension e"
        " JOIN pg_available_extensions a ON a.name = e.extname WHERE e.extname = 'postgis'"
    ).fetchone()
    return row if row and _version(row[0]) < _version(row[1]) else None


def _sorting(conn, names):
    """{database: (recorded, actual)} where the recorded sorting version is not the actual one."""
    rows = conn.execute(
        "SELECT datname, datcollversion, pg_database_collation_actual_version(oid)"
        " FROM pg_database WHERE datname = ANY(%s) AND datallowconn"
        " AND datcollversion <> pg_database_collation_actual_version(oid) ORDER BY datname",
        (list(names),),
    )
    return {name: (recorded, actual) for name, recorded, actual in rows}


def _drop_add_on(conn, name):
    """Drop one add-on. Returns why it was kept, or None when it is gone."""
    if name == "postgis_topology":
        # A topology's own tables do not depend on the add-on, so PostgreSQL would
        # drop the list of them without a word.
        made = conn.execute("SELECT count(*) FROM topology.topology").fetchone()[0]
        if made:
            return f"this site has {made} of its own in it"
    try:
        conn.execute(sql.SQL("DROP EXTENSION {}").format(sql.Identifier(name)))
    except psycopg.errors.DependentObjectsStillExist as error:
        return f"something depends on it: {error.diag.message_detail}"
    return None


def _rebuild_indexes(conn, name):
    """Rebuild every index in the database this connection is open to, then record the version."""
    database = sql.Identifier(name)
    conn.execute(sql.SQL("REINDEX DATABASE {}").format(database))
    conn.execute(sql.SQL("ALTER DATABASE {} REFRESH COLLATION VERSION").format(database))


def _report(conn, name, write):
    """What is out of date, for a site whose database role may not change it."""
    found = [f"{add_on} is installed and not used" for add_on in _installed_add_ons(conn)]
    postgis = _postgis(conn)
    if postgis:
        found.append(f"PostGIS is {postgis[0]} and the server has {postgis[1]}")
    for recorded, actual in _sorting(conn, [name]).values():
        found.append(f"text sorting was recorded as {recorded} and is now {actual}")
    if found:
        write(
            f"prepare_database: {'; '.join(found)}. This site's database role is not a superuser,"
            " so nothing was changed. The database's administrator can update it.\n"
        )


def prepare(params, server_databases, write):
    """Run the steps on the database ``params`` connects to. ``write`` gets one line a step."""
    name = params["dbname"]

    def say(text, started):
        write(f"prepare_database: {text} ({time.monotonic() - started:.1f} s)\n")

    with _connect(params) as conn:
        if conn.execute("SELECT current_setting('is_superuser')").fetchone()[0] != "on":
            _report(conn, name, write)
            return

        if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]:
            write("prepare_database: another container is updating the database; waiting for it\n")
            conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))

        step = "reading the database"
        try:
            for add_on in _installed_add_ons(conn):
                step = f"dropping {add_on}"
                started = time.monotonic()
                kept = _drop_add_on(conn, add_on)
                say(f"{add_on} kept: {kept}" if kept else f"dropped {add_on}, not used", started)

            postgis = _postgis(conn)
            if postgis:
                installed, available = postgis
                step = f"updating PostGIS from {installed} to {available}"
                started = time.monotonic()
                conn.execute("SELECT postgis_extensions_upgrade()")
                if _postgis(conn):
                    raise CommandError(f"prepare_database: {step} left it at {_postgis(conn)[0]}")
                say(f"updated PostGIS from {installed} to {available}", started)

            for database, (recorded, actual) in _sorting(conn, [name, *server_databases]).items():
                step = f"rebuilding the indexes of {database}"
                started = time.monotonic()
                if database == name:
                    _rebuild_indexes(conn, database)
                else:
                    with _connect({**params, "dbname": database}) as other:
                        _rebuild_indexes(other, database)
                say(
                    f"rebuilt the indexes of {database}: text sorting went from"
                    f" {recorded} to {actual}",
                    started,
                )
        except psycopg.Error as error:
            raise CommandError(f"prepare_database: {step} failed: {error}") from error


class Command(BaseCommand):
    help = "Bring an existing database up to the PostgreSQL and PostGIS the site now runs on."
    # The checks read models and settings this command does not need.
    requires_system_checks = []

    def handle(self, *args, **options):
        settings = connections["default"].settings_dict
        params = {
            "dbname": settings["NAME"],
            "user": settings["USER"],
            "password": settings["PASSWORD"],
            "host": settings["HOST"],
            "port": settings["PORT"],
        }

        def write(text):
            self.stdout.write(text, ending="")
            self.stdout.flush()

        prepare({key: value for key, value in params.items() if value}, SERVER_DATABASES, write)
