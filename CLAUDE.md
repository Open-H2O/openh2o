# OpenH2O

## Project overview

OpenH2O keeps records of wells and meters, surface-water diversions, water rights, recharge, drinking-water quality and production, and the use ledger. OpenH2O is for anyone who keeps water records, anywhere in the United States. That includes engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each site keeps one organization's records. The goal is that the organization installs and runs OpenH2O itself, with or without an AI agent.

### Reporting does not file

Reporting is an optional module, off by default. It writes the figures OpenH2O calculates as CSV files in the layouts of GEARS and CalWATRS, two State Water Board systems. OpenH2O does not submit reports to the state. Neither system can take its file today. Each would first need work on its own side, and that work has not been done. Never write "ready-to-file" or "prepares the filing", and never tell a reader to upload a file to GEARS, CalWATRS or the state. `tests/test_no_filing_path_claim.py` catches those phrases and some upload instructions in the HTML templates, the Markdown under `docs/`, `README.md` and `DEPLOY.md`.

### What the screens explain

Screens explain three kinds of term. The first is OpenH2O's own concepts, such as Allocation Ceiling, Use Area and Ledger Entry. The second is agency and program names, such as GEARS, SGMA and CDEC. The third is codes inside data OpenH2O did not author, such as EPA's STBY, GAC and DST. Screens do not explain water or hydrology terms, because the readers know water, and no test may require such a description on a page. A code is expanded and nothing is added: GAC becomes "granular activated carbon", with no word on what the filter removes. Copy rule 11 in [WRITING.md](WRITING.md) holds the rule, a worked example and the one exception, which is four sentences on two Help pages. The guard test is `tests/test_domain_vocabulary.py`, and the term list is `core/domain_vocabulary.py`.

### Tests check facts, not wording

A new test whose every check is an exact sentence fails `tests/test_wording_tests_need_approval.py`. Check the fact the page must show instead, such as a number, a name or a status. The test stays if the maintainer approved the exact words, and it carries this note, with the approval date in place of `<date>`:

`# Default wording, approved by the maintainer on <date>. To change the wording, update this test in the same commit.`

Put the note inside the test, or within the two lines above its `def` or its first decorator. Mark a test with `# not wording:` and a reason instead if it checks a literal that no person reads.

### Where it runs

The same code and the same guides serve any hardware: an office computer, a rented server or government-scale infrastructure. Nothing refuses to run, downgrades or shows a trial label because of the hardware. The configuration depends on who can reach the site: this computer alone, the office network or the public internet. Phase 2 of [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) sets the site's address and HTTPS from that answer.

This file is for working inside the code. Start at [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) to set up a site with an AI agent; the guide takes an agent from a computer with Docker to a running site.

## Tech stack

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

## Project structure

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

## Development commands

Run these on the computer where Docker runs the site. `make help` lists each `Makefile` shortcut with its description.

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

OpenH2O is dark mode only. `static/css/tokens.css` holds the design tokens and is the authority; the list below mirrors it. [`DESIGN.md`](DESIGN.md) gives the reasons, and [`WRITING.md`](WRITING.md) holds the rules for words on screen.

- Surface ladder: base (#090E14), nav (#0B121B), tile (#111A24), card (#141E2A), inset (#0E1620), elevated (#1A2633), hover (#22303F)
- Accent: Water Teal (#46B3C4): logo, links, active states, everyday emphasis. Gold (#E0A446): primary CTAs only. Pacific Blue (#1B7FAF / bright #3DB4E0) is parcels and links out to water data.
- Text: primary (#E7EEF2), secondary (#8FA3AE), tertiary (#7E93A4)
- Status: supply green (#55B678), deficit burnt-orange (#D1742E), warning amber (#fbbf24), error red (#f87171); a deficit is never alarm red
- OKLCH tonal ramps for data visualization (furnace-orange, reservoir-blue, forest-teal)
- Typography: Public Sans sitewide (one typeface; numeric columns use `tabular-nums`)

Never hardcode a colour. Use a token, `var(--color-...)`, in CSS and in templates. Two checks enforce this. `scripts/check_colour_literals.py` fails CI when one of six colours from the palette before Deep-Water spreads to a new file or grows in a file it lists. `tests/test_template_hygiene.py` fails on the old gold in `app.css` and in templates other than the map ones. The one exception is the map layer palette, `--color-entity-*` in `tokens.css`, which assigns colours by role: frame, water, the site's records, outside data and crop ET. `DESIGN.md` explains the map layer palette under "Map symbols".

The Tailwind standalone binary compiles the CSS during the Docker build; the project has no Node.js.

### Before a visual change

1. Read [`DESIGN.md`](DESIGN.md).
2. Find the existing component before you write CSS, and reuse it: one idea, one look. The house components `.budget-panel`, `.step-card`, `.card-raised` and `.card-inset` are all defined in `static/css/app.css`.
3. Keep prose on a page plain and left-aligned, at a measure of 65 to 75ch, as in `.about-purpose` and the Help page bodies.
4. Lift a passage with a plain `.card-raised`, as the Help pages and the demonstration banner do. Do not add a coloured stripe down its left edge or make an accent box for one page.
5. Use teal (`--color-accent`) for everyday emphasis. Use gold (`--color-gold`) only for primary calls to action and the single figure a page produces, and never for general emphasis. Use Pacific Blue (`--color-blue`) for parcels and links to water data.
6. Write section headers, eyebrows, labels and data-table column headers in sentence case; CSS sets the column headers in capitals. The exceptions are map and legend labels, breadcrumbs and Back links, which name a page in Title Case, and a filter's default option, also in Title Case. See "Casing convention" in [`WRITING.md`](WRITING.md).
7. Run the site and open it over HTTPS on port 443, never through Caddy's internal port in the container. Production settings turn on `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` by default. The browser drops the secure cookies when those settings are on over plain HTTP, and sign-in fails with a CSRF 403, while pages that do not need sign-in still render. A plain-HTTP site on a private network turns the settings off in `.env`.
8. Take a screenshot and compare it with the page around your change. Judge the whole page.

## Commit messages

Start with a type prefix such as `feat:` or `fix:`, then say what changed and why ([CONTRIBUTING.md](CONTRIBUTING.md)). The commit list on GitHub is public and reads as the change log. A message therefore does not name a person or cite an issue, plan, phase or decision number from outside the repository. The hook refuses the maintainer's first name and any word in your clone's `.git/info/commit-words`. A message may include full dates such as 2026-12-03, versions, commit hashes, file and test names, this repository's own issue and pull request numbers such as #123, and `Test-Change:` or `Fix-Test:` lines with a plain reason.

Run `make hooks` once after cloning. The `commit-msg` hook then runs `scripts/check_commit_message.py` before the commit exists, and the tests workflow checks the messages of each push to `main`.

The `pre-push` hook prints the missing `Test-Change:` lines when it refuses a push. You need one for each older test file you changed or deleted. You also need one for each older test file that names a changed or deleted test file. Commit the lines, each with its reason, then push again. `ruff` can also refuse a push.

## Staging and production access

openh2o.com and its staging copy are the maintainer's own sites and are documented outside this repository. Follow [DEPLOY.md](DEPLOY.md) instead if you run your own site.

Read a shared site's notes if a login fails on it, because the answer is written there. Never make an account or a password by hand on that site. A rebuild from the configuration would not make that account.

## Testing

The suite uses pytest, pytest-django and factory_boy, and lives in `tests/`. Add tests with any new model, view or data adapter.

```bash
make test            # runs pytest pinned to local settings
make test-release    # only the tests marked release (many minutes each)
make test-droppable  # prove every optional module can still be dropped
```

`make test` runs every test not marked `release`. It passes `config.settings.local` through `--ds`. Leave that pin in place, because the production settings refuse to start with an empty or stock database password or an empty `ALLOWED_HOSTS`.

### Slow tests

A test that takes many minutes is marked `release`. `make test` and `tests.yml` leave it out. `deploy-checks.yml` runs it before a release and once a week. Give every slow test a fast twin that proves the same fact on a few records, in the suite that runs on every change. A small copy of the demonstration's shape runs in seconds in `tests/test_engine_writes_only_changes.py`, and the full demonstration version is marked `release`.

### When a change moves a demonstration figure

`tests/data/demonstration_figures_before.json` holds the figures the demonstration's year pages print, as they were before a change. The release test `tests/test_year_reading_demonstration.py` compares every printed figure with that file. An accounting change can move a figure, and the test then fails until the file matches.

1. Run `make figures-moved` once after the change. In a few minutes it lists every value where the new figures differ from the stored file, or from the file at `BASE=<commit>`. It also leaves the new figures in `figures-now.json` in the working folder.
2. The person who made the change decides whether each move is intended. Any unintended move is a fault to find. Leave the stored file unchanged while you look for the fault.
3. Run `cp figures-now.json tests/data/demonstration_figures_before.json` for an intended move, and commit the result with a message that says which figures moved.
4. The pre-push hook (`scripts/git-hooks/pre-push`) prints any missing `Test-Change:` lines when you push. Add those lines in a new commit.

### Optional modules

`make test-droppable` starts one Django process per optional module. Each process removes its module from `OPENH2O_MODULES`, along with every module that depends on the removed one. A final process removes every optional module, for twelve processes in all. Each process checks that the kept pages render, that the dropped routes return 404 and that the sidebar has no dead links. `make test` runs these checks too. [tests/droppability/README.md](tests/droppability/README.md) explains the mechanism.

### Running in parallel

`make test` uses pytest-xdist and starts one worker per CPU the container sees, each with its own test database. `--dist loadfile` keeps each test file on one worker, except the droppability file, which is dealt one test at a time. Run serially with `make test TEST_WORKERS=0` to debug a failure. A run that names one file in `T` is also serial unless you set `TEST_WORKERS`.

Workers run files in orders a serial run never does. Every test must therefore return the database to the state it had before the test ran. Three rules follow:

- **Test ids are never random.** Every worker must collect the same ids, so do not put `uuid4()` in `parametrize`.
- **`transaction=True` needs `serialized_rollback=True`.** The flush at the end of a transactional test empties the rows that data migrations seed, and `conftest.py` puts those rows back from the serialized snapshot.
- **Rows committed outside a test must be cleaned up.** A fixture that commits through `django_db_blocker` deletes every row it committed. `tests/test_merced_drinking_seed.py` follows this rule.

## Module composition rule

OpenH2O lets an organization run the water domains it has and leave the rest out. `OPENH2O_MODULES` names the modules a site runs. `core`, `geography`, `measurements` and `standards` are always on. The other twelve modules can be left out. Two rules, set out in the docstring of `core/modules.py`, keep that promise.

1. A required or schema-resident module does not hold a database reference into a module that can be left out and that leaves `INSTALLED_APPS`. This covers foreign keys, one-to-one fields, many-to-many fields and migration dependencies. A reference like that dangles once the module is left out, and `migrate` fails while it builds the migration graph, before any table exists.
2. Every real dependency between modules is declared in that module's `requires` tuple in `core/modules.py`. A dependency missing from `requires` stays hidden until a deployment breaks.

`tests/test_composition_rule.py` enforces both rules. It fails the build on any of these:

- a dependency that is neither declared in `requires` nor excused by a record;
- a record whose target is not a module whose tables every site keeps;
- a record that no longer matches the code.

The test reads the edges from Django's live app registry and the migration graph, never from grep. Grep has already missed a reverse accessor and a field declared over several lines.

Ten older relationships are tolerated. Each one is a record in `SCHEMA_EXCEPTIONS` in `core/modules.py` that says why it stands and what turning it around would cost. Six of them break rule 1, and four join two optional modules.

A module is left out in one of two ways:

- **Schema-resident modules** (`wells`, `datasync`, `parcels` and `accounting`) keep their app in `INSTALLED_APPS` when left out. Schema-exception records point into these modules. Their migrations run and their tables stay, empty unless the site once ran the module. They do not give routes, sidebar links, dashboard cards or seed commands. A table of a schema-resident module is never removed.
- **Other optional modules**, such as `recharge`, `surface` and `drinking`, leave `INSTALLED_APPS`.

`parcels` and `accounting` each require the other, so leaving either one out means leaving out both. A module list that names only one of them is refused at start-up with `ImproperlyConfigured`. `wells`, `datasync`, `surface`, `recharge` and `reporting` go with the pair, because each of them requires `parcels` or `accounting`. What is left is sign-in, the map, Drinking Water and the site tools. The result is a drinking-water utility's site, on the same code.

Switching off a schema-resident module breaks nothing at import time, so `manage.py check` stays clean and proves nothing. What breaks is what an operator sees: routes, sidebar links, seed commands, counts and text. `make test-droppable` is the test that checks these. See [tests/droppability/README.md](tests/droppability/README.md). It renders the kept pages against one seeded row per kept domain, and it runs the empty-state and vocabulary checks against an empty database. It never uses an organization's own records. So whoever changes a view that reads rows from an optional module writes a test of that view with rows present.

## Key constraints

- No Node.js build. Tailwind is the standalone binary, and HTMX and MapLibre load from a CDN.
- No Celery or Redis. OpenH2O runs on a small server with 2 to 4 GB of memory. By default it runs 3 Gunicorn workers of 4 threads each.
- Caddy, not nginx, is the web server in front. Caddy gets the HTTPS certificate by itself when the site address is a domain name. Otherwise it serves plain HTTP on port 80.
- `AUTH_USER_MODEL` is `core.User` and has been set since the first migration. Never change it after migrations have run.
- PostGIS: every geographic model uses spatial fields.
- One organization per site. Serving several organizations from one site is outside the design.
- The license is AGPL-3.0-or-later. Whoever changes OpenH2O and runs it for others offers its users the source. See `LICENSE` and `NOTICE`.
