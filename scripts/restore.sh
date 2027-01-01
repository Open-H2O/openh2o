#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Restore an OpenH2O site from a backup made by scripts/backup.sh.
#
# THIS REPLACES EVERY RECORD ON THE SITE with the contents of the backup. It refuses to run
# without --yes, and it takes a safety backup of the current site first (so a mistaken restore
# can itself be undone) and stops if that backup fails.
#
# Usage:  scripts/restore.sh <dump file> [<media file>] --yes
#   e.g.  scripts/restore.sh backups/openh2o-20261019-012501.dump backups/media-20261019-012501.tar.gz --yes
#
# In order:
#   1. writes .restore-in-progress in the checkout. The scheduled sync (run-sync.sh) and backup
#      (backup.sh) skip while it exists, so nothing starts the website or dumps a half-built site
#      in the middle. It is removed when this script ends, on success and on failure alike.
#   2. runs scripts/backup.sh as the safety backup.
#   3. copies the dump into a private folder in the db container and lists it (pg_restore -l).
#      Then it stops the web container and drops and recreates the database from the db
#      container, using that container's own POSTGRES_USER and POSTGRES_DB (never names written
#      here). It connects to the `postgres` maintenance database to do this, ends other
#      connections first, and creates the new database from template0, so it starts empty. A
#      dump that cannot be copied or listed stops the script before anything is dropped.
#   4. pg_restore --no-owner --exit-on-error -L, loading the entries in that list. A backup made
#      on the postgis/postgis image names an add-on that OpenH2O never used and the current
#      database image does not have: postgis_tiger_geocoder. Its entries are left out, with its
#      schemas (tiger, tiger_data) and the rows it kept there, and the number left out is
#      logged. A table of the site's own inside one of those schemas is loaded, and so is its
#      schema. postgis_topology is loaded: the image has it, and a topology the site made
#      cannot load without it. Starting web then drops it if the site made none. The copy of
#      the dump is removed after the load, and on every other way out of the script, including
#      an interrupt.
#   5. Uploaded files, when a media file is given: the web container is stopped, so a one-off
#      `docker compose run --rm --no-deps --entrypoint sh web` mounts the same media volume,
#      empties /app/media and unpacks the archive into it. (The normal entrypoint would
#      migrate against the database first, so it is bypassed.)
#   6. starts the web container again. Its entrypoint migrates, so a backup made on an older
#      version is brought up to this version. Waits until web reports healthy, runs
#      run_health_checks and prints every table's row count.
#
# Environment (all optional):
#   OPENH2O_DIR            the checkout (default: the folder above scripts/)
#   OPENH2O_LOG_DIR        where restore.log goes (default: backups/logs in the checkout)
#   RESTORE_WAIT_TRIES     how many health polls to make (default 90)
#   RESTORE_WAIT_SECS      seconds between polls (default 5)
set -uo pipefail

OPENH2O_DIR="${OPENH2O_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
LOG_DIR="${OPENH2O_LOG_DIR:-$OPENH2O_DIR/backups/logs}"
TRIES="${RESTORE_WAIT_TRIES:-90}"
SECS="${RESTORE_WAIT_SECS:-5}"

usage() {
  echo "Usage: scripts/restore.sh <dump file> [<media file>] --yes   (replaces every record on the site)" >&2
  exit 2
}

dump="" media="" yes=0
for arg in "$@"; do
  case $arg in
    --yes) yes=1 ;;
    -*) usage ;;
    *) if [ -z "$dump" ]; then dump=$arg; elif [ -z "$media" ]; then media=$arg; else usage; fi ;;
  esac
done
[ -n "$dump" ] || usage
if [ ! -f "$dump" ] || [ ! -r "$dump" ]; then
  echo "Restore refused: cannot read the dump file $dump" >&2
  exit 2
fi
if [ -n "$media" ] && { [ ! -f "$media" ] || [ ! -r "$media" ]; }; then
  echo "Restore refused: cannot read the media file $media" >&2
  exit 2
fi
if [ "$yes" != 1 ]; then
  echo "Restore refused: this replaces every record on the site with the contents of $dump." >&2
  echo "Run it again with --yes to go ahead." >&2
  exit 2
fi
# Absolute paths, since the script changes folder.
case $dump in /*) ;; *) dump="$PWD/$dump" ;; esac
case $media in ''|/*) ;; *) media="$PWD/$media" ;; esac

mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/restore.log"
ts() { date '+%Y-%m-%d %H:%M:%S'; }
log() { echo "$(ts) $*" | tee -a "$LOG"; }

cd "$OPENH2O_DIR" 2>/dev/null || { echo "Restore refused: cannot cd to $OPENH2O_DIR" >&2; exit 1; }

if [ -f .restore-in-progress ]; then
  echo "Restore refused: .restore-in-progress already exists in $OPENH2O_DIR." >&2
  echo "Another restore is running, or an earlier one was cut off. If none is running, delete the file and try again." >&2
  exit 1
fi

box="" listing="" wanted=""  # the folder in the db container, and the two lists here
remove_copy() {
  [ -n "$box" ] || return 0
  if docker compose exec -T db sh -c 'rm -rf "$1"' sh "$box" </dev/null >>"$LOG" 2>&1; then
    box=""
  else
    log "Could not remove the copy of the dump: delete $box in the db container."
  fi
}
cleanup() {
  remove_copy
  rm -f "$listing" "$wanted" "$ROOT/.restore-in-progress"
}

# From here on the marker exists, and it is removed however this script ends.
: > .restore-in-progress
ROOT=$PWD
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

stopped() {  # stopped <reason>: say what state the site is left in
  log "RESTORE FAILED: $1"
  [ -n "${safety:-}" ] && log "The site's records before this restore are in backups/$safety; restore that file to undo."
  [ "${web_stopped:-0}" = 1 ] && log "The web container may be stopped. Fix the problem above, then run: docker compose start web"
  exit 1
}

log ">>> restore from $dump${media:+ and $media}"

# Safety backup of the site as it is now.
log "taking a safety backup first"
OPENH2O_IGNORE_RESTORE_MARKER=1 bash "$OPENH2O_DIR/scripts/backup.sh" >>"$LOG" 2>&1 \
  || { log "Restore stopped: the safety backup failed. Nothing was changed."; exit 1; }
safety=$(sed -n 's/.*"dump_file": *"\([^"]*\)".*/\1/p' backups/last-backup.json 2>/dev/null)
log "safety backup: backups/${safety:-unknown}"

# Checked again: nothing may have removed the file between the start and now.
[ -r "$dump" ] || { log "Restore stopped: $dump is no longer readable. Nothing was changed."; exit 1; }
[ -z "$media" ] || [ -r "$media" ] || { log "Restore stopped: $media is no longer readable. Nothing was changed."; exit 1; }

# The dump goes into the db container, because pg_restore -L cannot read an archive from a pipe.
# It holds every record, so the folder and the file are readable by their owner only.
unchanged() { log "Restore stopped: $1. Nothing was changed."; exit 1; }
log "copying the dump into the db container and listing it"
box="/tmp/openh2o-restore.$$.$RANDOM$RANDOM"
docker compose exec -T db sh -c 'umask 077; mkdir "$1" && cat >"$1/dump"' sh "$box" \
  <"$dump" >>"$LOG" 2>&1 || unchanged "could not copy the dump into the db container (is there room?)"
listing=$(mktemp "${TMPDIR:-/tmp}/openh2o-restore.XXXXXX") && wanted=$(mktemp "${TMPDIR:-/tmp}/openh2o-restore.XXXXXX") \
  || unchanged "could not make a temporary file"
docker compose exec -T db sh -c 'pg_restore -l "$1/dump"' sh "$box" </dev/null >"$listing" 2>>"$LOG" \
  || unchanged "pg_restore could not list the dump"

# A listing line reads: id; number number TYPE schema name owner. TYPE is one or more words in
# capitals, and the schema is "-" for an entry that is in none. Read twice: first what the dump
# holds, then the lines to keep. A left-out line is marked with ";", which pg_restore skips.
awk '
  function at(  i) { for (i = 4; i <= NF; i++) if ($i !~ /^[A-Z_]+$/) return i; return 0 }
  function type(i,  j, t) { t = $4; for (j = 5; j < i; j++) t = t " " $j; return t }
  /^;/ { if (NR != FNR) print; next }
  NR == FNR {
    if ($4 == "EXTENSION" && $6 == "postgis_tiger_geocoder") { addon[$6] = 1; theirs["tiger"] = 1; theirs["tiger_data"] = 1 }
    i = at(); if (!i || $i == "-") next
    t = type(i)
    # The add-on leaves only rows behind in a dump, so a definition here belongs to the site.
    if (t != "TABLE DATA" && t != "SEQUENCE SET" && t != "ACL" && t != "COMMENT") {
      ours[$i] = 1; defined[$i, $(i + 1)] = 1
    }
    next
  }
  {
    out = 0; i = at(); s = i ? $i : ""
    if ($4 == "EXTENSION") out = ($6 in addon)
    else if (s == "-" && $(i + 1) == "EXTENSION") out = ($(i + 2) in addon)
    else if (s == "-" && $(i + 1) == "SCHEMA") out = (($(i + 2) in theirs) && !($(i + 2) in ours))
    else if ($4 == "SCHEMA") out = (($6 in theirs) && !($6 in ours))
    else if (s in theirs) {
      t = type(i)
      if (!(s in ours)) out = 1
      else if (t == "TABLE DATA" || t == "SEQUENCE SET") out = !((s, $(i + 1)) in defined)
      else if ((t == "ACL" || t == "COMMENT") && ($(i + 1) == "TABLE" || $(i + 1) == "SEQUENCE"))
        out = !((s, $(i + 2)) in defined)
    }
    print (out ? ";left-out " : "") $0
  }
' "$listing" "$listing" >"$wanted" || unchanged "could not read the list of the dump"
log "left out $(grep -c '^;left-out ' "$wanted") entries of the unused add-on postgis_tiger_geocoder"
docker compose exec -T db sh -c 'umask 077; cat >"$1/list"' sh "$box" \
  <"$wanted" >>"$LOG" 2>&1 || unchanged "could not copy the list into the db container"

web_stopped=1
docker compose stop web >>"$LOG" 2>&1 || stopped "could not stop the web container"

RECREATE='set -e
psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -At -c "select pg_terminate_backend(pid) from pg_stat_activity where datname = '"'"'$POSTGRES_DB'"'"' and pid <> pg_backend_pid()" >/dev/null
dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB"
createdb -U "$POSTGRES_USER" -T template0 -O "$POSTGRES_USER" "$POSTGRES_DB"'
log "dropping and recreating the database"
docker compose exec -T db sh -c "$RECREATE" >>"$LOG" 2>&1 || stopped "could not recreate the database"

log "loading the dump"
docker compose exec -T db sh -c 'pg_restore --no-owner --exit-on-error -L "$1/list" -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$1/dump"' \
  sh "$box" </dev/null >>"$LOG" 2>&1 || stopped "pg_restore failed; the database is not complete"
remove_copy

if [ -n "$media" ]; then
  log "replacing the uploaded files"
  docker compose run --rm --no-deps -T --entrypoint sh web \
    -c 'mkdir -p /app/media && find /app/media -mindepth 1 -delete && tar xzf - -C /app' \
    <"$media" >>"$LOG" 2>&1 || stopped "could not unpack the uploaded files"
fi

log "starting the web container (it migrates an older backup up to this version)"
docker compose start web >>"$LOG" 2>&1 || stopped "could not start the web container"
web_stopped=0

healthy=0 i=0
while [ "$i" -lt "$TRIES" ]; do
  cid=$(docker compose ps -q web 2>/dev/null)
  state=$([ -n "$cid" ] && docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null)
  if [ "$state" = healthy ]; then healthy=1; break; fi
  i=$((i + 1))
  sleep "$SECS"
done
if [ "$healthy" != 1 ]; then
  docker compose logs --tail 50 web 2>&1 | tee -a "$LOG"
  stopped "the web container did not become healthy"
fi

rm -f .restore-in-progress

# Counted before the health checks, which write rows of their own, so these numbers are the
# restored backup's and can be compared with it table by table.
log "row counts, table by table"
docker compose exec -T db sh -c 'psql -At -F " " -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL' 2>&1 | tee -a "$LOG"
select table_name, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text
from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE' order by 1;
SQL

log "running the health checks"
health_out=$(docker compose exec -T web python manage.py run_health_checks 2>&1)
health_rc=$?
printf '%s\n' "$health_out" | tee -a "$LOG"

if [ "$health_rc" != 0 ]; then
  log "Restore finished, but run_health_checks reported a problem (exit $health_rc). Read its output above."
  exit 1
fi
log "<<< restore OK from $dump (safety backup: backups/${safety:-unknown})"
exit 0
