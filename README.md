<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

<p align="center"><img src="static/img/favicon-192.png" alt="OpenH2O" width="110"></p>

# OpenH2O (Open Water Accounting Platform)

OpenH2O stores a water manager's records: wells and meters, surface-water diversions, water rights, recharge, drinking-water quality and production, and the use ledger. Every month it calculates the water balance of each [use area](#a-note-on-terms) from meter readings, diversion records, the month's rainfall and OpenET's crop evapotranspiration.

OpenH2O is open source under the GNU Affero General Public License, version 3 or later. It runs on an office computer, on an organization's own servers or on a rented server. Three guides cover installation:

- [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) is for an AI agent or the person directing one. It says what to ask the organization and in what order to work.
- [DEPLOY.md](DEPLOY.md) gives every command for installing with Docker, for an AI agent or a person.
- [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) installs OpenH2O directly on a Linux computer without Docker.

## Who this is for

OpenH2O is for anyone who keeps water records, anywhere in the United States. That includes engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each site keeps one organization's records.

Some parts cover California only. Among them are the following:

- the basin and parcel downloads in setup
- the CIMIS and CDEC station sources
- two groundwater-level sources from the California Department of Water Resources (DWR), one for all wells and one for SGMA monitoring wells
- DWR's groundwater-level export on the water-level import
- California's eWRIMS water-rights import
- California's Water Use Reported export on the diversion import
- California's SDWIS4 file of lab results
- the Division of Drinking Water's sampling schedule
- two production layouts from the Division of Drinking Water's electronic Annual Report: its export, and a monthly log on Section 5 of its template
- the GEARS and CalWATRS report layouts

Every site adds its own boundary, through the Setup Wizard or the `import_boundary` command. The setup downloads do not supply one. A site can start without a boundary, but the map needs one before it can be used, and so do Populate and zones. Section 2 of [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) explains how to add one.

The basin and parcel downloads cover California only, so a site elsewhere loads its own use areas through the Import use areas screen or the `import_parcels` command. Such a site skips those downloads. Section 3 of [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) explains the steps.

### A note on terms

- **Use area**: OpenH2O's record of one parcel's land or one named field. It holds the parcel number, owner, area in acres and outline on the map. Outlines that share a parcel number in an imported file become one use area, so one use area can cover several pieces of land.

## What it does

OpenH2O is built from modules: use areas, the water accounting, wells, surface water, recharge, drinking water, data from public sources, reporting, Site Health and others. The `OPENH2O_MODULES` setting names the modules a site runs. The site runs every module except reporting if the setting is unset.

### The calculation and when it runs

The calculation works through each use area's month as a chain of steps. It starts from crop water use, subtracts effective rain, subtracts surface water delivered times the use area's irrigation efficiency, and then applies a floor, which is zero unless an administrator sets another.

Meter readings belong to a meter and count under the well that meter is linked to. Each well's water is divided among the use areas it serves by the share entered for each, or evenly where none is entered. Diversion records belong to a point of diversion and count only with the surface water module on. Each point divides its water among the use areas it serves by its own method: by the shares entered, by acreage where none is entered, or by crop ET, which caps each use area and lists the rest as not divided.

The Methodology Settings page turns steps on and off, sets their order and edits the settings of the effective rain and floor steps.

The calculation runs every night for each reporting period that is not finalized. It is queued again when a ledger entry, meter reading, diversion record or fallow period is saved, voided or corrected, and when a use area is voided.

### Voiding, correcting and Change history

On the site's pages, a record that a person entered or imported is voided, not deleted: it stays, marked void with who voided it and when, and every calculation and total leaves it out. The administration site refuses to delete these records. Removing the demonstration deletes them, including records people added after it was loaded. These records are meter readings, water levels, hand-entered ledger entries, fallow periods, use areas, diversion records, recharge events, lab results, production records and station readings typed by hand.

- Every kind except a use area can also be corrected: a correction writes a new record that replaces the old one.
- A voided or corrected-away record is shown struck through.
- A voided use area keeps its page, with a line under its name saying who voided it and why.
- Calculated ledger rows cannot be voided.

Diversion records, recharge events and a use area's acres can also be edited in place. Every void and each of those edits asks for a reason.

Change history keeps that reason. It logs each change to tracked records, with the user or command that made the change where known, and no scheduled job prunes its entries.

### Finalized water years

The nightly run and the Run the calculation button both refuse a finalized water year. Only an administrator corrects or voids a record in that year when access control is on, as it is by default, and the administrator must type a reason that Change history keeps.

### Data from public sources

OpenH2O reads USGS, CDEC and two DWR groundwater-level sources without a key. Both DWR sources read DWR's periodic groundwater-level measurements on the state Natural Resources Agency's open data portal: one covers all wells and the other covers SGMA monitoring wells.

- CIMIS, NOAA and OpenET's monthly crop ET each sync once their key is set.
- CNRFC is switched off because it publishes forecasts, not readings.
- Readings for a station the organization measures itself, such as a staff gauge, are typed by hand.

### Drinking water

A site keeps the records of one water system.

The Add a water system page looks up the system's PWSID in EPA's Envirofacts records and saves the system and its facilities. It skips any facility without a state facility ID. You can add such a facility by hand on Add facility, using the facility ID the state issued.

OpenH2O imports lab results, monthly production and the Division of Drinking Water's sampling schedule from the files described in [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md).

### Reporting

Reporting is under development and off by default. It writes CSV files in California's reporting format for GEARS and CalWATRS. OpenH2O does not submit reports to the state.

### Site Health

Site Health runs 16 checks every 6 hours. They cover the database, disk space, the HTTPS certificate, migrations, backups, the calculation, how current the syncing data sources are and the records themselves.

## What it looks like

These screenshots show the demonstration that runs at [openh2o.com](https://openh2o.com). Every page built on the main page layout carries a banner while the demonstration is loaded: "This demo mixes invented sample data with real published records."

**The dashboard** shows the water year's recorded supplies and uses by account and zone. Its water balance panel gives supplies by source and marks surface water and groundwater as metered, estimated or unknown. It gives two uses: crop ET, which is OpenET's satellite estimate, and infiltration of applied water, which is the canal and pumped water the crop did not take up. The balance is supplies minus uses. The panel counts the accounts in surplus and in deficit once the year's calculation has run.

![The Dashboard, with its page heading and the demonstration banner beneath it, shows the Water balance panel for one water year, listing supplies from surface water, groundwater and effective precipitation, uses as crop ET and infiltration of applied water, the balance as supplies minus uses, and accounts in surplus, in deficit and balanced.](docs/screenshots/dashboard.png)

**The map** opens on aerial imagery. Its Layers panel groups the layers as Areas, Waterways, Crop ET, Records and Monitoring stations. Use areas, wells, points of diversion, recharge sites and drinking-water facilities each have a layer and a page of their own. Clicking one on the map gives a link to its page. By default the map requires signing in. The map does not require it where `ACCESS_CONTROL_ENFORCED` is off, and openh2o.com runs with it off.

![Aerial imagery with a basin boundary, rivers, streams, canals and ditches, and record points, beside the map toolbar and the Layers panel showing its Areas, Waterways, Crop ET and Records groups.](docs/screenshots/map.jpg)

**The Water systems page** is under Drinking water. It shows the site's public water system with its PWSID, status, system type, state classification, owner type, primary source, regulating agency, population served and service connections. The identity and population sections are labeled "Source: EPA Envirofacts (SDWIS)". A regulating agency filled in from a lab file is labeled as coming from that file.

![One public water system: its PWSID, status, system type, state classification, owner type and primary source; its regulating agency, labeled as from an imported lab file; its population served and service connections; and sections labeled "Source: EPA Envirofacts (SDWIS)".](docs/screenshots/drinking-water.png)

## Ways to install

Follow one of these guides to install OpenH2O for an organization.

| Route | Guide | What the guide gives | Who can reach the site |
|---|---|---|---|
| With Docker | [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) | What to ask the organization, what to choose and in what order to work; for an AI agent or the person directing one. | The computer itself, an office network or the public internet |
| With Docker | [DEPLOY.md](DEPLOY.md) | Every command, the reference for each step; for an AI agent or a person. | The computer itself, an office network or the public internet |
| Without Docker | [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) | Installs OpenH2O directly on a Linux computer, with commands written for Ubuntu 24.04 LTS. | That computer or an office network; not people outside the office |

Every route except the install without Docker runs OpenH2O in three Docker containers: the database, the web application and Caddy. Only a site on the public internet needs a domain name and HTTPS. The shipped docker-compose.yml opens the site's ports on every network the computer is connected to, so anything that can reach the computer can reach the site.

The [quick start](#quick-start-single-computer) below is a way to try OpenH2O on one computer. Follow the Getting set up steps in [CONTRIBUTING.md](CONTRIBUTING.md) to change the code.

### Quick start (single computer)

The quick start is for trying OpenH2O on one computer. It uses the local settings, which are only for work on the code. Never use them on a site that holds an organization's records; that site uses the production settings described in Phase 2 of [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md).

Copy `.env.example`, then set the two lines shown as comments in `.env`: any random string for `SECRET_KEY`, and the local settings for `DJANGO_SETTINGS_MODULE`.

```bash
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
cp .env.example .env
# SECRET_KEY=<any-random-string>
# DJANGO_SETTINGS_MODULE=config.settings.local
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py load_demonstration
docker compose exec web python manage.py createsuperuser
```

The local settings turn DEBUG on. Anyone on a network the computer is connected to can reach the quick start site, because the shipped ports open the site on every such network.

A new site keeps sign-up closed through the `ACCESS_CONTROL_ENFORCED` setting; the public demonstration at openh2o.com turns that setting off. Sign in with the superuser account you created.

`load_demonstration` loads the same demonstration openh2o.com shows: a real groundwater basin's published records with invented sample data, labeled as demonstration data. It reads files in the repository, so it does not need a key or a network. To take it out:

```bash
docker compose exec web python manage.py remove_demonstration
```

`run_accounting` calculates a site's monthly figures and needs a calculation plan. `load_demonstration` creates one for the demonstration; `seed_calculation_plan` creates one for a site's own records. A site's own crop ET comes from OpenET with an OpenET key, or through Google Earth Engine; see [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md).

## Running the site with an AI agent

[docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) is written for an AI agent setting up OpenH2O for an organization, or for the person directing one. It takes the agent from a computer with Docker installed to a running site. The agent confirms with that person at each checkpoint before going on. A staff member can sign in and see and manage the organization's records without the agent once setup is done.

The agent reads the organization's files and asks how its records are kept before loading any records. OpenH2O is built to import records in the organization's current form, though the agent converts a few first, such as deliveries in miner's inches. [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) describes each import.

During setup the agent installs a schedule that runs without it. Each night the schedule calculates every reporting period not yet finalized and backs up the database and uploaded files. Every 6 hours it runs the health checks. It also syncs the monitoring stations that are switched on, and it syncs CIMIS and NOAA once their keys are set. On Windows it runs only while the account that installed it is signed in.

Backups sit on the same disk as the database, so one failed disk takes both. The agent asks where a second copy should live, such as another disk or computer, and sets it up.

Later, the organization can ask the agent to look at the site again. The guide gives the agent the fix for each health check on the server, the schedule and OpenH2O's stored data. The card for a check on the organization's own records links to the page showing those records when that check finds a problem.

## Cost to run

| Item | Cost |
|---|---|
| OpenH2O | Free software under the GNU AGPL, version 3 or later |
| Computer | An office computer, a rented server or your organization's own data center. The software is designed for 2 to 4 GB of memory. |
| CDEC, USGS and the two DWR groundwater-level sources | No key. |
| USGS key (optional) | Free. Set as `USGS_API_KEY`, it raises the USGS request limit. |
| CIMIS and NOAA's Climate Data Online | A key each, set in `.env` |
| OpenET | A key for the default setting, free from etdata.org |
| Google Earth Engine (optional) | A Google service-account key file, with charges billed to a Google Cloud project linked to a billing account. The Limited plan has no plan fee and charges only for computing time, at $0.40 per EECU-hour (an hour of computing time). Other plans start at $500 a month. |
| Password-reset email | A mail server from any SMTP provider |

[DEPLOY.md](DEPLOY.md) covers setting the keys and the email.

### OpenET's free allowance

OpenET's free account allowed 100 requests a month in November 2026, with 100 fields in each request. Your account's status page shows its current figures.

The monthly OpenET run on the default setting asks for every OpenET field that overlaps a use area, at 99 fields to a request. A first run also spends requests finding and outlining those fields. The next run continues where it stopped if the allowance runs out.

### Google Earth Engine

Google Earth Engine is optional. It reads OpenET's crop ET and gridMET rainfall with a Google service-account key file, and its reads do not count against the OpenET allowance. A site that leaves Earth Engine off has no Google charge. Google's free use covers research, teaching, some nonprofit work and a government agency only in a few cases, so a public agency or a business that turns Earth Engine on needs Google's paid version.

The Limited plan would cost an estimated 26 cents for a year of monthly ET for 50,000 parcels of about 70 acres under Google's terms as of December 2026. That figure covers reading the ET only. Google offers the Limited plan to self-serve customers whose work is occasional and not business-critical, so a public agency should ask Google which plan applies. See [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md).

### Months with no rain on record

`OPENET_MODE` in `.env` has three values, `fields` (the default), `api` and `gee` ([DEPLOY.md section 12](DEPLOY.md#12-environment-variables-reference)), and decides where a use area's rain comes from. A use area matched to OpenET's fields takes the monthly rain OpenET sends for each of them under `fields`. In that mode land outside OpenET's fields adds 0 rain, and so does the whole use area in a month when any field's rain or crop ET is missing. A use area not matched to OpenET's fields, and every use area under `api` or `gee`, takes its rain only from Earth Engine through `sync_precip_parcels`. That command needs the Earth Engine settings and is not on the schedule, so run it by hand for each new period.

A month with no rain on record is still calculated, with effective precipitation 0, so its ETAW (evapotranspiration of applied water: crop ET minus effective precipitation) equals its crop ET. The month's calculation page for a use area with a well and no meter reading marks the month's rain as missing. The water year's page lists these months, and also the months with rain for only some fields.

## Data standards and interoperability

OpenH2O keeps one list of the eighteen kinds of measurement it handles, such as stream discharge and depth to groundwater, each with a UCUM unit. Drinking-water lab results use their own list of substances. Parameter codes from seven outside sources and from hand-entered readings map onto that list. For example, USGS `00060`, CDEC `20` and CNRFC `streamflow` all map to stream discharge. A stored reading keeps its source's own code. The mapping is published as [docs/crosswalk.csv](docs/crosswalk.csv), and [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md) has the details. OpenET's ET and gridMET's precipitation are stored as inputs to the monthly water balance and are not mapped to the list.

Meter readings and sensor measurements carry a quality flag: provisional, approved or estimated. Hand-entered water levels and synced station readings carry none. A groundwater well's vertical datum, when entered, is NAVD88 or NGVD29. The kind of measurement is optional on a meter reading, a sensor measurement and a water measurement.

Eleven types of record, among them use areas, wells, points of diversion and water systems, have addresses ending in `/id/<kind>/<number>/`. That ending stays fixed. The start comes from the "Where your record addresses are published" setting, or is the site's own address when that setting is blank. A browser that opens an address goes to the record's page, which needs a sign-in, or to the map for a boundary. A program that asks for JSON-LD receives the record as schema.org JSON-LD. A site on the public internet can register its records that have a location with the Internet of Water's Geoconnex index.

Planned but not built: publishing through the OGC SensorThings API, as a Frictionless Data Package and in WaDE 2.0.

`check_conformance` exits with an error when a kind of measurement lacks a UCUM unit. The test suite runs it on every push to main and every pull request, but the shipped schedule does not run it. The test `test_every_adapter_code_resolves` in `tests/test_standards_registry.py` requires every parameter code from the seven sources and from hand-entered readings to map to a kind, and it runs on every push to `main` and every pull request.

The design can be copied into another system: one list of kinds, a mapping of each outside source's codes onto it, a command that checks every kind has a unit, and a test that every source code maps to a kind. The `standards/` folder is a working example. Its code is reusable under the AGPL but depends on OpenH2O's `datasync`, `measurements` and `wells` apps.

## Tech stack

| Component | Technology |
| --- | --- |
| Language | Python 3.12 |
| Web framework | Django 5.2 with GeoDjango |
| Database | PostgreSQL 16 with PostGIS 3.4 |
| Application server | Gunicorn |
| Web server | Caddy |
| Containers | Docker Compose: `db` (PostGIS), `web` (Gunicorn), `caddy` (in front) |
| Front end | htmx, MapLibre GL JS, Chart.js, Tailwind CSS |
| Change history | django-pghistory |
| Scheduled work | cron |

There is no Node.js build step. Tailwind CSS is compiled by its standalone binary while the image builds, so building the site needs only Docker and a network connection. Visitors' browsers load htmx and MapLibre GL JS from unpkg, Chart.js from jsDelivr, the Public Sans font from Google Fonts, and map tiles from OpenFreeMap and ArcGIS Online.

OpenH2O is designed for a small server with 2 to 4 GB of memory, so it runs without Celery or Redis. The calculation and the scheduled syncs run as their own `manage.py` processes. The site starts the calculation when a record changes or someone presses the button. Cron also runs it nightly and runs the syncs, as set in `crontab.txt`.

Caddy serves the address in `OPENH2O_SITE_ADDRESS`. Caddy obtains a certificate for the domain if that address is a bare domain name. Caddy serves plain HTTP on port 80 if `OPENH2O_SITE_ADDRESS` is unset. That suits a site behind a service that handles HTTPS. It also suits a site reached only from its own computer or the office network, which needs the four settings of [Branch A of DEPLOY.md](DEPLOY.md#branch-a-only-this-computer-or-the-office-network): `SECURE_SSL_REDIRECT=False`, `SESSION_COOKIE_SECURE=False`, `CSRF_COOKIE_SECURE=False` and `OPENH2O_FORWARDED_PROTO=http`.

Change history comes from django-pghistory database triggers. They record each insert, update and delete on every tracked model, whether the change came from a form, the admin, a management command or raw SQL. Geometry columns and a few others, such as `updated_at`, are left out.

[ARCHITECTURE.md](ARCHITECTURE.md) is written for a programmer opening the repository for the first time and names the files to open for each part of the system.

## Repository layout

Each of the 16 Django apps has its own top-level folder and its own module entry in `core/modules.py`, and the other folders hold the project settings, pages, styles and scripts, tests, guides, tools, data, backups, keys and the GitHub checks.

| Folder | What it holds |
| --- | --- |
| `config/` | The Django project: URL routing, three settings files (`base.py`, `local.py` for development, `production.py`), and in `views.py` the pages outside the apps (home, Help, About, Settings, Profile) |
| `core/` | Users, site settings, change history and corrections, pending imports, record attachments, role access rules (`access.py`), the module registry (`modules.py`), the demonstration commands and `seed_data`, which runs every reference-data seed command |
| `geography/` | Boundaries, zones, rivers and canals, the map |
| `parcels/` | Use areas, the Use Ledger's rows, fallow periods, irrigation methods |
| `wells/` | Wells |
| `measurements/` | Meters, meter readings, sensors, water measurements |
| `accounting/` | Water accounts, allocations, water years, the calculation and its methodology, the dashboard, the Use Ledger's pages, the Delivery Settings and Methodology pages |
| `surface/` | Water rights, points of diversion, diversion records, canal losses |
| `recharge/` | Recharge sites, events and measurements |
| `drinking/` | Water systems, facilities, sampling points, lab results, production, the sampling schedule |
| `datasync/` | Data sources and their adapters, sync commands, monitoring stations, OpenET's crop ET |
| `infrastructure/` | Add and Import pages for wells, points of diversion and recharge sites |
| `setup/` | The Setup Wizard |
| `reporting/` | GEARS and CalWATRS files, off by default (OpenH2O does not submit reports to the state) |
| `standards/` | Kinds of measurement and the source-code mapping |
| `health/` | Site Health, the liveness probe the container checks, the database and API health endpoints |
| `feedback/` | Stored feedback, the form's submit view and a forwarder to an outside triage endpoint (the button's markup is in `templates/partials/`) |
| `templates/` | Django templates: a folder for most apps, shared partials, sign-in pages, Help, the base and error pages |
| `static/` | CSS, JavaScript (including the shared map code), images |
| `tests/` | The pytest suite, using pytest-django and factory_boy, run in parallel by pytest-xdist |
| `docs/` | The guides, listed in `docs/README.md` |
| `scripts/` | Operator and developer tools such as backup, restore, upgrade, the sync runner and the git hooks (the schedule runs some of them) |
| `data/` | `merced/`, the files the demonstration loads, and `demo/`, the inputs that checks of the demonstration read |
| `.github/` | GitHub checks in `workflows/` (tests, deploy checks, clean install) and issue forms in `ISSUE_TEMPLATE/` |
| `error-pages/` | `503.html`, the page Caddy shows when the web app cannot be reached |
| `backups/` | Empty in git apart from a `.gitkeep`. It receives the nightly backups from `scripts/backup.sh` once the schedule is installed, and it holds the backup record Site Health reads |
| `secrets/` | Empty in git apart from a `.gitkeep`. It holds the Earth Engine key file |

Core, geography, measurements and standards are always on, and the other twelve can be switched off, some only together ([ARCHITECTURE.md](ARCHITECTURE.md) has the details). `parcels` (use areas) and `accounting` require each other and go off only together, and `wells`, `datasync`, `surface`, `recharge` and `reporting` must go off with them. `recharge` needs `surface`, so `recharge` must go off with `surface`, while `health`, `setup`, `infrastructure`, `feedback` and `drinking` can go off alone. A combination that breaks these rules stops the site from starting, with an error that names the missing module. The use area model's class in `parcels/` is named `Parcel`.

## Testing

```sh
make test
make test T=tests/<file>.py
```

`make test` runs the pytest suite in `tests/` inside the web container, with every module on, in parallel with one worker per CPU. It is pinned to the local settings (`--ds=config.settings.local`) because the production settings refuse to start with an empty database password, a stock one such as the shipped default, or an empty `ALLOWED_HOSTS`. `T=` names a file, a folder or one test, and any run narrower than `tests/` runs serially by default.

Release tests, marked `release`, take many minutes each, so `make test` leaves them out. `make test-release` runs them, and GitHub's deploy-checks workflow runs them before a release and every Monday. A change that moves a figure the demonstration's water-year pages print fails a release test until the stored figures file matches; `make figures-moved` lists every figure that moved.

`make test-droppable` checks that every optional module can be left out: the remaining pages still render, the dropped routes return 404 and the sidebar has no dead links.

GitHub runs the following on every push to main and every pull request:

- the lint check
- the suite, without the release tests and the tests that reach outside services
- a clean-install check that a fresh install does not hold demonstration data
- two more checks in the clean-install workflow: the migrations match the models, and the demonstration data does not name a real water district, agency or farm

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Contributing

Bugs and ideas go in a [GitHub issue](https://github.com/Open-H2O/openh2o/issues). A bug report needs what you expected, what happened, the steps to reproduce it, and the build version from the site footer or the commit deployed. An idea should describe the problem it would solve.

Report security problems privately, never in a public issue. Use GitHub's private vulnerability reporting: open the Security tab, then choose Report a vulnerability. [SECURITY.md](SECURITY.md) describes the process.

[CONTRIBUTING.md](CONTRIBUTING.md) covers getting set up, the ground rules for a change, and adding a data adapter. You agree to license your contribution under AGPL-3.0-or-later by submitting it.

## License

OpenH2O is licensed under the GNU Affero General Public License, version 3 or later. [LICENSE](LICENSE) holds the full text and [NOTICE](NOTICE) the notice.

Section 13 of the AGPL applies if you modify OpenH2O and let people use your version over a network. Your version must then prominently offer them its source code, at no charge. The page footer and the About page link to OpenH2O's own source. A site running a modified version should set `SOURCE_CODE_URL` in `.env` to an `http://` or `https://` address, and those links will point at your published source.

Libraries OpenH2O depends on carry their own licenses, and three of them are under the LGPL: psycopg (LGPL-3.0-only), GEOS (LGPL-2.1-or-later) and GNU gettext (LGPL-2.1-or-later). [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) acknowledges the main libraries and points to their license texts.

## Acknowledgments

OpenH2O independently reimplements the methodology of the Groundwater Accounting Platform. It is original code, written from scratch in Python. The Groundwater Accounting Platform is stewarded by the California Water Data Consortium and developed by ESA. OpenH2O's design most closely parallels the platform's Qanat community release. It also draws on the earlier Rio implementation (Rosedale-Rio Bravo) and on the Zybach sibling deployment (Natural Resources Districts, Nebraska).

Thanks to ESA and the California Water Data Consortium for their work on the Groundwater Accounting Platform.
