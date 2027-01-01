# OpenH2O

## Project overview

OpenH2O keeps water records: wells and meters, surface-water diversions, water rights, recharge, drinking-water quality and production, and the use ledger. OpenH2O is for anyone who keeps water records, anywhere in the United States. That includes engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each site keeps one organization's records. The goal is that an organization installs and runs OpenH2O itself, with or without an AI agent.

### GEARS and CalWATRS report files

The optional reporting module, labelled Reporting with the sidebar link Reports, writes CSV files in the layouts of GEARS and CalWATRS, two California State Water Board systems. OpenH2O calculates the figures. The GEARS by-well file is built from metered ledger rows and the wells' own meter readings, and the by-ET file from calculated ledger rows at each run's groundwater extraction. The module is off unless a site names it in `OPENH2O_MODULES`, and while it is off the sidebar shows Reports greyed out as "Under development". OpenH2O does not submit reports to the state. The report detail page prints that sentence, and `tests/test_state_exports.py` asserts it in the page body. Neither system has an intake API, and neither can take a file from OpenH2O today, because each would need work on its own side first and that work has not been done. The user files by hand. The states of a `ReportSubmission` row track the site's own progress, and no state means the State received or accepted anything.

No document or screen may imply a way to file. Any reader-facing mention of GEARS or CalWATRS must say plainly, in that wording, that OpenH2O does not submit reports to the state. Never write "ready-to-file" or "prepares the filing", and never tell a reader to upload a file to GEARS, CalWATRS or the state. `tests/test_no_filing_path_claim.py` checks the HTML templates, the Markdown files under `docs/`, `README.md` and `DEPLOY.md` for those phrases and for a few upload instructions. The test catches only five phrase shapes. The rule covers every document and screen, including anything the test misses.

### What the screens explain

Screens explain OpenH2O's own concepts (Allocation Ceiling, Use Area, Ledger Entry), agency and program names (GEARS, SGMA, CDEC), and codes inside data OpenH2O did not author (EPA's STBY, GAC, DST). They do not explain water or hydrology terms, because the readers already know water. A code gets its expansion and nothing more: "granular activated carbon", with no description of what the filter removes. The rule is copy rule 11 in [WRITING.md](WRITING.md). That rule has a worked example. `tests/test_domain_vocabulary.py` guards the rule, and the term list is in `core/domain_vocabulary.py`.

### Tests and wording

A test never requires a description of water on a page. A new test whose checks are all exact sentences fails `tests/test_wording_tests_need_approval.py`. Check the fact the page must show instead, such as a number, a name or a status. Keep the test if the maintainer approved the exact words. Put this note inside the test, or within the two lines above the `def` or its first decorator, with the date of the approval in place of `<date>`: `# Default wording, approved by the maintainer on <date>. To change the wording, update this test in the same commit.` Use a `# not wording:` note, with the reason, for a literal that no person reads.

### Where it runs

Every kind of hardware gets the same code and the same guides: an office computer, a rented server or government-scale infrastructure. OpenH2O's defaults are tuned for a server with 2 to 4 GB of memory: 2 GB is the smallest server OpenH2O is set up for and the least the requirements table in `DEPLOY.md` asks for, 4 GB is recommended, and a larger server runs on the same settings. Nothing in this repository may refuse a deployment, downgrade it or label it a trial because of its hardware. The security settings depend on one thing only, which is who can reach the site: only this computer, the office network or the public internet. Phase 2 of [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) uses that answer to set the site's address and HTTPS. This file covers working inside the code. Start at that guide to set up a site with an AI agent. It takes an agent from a computer with Docker to a running site.

## Tech stack

| Component | Technology |
|-----------|------------|
| Framework | Django 5.x with GeoDjango |
| Database | PostgreSQL 16 + PostGIS 3.7, built from `docker/db/Dockerfile` |
| Web Server | Gunicorn (3 workers) |
| Reverse Proxy | Caddy (auto-HTTPS) |
| Frontend | HTMX (CDN), Tailwind CSS (standalone binary) |
| Maps | MapLibre GL JS (CDN) |
| Static Files | WhiteNoise |
| Containerization | Docker Compose |
| Design System | `static/css/tokens.css` (OKLCH color ramps) |

## Project structure

The tree shows part of the layout. ARCHITECTURE.md, "Apps and modules", lists every app.

```
openh2o/
├── config/                  # Django project package
│   ├── settings/
│   │   ├── base.py          # Shared settings
│   │   ├── local.py         # Development (DEBUG=True)
│   │   └── production.py    # Production (SECURE_*)
│   ├── urls.py              # URL routing
│   ├── views.py             # Root views
│   ├── wsgi.py
│   └── asgi.py
├── core/                    # Core app (User model, seed commands)
│   ├── management/commands/
│   │   ├── seed_data.py     # Runs all seed commands
│   │   ├── load_demonstration.py    # Load the Merced demonstration (core/demonstration.py)
│   │   ├── remove_demonstration.py  # Remove it, leaving a clean install
│   │   └── seed_merced.py    # One step of the load: the Merced seed sequence
│   ├── apps.py
│   └── models.py
├── accounting/views/        # Accounting pages, one module per screen (dashboard, ledger, periods, ...)
├── drinking/views/          # Drinking water pages, one module per screen (facilities, results, ...)
├── static/
│   └── css/
│       ├── tokens.css       # Design tokens
│       └── input.css        # Tailwind input with base styles
├── templates/
│   ├── base.html            # Layout shell (HTMX, fonts, CSS)
│   └── index.html           # Landing page
├── scripts/                 # Operator and developer scripts (scripts/README.md)
├── Dockerfile
├── docker-compose.yml
├── Caddyfile
├── pyproject.toml
├── manage.py
├── Makefile                 # Development shortcuts (make help)
├── README.md                # Project overview and quick start
├── DEPLOY.md                # Deployment guide
└── CLAUDE.md                # This file
```

## Development commands

Run these commands on the computer where Docker runs the site. The `Makefile` has shortcuts for the common operations, and `make help` lists each one with its description.

```bash
# Makefile shortcuts
make up                # Start services (build + detach)
make down              # Stop services
make logs              # Follow web container logs
make shell             # Django shell_plus
make dbshell           # PostgreSQL shell
make migrate           # Run migrations
make seed              # Load all reference data
make demo              # Load the Merced demonstration data (make remove-demo takes it out)
make fresh             # Full reset: destroy, rebuild, migrate, seed, load the demonstration
make health            # Run health checks
make check             # Django deployment checks

# Direct Docker Compose commands
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py collectstatic --noinput
docker compose exec db psql -U openh2o -d openh2o
```

## Design system

OpenH2O has a dark theme, a light theme and a written design system. Follow it, and never invent a new look by eye. `static/css/tokens.css` is the authority, [DESIGN.md](DESIGN.md) gives the reasons, and [WRITING.md](WRITING.md) has the rules for the words on screen. The main tokens and rules, with colors given as dark / light:

- Ground and field: `--color-base` #0F1D2A / #F6F4EF is the ground a page sits on; `--color-panel` #142636 / #F6F4EF fills a section; `--color-field` #0A151F / #FFFFFF is a field to type in.
- Text: `--color-text-primary` #EAF2F7 / #161C21, `--color-text-secondary` #B7CAD8 / #39424A, `--color-text-tertiary` #8FA9BC / #576169.
- Accent: `--color-accent` #3FC3D8 / #0B6F66, for the logo, the bar beside the current page's link and links in running prose.
- Gold: `--color-gold` #E8B453 / #8A610F, only for the Demo chip.
- Primary button: the `--color-primary-*` tokens, never the accent or gold.
- Status: `--color-supply` #5BD08D / #2F7A2B, `--color-deficit` #F59A52 / #AE4A0A, `--color-error` #EE8C8C / #B3261E.
- Charts: the three OKLCH ramps, which keep one value in both themes.
- Type: Inter, served from `static/fonts/`, with tabular figures for numbers.
- Elevation: no shadows and no glow.
- Frame: sidebar 228 px, top bar 54 px, page measure 1,600 px; body and table text 15 px (`--fs-sm`, `--fs-tbl`).
- Older components: one gold link on the Monitoring page still breaks the gold rule. `DESIGN.md` names it as a thing not to copy.

Never hardcode a color. Use a token, `var(--color-...)`, in CSS and in templates. Two checks catch only part of this rule. `scripts/check_colour_literals.py` fails CI when one of the six color values it lists appears in a new file or grows past its count in a listed one. `tests/test_template_hygiene.py` fails when a template outside the map templates hard-codes `#E4A317`. Any other hard-coded color passes both, so a passing run does not prove a change clean. The one exception is the map's two palettes: the `--color-entity-*` tokens in `tokens.css`, under `:root` and under `[data-map-base="light"]`, and `OH2O.colors` and `OH2O.colorsOnLight` in `static/js/map-core.js`, which hold the same values. `DESIGN.md` describes them under "Map symbols". The base map styles in the same file hold their own colors too. A few older literals remain, among them two key defaults in `static/js/map-engine.js` and the outage page, `error-pages/503.html`, which does not load a stylesheet.

The Tailwind standalone binary compiles the CSS during the Docker build; there is no Node.js.

### Before a visual change

1. Read `DESIGN.md`.
2. Find the existing component before writing CSS, and reuse it: one idea, one look. `.card-raised`, `.card-inset`, `.budget-panel` and `.step-card` are defined in `static/css/app.css` and listed in `DESIGN.md`.
3. Set prose plain and left-aligned at a measure of 65 to 75ch, as `.about-purpose` and the Help page bodies do.
4. Use the existing `.card-raised` panel to set a passage apart: a hairline above it in the light theme, a filled panel in the dark one. Do not add a colored stripe down its left edge, and do not build an accent box for one page.
5. Keep gold (`--color-gold`) for the Demo chip. Print a page's lead figure in the text color or its status color, never gold. The accent (`--color-accent`) marks the brand, the bar beside the current page's link and links in running prose. Check every change in both themes with the switch in the top bar.
6. Write section headers, eyebrows, labels and data-table column headers in sentence case. CSS does not set them in capitals, so they show as written. "Casing convention" in `WRITING.md` gives the exceptions.
7. Run the site and reach it as its users do. "Running the site to check a change" below says how.
8. Take a screenshot, compare it with the page around the change, and judge the whole page.

### Running the site to check a change

Run the site and reach it as its users do. Use HTTPS when `OPENH2O_SITE_ADDRESS` is a domain name. Go through the service in front when one handles HTTPS. Use plain HTTP on port 80 when the address is unset. Never use Caddy's internal port in the container. Production settings turn on `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` by default. The browser then drops the secure cookies over plain HTTP, so sign-in fails with a 403, even though pages that do not need a sign-in still load.

Serve plain HTTP only to this computer or the office network. Add `SECURE_SSL_REDIRECT=False`, `SESSION_COOKIE_SECURE=False`, `CSRF_COOKIE_SECURE=False` and `OPENH2O_FORWARDED_PROTO=http` to `.env`, then run `docker compose up -d`. Every sign-in still fails with a 403 without the last line.

## Commit messages

The commit list on GitHub is public and serves as the change log. Start each message with a type prefix such as `feat:` or `fix:`, then say what changed and why. [CONTRIBUTING.md](CONTRIBUTING.md) has the ground rules.

Run `make hooks` once after cloning to install the hooks in your clone. The `commit-msg` hook runs `scripts/check_commit_message.py` before the commit exists. The tests workflow also checks the messages of each push to `main`.

A message must not name a person. The hook refuses the maintainer's first name and any word listed in your clone's `.git/info/commit-words`. A message also must not cite an issue, plan, phase or decision number from outside the repository. You may include:

- full dates such as 2026-12-03
- versions
- commit hashes
- file and test names
- this repository's own issue and pull request numbers, such as #123
- `Test-Change:` and `Fix-Test:` lines with a plain reason

**When a commit is refused:** the hook prints the refused lines. Rewrite them and commit again.

**When a push is refused:** the `pre-push` hook prints the `Test-Change:` lines that are still missing. You need one line for each older test file you changed or deleted. You also need one for each older test file that names a changed file under `tests/`, including helper and data files, followed through the test files. Commit those lines, each with its reason, then push again. `ruff` can also refuse a push.

## Staging and production access

The maintainer's own sites, openh2o.com and its staging copy, are documented outside this repository. Someone running their own site follows [DEPLOY.md](DEPLOY.md).

Never invent access to a shared site: no hand-made account, password or login path. A rebuild from the configuration would not recreate anything made by hand.

## Testing

The suite uses pytest, pytest-django and factory_boy, and lives in `tests/`. Add tests with any new model, view or data adapter.

```bash
make test            # runs pytest pinned to local settings
make test-release    # only the tests marked release (many minutes each)
make test-droppable  # prove every optional module can still be dropped
```

Tests run with `config.settings.local`, passed to pytest through `--ds`, and `make test` sets this for you. The production settings refuse to start with an empty or stock database password or an empty `ALLOWED_HOSTS`.

### Reviewing a test that touches a figure

Every test that touches a figure answers three review questions:

1. Does the test assert a value? A numeric test asserts a value, and a direction is no assertion: `> 0`, `!= None` and `status == 200` all pass with the defect they were written to catch.
2. Does the test re-derive the formula under test? It must not. Work the expected number out by hand from the fixture once, and paste it in as a literal. `assert remaining == budget - used` passes whatever `used` holds.
3. What makes the rows addable, if the figure adds rows? A figure that adds rows says what makes them addable. The total is wrong if the only answer is "they are all numbers", and the fix is to stop printing it.

### Which tests run when

A test that takes many minutes is marked `release`. `make test` and `tests.yml` leave release tests out. `deploy-checks.yml` runs them before a release and once a week. Give every slow test a fast twin that proves the same fact on a few records, so the fact is checked on every change. A small copy of the demonstration's shape runs in seconds in `tests/test_engine_writes_only_changes.py`, and the full demonstration version is marked `release`.

### When a change moves a demonstration figure

`tests/data/demonstration_figures_before.json` holds the figures the demonstration's year pages print, as they were before a change. The release test `tests/test_year_reading_demonstration.py` compares every printed figure with this file. An accounting change can move a figure, and the test then fails until the file matches.

1. Run `make figures-moved` once after the change. It takes a few minutes and lists every value where the new figures differ from the stored file, or from the file at `BASE=<commit>` if you pass one. It leaves the new figures in `figures-now.json` in the working folder.
2. The person who made the change decides whether each move is intended. An unintended move is a fault to find, never a reason to rewrite the stored figures file.
3. Run `cp figures-now.json tests/data/demonstration_figures_before.json` and commit the file with a message that says which figures moved, if the move is intended.
4. The pre-push hook prints any missing `Test-Change:` lines when you push. Add them in a new commit.

### Dropping optional modules

`make test-droppable` starts one Django process for each distinct set of modules left out of `OPENH2O_MODULES`. A set is one optional module together with every module that needs it. `parcels` and `accounting` share one set, which gives eleven sets. One more process leaves out every optional module, for twelve processes in all. Each process checks that the kept pages render, the dropped routes return 404 and the sidebar has no dead links. `make test` also runs this check. [tests/droppability/README.md](tests/droppability/README.md) explains how it works.

### Running in parallel

`make test` runs under pytest-xdist with one worker per CPU the container sees. Each worker gets its own test database. `--dist loadfile` keeps each test file on one worker, except the droppability file, whose tests are dealt out one at a time. Run `make test TEST_WORKERS=0` for a serial run to debug a failure. A run that names a single file in `T` is serial unless told otherwise.

### Rules for parallel runs

Workers run test files in orders a serial run never does, so every test must hand the database back unchanged. Three rules follow:

- Test ids are never random. Every worker must collect the same ids, so never use `uuid4()` in `parametrize`.
- A test with `transaction=True` also sets `serialized_rollback=True`. The flush at the end of the test empties the rows that data migrations seed, and `conftest.py` restores them from that snapshot.
- A fixture that commits rows outside a test through `django_db_blocker` deletes every row it committed. `tests/test_merced_drinking_seed.py` shows how.

## Module composition rule

An organization runs the water domains it has and leaves the rest out. `OPENH2O_MODULES` names the modules a site runs. `core`, `geography`, `measurements` and `standards` are always on. The other twelve modules can be left out. Two rules keep that working:

1. A module that is standard (`required=True`) or schema-resident may never hold a database reference into a truly-optional one, which leaves `INSTALLED_APPS` when it is left out. That covers a foreign key, one-to-one, many-to-many or migration dependency. When it does, omitting the optional module leaves a dangling foreign key, and `migrate` fails while building the migration graph.
2. Every real cross-module dependency must be declared in `requires` in `core/modules.py`. Otherwise the dependency is found only when a site leaves the module out and fails.

`tests/test_composition_rule.py` holds both rules. It fails the build in three cases: a dependency neither declared in `requires` nor excused by a record, a record whose target is not a module every site keeps the tables of, and a record that no longer matches the code. It reads the edges from Django's live app registry and the migration graph, never from grep. Grep has already missed a reverse accessor and a field declared over several lines.

Ten older references are tolerated. Each is a record in `SCHEMA_EXCEPTIONS` in `core/modules.py` saying why it stands and what turning it around would cost. Six of them break rule 1: a module everybody gets points at an optional one. The other four join two optional modules, so only rule 2 applies to them. Every record points into a module whose tables every site keeps, either a required module or a schema-resident one. A record pointing into a module that can be uninstalled fails the test.

A module is left out in one of two ways. The schema-resident optional modules are `wells`, `datasync`, `parcels` and `accounting`. Schema-exception records point into them. Such a module's app stays in `INSTALLED_APPS`, its migrations run and its tables stay when it is left out. A table of a schema-resident module is never removed. A table a migration fills, such as `parcels_irrigationmethod`, has rows on every site. The other tables keep what was written to them: what the site entered, what OpenH2O calculated and what it fetched. The left-out module does not add routes, sidebar links, dashboard cards or seed commands. The optional modules that are not schema-resident, such as `recharge`, `surface` and `drinking`, leave `INSTALLED_APPS`.

`parcels` and `accounting` each require the other, so leaving either out means leaving out both. A list naming only one is refused at start-up with `ImproperlyConfigured`. `wells`, `datasync`, `surface`, `recharge` and `reporting` also go when the pair is off, because each requires `parcels` or `accounting`. What is left is sign-in, the map, Drinking Water and the site tools.

A schema-resident module switched off breaks nothing at import time, so `manage.py check` stays clean and proves nothing. What breaks is what an operator sees: routes, sidebar links, seed commands, counts and text. `make test-droppable` is the test that looks. It starts a process without each optional module in turn, so routes, `INSTALLED_APPS` and tables are the real ones. A few other tests start such a process for a single case. Others check page text and the sidebar with `OPENH2O_MODULES` changed inside one process. Kept pages are rendered against one seeded row per kept domain. The empty-state and vocabulary checks run against an empty database. No check sees an organization's own records. The fixture seeds only the modules that are on, so a site that ran a module and then switched it off is never tested. Write a test with rows present for any view you change that reads rows from an optional module. See [tests/droppability/README.md](tests/droppability/README.md).

## Key constraints

- No Node.js build. Tailwind is the standalone binary. HTMX and MapLibre load from a CDN.
- No Celery or Redis.
- `entrypoint.sh` starts `gunicorn` with `--worker-class gthread`. It takes `--workers` from `GUNICORN_WORKERS` (default 3), `--threads` from `GUNICORN_THREADS` (default 4) and `--timeout` from `GUNICORN_TIMEOUT` (default 60). Three workers of four threads serve 12 requests at once, which the entrypoint comment calls safe on a 2 to 4 GB server. Tune these settings per host in `.env`. No code reads installed memory or refuses or downgrades a deployment because of it, and `docker-compose.yml` sets no `mem_limit`.
- Caddy, not nginx, is the web server in front. It gets the HTTPS certificate by itself when the site address is a domain name. Otherwise it serves plain HTTP on port 80.
- `AUTH_USER_MODEL` is `core.User`, set from the first migration. Never change it after migrations have run.
- PostGIS: every geographic model uses spatial fields.
- One organization per site. Serving several organizations from one site is outside the design.
- Label demonstration data as demonstration on every row it appears in, as well as site-wide: published-source rows and invented rows sit side by side, and a screenshot of one must not read as a real record. Build on `SiteConfig.demonstration_mode` and the Demo chip, the one demonstration marker, and name the source of a real value ("EPA Envirofacts", "DDW SDWIS4").
- The license is AGPL-3.0-or-later. Whoever changes OpenH2O and runs it for others offers its users the source. See `LICENSE` and `NOTICE`.
