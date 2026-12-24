# OpenH2O: Development Shortcuts
#
# Usage: make <target>
# Run `make help` to see all available targets.

COMPOSE = docker compose
EXEC    = $(COMPOSE) exec web python manage.py

# Build version stamp from git, baked into the image and shown in the app footer.
# Recomputed inside `deploy` after the reset so it reflects the deployed commit.
VERSION := $(shell git describe --tags --always --dirty 2>/dev/null || echo dev)
export APP_VERSION = $(VERSION)

.PHONY: help up down build logs shell dbshell migrate makemigrations health prune hooks \
        createsuperuser collectstatic seed seed-water-types \
        seed-data-sources seed-report-templates seed-water-right-types \
        seed-well-types demo remove-demo \
        check test test-release table-check contrast-check figures-moved test-droppable golden-update dev-up dev-css guard-fresh fresh snapshot-demo reset-demo calc-rebuild verify-clean install-cron show-cron sync guard-prod guard-demo-host deploy rebuild-golden \
        verify-candidate promote-golden ci-gate release upgrade guard-demo-target

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------------------
# Docker Compose
# ---------------------------------------------------------------------------

up: guard-prod ## Start all services (refuses under .production-lock; to upgrade a live site use `make upgrade`)
	$(COMPOSE) up -d --build

down: guard-prod ## Stop all services (refuses in prod)
	$(COMPOSE) down

build: guard-prod ## Rebuild containers without starting (refuses under .production-lock; to upgrade a live site use `make upgrade`)
	$(COMPOSE) build

# Which ref `deploy` ships. A deliberate branch-deploy door: it lets a release be
# rehearsed against a throwaway branch (which is how the refusal path is proved)
# and it retires the old manual workaround of resetting to a branch first
# instead of running make deploy.
REF ?= origin/main

# A REFUSED promotion has to alert somebody.
#
# `scripts/_demo-lib.sh` reads OPENH2O_NTFY_URL out of the SHELL environment,
# and promote-golden.sh runs on the HOST. Nothing under scripts/ sources .env —
# that file is consumed by `docker compose` to populate the CONTAINER's
# environment, so a key placed there never reaches the deploy path. The topic
# was set only inline on the crontab lines, which is why the nightly jobs alert
# and `make deploy` was silent.
#
# So the Makefile lifts the key out of .env itself and exports it for every
# recipe. `?=` means an operator's own `OPENH2O_NTFY_URL=… make deploy` still
# wins; a host whose .env has no such key gets an empty value and alerting stays
# disabled exactly as before, which is the case for most deployments.
#
# HARDCODE NO URL HERE. The repository ships the mechanism, never an address —
# this platform is meant to be self-deployed by agencies who have their own.
OPENH2O_NTFY_URL ?= $(shell sed -n 's/^OPENH2O_NTFY_URL=//p' .env 2>/dev/null | tail -1)
export OPENH2O_NTFY_URL

# THE ORDER BELOW IS LOAD-BEARING. Three things about it will look like waste to
# the next person who reads it, and all three are deliberate:
#
#   1. THE REBUILD RUNS AFTER `git reset`, NEVER BEFORE. Gate 3 refuses a
#      candidate whose source_commit is not HEAD, and refuses a -dirty tree.
#      Building first would fail every deploy, and the fix for that is not a
#      bypass flag — it is this ordering.
#   2. THE GATES RUN BEFORE `up -d --build`. Make aborts a target on the first
#      non-zero line, so a refused promotion stops the deploy with the OLD code
#      still serving, the OLD golden still installed, and the demo database
#      untouched. That is the strongest failure state available, and it is why
#      this order was chosen over ship-code-first.
#   3. promote-golden.sh RE-RUNS the gates even though nothing changed since
#      rebuild-golden.sh. That costs a few minutes per deploy and is deliberate:
#      promotion trusts no marker written by an earlier step. Do not
#      add a fast path.
#
# snapshot-demo.sh is deliberately ABSENT. It re-stamped the golden from the
# live database it had just restored — a closed loop, and the mechanism that let
# production's demonstration content drift out of reach of the repository for
# eight weeks. The repository is the source of truth now.
# THE MARKER IS A POSITIVE OPT-IN, AND THAT DIRECTION IS THE WHOLE POINT.
#
# `deploy` is the maintainer's own path for the public canned demonstration. It
# is destructive to everybody else: `git reset --hard` discards an operator's
# edited Caddyfile and every other local change, and reset-demo.sh restores the
# demonstration snapshot OVER the live database. `make help` lists it beside
# `up` and `down`, and its name is exactly what a new operator reaches for.
#
# So the guard refuses by DEFAULT and only the demo host opts in, rather than
# trying to detect "is this production" — a detector is wrong the one time it
# matters. `.demo-host` means "this checkout IS the public demonstration and its
# database is disposable"; it is gitignored and lives on the demo host alone.
#
# ⚠ DO NOT reuse `.production-lock` for this. It means "this checkout is
# PROTECTED" — the opposite claim — and an agency running real data might very
# reasonably create one after reading guard-prod below, which would arm this
# trap on the exact deployment that must never fire it. Both markers belong on
# the demo host, and they mean opposite things.
guard-demo-host:
	@if [ ! -f .demo-host ]; then \
		echo ""; \
		echo "  This command is only for the public demonstration site, and this"; \
		echo "  checkout is not marked as that site. Nothing was done."; \
		echo ""; \
		echo "  It would run git reset --hard here, losing uncommitted changes to"; \
		echo "  tracked files, build the demonstration database and restore it over"; \
		echo "  the live database. The records on this site would be replaced by"; \
		echo "  demonstration data."; \
		echo ""; \
		echo "  Use make upgrade, never make deploy, to upgrade a site. It backs up"; \
		echo "  first, stops if the backup fails, updates the code and the database"; \
		echo "  structure, and keeps your records. Steps: DEPLOY.md, section 11, Upgrades."; \
		echo ""; \
		echo "  Create the marker file once if this is the public demonstration site."; \
		echo "  Never create it on a site that holds records:"; \
		echo "      touch .demo-host"; \
		echo ""; \
		exit 1; \
	fi

# THE CI GATE. `deploy` refuses a commit whose `tests` run on GitHub did not
# pass, BEFORE its `git reset --hard`, so a red, still-running or never-tested
# commit leaves the old code, the old golden and the demo database exactly as
# they were. Three things about it are deliberate:
#
#   1. The gate resolves REF to one full SHA and `deploy` resets to THAT SHA,
#      read back from .deploy-verified-sha, never to $(REF) again. origin/main
#      moving between the check and the reset cannot ship a commit nobody
#      checked.
#   2. .deploy-verified-sha is deleted first thing on every run, so a file left
#      by an earlier run can never stand in for this run's check.
#   3. It FAILS CLOSED. When GitHub cannot be asked (no network, an HTTP error,
#      the anonymous rate limit of 60 requests an hour), the deploy is refused
#      and the reason printed. It does not fall back to running the suite here:
#      the suite needs PostGIS in Docker and takes close to half an hour, on the
#      machine serving the live site. Wait and retry, or check the run by hand.
#
# `make ci-gate REF=<sha>` runs the check alone and changes nothing but the
# marker file. CI_REPO names the repository whose Actions runs are asked; a
# fork that runs its own `tests` workflow sets CI_REPO=<owner>/<name>.
CI_REPO ?= Open-H2O/openh2o

ci-gate: ## Refuse unless REF's `tests` run on GitHub passed (make deploy runs this before its reset); REF=<sha> to check one commit
	@rm -f .deploy-verified-sha
	git fetch origin
	@sha=$$(git rev-parse --verify --quiet "$(REF)^{commit}") || { \
		echo ""; \
		echo "  REFUSING: '$(REF)' is not a commit in this checkout, even after git fetch origin."; \
		echo ""; \
		exit 1; \
	}; \
	python3 scripts/ci_gate.py --fetch --repo "$(CI_REPO)" --workflow tests.yml --sha "$$sha" || { \
		code=$$?; \
		echo ""; \
		echo "  REFUSING to deploy $$sha: its \`tests\` run did not pass, or GitHub could not be asked (ci_gate exit $$code)."; \
		echo "  Nothing was changed. Deploy a commit whose run is green, or wait for this one's run to finish."; \
		echo ""; \
		exit 1; \
	}; \
	echo "$$sha" > .deploy-verified-sha; \
	echo "ci-gate: $$sha passed its tests run; wrote .deploy-verified-sha"

deploy: guard-demo-host ## REFUSES unless this checkout is the demo host (.demo-host) and REF's `tests` run passed (ci-gate). It resets code to that commit and REPLACES THE LIVE DATABASE with the demonstration snapshot; agencies upgrade via DEPLOY.md §11
	@$(MAKE) --no-print-directory ci-gate REF="$(REF)"
	sha=$$(cat .deploy-verified-sha) && test -n "$$sha" && git reset --hard "$$sha"
	@echo ""
	@echo "Building the demonstration database from this commit in a temporary stack, into candidate.dump. The live database and golden snapshot are untouched until the four checks pass…"
	bash scripts/rebuild-golden.sh
	@echo ""
	@echo "Running the four promotion gates. A refusal here stops the deploy with the old code and the old golden both still in place…"
	bash scripts/promote-golden.sh
	# up the WHOLE stack, not just web: caddy must be recreated so it picks up
	# the readiness gate (depends_on: service_healthy) and reloads the Caddyfile
	# (the lb_try_duration retry). `up -d --build web` alone leaves caddy on its
	# old config, so a Caddyfile/compose change would silently never deploy.
	APP_VERSION=$$(git describe --tags --always --dirty 2>/dev/null || echo dev) $(COMPOSE) up -d --build
	@echo ""
	@echo "Restoring the newly promoted golden into the live database…"
	FORCE=1 bash scripts/reset-demo.sh
	@echo ""
	@echo "Deployed $$(git describe --tags --always --dirty)."
	@echo "  The demonstration database was BUILT from this commit, passed all four gates,"
	@echo "  and was promoted to golden (the previous golden is backed up beside it as"
	@echo "  golden.dump.bak-pre-<version>-<date>). The live database now holds that build,"
	@echo "  and so will every nightly reset until the next deploy."

# An agency's upgrade, and NOT `make deploy` (the demonstration host's own target, above). It is
# deliberately not behind guard-prod: upgrading a live site is its job, so it runs under a
# .production-lock too. scripts/upgrade.sh backs up first, stops if the backup fails, and
# computes the new version itself AFTER it updates the code, because APP_VERSION at the top of
# this file is worked out when make starts, before the update.
upgrade: ## Back up this site, then update the code, rebuild and check the site is healthy. Stops if the backup fails. For a site that holds its own records; runs under .production-lock.
	@bash scripts/upgrade.sh

# `make deploy` checks before it ships and nothing after. `make release` (and deploy.sh, which
# runs the same script from origin/main) first asks GitHub for a green deploy-checks run of REF
# against the live commit and refuses without one, then runs make deploy, then asks the live home
# page for its title and the new version, and when that fails puts the previous code, web image
# and demonstration database back in the same run. Exit codes are in the header of
# scripts/release.sh.
release: guard-demo-host ## Refuse without a green deploy-checks run for REF against the live commit, then make deploy and a smoke test of the live home page; a failure puts the previous release back (scripts/release.sh); REF=<sha>
	bash scripts/release.sh REF="$(REF)"

logs: ## Tail web container logs
	$(COMPOSE) logs -f web

# ---------------------------------------------------------------------------
# Django Management
# ---------------------------------------------------------------------------

shell: ## Open Django shell_plus
	$(EXEC) shell_plus

dbshell: ## Open PostgreSQL shell
	$(COMPOSE) exec db psql -U openh2o -d openh2o

migrate: ## Run database migrations
	$(EXEC) migrate

makemigrations: ## Generate new migration files
	$(EXEC) makemigrations

createsuperuser: ## Create admin user
	$(EXEC) createsuperuser

collectstatic: ## Collect static files
	$(EXEC) collectstatic --noinput

check: ## Run Django system checks (deployment readiness)
	$(EXEC) check --deploy

verify-clean: ## Assert this install has reference data only (no demo/agency content)
	$(EXEC) verify_clean_install

guard-fresh: ## Fail loudly if the web image's source has drifted from the working tree
	@COMPOSE="$(COMPOSE)" bash scripts/assert-image-fresh.sh

# The development overlay (docker-compose.dev.yml) bind-mounts this folder over /app.
# DEV_BIND prints "bind" when the running web container is in that state: the real
# mount is asked, not a variable, so a stale shell cannot answer wrongly.
DEV_COMPOSE = $(COMPOSE) -f docker-compose.yml -f docker-compose.dev.yml
DEV_BIND = $$(id=$$($(COMPOSE) ps -q web 2>/dev/null); [ -n "$$id" ] && docker inspect -f '{{range .Mounts}}{{if eq .Destination "/app"}}{{.Type}}{{end}}{{end}}' $$id 2>/dev/null)

# T is the pytest path or node id; all of tests/ when it is not given.
T ?= tests/

dev-css: ## Compile static/css/output.css from this folder with the image's Tailwind binary (the bind mount hides the image's copy)
	$(COMPOSE) run --rm --no-deps -T -v "$$PWD":/src -w /src --entrypoint /app/tailwindcss web -i static/css/input.css -o static/css/output.css --minify

dev-up: guard-prod dev-css ## Start the stack with docker-compose.dev.yml: edits are live in the web container with no rebuild
	$(DEV_COMPOSE) up -d --build

# Parallel test workers (pytest-xdist). "auto" is one per CPU the container sees,
# so each machine uses what its Docker allows. Every worker builds its own test
# database first, and --dist loadfile keeps a file on one worker, so a run whose
# T is narrower than tests/ (usually one file) stays serial by default. TEST_WORKERS=0 runs
# serially, for debugging a failure; TEST_WORKERS=4 leaves CPUs free.
TEST_WORKERS ?= $(if $(filter-out tests/ tests,$(T)),0,auto)

# Tests marked `release` take many minutes each, so `make test` leaves them out, as
# tests.yml does; deploy-checks.yml runs them before a release. `make test-release`
# runs them here. MARK= (empty) runs everything in T, release tests included.
MARK ?= not release

test: ## Run the tests in T (a path or node id; all of tests/ when T is not given) except those marked release, pinned to local settings with every module on; waits on a lock so two runs never share the test database
	@if [ "$(DEV_BIND)" = "bind" ]; then \
		echo "guard-fresh skipped: docker-compose.dev.yml is in use, so the web container runs this folder's own source."; \
	else \
		$(MAKE) --no-print-directory guard-fresh; \
	fi
	python3 scripts/with_test_lock.py $(COMPOSE) exec -e OPENH2O_MODULES=all web python -m pytest $(T) -v --ds=config.settings.local -n $(TEST_WORKERS) --dist loadfile -m "$(MARK)"

table-check: ## Measure the data tables on a sample of a running site's pages at 1,024, 1,440 and 1,730 px and fail on one off balance (BASE=https://... LOGIN=email; the password from TABLE_CHECK_PASSWORD); runs on the host with playwright, see scripts/table_check.py
	@test -n "$(BASE)" -a -n "$(LOGIN)" || { echo "make table-check needs BASE=<site> LOGIN=<email>, and TABLE_CHECK_PASSWORD in the environment"; exit 2; }
	python3 scripts/table_check.py --base $(BASE) --login $(LOGIN)

contrast-check: ## Measure the contrast of every text on every page of a running site, in both themes, and fail on any too faint to read (BASE=https://... LOGIN=email THEME=light|dark|both; the password from CONTRAST_CHECK_PASSWORD); runs on the host with playwright, see scripts/contrast_check.py
	@test -n "$(BASE)" -a -n "$(LOGIN)" || { echo "make contrast-check needs BASE=<site> LOGIN=<email>, and CONTRAST_CHECK_PASSWORD in the environment"; exit 2; }
	python3 scripts/contrast_check.py --base $(BASE) --login $(LOGIN) --theme $(or $(THEME),both) $(ARGS)

test-release: ## Run only the tests marked release (many minutes each; deploy-checks.yml runs them before a release)
	@$(MAKE) --no-print-directory test MARK=release

# The release test that compares every figure the demonstration prints, in write mode into a file
# of its own; then scripts/figures_moved.py lists every value that differs from the stored file
# (as it is in the working tree, or at BASE=<commit>). Loads the demonstration: a few minutes.
# guard-fresh first, as `test` does: without it the container could run code older than the tree.
FIGURES_TEST = tests/test_year_reading_demonstration.py
figures-moved: ## List every printed demonstration figure that differs from the stored figures file (BASE=<commit> to read that file as it was at a commit); loads the demonstration, a few minutes
	@if [ "$(DEV_BIND)" = "bind" ]; then \
		echo "guard-fresh skipped: docker-compose.dev.yml is in use, so the web container runs this folder's own source."; \
	else \
		$(MAKE) --no-print-directory guard-fresh; \
	fi
	python3 scripts/with_test_lock.py $(COMPOSE) exec -e OPENH2O_MODULES=all -e YEAR_FIGURES_OUT=/tmp/figures-now.json web \
		python -m pytest $(FIGURES_TEST) --ds=config.settings.local -m release -p no:cacheprovider -q -rs
	$(COMPOSE) cp web:/tmp/figures-now.json figures-now.json
	python3 -I scripts/figures_moved.py $(if $(BASE),--base-commit $(BASE)) figures-now.json $(if $(TSV),--tsv $(TSV))

golden-update: ## Rewrite the golden files for the tests in T (required), then copy tests/golden out of the container unless docker-compose.dev.yml is in use
	@test -n "$(T)" -a "$(T)" != "tests/" || { echo "Usage: make golden-update T=tests/test_nav_golden.py"; exit 1; }
	@if [ "$(DEV_BIND)" = "bind" ]; then \
		echo "guard-fresh skipped: docker-compose.dev.yml is in use, so the web container runs this folder's own source."; \
	else \
		$(MAKE) --no-print-directory guard-fresh; \
	fi
	$(COMPOSE) exec -e OPENH2O_MODULES=all -e GOLDEN_UPDATE=1 web python -m pytest $(T) -v --ds=config.settings.local
	@if [ "$(DEV_BIND)" != "bind" ]; then \
		$(COMPOSE) cp web:/app/tests/golden/. tests/golden/ && echo "Copied tests/golden out of the container."; \
	fi

test-droppable: guard-fresh ## Prove every optional module can be dropped (see tests/droppability/README.md)
	$(COMPOSE) exec -e OPENH2O_MODULES=all web python -m pytest tests/test_droppability_acceptance.py -v --ds=config.settings.local -n $(TEST_WORKERS) --dist load

# ---------------------------------------------------------------------------
# Seed Data
# ---------------------------------------------------------------------------

seed: ## Run ALL required seed commands (reference data)
	$(EXEC) seed_data

seed-water-types: ## Seed water type definitions
	$(EXEC) seed_water_types

seed-data-sources: ## Seed external data source definitions
	$(EXEC) seed_data_sources

seed-report-templates: ## Seed report template definitions
	$(EXEC) seed_report_templates

seed-water-right-types: ## Seed water right type definitions
	$(EXEC) seed_water_right_types

seed-well-types: ## Seed well type definitions
	$(EXEC) seed_well_types

demo: guard-demo-target ## Load the demonstration data for the Merced Subbasin into this site. Refused before anything is written if the site already holds its own records or a module the demonstration needs is switched off.
	$(EXEC) load_demonstration

remove-demo: guard-demo-target ## Remove the demonstration data, leaving users, reference lists and settings
	$(EXEC) remove_demonstration

# ---------------------------------------------------------------------------
# Health & Maintenance
# ---------------------------------------------------------------------------

health: ## Run health checks
	$(EXEC) run_health_checks

prune: ## Prune old staging data and sync logs
	$(EXEC) prune_old_data

install-cron: ## Install crontab.txt in the schedule: this checkout's path and a log folder (OPENH2O_LOG_DIR=/path to choose it) are written for you; run again to refresh
	@bash scripts/install-cron.sh

hooks: ## Install the commit-message and pre-push checks in this clone (CONTRIBUTING.md, Ground rules); run once after cloning
	@sh scripts/install-hooks.sh

show-cron: ## Display current crontab entries
	crontab -l

sync: ## Run sync_all manually (syncs all active data sources)
	$(EXEC) sync_all

rebuild-golden: ## Build a candidate demo database from the repository in a disposable stack (does NOT promote it)
	bash scripts/rebuild-golden.sh

verify-candidate: ## Run the four promotion gates against candidate.dump (read-only; promotes nothing)
	bash scripts/verify-candidate.sh

promote-golden: ## Verify the candidate and, only if all four gates pass, install it as the golden snapshot
	bash scripts/promote-golden.sh

# ---------------------------------------------------------------------------
# Composite Targets
# ---------------------------------------------------------------------------

# Safety guard: destructive resets refuse to run in a checkout that carries a
# .production-lock marker (placed only in the live deployment). This is a human-
# error backstop on top of the real protection — prod and staging are separate
# compose projects with separate database volumes, so a reset can only ever wipe
# the data of the checkout it runs in. To intentionally reset a locked checkout,
# remove .production-lock, run the command, then recreate the marker.
guard-prod:
	@if [ -f .production-lock ]; then \
		echo ""; \
		echo "  This checkout holds .production-lock. Nothing was done."; \
		echo "  '$(MAKECMDGOALS)' would stop, rebuild or reset this site, and"; \
		echo "  make fresh also deletes the database."; \
		echo "  Run make upgrade to upgrade this site. It backs up first."; \
		echo "  Use a separate checkout without .production-lock for development work."; \
		echo "  Type this first to run the command here anyway:"; \
		echo "      rm .production-lock"; \
		echo "  Then run the command, and afterwards:"; \
		echo "      touch .production-lock"; \
		echo ""; \
		exit 1; \
	fi

# The demonstration targets: refuse in a protected checkout unless it is also the
# demonstration host (.demo-host), as the nightly reset on that host needs. The rule is in
# scripts/guard-demo-target.sh, which reset-demo.sh and snapshot-demo.sh run as well, so a
# script run by hand or from cron is guarded the same way.
guard-demo-target:
	@bash scripts/guard-demo-target.sh "$(firstword $(MAKECMDGOALS))" .

fresh: guard-prod down ## Full reset: destroy volumes, rebuild, migrate, seed, Merced demo
	$(COMPOSE) down -v
	$(COMPOSE) up -d --build
	@echo "Waiting for database to be healthy..."
	@sleep 5
	$(EXEC) migrate
	$(EXEC) seed_data
	$(EXEC) load_demonstration
	@echo ""
	@echo "Fresh environment ready (Merced Subbasin demo). Run 'make createsuperuser' to create an admin."

# Kept as an explicitly-labelled MANUAL escape hatch, not part of any automated
# path. It stamps a golden from whatever the live database happens to hold, which
# is the photocopy habit this milestone replaced — so what it writes is temporary
# by construction.
snapshot-demo: guard-demo-target ## ESCAPE HATCH: stamp a golden from the LIVE database; the next `make deploy` REPLACES it (the repository is the source of truth)
	bash scripts/snapshot-demo.sh

reset-demo: guard-demo-target ## Restore the demo DB to its golden snapshot NOW (wipes visitor-added data); the same script runs nightly via cron
	bash scripts/reset-demo.sh

calc-rebuild: guard-demo-target ## Re-run accounting calc for PERIOD=YYYY-MM and re-stamp the golden; TEMPORARY, the next deploy replaces it (durable fix = change the seed)
	@test -n "$(PERIOD)" || { echo "Usage: make calc-rebuild PERIOD=YYYY-MM"; exit 1; }
	$(EXEC) run_calculations --period $(PERIOD)
	# The snapshot call stays. Without it a recalculation would survive until the
	# next nightly reset and then vanish with no warning at all, which is worse
	# than a golden everyone knows is temporary.
	bash scripts/snapshot-demo.sh
	@echo ""
	@echo "Recalculated $(PERIOD) and re-stamped the golden snapshot."
	@echo "  This golden is TEMPORARY: the next 'make deploy' rebuilds the demonstration"
	@echo "  from the repository and replaces it. The durable fix for a calculation the"
	@echo "  demonstration should always show is to change the seed, commit it, and deploy."
