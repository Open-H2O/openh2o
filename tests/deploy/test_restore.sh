#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Tests for scripts/restore.sh and the restore check in scripts/run-sync.sh. No Docker and no
# database: a stand-in for docker goes first on PATH and logs each call (with whether the
# .restore-in-progress marker existed at that moment) to calls.log, a stand-in backup.sh plays
# the safety backup, and a temporary folder plays the checkout. Files in the state folder steer
# the stand-ins:
#   backup_fail    the safety backup exits 1
#   restore_fail   pg_restore exits 1 while loading
#   copy_fail      copying the dump into the db container exits 1 (a full disk)
#   list_fail      pg_restore -l exits 1 (an unreadable dump)
#   interrupt      restore.sh is sent TERM while pg_restore is loading
#   listing        what pg_restore -l prints
# and the stand-in keeps the list of entries restore.sh sends back in list.out.
#   health_fail    run_health_checks exits 1
#   unhealthy      the web container never reports healthy
#
# Run: bash tests/deploy/test_restore.sh   (bash 3.2 on a Mac, bash 5 on Linux)
set -uo pipefail

REPO=$(cd "$(dirname "$0")/../.." && pwd)
SH=${BASH:-bash}
T=$(mktemp -d "${TMPDIR:-/tmp}/test-restore.XXXXXX")
trap 'rm -rf "$T"' EXIT

mkdir -p "$T/bin"

cat > "$T/bin/docker" <<'EOF'
#!/usr/bin/env bash
m=0; [ -f "$CO/.restore-in-progress" ] && m=1
echo "marker=$m docker $(printf '%s ' "$@" | tr '\n' ' ')" >> "$S/calls.log"
if [ "$1" = inspect ]; then
  if [ -f "$S/unhealthy" ]; then echo starting; else echo healthy; fi
  exit 0
fi
[ "$1" = compose ] || exit 0
shift
case $1 in
  ps) echo abc123 ;;
  logs) echo "web log line" ;;
  run) cat > /dev/null ;;
  exec)
    case " $* " in
      *'cat >"$1/dump"'*) cat > /dev/null; [ -f "$S/copy_fail" ] && { echo "cat: write error: No space left on device" >&2; exit 1; } ;;
      *'cat >"$1/list"'*) cat > "$S/list.out" ;;
      *" pg_restore -l "*) [ -f "$S/list_fail" ] && { echo "pg_restore: error: not a dump" >&2; exit 1; }; cat "$S/listing" ;;
      *" pg_restore "*)
        [ -f "$S/interrupt" ] && kill -TERM "$PPID"
        [ -f "$S/restore_fail" ] && { echo "pg_restore: error: boom" >&2; exit 1; } ;;
      *" run_health_checks "*) echo "health: ok"; [ -f "$S/health_fail" ] && exit 1 ;;
      *" psql "*) echo "core_user 3" ;;
    esac ;;
esac
exit 0
EOF
chmod +x "$T/bin/docker"

setup() {
  export S="$T/case$1/state" CO="$T/case$1/co"
  mkdir -p "$S" "$CO/scripts" "$CO/backups" "$T/case$1/logs"
  cp "$REPO/scripts/restore.sh" "$REPO/scripts/run-sync.sh" "$CO/scripts/"
  # The stand-in safety backup: logs, then writes the record restore.sh reads.
  cat > "$CO/scripts/backup.sh" <<'EOS'
m=0; [ -f "$OPENH2O_DIR/.restore-in-progress" ] && m=1
echo "marker=$m backup.sh ignore=${OPENH2O_IGNORE_RESTORE_MARKER-unset}" >> "$S/calls.log"
[ -f "$S/backup_fail" ] && exit 1
echo '{ "dump_file": "openh2o-SAFETY.dump" }' > "$OPENH2O_DIR/backups/last-backup.json"
EOS
  : > "$S/calls.log"
  printf '%s\n' '; a listing' '215; 1259 1 TABLE public core_user openh2o' > "$S/listing"
  mkdir -p "$T/case$1/tmp"
  echo "PGDMP" > "$T/case$1/site.dump"
  echo "media" > "$T/case$1/media.tar.gz"
  DUMP="$T/case$1/site.dump" MEDIA="$T/case$1/media.tar.gz" LOGS="$T/case$1/logs"
}

pass=0 fail=0
OUT="" RC=0
run() {
  OUT=$(cd "$CO" && PATH="$T/bin:$PATH" OPENH2O_DIR="$CO" OPENH2O_LOG_DIR="$LOGS" \
        RESTORE_WAIT_TRIES=2 RESTORE_WAIT_SECS=0 TMPDIR="${S%/state}/tmp" "$SH" scripts/restore.sh "$@" 2>&1)
  RC=$?
}
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { fail=$((fail + 1)); echo "FAIL $1"; echo "     exit $RC, output: $(printf '%s' "$OUT" | tail -c 700)"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
called()     { grep -qF -- "$1" "$S/calls.log"; }
not_called() { ! grep -qF -- "$1" "$S/calls.log"; }
says()       { case $OUT in *"$1"*) return 0 ;; esac; return 1; }
# line number of the first call containing the text (0 when absent)
at() { grep -nF -- "$1" "$S/calls.log" | head -1 | cut -d: -f1; }
no_marker() { [ ! -f "$CO/.restore-in-progress" ]; }
# the folder restore.sh made in the db container, and whether its last use was removing it
box() { sed -n 's/.*cat >"\$1\/dump" sh \([^ ]*\).*/\1/p' "$S/calls.log" | head -1; }
box_removed() { [ -n "$(box)" ] && grep -F -- "$(box)" "$S/calls.log" | tail -1 | grep -qF 'rm -rf "$1"'; }
no_temp_files() { [ -z "$(ls -A "${S%/state}/tmp")" ]; }

# (1) refusals before anything happens: exit 2, no docker call, no marker.
setup 1; run
check "1 no arguments: one-line usage, exit 2" '[ $RC = 2 ] && says "Usage: scripts/restore.sh" && [ ! -s "$S/calls.log" ] && no_marker'
setup 2; run "$T/case2/missing.dump" --yes
check "2 a missing dump file is refused" '[ $RC = 2 ] && says "cannot read the dump file" && [ ! -s "$S/calls.log" ] && no_marker'
setup 3; run "$DUMP"
check "3 without --yes is refused and says what it would do" '[ $RC = 2 ] && says "replaces every record" && [ ! -s "$S/calls.log" ] && no_marker'
setup 4; run "$DUMP" "$T/case4/missing.tar.gz" --yes
check "4 a missing media file is refused" '[ $RC = 2 ] && says "cannot read the media file" && [ ! -s "$S/calls.log" ] && no_marker'

# (5) a good restore with media: order, marker during, gone after.
setup 5; run "$DUMP" "$MEDIA" --yes
check "5 a good restore exits 0" '[ $RC = 0 ] && says "restore OK"'
check "5 the marker is gone after success" 'no_marker'
check "5 the safety backup runs first, with the marker bypass" 'grep -qF "marker=1 backup.sh ignore=1" "$S/calls.log" && [ "$(at backup.sh)" = 1 ]'
check "5 order: backup, stop web, recreate db, pg_restore, media, start web, health" '
  a=$(at "backup.sh"); b=$(at "compose stop web"); c=$(at "dropdb"); d=$(at "pg_restore --no-owner"); e=$(at "compose run"); f=$(at "compose start web"); g=$(at "run_health_checks")
  [ "$a" -gt 0 ] && [ "$a" -lt "$b" ] && [ "$b" -lt "$c" ] && [ "$c" -lt "$d" ] && [ "$d" -lt "$e" ] && [ "$e" -lt "$f" ] && [ "$f" -lt "$g" ]'
check "5 the marker existed during every step up to the row counts, and is gone from them on" 'g=$(at "psql -At -F"); ! head -n $((g - 1)) "$S/calls.log" | grep -qF "marker=0" && sed -n "${g}p" "$S/calls.log" | grep -qF "marker=0"'
check "5 the database is recreated from template0 through the postgres database, with the container user and name" 'grep -F dropdb "$S/calls.log" | grep -qF -- "-d postgres" && grep -F createdb "$S/calls.log" | grep -qF -- "-T template0" && grep -F createdb "$S/calls.log" | grep -qF "\$POSTGRES_USER" && grep -F createdb "$S/calls.log" | grep -qF "\$POSTGRES_DB"'
check "5 pg_restore uses --no-owner --exit-on-error" 'grep -F "pg_restore" "$S/calls.log" | grep -qF -- "--no-owner --exit-on-error"'
check "5 the media unpack is a one-off with no dependencies and the sh entrypoint" 'grep -F "compose run" "$S/calls.log" | grep -qF -- "--rm --no-deps -T --entrypoint sh web"'
check "5 run_health_checks runs in the web container" 'grep -F run_health_checks "$S/calls.log" | grep -qF "compose exec -T web python manage.py run_health_checks"'
check "5 the row counts are printed" 'says "core_user 3"'
check "5 the counts come before the health checks, which write rows of their own" '[ "$(at "psql -At -F")" -lt "$(at run_health_checks)" ]'
check "5 no hard-coded database user or name in the script" '! grep -qE "(-U|-d) openh2o" "$REPO/scripts/restore.sh"'

# (6) no media file: no one-off run.
setup 6; run "$DUMP" --yes
check "6 without a media file the uploads are left alone" '[ $RC = 0 ] && not_called "compose run" && not_called "find /app/media"'

# (7) the safety backup fails: stop before touching anything.
setup 7; : > "$S/backup_fail"; run "$DUMP" "$MEDIA" --yes
check "7 a failed safety backup exits 1 and says nothing was changed" '[ $RC = 1 ] && says "Nothing was changed"'
check "7 no stop, no drop, no restore" 'not_called "compose stop" && not_called "dropdb" && not_called "pg_restore" && no_marker'

# (8) pg_restore fails: marker still removed, safety backup named, web not started.
setup 8; : > "$S/restore_fail"; run "$DUMP" "$MEDIA" --yes
check "8 a failed pg_restore exits 1" '[ $RC = 1 ] && says "RESTORE FAILED"'
check "8 the marker is gone after a failure" 'no_marker'
check "8 it names the safety backup and web is not started" 'says "backups/openh2o-SAFETY.dump" && not_called "compose start web" && says "docker compose start web"'

# (9) the website never gets healthy: failure, marker gone, log tail shown.
setup 9; : > "$S/unhealthy"; run "$DUMP" --yes
check "9 an unhealthy web exits 1, marker gone, log shown" '[ $RC = 1 ] && no_marker && says "web log line" && says "did not become healthy"'

# (10) the health checks report a problem: exit 1, marker gone, counts still printed.
setup 10; : > "$S/health_fail"; run "$DUMP" --yes
check "10 a failing run_health_checks exits 1 and still prints counts" '[ $RC = 1 ] && no_marker && says "core_user 3" && says "reported a problem"'

# (11) a marker already there: refuse and leave it alone.
setup 11; : > "$CO/.restore-in-progress"; run "$DUMP" --yes
check "11 an existing marker is refused and kept" '[ $RC = 1 ] && [ -f "$CO/.restore-in-progress" ] && [ ! -s "$S/calls.log" ]'

# (15) to (18): which entries of the dump are loaded. The lines are as pg_restore -l prints them.
# A backup made on the postgis/postgis image: both add-ons, their schemas and their data, beside
# tables of the site's own whose names only look like theirs. Only the geocoder is left out: the
# database image still has postgis_topology, and a site's own topology needs it to load.
old_listing() {
  cat <<'EOL'
;
; Archive created at 2026-12-31 19:49:16 UTC
;     dbname: openh2o
;
10; 2615 101 SCHEMA - tiger openh2o
11; 2615 102 SCHEMA - tiger_data openh2o
12; 2615 103 SCHEMA - topology openh2o
7532; 0 0 COMMENT - SCHEMA topology openh2o
7540; 0 0 ACL - SCHEMA tiger openh2o
2; 3079 104 EXTENSION - fuzzystrmatch 
7533; 0 0 COMMENT - EXTENSION fuzzystrmatch 
3; 3079 105 EXTENSION - postgis 
7534; 0 0 COMMENT - EXTENSION postgis 
4; 3079 106 EXTENSION - postgis_tiger_geocoder 
7535; 0 0 COMMENT - EXTENSION postgis_tiger_geocoder 
5; 3079 107 EXTENSION - postgis_topology 
7536; 0 0 COMMENT - EXTENSION postgis_topology 
300; 1259 201 TABLE public site_topology_note openh2o
301; 1259 202 TABLE public topology openh2o
302; 1259 203 TABLE public tiger openh2o
5619; 0 111 TABLE DATA tiger geocode_settings openh2o
5620; 0 112 TABLE DATA tiger pagc_gaz openh2o
5624; 0 113 TABLE DATA topology topology openh2o
5625; 0 114 TABLE DATA topology layer openh2o
5700; 0 201 TABLE DATA public site_topology_note openh2o
5701; 0 202 TABLE DATA public topology openh2o
5702; 0 203 TABLE DATA public tiger openh2o
7702; 0 0 SEQUENCE SET topology topology_id_seq openh2o
EOL
}
# The lines of the listing that were left out: everything not sent back to pg_restore as it was.
left_out() { grep -v '^;' "$S/listing" | while IFS= read -r line; do grep -qxF -- "$line" "$S/list.out" || printf '%s\n' "$line" | sed 's/^[^;]*; [0-9]* [0-9]* //; s/ openh2o$//; s/ *$//'; done; }

setup 15; old_listing > "$S/listing"; run "$DUMP" --yes
EXPECT='SCHEMA - tiger
SCHEMA - tiger_data
ACL - SCHEMA tiger
EXTENSION - postgis_tiger_geocoder
COMMENT - EXTENSION postgis_tiger_geocoder
TABLE DATA tiger geocode_settings
TABLE DATA tiger pagc_gaz'
check "15 an older backup: exactly the geocoder and its schemas are left out" '[ $RC = 0 ] && [ "$(left_out)" = "$EXPECT" ]'
check "15 the number left out is logged" 'says "left out 7 entries of the unused add-on postgis_tiger_geocoder"'
check "15 pg_restore loads only the listed entries, from the copy in the container" 'grep -F "pg_restore --no-owner" "$S/calls.log" | grep -F -- "-L \"\$1/list\"" | grep -qF "\"\$1/dump\" sh $(box)"'
check "15 the dump is copied in and listed before the website stops or the database is dropped" '
  a=$(at "cat >\"\$1/dump\""); b=$(at "pg_restore -l"); c=$(at "compose stop web"); d=$(at "dropdb")
  [ "${a:-0}" -gt 0 ] && [ "${b:-0}" -gt "$a" ] && [ "${c:-0}" -gt "$b" ] && [ "${d:-0}" -gt "$c" ]'
check "15 the copy is private and is removed, as are the lists" 'grep -F "cat >\"\$1/dump\"" "$S/calls.log" | grep -qF "umask 077" && box_removed && no_temp_files'

# A site table inside an add-on's schema: the schema and the table stay, the add-on's rows do not.
setup 16; { old_listing; cat <<'EOL'
303; 1259 204 TABLE tiger site_parcels openh2o
5703; 0 204 TABLE DATA tiger site_parcels openh2o
6000; 2606 205 CONSTRAINT tiger site_parcels site_parcels_pkey openh2o
EOL
} > "$S/listing"; run "$DUMP" --yes
EXPECT='SCHEMA - tiger_data
EXTENSION - postgis_tiger_geocoder
COMMENT - EXTENSION postgis_tiger_geocoder
TABLE DATA tiger geocode_settings
TABLE DATA tiger pagc_gaz'
check "16 a site table inside the tiger schema is kept, with its schema" '[ $RC = 0 ] && [ "$(left_out)" = "$EXPECT" ]'

# A topology the site made itself: a trigger on its tables calls a function of postgis_topology.
setup 21; { old_listing; cat <<'EOL'
13; 2615 301 SCHEMA - canals openh2o
304; 1259 302 TABLE canals edge_data openh2o
305; 1259 303 TABLE canals relation openh2o
5704; 0 302 TABLE DATA canals edge_data openh2o
7000; 2620 304 TRIGGER canals relation relation_integrity_checks openh2o
EOL
} > "$S/listing"; run "$DUMP" --yes
check "21 a site's own topology is loaded with the add-on, its list and its triggers" '[ $RC = 0 ] && ! left_out | grep -qE "topology|canals" && says "left out 7 entries"'

# Without the add-ons, schemas of these names are the site's own or empty: everything is loaded.
setup 17; cat > "$S/listing" <<'EOL'
; a backup made after the upgrade
10; 2615 101 SCHEMA - tiger openh2o
11; 2615 102 SCHEMA - tiger_data openh2o
12; 2615 103 SCHEMA - topology openh2o
7532; 0 0 COMMENT - SCHEMA topology openh2o
3; 3079 105 EXTENSION - postgis 
300; 1259 201 TABLE public site_topology_note openh2o
5624; 0 113 TABLE DATA topology layer openh2o
EOL
run "$DUMP" --yes
check "17 a backup without the add-ons loses nothing" '[ $RC = 0 ] && says "left out 0 entries" && [ "$(left_out)" = "" ] && [ -s "$S/list.out" ]'

# (18) the dump cannot be copied in or listed: the database and the website are left alone.
for why in copy_fail list_fail; do
  setup "18$why"; : > "$S/$why"; run "$DUMP" "$MEDIA" --yes
  check "18 $why: exit 1, nothing changed" '[ $RC = 1 ] && says "Nothing was changed" && not_called "compose stop" && not_called dropdb && not_called "pg_restore --no-owner"'
  check "18 $why: the copy, the lists and the marker are removed" 'box_removed && no_temp_files && no_marker'
done

# (19) the copy is removed when the load fails, and when the script is interrupted.
setup 19; : > "$S/restore_fail"; run "$DUMP" --yes
check "19 a failed load removes the copy and the lists" '[ $RC = 1 ] && box_removed && no_temp_files'
setup 20; : > "$S/interrupt"; run "$DUMP" --yes
check "20 an interrupted restore removes the copy, the lists and the marker" '[ $RC != 0 ] && not_called "compose start web" && box_removed && no_temp_files && no_marker'

# run-sync.sh: skips while the marker exists, unchanged otherwise.
run_sync() {
  OUT=$(cd "$CO" && PATH="$T/bin:$PATH" OPENH2O_DIR="$CO" OPENH2O_LOG_DIR="$LOGS" "$SH" scripts/run-sync.sh cdec usgs 2>&1)
  RC=$?
}
setup 12; : > "$CO/.restore-in-progress"; run_sync
check "12 run-sync exits 0 without syncing while the marker exists" '[ $RC = 0 ] && [ ! -s "$S/calls.log" ] && grep -q "restore in progress, sync skipped" "$LOGS/sync.log"'
setup 13; run_sync
EXPECT='marker=0 docker compose up -d
marker=0 docker compose exec -T web python manage.py sync_source cdec
marker=0 docker compose exec -T web python manage.py sync_source usgs'
check "13 with no marker run-sync makes exactly the calls it always made" '[ $RC = 0 ] && [ "$(sed "s/ *$//" "$S/calls.log")" = "$EXPECT" ]'

# backup.sh from the real repo agrees with the bypass restore.sh uses.
check "14 restore.sh sets the bypass backup.sh reads" 'grep -q "OPENH2O_IGNORE_RESTORE_MARKER=1" "$REPO/scripts/restore.sh" && grep -q "OPENH2O_IGNORE_RESTORE_MARKER" "$REPO/scripts/backup.sh"'

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
