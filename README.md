<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

<p align="center"><img src="static/img/favicon-192.png" alt="OpenH2O" width="110"></p>

# OpenH2O (Open Water Accounting Platform)


OpenH2O stores a water manager's records: wells and meters, surface-water diversions, recharge and drinking-water quality. Every month it calculates the water balance of each [use area](#a-note-on-terms) from the area's meter readings, its diversion records, the month's rainfall and OpenET's crop evapotranspiration. It is open source under the GNU Affero General Public License, version 3 or later.

OpenH2O runs on an office computer, on an organization's own servers or on a rented server. Follow [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) to install it with an AI agent; the guide is written for the agent or the person directing it. Follow [DEPLOY.md](DEPLOY.md) to install it yourself; it gives every command.

## Who this is for

OpenH2O is for anyone in the United States who keeps water records. That includes engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each site keeps one organization's records.

Some parts cover California only. Among them are the following:

- the basin and parcel downloads in setup
- the CIMIS and CDEC station sources
- the Water Data Library and SGMA Portal sources of the California Department of Water Resources
- the Division of Drinking Water's sampling schedule and electronic Annual Report production layout
- the GEARS and CalWATRS report layouts

A site in another state loads its own boundary through the Setup Wizard or the `import_boundary` command. It loads its own use areas through the Import use areas screen or the `import_parcels` command. Sections 2 and 3 of [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) explain both.

### A note on terms

- **Use area**: OpenH2O's record of one parcel's land, holding its parcel number, owner, area in acres and outline on the map. Outlines in an imported file that share a parcel number become one use area, so one use area can cover several pieces of land.

## Three ways to deploy

| Path | Who installs | Who can reach the site | Guide |
|---|---|---|---|
| AI-assisted | An AI agent | Only the computer itself, an office network, or the public internet | [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) |
| Manual | A person | Only the computer itself, an office network, or the public internet | [DEPLOY.md](DEPLOY.md) |
| Quick start | A person, on one computer | Anything that can reach that computer | [Quick start](#quick-start-single-computer) |

Only a site on the public internet needs a domain name and HTTPS. OpenH2O runs with Docker as three containers: the database, the web application and Caddy. The shipped `docker-compose.yml` opens the site's ports on every network the computer is connected to, so anything that can reach the computer can reach the site. Follow [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) to install without Docker. It installs OpenH2O directly on a Linux computer, with commands written for Ubuntu 24.04 LTS, for a site reached from that computer or an office network. It does not cover people outside the office.

### Quick start (single computer)

The quick start uses the local settings, which are only for work on the code. Never use them on a site that holds an organization's records. That site uses the production settings described in Phase 2 of [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md). Set the two lines shown as comments below the `cp` command after you copy `.env.example` to `.env`.

```bash
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
cp .env.example .env
# SECRET_KEY=<any-random-string>
# DJANGO_SETTINGS_MODULE=config.settings.local
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_data
docker compose exec web python manage.py load_demonstration
docker compose exec web python manage.py createsuperuser
```

Sign in with the superuser account you created. A new site keeps sign-up closed through the `ACCESS_CONTROL_ENFORCED` setting. The public demonstration at openh2o.com turns that setting off.

`load_demonstration` loads the same demonstration that openh2o.com shows. It pairs a real groundwater basin's published records with invented sample data, and the site labels it as demonstration data. It reads files in the repository, so it does not need a key or a network. To take the demonstration out:

```bash
docker compose exec web python manage.py remove_demonstration
```

`run_accounting` calculates a site's monthly figures, and it needs a calculation plan to do so. `load_demonstration` creates a plan for the demonstration. Create a plan for a site's own records with `seed_calculation_plan`. A site's own crop ET comes from OpenET, which needs an OpenET key, or through Google Earth Engine. See [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md) for Earth Engine.

## Running the site with an AI agent

[docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) is written for an AI agent, or the person directing one, that sets up OpenH2O for an organization. It takes the agent from a bare computer to a running site. At each checkpoint the agent stops and confirms with the person it works for before going on. A member of the organization's staff can sign in and see and manage the organization's records without the agent once setup is done.

The agent reads the organization's files and asks how its records are kept before loading any records. OpenH2O is built to import records in the organization's current form, though the agent converts a few first, such as deliveries in miner's inches. [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) describes each import.

During setup the agent installs the schedule. Each night it calculates every reporting period not yet finalized and backs up the database and uploaded files. It runs health checks every 6 hours. It also syncs the monitoring stations that are switched on, though CIMIS and NOAA sync only once their keys are set. On Windows the jobs run only while the account that installed them is signed in.

The agent looks at the site again when the organization asks. The guide gives it the fix for each health check about the server, the schedule and OpenH2O's stored data. The card of a health check about the organization's own records links to the page that shows those records when that check finds a problem.

## What it looks like

These screenshots show the demonstration at openh2o.com. Every page built on the main layout carries a banner while the demonstration is loaded: "This demo mixes invented sample data with real published records."

**The dashboard** shows the water year's recorded supplies and uses by account and zone. Its water balance panel subtracts uses from supplies. The panel also counts how many accounts are in surplus and how many are in deficit once the year's calculation has run.

![Dashboard showing the water year's recorded supplies and uses by account and zone, with a water balance panel listing supplies by source, surface water and groundwater marked metered, estimated or unknown, and uses as OpenET crop ET and pumped water not consumed.](docs/screenshots/dashboard.png)

**The map** opens on aerial imagery. Use areas, wells, points of diversion, recharge sites and drinking-water facilities each have a layer and a page of their own. Clicking one on the map gives a link to its page. By default the map requires signing in. It does not when ACCESS_CONTROL_ENFORCED is off, which is the documented setting for an open demonstration such as openh2o.com.

![Map over aerial imagery, with a Layers panel grouping layers as Areas, Waterways, Crop ET, Records and Monitoring stations.](docs/screenshots/map.jpg)

**The Water systems page**, under Drinking water, lists each public water system on the site. Its identity and population sections are labeled "Source: EPA Envirofacts (SDWIS)." A regulating agency taken from a lab file is labeled as such.

![Water systems page listing public water systems with PWSID, status, system type, state classification, owner type, primary source, regulating agency, population served and service connections.](docs/screenshots/drinking-water.png)

## What it does

OpenH2O is built from modules: use areas, the water accounting, wells, surface water, recharge, drinking water, data from public sources, reporting, Site Health and others. The `OPENH2O_MODULES` setting names the modules a site runs. The site runs every module except reporting if the setting is unset.

- The calculation takes each use area's month through a chain of steps: crop water use, less effective rain, less surface water delivered times its irrigation efficiency, with a floor at zero. The Methodology Settings page turns steps on and off and sets their order. The calculation runs every night for each reporting period that is not finalized. It is queued again when a ledger entry, meter reading, surface-water record or fallow period is saved, voided or corrected.
- A wrong record, such as a meter reading, ledger entry or lab result, is voided, not deleted. A wrong figure is replaced by a new correcting record, and the page shows the old record struck through. Change history logs changes to tracked records and the user or command that made each change. No scheduled job prunes its entries.
- The nightly run and the Run the calculation button both refuse a finalized water year. Only an administrator can correct or void a record in that year while access control is on, as it is by default, and must type a reason. Change history keeps the reason.
- OpenH2O brings in data without a key from USGS, CDEC and the Department of Water Resources' Water Data Library and SGMA Portal. CIMIS, NOAA and OpenET's monthly crop ET each sync once their key is set. CNRFC is switched off; it publishes forecasts, not readings. Readings for stations that no source covers can be typed by hand.
- A site keeps the records of one water system. The Add a water system page looks up the system's PWSID in EPA's Envirofacts records and saves the system and its facilities. Lab results, monthly production and the Division of Drinking Water's sampling schedule are imported from files described in [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md).
- Reporting is under development and off by default. It produces CSV files in California's reporting format for GEARS and CalWATRS. OpenH2O does not submit reports to the state.
- Site Health runs 16 checks every 6 hours. They cover the database, disk space, the HTTPS certificate, migrations, backups, the calculation, how current the syncing data sources are and the records themselves.

## Data standards & interoperability

OpenH2O keeps one list of eighteen kinds of measurement, such as stream discharge and depth to groundwater, and each kind has a UCUM unit. [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md) gives the details.

The parameter codes from seven outside sources, and the codes for readings entered by hand, are mapped onto that list in [docs/crosswalk.csv](docs/crosswalk.csv). For example, USGS `00060`, CDEC `20` and CNRFC `streamflow` are all recorded as stream discharge. OpenET's ET and GRIDMET's precipitation are not in that mapping. They are stored as inputs to the monthly water balance. A measurement's link to a kind can be empty.

Each meter reading and sensor measurement has a quality flag: provisional, approved or estimated. A groundwater well's vertical datum is NAVD88 or NGVD29 when it is entered.

Eleven kinds of record have addresses ending `/id/<kind>/<number>/`, including use areas, wells, points of diversion and water systems. The ending stays fixed, and the start follows the "Where your record addresses are published" setting. A browser that opens an address goes to the record's page, which needs a sign-in. A program that asks for JSON-LD receives the record as schema.org JSON-LD. A site on the public internet can register its records that have a location with the Internet of Water's Geoconnex index.

Publishing through the OGC SensorThings API, as a Frictionless Data Package and in WaDE 2.0 is planned but not built.

`check_conformance` exits with an error when a kind of measurement lacks a UCUM unit. The test suite runs it on every change, but no site runs it on a schedule.

Another water-data platform can copy this design:

- one list of kinds of measurement
- a mapping of outside sources' codes onto that list
- a check that every kind has a unit and every code has a key

The `standards/` folder is a working example, and its code can be reused under the AGPL.

## Tech stack

| Component | Technology |
| --- | --- |
| Language | Python 3.12 |
| Web framework | Django 5.2 with GeoDjango |
| Database | PostgreSQL 16 with PostGIS 3.4 |
| Application server | Gunicorn |
| Web server | Caddy |
| Containers | Docker Compose: `db` (PostGIS), `web` (Gunicorn), `caddy` in front |
| Styles | Tailwind CSS, compiled by its standalone binary while the image builds |
| Browser libraries | htmx, MapLibre GL JS, Chart.js |
| Change history | django-pghistory |
| Scheduled work | cron (`crontab.txt`) |

OpenH2O is designed for a small server with 2 to 4 GB of memory, so it runs without Celery or Redis. Work that would outlast a web request, such as the calculation, runs as its own `manage.py` process. Scheduled work runs from cron.

There is no Node.js build step, and building the site needs only Docker and a network connection. Visitors' browsers load htmx and MapLibre GL JS from unpkg, Chart.js from jsDelivr, the Public Sans font from Google Fonts, and map tiles from OpenFreeMap and ArcGIS Online.

Caddy serves the address in `OPENH2O_SITE_ADDRESS`. Caddy obtains a certificate for that domain if you set it to a bare domain name. Caddy serves plain HTTP on port 80 if you leave it unset. That suits a site behind a service that handles HTTPS, or a site reached only from its own computer or the office network. A local site also sets `OPENH2O_FORWARDED_PROTO=http`.

Change history is kept by django-pghistory database triggers. They record each insert, update and delete on every tracked model, whether the change came from a form, the admin, a management command or raw SQL. They leave out geometry columns and a few others, such as `updated_at`.

The full design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Repository layout

Each Django app has its own top-level folder and belongs to a module in `core/modules.py`, and the remaining folders hold the project settings, pages, tests, guides and tools.

| Folder | What it holds |
| --- | --- |
| `config/` | The Django project: URL routing, three settings files (`base.py`, `local.py` for development, `production.py`), and `views.py` for the pages outside the apps (home, Help, About, Settings, search) |
| `core/` | Users, site settings, change history and corrections; the module registry; the demonstration commands; `seed_data`, which runs every reference-data seed command |
| `geography/` | Boundaries, zones, rivers and canals, the map |
| `measurements/` | Meters, meter readings, sensors, water measurements |
| `standards/` | The kinds of measurement and the source-code mapping |
| `parcels/` | Use areas, the Use Ledger's rows, fallow periods, irrigation methods |
| `accounting/` | Water accounts, allocations, water years, the calculation and its methodology; the dashboard, the Use Ledger's pages, the Delivery Settings and Methodology pages |
| `wells/` | Wells |
| `surface/` | Water rights, points of diversion, diversion records, canal losses |
| `recharge/` | Recharge sites, events and measurements |
| `drinking/` | Water systems, facilities, sampling points, lab results, production, the sampling schedule |
| `datasync/` | Data sources and their adapters, sync commands, monitoring stations, OpenET's crop ET |
| `reporting/` | GEARS and CalWATRS files, off by default (OpenH2O does not submit reports to the state) |
| `infrastructure/` | The Add and Import pages for wells, points of diversion and recharge sites |
| `setup/` | The Setup Wizard |
| `health/` | Site Health |
| `feedback/` | The in-app Feedback button |
| `templates/` | Django templates: a folder for most apps, shared partials, the sign-in pages, Help, the base and error pages |
| `static/` | CSS, JavaScript (including the shared map code), images |
| `tests/` | The pytest suite, using pytest-django and factory_boy |
| `docs/` | The guides, listed in `docs/README.md` |
| `scripts/` | Operator and developer tools that are not part of the running site, such as backup, restore, upgrade, the sync runner and the git hooks |
| `data/` | `merced/`: the files the demonstration loads; `demo/`: checks run against the demonstration |
| `.github/` | `workflows/`: the GitHub checks for tests, deploy checks and a clean install |
| `error-pages/` | `503.html`, which Caddy shows when the web app cannot be reached |
| `backups/` | Kept empty in git with a `.gitkeep`; receives the nightly backups from `scripts/backup.sh` |
| `secrets/` | Kept empty in git with a `.gitkeep`; holds key files such as the Earth Engine key |

Core, geography, measurements and standards are always on, and the other twelve can be switched off, some only together ([ARCHITECTURE.md](ARCHITECTURE.md) has the details). Parcels and accounting go off as a pair and take wells, datasync, surface, recharge and reporting with them, and the use area model in `parcels/` is still named Parcel.

## Cost to run

| Item | Cost |
|---|---|
| OpenH2O | Free software under the GNU AGPL, version 3 or later |
| Server | An office computer, your own data center, or a rented server at about $15 a month; designed for 2 to 4 GB of memory |
| CDEC, USGS, DWR Water Data Library, SGMA Portal | No key |
| CIMIS, NOAA Climate Data Online | A key each, set in `.env` |
| OpenET (default setting) | A key, free from etdata.org; first tier (November 2026): 100 requests a month, 100 fields in each |
| Google Earth Engine (optional) | A Google service-account key file; Limited plan: no plan fee, $0.40 per hour of computing time (EECU-hour) |
| Password-reset email | A mail server; any SMTP provider |

The monthly OpenET run on the default setting asks for every OpenET field that overlaps a use area, 99 fields to a request. A first run also spends requests finding and outlining those fields. The next run continues where the last run stopped if the allowance runs out.

Google Earth Engine is optional. It reads OpenET's crop ET and gridMET rainfall with a Google service-account key file, and its reads do not count against the OpenET allowance. Most government and business use requires Earth Engine's paid version. A year of monthly ET for 50,000 parcels of about 70 acres is estimated at about 26 cents on the Limited plan. Google offers that plan to self-serve customers whose work is occasional and not business-critical, and the other plans start at $500 a month, so a public agency should ask Google which plan applies. See [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md).

[DEPLOY.md](DEPLOY.md) covers setting up the keys and email.

## Testing

```sh
make test
make test T=tests/<file>.py
```

`make test` runs the pytest suite in `tests/` inside the web container, with every module on, in parallel with one worker per CPU. It is pinned to the local settings (`--ds=config.settings.local`) because the production settings refuse to start with an empty database password, a stock one such as the shipped default, or an empty `ALLOWED_HOSTS`. `T=` names one file or test; a run of one file runs serially.

Release tests, marked `release`, take many minutes each, so `make test` leaves them out. `make test-release` runs them, and GitHub's deploy-checks workflow runs them before a release and every Monday. A change that moves a figure the demonstration's water-year pages print fails a release test until the stored figures file matches; `make figures-moved` lists every figure that moved.

`make test-droppable` checks that every optional module can be left out: the remaining pages still render, the dropped routes return 404 and the sidebar has no dead links.

GitHub runs the following on every push to main and every pull request:

- the lint check
- the suite, without the release tests and the tests that reach outside services
- a clean-install check that a fresh install does not hold demonstration data

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Contributing

Open a [GitHub issue](https://github.com/Open-H2O/openh2o/issues) for a bug or an idea. Say what you expected and what happened. Include the steps to reproduce a bug.

Report security problems privately, never in a public issue. Use GitHub's private vulnerability reporting: open the **Security** tab, then choose **Report a vulnerability**. [SECURITY.md](SECURITY.md) has the details.

[CONTRIBUTING.md](CONTRIBUTING.md) covers getting set up, the ground rules for a change, and adding a data adapter. You agree to license your contribution under AGPL-3.0-or-later by submitting it.

## License

OpenH2O is licensed under the GNU Affero General Public License, version 3 or later. The full text is in [LICENSE](LICENSE) and the notice is in [NOTICE](NOTICE).

Section 13 of the AGPL applies to anyone who runs a modified version and lets people use it over a network: they must offer those users its source code. The page footer and the About page link to the source. A site running a modified version sets `SOURCE_CODE_URL`, which points the footer's Source code link at its own published source.

Libraries OpenH2O depends on carry their own licenses, including psycopg (LGPL-3.0) and GEOS (LGPL-2.1). [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) lists them.

## Acknowledgments

OpenH2O independently reimplements the methodology of the Groundwater Accounting Platform. The Groundwater Accounting Platform is stewarded by the California Water Data Consortium and developed by ESA. OpenH2O's design most closely parallels the platform's Qanat community release. It also draws on the earlier Rio implementation (Rosedale-Rio Bravo) and the Zybach sibling deployment (Natural Resources Districts, Nebraska). OpenH2O is original code, written from scratch in a different language (Python) and stack.

Thanks to ESA and the California Water Data Consortium for their work on the Groundwater Accounting Platform.
