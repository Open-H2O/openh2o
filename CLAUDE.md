# OpenH2O

## Project Overview

OpenH2O is for anyone who keeps water records, anywhere in the United States: engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each OpenH2O site keeps the water records of one organization: water districts, water agencies, farms and ditch companies each keep theirs on a site of their own. It manages that organization's water data: measurements, deliveries, wells, surface diversions, mixed-use accounting, and managed aquifer recharge. Where an organization files with a state, OpenH2O can generate the data for the required reports; today the formats are the California State Water Board's GEARS CSV and CalWATRS CSV. Reporting is an optional feature and is not the platform's purpose.

OpenH2O does not have a working way to file a report, and no document or screen may suggest that it does. GEARS and CalWATRS are large state platforms, and each would need work on its own side before it could accept data from OpenH2O; that work has not been done. OpenH2O calculates the figures and writes them out in the GEARS and CalWATRS layouts; it cannot submit them, and neither GEARS nor CalWATRS can currently take a file it produces. "Ready-to-file", "prepares the filing" and any upload instruction are all overclaims: every reader-facing mention must say plainly that OpenH2O does not submit to either system, in professional wording ("OpenH2O does not submit reports to the state"), never "wanted and not built".

Explain the software and the data conventions; never explain the water. OpenH2O's readers all know water. OpenH2O's own coined concepts (Allocation Ceiling, Use Area, Ledger Entry), agency and program names (GEARS, SGMA, CDEC) and codes inside data it did not author (EPA's `STBY`, `GAC`, `DST`) all get explained, because they are not hydrology. Water and
hydrology terms never do: for a code, expand it and stop: "granular activated
carbon", not "a filter that removes organic chemicals". The full statement,
with the worked example, is copy rule 11 in `DESIGN.md`; the guard is
`tests/test_domain_vocabulary.py` against the term list in
`core/domain_vocabulary.py`. **A test may never mandate a domain description.**
`tests/test_wording_tests_need_approval.py` fails the suite when a new test
asserts nothing but exact sentences. Instead, check the fact the page must show,
such as a number, a name or a status. If the maintainer approved a sentence word
for word, keep the test and add `# Default wording, approved by the maintainer on <date>. To change
the wording, update this test in the same commit.` above it, with the date of the approval.

The goal is that an organization can install and run OpenH2O itself, with or without an AI agent.

Where OpenH2O runs must not matter. The same code, the same documentation and the same deployment path must serve an office computer, a rented server, and government-scale infrastructure alike. Nothing in this
repository may refuse, downgrade or treat as a "trial" a deployment because of the hardware it sits on. The variable that legitimately
changes the configuration is **who can reach the instance** (one computer / a
local network / the public internet), and that is what `docs/AI-OPERATOR-GUIDE.md`
Phase 2 branches on.

## Tech Stack

| Component | Technology |
|-----------|------------|
| Framework | Django 5.x with GeoDjango |
| Database | PostgreSQL 16 + PostGIS 3.4 |
| Web Server | Gunicorn (3 workers) |
| Reverse Proxy | Caddy (auto-HTTPS) |
| Frontend | HTMX (CDN), Tailwind CSS (standalone binary) |
| Maps | MapLibre GL JS (CDN) |
| Static Files | WhiteNoise |
| Containerization | Docker Compose |
| Design System | `static/css/tokens.css` (OKLCH color ramps) |

## Project Structure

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
├── tailwind.config.js
├── manage.py
├── Makefile                 # Development shortcuts (make help)
├── README.md                # Project overview and quick start
├── DEPLOY.md                # Deployment guide
└── CLAUDE.md                # This file
```

> **Deploying this platform with an AI agent?** Start with
> [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md): it walks a fresh
> agent from a bare server to a running, seeded instance. This file is for
> working *inside* the codebase once it is running.

## Development Commands

All commands run on the server where Docker is running.

A `Makefile` provides shortcuts for common operations. Run `make help` to see all targets.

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

## Design System

OpenH2O is dark mode only.

Design tokens live in `static/css/tokens.css`, which is the authority: the list
below mirrors it and `DESIGN.md` explains the reasoning:
- Surface ladder: base (#090E14), nav (#0B121B), tile (#111A24), card (#141E2A), inset (#0E1620), elevated (#1A2633), hover (#22303F)
- Accent: Water Teal (#46B3C4): logo, links, active states, everyday emphasis. Gold (#E0A446): primary CTAs only. Pacific Blue (#1B7FAF / bright #3DB4E0) is parcels and links out to water data.
- Text: primary (#E7EEF2), secondary (#8FA3AE), tertiary (#7E93A4)
- Status: supply green (#55B678), deficit burnt-orange (#D1742E), warning amber (#fbbf24), error red (#f87171); a deficit is never alarm red
- OKLCH tonal ramps for data visualization (furnace-orange, reservoir-blue, forest-teal)
- Typography: Public Sans sitewide (one typeface; numeric columns use `tabular-nums`)

Never hardcode a colour. `scripts/check_colour_literals.py` and
`tests/test_template_hygiene.py` fail the build when the old palette's colors
spread. The one documented exception is
`--color-entity-*` in tokens.css, the map layer palette by role (frame, water, the site's records, outside data, crop ET; DESIGN.md "Map symbols").

Tailwind config extends the default theme with these tokens. CSS is compiled by the Tailwind standalone binary during Docker build (no Node.js required).

### Before a visual change

This site has a written design system and a named component vocabulary. Follow
it: do not eyeball a new look.

1. **Read `DESIGN.md` first**, then find the existing component before writing CSS.
   The house "concept" components live in `static/css/app.css` and are catalogued
   in `DESIGN.md` → *House "concept" components*: `.budget-panel`, `.step-card`,
   `.card-raised`/`.card-inset`. The same idea must
   always look the same: reuse the component, don't reinvent it.
2. **Emphasize prose with the site's own panel, never a bespoke accent box.**
   Body and intro text is plain left-aligned prose at a 65–75ch measure (see
   `.about-purpose`, Help page bodies). To lift a passage, wrap it in a plain
   `.card-raised` (the same panel the Help "short version"
   blocks use) with **no colored left-stripe**.
3. **Accent discipline (authority: `static/css/tokens.css`).** Teal
   (`--color-accent`, `#46B3C4`) is the primary accent and OpenH2O's identity:
   logo, title, links, active states, everyday emphasis. Gold (`--color-gold`,
   `#E0A446`) is for primary CTAs only, used sparingly; do not use
   it as general emphasis. Pacific Blue (`--color-blue`, `#1B7FAF`) is parcels
   and links to water data.
4. **Casing:** section headers, eyebrows, and labels are sentence case (the two
   exceptions are data-table column headers and map/legend labels).
5. **Preview it running and screenshot before calling it done.** Compare against
   the surrounding page, not in isolation.

   Reach your instance over **HTTPS on 443**, not over the container's internal
   Caddy port. Django's production settings force `SECURE_SSL_REDIRECT` /
   `SESSION_COOKIE_SECURE` / `CSRF_COOKIE_SECURE`, so over plain HTTP the browser
   drops the secure cookies and **login fails with a CSRF 403**: pages you can
   reach without logging in still render.

## Commit messages

Commit messages carry a type prefix (`fix:`), what changed and why, and no person's name or outside issue, plan, phase or decision number; `#123`, `Test-Change:` and `Fix-Test:` lines with plain reasons are fine. If a hook refuses, rewrite the message or commit the `Test-Change:` lines the pre-push hook prints. See CONTRIBUTING.md, Ground rules.

## Staging & production access

The maintainer's own deployments (openh2o.com and its staging copy) are documented outside this repository, because the notes on them apply only to the maintainer's sites and do not apply to anyone running their own instance. For that, [DEPLOY.md](DEPLOY.md) is the whole story.

Never invent access to a shared environment. If a login does not work the
answer is written down: read it. Creating an account or generating a password
by hand is undocumented drift in the one place whose value is being reproducible
from config.

## Testing

The suite uses pytest + pytest-django + factory_boy and lives in `tests/`.

```bash
make test            # runs pytest pinned to local settings
make test-release    # only the tests marked release (many minutes each)
make test-droppable  # prove every optional module can still be dropped
```

A test that takes many minutes is marked `release`. `make test` and `tests.yml` leave
it out. `deploy-checks.yml` runs it before a release and every week. Prove the same
fact on a few records in the every-change suite, as
`tests/test_engine_writes_only_changes.py` does for the demonstration test.

A change to the accounting can move a figure the demonstration prints, and the release test `tests/test_year_reading_demonstration.py` then fails until the stored file `tests/data/demonstration_figures_before.json` matches. The stored file is the before.

1. Run `make figures-moved` once, after your change. In a few minutes it lists every value where the figures the test just wrote (`figures-now.json`) differ from the stored file, or from it at `BASE=<commit>`. `figures-now.json` in the working folder now holds the new figures.
2. You made the change, so you say whether the move is intended. Any move you did not intend is a fault to find; do not rewrite the stored file to match it.
3. If the move is intended, rewrite the stored file with `cp figures-now.json tests/data/demonstration_figures_before.json` in a commit that says which figures moved.
4. Then add, in a new commit, the missing `Test-Change:` lines that the pre-push hook prints.

`make test-droppable` boots a Django process per optional module with that module left out of `OPENH2O_MODULES` and asserts that the kept pages still render, the dropped routes return 404 and the sidebar does not carry any dead links. It is part of
`make test` too. See
[tests/droppability/README.md](tests/droppability/README.md).

The suite runs in parallel (pytest-xdist): `make test` starts one worker per CPU
the container sees, each with its own test database, and `--dist loadfile` keeps
every test file on one worker. `make test TEST_WORKERS=0` runs serially, for
debugging a failure; a run that names a single file in `T` is serial by default.
Parallel workers run files in an order a serial run never does, so a test must
leave the database as it found it. Three rules follow from that. A
test id may not be random: workers must collect the same ids, so no `uuid4()` in
`parametrize`. A `transaction=True` test must also set `serialized_rollback=True`:
its closing flush empties the rows data migrations seed, and `conftest.py` can
only put them back from that snapshot. A fixture that commits rows outside a test's transaction (through `django_db_blocker`) must delete every row it committed, including the ones the test does not use, as `tests/test_merced_drinking_seed.py` does.

Tests are pinned to `config.settings.local` via `--ds` because the production
settings refuse to boot without a strong DB password and a real ALLOWED_HOSTS.
Add tests alongside any new model, view, or data adapter.

## Module composition rule

Each site runs the water domains its organization has and leaves the rest out. Two rules keep
that promise true, and `tests/test_composition_rule.py` fails the build on
either violation:

1. **A module everybody gets may not point at a module they might not have.** A
   standard or schema-resident module may never hold a database reference (FK,
   O2O, M2M, or a migration dependency) into a truly-optional one. Omitting the
   optional module would leave a dangling reference and `migrate` dies building
   the migration graph, before creating a single table.
2. **Every real cross-module dependency must appear in that module's `requires`
   tuple** in `core/modules.py`. An undeclared edge is a dependency nobody can
   see until a deployment breaks on it.

Ten pre-existing violations are tolerated, and only as the reasoned records in
`core/modules.py::SCHEMA_EXCEPTIONS`: each naming why it stands and what
turning it around would cost. The tripwire fails on an eleventh, and equally on a
record that no longer matches real code. It derives the graph from Django's live
app registry, never from grep.

Every water domain can be switched off, and is left out in one of two ways. `recharge` and `surface` are truly removable: their apps leave `INSTALLED_APPS` and their tables go. `wells` and
`datasync`, `parcels` and `accounting` are
`schema_resident=True`: switched off, they keep their apps and their empty
tables, because schema-exception records point into them and would otherwise
dangle.

`parcels` and `accounting` are an **inseparable pair**, enforced by a
requires-cycle: turning either off turns both off, and the one-sided
configuration is refused at boot with `ImproperlyConfigured`. Switching the pair
off takes five more sections with it (`wells`, `datasync`, `surface`,
`recharge`, `reporting`), leaving a login, a map and Drinking Water: the
drinking-water utility flavor, running this same code. No table belonging to a
schema-resident module is ever removed.

The practical consequence: switching a schema-resident module off breaks **nothing** at import time,
so `manage.py check` staying clean proves nothing. What breaks is what the
operator can see (routes, nav links, seed commands, counts and prose) and
`make test-droppable` is the only thing that looks.

`make test-droppable` renders the kept pages against an empty database and against a small seeded fixture of one row per surviving domain (`seed_droppable_fixture()` in `tests/droppability/fixture.py`). It does not use a site's real records, so a pass cannot show what happens when a site that has been *using* the platform switches a module off. If you touch a view that reads rows from an optional module, test it with rows present.

## Key Constraints

- **No Node.js.** Tailwind uses the standalone binary. HTMX and MapLibre load from CDN.
- **No Celery or Redis.** The platform targets 2-4GB RAM on a small server.
- **Caddy, not nginx.** Auto-HTTPS.
- **AUTH_USER_MODEL = 'core.User'** is set from day one. Never change this after migrations run.
- **PostGIS from day one.** All geographic models use spatial fields.
- **Single-tenant.** Each OpenH2O site keeps the water records of one organization: water districts, water agencies, farms and ditch companies each keep theirs on a site of their own. Serving several organizations from one site is outside the project's scope; the design excludes it.
- **License: AGPL-3.0-or-later.** If you modify and host it, you must offer users the source (see NOTICE).
