#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# An agency's upgrade: `make upgrade`. Backs up, updates the code, rebuilds, checks, and stamps the
# new version into the footer. It is NOT `make deploy`, which is the demonstration host's
# own target and replaces the database with a canned one.
#
# In order:
#   1. git fetch (changes nothing in the working tree). An operator can edit a tracked file by
#      hand. The upgrade stops on a locally edited file only when this update also changes
#      that file; the script names it and stops before the backup, before anything changes. Edited files the
#      update does not touch are kept, and listed.
#   2. scripts/backup.sh. If it fails: "Upgrade stopped: the backup failed. Nothing was changed."
#   3. git merge --ff-only @{upstream} (the commit step 1 fetched, so there is no second fetch
#      that could land a different commit). A branch that cannot fast-forward stops here, before
#      anything is rebuilt.
#   4. The new version is `git describe --tags --always`, worked out AFTER step 3 (the Makefile's
#      own APP_VERSION is fixed when make starts, before the update). No --dirty: a site whose
#      Caddyfile names its own domain is not running a different version. Then
#      APP_VERSION=<new> docker compose up -d --build for the whole stack, then
#      `docker compose restart caddy` every time (up --build does not reload the Caddyfile).
#   5. Waits for the web container to report healthy (bounded). On timeout, or when step 4 fails,
#      it prints the website's last 50 log lines, names the old version and the backup to restore
#      from, and exits 1.
#   6. run_health_checks, then prints the old version, the new version and the backup file name.
#   7. After a good upgrade, refreshes the installed schedule so a job the update added to
#      crontab.txt takes effect: when the schedule carries the `# BEGIN OpenH2O schedule` marker,
#      scripts/install-cron.sh rewrites that block, keeping the log folder the block names.
#      A schedule without the marker is left alone, with one sentence naming `make install-cron`.
#
# Environment (all optional):
#   OPENH2O_DIR          the checkout (default: the folder above scripts/)
#   OPENH2O_LOG_DIR      where backup.log goes (default: backups/logs in the checkout)
#   CRONTAB              the command that reads and writes the schedule (default: crontab)
#   UPGRADE_WAIT_TRIES   how many health polls to make (default 90)
#   UPGRADE_WAIT_SECS    seconds between polls (default 5)
set -uo pipefail

OPENH2O_DIR="${OPENH2O_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
export OPENH2O_DIR
export OPENH2O_LOG_DIR="${OPENH2O_LOG_DIR:-$OPENH2O_DIR/backups/logs}"
TRIES="${UPGRADE_WAIT_TRIES:-90}"
SECS="${UPGRADE_WAIT_SECS:-5}"

cd "$OPENH2O_DIR" 2>/dev/null || { echo "Upgrade stopped: cannot cd to $OPENH2O_DIR. Nothing was changed." >&2; exit 1; }

if [ -f .restore-in-progress ]; then
  echo "Upgrade stopped: a restore is in progress (.restore-in-progress exists). Nothing was changed." >&2
  exit 1
fi

# 1. Fetch, then look at what is edited here against what the update changes.
git fetch >/dev/null 2>&1 || { echo "Upgrade stopped: git fetch failed (is this server online?). Nothing was changed." >&2; exit 1; }
git rev-parse --abbrev-ref '@{upstream}' >/dev/null 2>&1 \
  || { echo "Upgrade stopped: this branch does not track a remote branch. Nothing was changed." >&2; exit 1; }

edited=$(git status --porcelain --untracked-files=no | cut -c4-)
incoming=$(git diff --name-only HEAD '@{upstream}')
clash="" kept=""
for f in $edited; do
  if printf '%s\n' "$incoming" | grep -qxF -- "$f"; then clash="$clash $f"; else kept="$kept $f"; fi
done
if [ -n "$clash" ]; then
  for f in $clash; do
    echo "Upgrade stopped: this update changes $f, which has local edits on this server. Nothing was changed. Save a copy of your edits, run \`git checkout -- $f\`, run \`make upgrade\` again, then put your edits back." >&2
    if [ "$f" = crontab.txt ]; then
      echo "The installed schedule is a copy, so crontab.txt's edits are already in effect and can be discarded." >&2
    fi
  done
  exit 1
fi
[ -z "$kept" ] || echo "Keeping your local edits to:$kept (this update does not change them)."

# 2. Back up first.
if ! bash "$OPENH2O_DIR/scripts/backup.sh"; then
  echo "Upgrade stopped: the backup failed. Nothing was changed." >&2
  exit 1
fi
backup_file=$(sed -n 's/.*"dump_file": *"\([^"]*\)".*/\1/p' backups/last-backup.json 2>/dev/null)
media_file=$(sed -n 's/.*"media_file": *"\([^"]*\)".*/\1/p' backups/last-backup.json 2>/dev/null)

# 3. Update the code.
old_sha=$(git rev-parse HEAD)
old_version=$(git describe --tags --always)
git merge --ff-only '@{upstream}' \
  || { echo "Upgrade stopped: this branch cannot fast-forward to the update (it has commits of its own). Nothing was rebuilt. The backup is backups/$backup_file." >&2; exit 1; }

# What to read and what to go back to, for an upgrade that stops after the code has moved.
stopped_after_update() {
  docker compose logs --tail 50 web
  echo "$1 The website's last 50 log lines are above." >&2
  echo "The version before the upgrade was $old_version ($old_sha)." >&2
  echo "The backup taken before anything changed: backups/$backup_file and backups/$media_file" >&2
  exit 1
}

# 4. Rebuild the whole stack stamped with the new version. Caddy waits for a healthy website, so a
# website that stops at its start (a failed database step) usually fails this command.
new_version=$(git describe --tags --always)
APP_VERSION="$new_version" docker compose up -d --build \
  || stopped_after_update "Upgrade stopped: docker compose up --build failed."
# Caddy reads the Caddyfile only when it starts, and `up -d --build` leaves it running. Restart
# it every time rather than only when the Caddyfile changed between old_sha and new_sha: on a
# site that ran `git pull` by hand first, both are the same commit and a changed Caddyfile would go unread.
docker compose restart caddy

# 5. Wait for the website to be healthy.
healthy=0 i=0
while [ "$i" -lt "$TRIES" ]; do
  cid=$(docker compose ps -q web 2>/dev/null)
  state=$([ -n "$cid" ] && docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null)
  if [ "$state" = healthy ]; then healthy=1; break; fi
  i=$((i + 1))
  sleep "$SECS"
done
if [ "$healthy" != 1 ]; then
  stopped_after_update "Upgrade failed: the web container did not become healthy."
fi

# 6. Health checks and the summary.
docker compose exec -T web python manage.py run_health_checks
health_rc=$?
echo ""
echo "Old version: $old_version"
echo "New version: $new_version"
echo "Backup:      backups/$backup_file and backups/$media_file"
if [ "$health_rc" != 0 ]; then
  echo "run_health_checks reported a problem (exit $health_rc). Read its output above." >&2
  exit 1
fi

# 7. Refresh the installed schedule, so a job this update added to crontab.txt takes effect.
crontab_cmd=${CRONTAB:-crontab}
installed=$("$crontab_cmd" -l 2>/dev/null || true)
if printf '%s\n' "$installed" | grep -q '^# BEGIN OpenH2O schedule'; then
  block_logdir=$(printf '%s\n' "$installed" | awk '
    /^# BEGIN OpenH2O schedule/ { inblock = 1; next }
    /^# END OpenH2O schedule/ { inblock = 0 }
    inblock && /^OPENH2O_LOG_DIR=/ { sub(/^OPENH2O_LOG_DIR=/, ""); print; exit }
  ')
  if ! (
    if [ -n "$block_logdir" ]; then export OPENH2O_LOG_DIR="$block_logdir"; else unset OPENH2O_LOG_DIR; fi
    bash "$OPENH2O_DIR/scripts/install-cron.sh"
  ); then
    echo "The upgrade finished, but the installed schedule was not refreshed. Run \`make install-cron\` to refresh it." >&2
  fi
else
  echo "The installed schedule was not written by \`make install-cron\`, so the upgrade did not refresh it. Run \`make install-cron\` to install the jobs in crontab.txt (DEPLOY.md, Scheduled jobs)."
fi
exit 0
