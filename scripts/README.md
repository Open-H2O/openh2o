# scripts/

This folder holds tooling that runs beside the product, apart from the site people use. Each script opens with a header comment that says what it does and why. This page lists the scripts and how to run them, and that header has the rest of the detail.

The first part covers the scripts a site operator runs. The second covers the tools a contributor runs.

## Running a site

These scripts back the site up, restore it, upgrade it, and put its scheduled jobs in place.

### Backing up

`scripts/backup.sh` backs up the database and the uploaded files. It reads the database dump back after writing it. A dump that cannot be listed, or that holds too few tables, fails the run. More in DEPLOY.md section 11, "Backups and restore".

It writes these files to `backups/` in the checkout:

- `openh2o-<stamp>.dump`, the database
- `media-<stamp>.tar.gz`, the uploaded files
- `last-backup.json`, the last good run
- `last-backup-failure.json`, why the last run failed

It runs on the schedule every night at 1:25, and `make upgrade` runs it before changing anything. To run it by hand:

```
scripts/backup.sh
```

Run by hand, it prints one line that says what it wrote or why it failed.

Two settings change what it does:

- `OPENH2O_BACKUP_KEEP` is how many dumps and media files to keep. The default is 14.
- `OPENH2O_NTFY_URL` is an ntfy topic URL that a failed backup posts to.

### Restoring from a backup

`scripts/restore.sh` replaces every record on the site with the backup's records. It refuses to run without `--yes`. More in DEPLOY.md section 11, "Backups and restore".

```
scripts/restore.sh backups/openh2o-20261019-012501.dump backups/media-20261019-012501.tar.gz --yes
```

The media file is optional.

It runs `scripts/backup.sh` before the restore begins, so that a mistaken restore can itself be undone. The restore stops if that backup fails.

The scheduled sync and backup skip while the restore runs.

It does the following when the restore is done:

1. It starts the website again, which brings a backup from an older version up to this one.
2. It waits until the website is healthy.
3. It prints every table's row count.
4. It runs the health checks.

### Upgrading

An organization upgrades its own site with this command, which runs `scripts/upgrade.sh`:

```
make upgrade
```

Never use `make deploy` to upgrade. That target belongs to the demonstration host and replaces the database with the demonstration snapshot. More in DEPLOY.md section 11, "Upgrades".

The upgrade goes through these steps in order:

1. It looks for files you have edited locally. The upgrade stops before anything changes and names the file if the update also changes one of them. Edited files that the update does not touch are kept and listed.
2. It runs `scripts/backup.sh`. It prints "Upgrade stopped: the backup failed. Nothing was changed." if the backup fails.
3. It updates the checkout by fast-forward only. The upgrade stops before anything is rebuilt if the branch cannot fast-forward. It then rebuilds the whole stack and restarts Caddy.
4. It waits for the website to report healthy. It prints the last 50 log lines on a timeout and names the backup to restore from.
5. It runs the health checks and prints the old version, the new version and the backup file name.
6. It refreshes the installed schedule after a good upgrade if `make install-cron` wrote it. It names `make install-cron` if that command did not write it.

### Putting the scheduled jobs in place

The scheduled jobs are listed in `crontab.txt` in the checkout. They cover data sync, the nightly backup, the calculation, health checks, the OpenET sync and pruning old data. More in DEPLOY.md section 11, "Scheduled jobs".

This command runs `scripts/install-cron.sh`:

```
make install-cron
```

It writes the jobs into the schedule as one block between two marker lines. Every other line in the schedule stays as it is.

The block sets three values:

- `OPENH2O_DIR` is this checkout.
- `OPENH2O_LOG_DIR` comes from the environment. It is `$HOME/openh2o-logs` when the environment has none.
- `OPENH2O_NTFY_URL` is set only when you have set it.

Running the command again replaces its own block. A changed `crontab.txt` then takes effect, and no job runs twice. To choose the log folder:

```
make install-cron OPENH2O_LOG_DIR=/var/log/openh2o
```

The schedule may already hold OpenH2O jobs without the markers. The script then stops, says which lines to delete, and changes nothing.

`scripts/windows/install-schedule.ps1` does the same job on a computer that runs OpenH2O in Docker Desktop. It creates one Task Scheduler task per job, in an OpenH2O folder.

```
powershell -ExecutionPolicy Bypass -File scripts\windows\install-schedule.ps1
```

`-LogDir` chooses the log folder. `-List` prints the tasks and changes nothing.

Each task runs as the account that installed it, and only while that account is signed in. The script does not store a password or need administrator rights.

### Data sync

`scripts/run-sync.sh` runs the outside data sources you name, one after another. The sync jobs on the schedule call it. More in DEPLOY.md section 11, "Data sync".

The schedule runs this every hour:

```
run-sync.sh cdec usgs
```

And this every day at 2:00:

```
run-sync.sh dwr_wdl dwr_sgma noaa cimis
```

What it does when it runs:

- It starts the containers first if they are down.
- It writes `sync.log` in `OPENH2O_LOG_DIR`.
- It posts to `OPENH2O_NTFY_URL` when a source fails.
- It skips while a restore runs.

## Contributor tools

These tools are for people who change OpenH2O itself.

### Checking for security fixes

`scripts/security_check.py` fails when a fix exists that this repository does not have. It checks three things:

- every version in `requirements.lock`, against the advisories OSV holds
- the PostgreSQL release in the database image, against the newest release of its major version
- the end of support of Django, PostgreSQL and Python, from 180 days before each date

```
uv run --no-project --with packaging python scripts/security_check.py
```

`--part advisories`, `--part postgresql` or `--part support` runs one part. `--root DIR` checks another checkout. The `postgresql` part needs Docker.

The "Security check" workflow runs it every week. GitHub turns that schedule off after 60 days without repository activity, and in a fork it is off until the owner turns it on.

### Walking a deployment shape

Two scripts work together. `scripts/shape_stack.sh` stands up one of six deployment shapes on a fresh instance. `scripts/walk.py` then walks that shape through its real screens.

The module lists for the six shapes are in `scripts/shape_stack.sh`. Shape 2 is drinking water only. Shape 6 runs the default modules.

This command builds, starts, checks, seeds and verifies shape 1, then prints its `OPENH2O_MODULES`:

```
scripts/shape_stack.sh up 1
```

This one loads a page:

```
scripts/walk.py --shape 1 get /
```

This one removes the stack, its volumes and its override file:

```
scripts/shape_stack.sh down 1
```

Shape 1 signs in as `shape1@local.test` with `password123`, and shape `<n>` signs in as `shape<n>@local.test`. This is a development login on localhost. Each shape's web container listens on `810<n>`.

Every stack is its own `openh2o-shape-<n>` Compose project. The override file goes in the temporary folder and never in the repository.

`scripts/walk.py` is a text-mode browser. Its commands are `login`, `get`, `click`, `fill`, `shot` and `js`. It needs `playwright` on the host. It uses a headless Chrome on port 9222 if one is listening, and a private headless Chromium if not.

Its page report prints a `PAGE ACTIONS` line. That line lists the controls in the page header, above the main content, where a person sees them first. Check the control against that line if a walk log says it is missing.

### Listing new wording

`scripts/new_wording.py` lists each sentence and label that a change puts on a screen or in a guide. It exists so that the words are read before the screens are built.

```
scripts/new_wording.py --since BASE
```

The flags:

- `--since BASE` names the commit. Every run uses it.
- `--drawing FILES` reads the words in a mock-up.
- `--rows FILES` exits 1 on a line that is in no row of those files.

It runs on the host and needs only git and the standard library. The script's header has the rest.

### Checking commit messages

```
scripts/check_commit_message.py <message file>
```

This check refuses a commit message that names the maintainer or points at the maintainer's private planning record. It prints each refused line with its reason and exits 1.

The patterns come from `tests/test_no_planning_references.py`. A clone can add more words in `.git/info/commit-words`. That file is never committed.

To check the commits in a range:

```
scripts/check_commit_message.py --range <base>..<head>
```

The tests workflow runs this on each push to main.

To install the hooks:

```
make hooks
```

This runs `scripts/install-hooks.sh`, which installs `scripts/git-hooks/commit-msg` and `scripts/git-hooks/pre-push`. The commit-msg hook runs the check above.

The pre-push hook runs `scripts/test_reasons.py check`. It refuses a push while a `Test-Change:` line is missing.

### Listing the reasons a release will ask for

```
scripts/test_reasons.py check
```

This lists the `Test-Change:` lines that the release check will ask for. It does not run any tests.

It asks for one line per old test file that the range changed or deleted. It also asks for one line per old test that names a changed file under `tests/`. Write each line in the commit that changes the test, while the reason is still known.

The flags:

- `--base live` is the default. It reads the commit that openh2o.com runs and keeps it for an hour.
- `--base COMMIT` works without a network connection.
- `--json` prints everything.

Exit status:

- 0 means every line is there.
- 1 means lines are missing.
- 3 means the live commit cannot be read.

It runs on the host and needs only git and the standard library.

### Listing the printed figures a change moved

`scripts/figures_moved.py` compares two figures files. `NOW` is the one the demonstration release test wrote. The other is a stored figures file.

```
scripts/figures_moved.py [--before FILE | --base-commit COMMIT [--repo DIR]] NOW [--tsv OUT]
```

The flags choose the stored file:

- `--before FILE` reads that file.
- `--base-commit COMMIT` reads `tests/data/demonstration_figures_before.json` at that commit.
- It reads that file in the current folder when neither flag is given.

It prints one tab-separated line per moved value. Each line has four fields:

- path: the water year, the section, then the keys
- before
- now
- change: now minus before, or empty

After those lines comes a summary. The summary gives how many values moved, the moves per water year and section, and the ten largest moves. It prints "No printed figure moved." if nothing moved.

`--tsv OUT` writes the per-value lines to `OUT` under a header line. The summary still prints.

It reports and exits 0 whether or not figures moved; the release test is the gate. The person who made the change decides whether a move is intended.

It runs on the host with `python3` and needs only the standard library. `--base-commit` also needs git. `make figures-moved` runs it:

```
make figures-moved BASE=<commit> TSV=<file>
```

### Checking table balance

`scripts/table_check.py` signs in to a running site and visits a sample of the pages it can reach by GET: one page per URL shape, up to 15 for a shape with a column rule, and 400 pages at most. It runs `scripts/table_balance.js` on each one at 1,024, 1,440 and 1,730 px.

It exits 1 and names each table that has any of these faults:

- a column rule with unequal sides
- headers that sit off their figures
- bracket labels that sit off their figures or underlines
- a pinned header that lets the rows beneath it show through

`LOGIN` is an account that can read every page. Put its password in `TABLE_CHECK_PASSWORD` and use this to run it:

```
make table-check BASE=https://localhost LOGIN=you@example.org
```

It runs on the host and needs `playwright` there. It uses a headless Chrome on port 9222 if one is listening, and a private headless Chromium if not.
