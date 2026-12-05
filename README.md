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
| AI-assisted | An AI agent | The computer itself, an office network or the public internet | [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) |
| Manual | A person | The computer itself, an office network or the public internet | [DEPLOY.md](DEPLOY.md) |
| Quick start | A person, on one computer | Anything that can reach that computer | [Quick start](#quick-start-single-computer) |

Only a site on the public internet needs a domain name and HTTPS. OpenH2O runs with Docker in three containers: the database, the web application and Caddy. `docker-compose.yml` as shipped opens the site's ports on every network the computer is connected to, so anything that can reach the computer can reach the site.

Follow [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) to install OpenH2O directly on a Linux computer without Docker. Its commands are written for Ubuntu 24.04 LTS. It covers a site reached from that computer or from an office network, but not one reached by people outside the office.

### Quick start (single computer)

The quick start runs on the local settings, which are only for work on the code. Never use them on a site that holds an organization's records. That site uses the production settings in Phase 2 of [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md). Set the two lines shown as comments below after copying `.env.example` to `.env`.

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

A new site keeps sign-up closed through the `ACCESS_CONTROL_ENFORCED` setting. Sign in with the superuser account you created in the last command. The public demonstration at [openh2o.com](https://openh2o.com) turns that setting off.

`load_demonstration` loads the same demonstration that openh2o.com shows: a real groundwater basin's published records with invented sample data, labeled as demonstration data. It loads from files in the repository and needs no key and no network. To take it out:

```bash
docker compose exec web python manage.py remove_demonstration
```

`run_accounting` calculates a site's monthly figures, and it needs a calculation plan to do so. `load_demonstration` creates one for the demonstration. `seed_calculation_plan` creates one for a site's own records. A site's own crop ET comes from OpenET with an OpenET key or through Google Earth Engine. See [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md) for Earth Engine.

## Running the site with an AI agent

[docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) is written for an AI agent setting up OpenH2O for an organization, or for the person directing one. It takes the agent from a bare computer to a running site. At each checkpoint the agent stops and confirms with the person it works for before going on. The organization's staff can sign in and manage their records without the agent when setup is done.

OpenH2O is built to import records in the form the organization already keeps them. Some need converting first, such as deliveries in miner's inches. [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) describes each import.

The agent also installs the schedule. Each night it calculates every reporting period not yet finalized and backs up the database and uploaded files. Every 6 hours it runs the health checks. It syncs the monitoring stations that are switched on, but CIMIS and NOAA sync only once their keys are set. On Windows the jobs run only while the account that installed them is signed in. Later, when the organization asks, the guide gives the agent the fix for each health check about the server, the schedule and OpenH2O's stored data.

## What it looks like

These screenshots show the demonstration that runs at [openh2o.com](https://openh2o.com). Its pages carry a banner while the demonstration is loaded: "This demo mixes invented sample data with real published records."

**The dashboard** shows the water year's recorded supplies and uses by account and zone. Its water balance panel sets supplies against uses. It also counts the accounts in surplus and in deficit once the year's calculation has run.

![OpenH2O dashboard showing the water year's supplies and uses by account and zone, with a water balance panel that sets supplies by source against crop ET from OpenET and pumped water not consumed.](docs/screenshots/dashboard.png)

**The map** opens on aerial imagery. By default the map requires signing in. It doesn't where `ACCESS_CONTROL_ENFORCED` is off, which is the documented setting for an open demonstration such as openh2o.com.

![OpenH2O map over aerial imagery, with a Layers panel grouping Areas, Waterways, Crop ET, Records and Monitoring stations, and use areas, wells, points of diversion, recharge sites and drinking-water facilities drawn as layers.](docs/screenshots/map.jpg)

**The Water systems page**, under Drinking water, lists each public water system on the site. Sections drawn from EPA Envirofacts (SDWIS) are labeled with that source.

![OpenH2O Water systems page listing each public water system with its PWSID, status, system type, state classification, owner type, primary source, regulating agency, population served and service connections.](docs/screenshots/drinking-water.png)

## What it does

Each site chooses the modules it runs: use areas, the water accounting, wells, surface water, recharge, drinking water, data from public sources, reporting, Site Health and others. The `OPENH2O_MODULES` setting names them. A site runs every module except reporting if the setting is unset.

- The calculation takes each use area's month through a chain of steps. It starts with crop water use, subtracts effective rain, then subtracts surface water delivered times its irrigation efficiency, with a floor at zero. The Methodology Settings page turns steps on and off and sets their order. The calculation runs every night for each reporting period not yet finalized. Saving, voiding or correcting a ledger entry, meter reading, surface-water record or fallow period queues it again.
- A wrong meter reading, ledger entry, lab result or other record is voided, not deleted. A new correcting record replaces the wrong figure, and the page shows the old record struck through. Change history logs each change to a tracked record along with the user or command that made it, and no scheduled job prunes its entries.
- The nightly run and the Run the calculation button both refuse a finalized water year. Only an administrator can correct or void a record in that year while access control is on (the default), and the administrator must type a reason, which Change history keeps.
- OpenH2O brings in data from USGS, CDEC and the Department of Water Resources' Water Data Library and SGMA Portal with no key. CIMIS, NOAA and OpenET's monthly crop ET each sync once their key is set. CNRFC is switched off; it publishes forecasts, not readings. Readings can be typed by hand for stations no source covers.
- A site keeps the drinking water records of one water system. OpenH2O looks up the system's PWSID in EPA's Envirofacts records on the Add a water system page and saves the system and its facilities. It then imports lab results, monthly production and the Division of Drinking Water's sampling schedule from the files described in [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md).
- Reporting is under development and off by default. It produces CSV files in California's reporting format for GEARS and CalWATRS. OpenH2O does not submit reports to the state.
- Site Health runs 16 checks every 6 hours. They cover the database, disk space, the HTTPS certificate, migrations, backups, the calculation, how current the syncing data sources are and the records themselves.

## Data standards & interoperability

OpenH2O keeps one list of the kinds of measurement it handles. The list has eighteen kinds, such as stream discharge and depth to groundwater, and each kind has a UCUM unit. Details are in [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md).

- **Source codes.** The parameter codes of seven outside sources, and of readings entered by hand, are mapped onto the list. For example, USGS code `00060`, CDEC code `20` and CNRFC code `streamflow` are all recorded as stream discharge. The mapping is published as [docs/crosswalk.csv](docs/crosswalk.csv).
- **Quality and datum.** Each meter reading and sensor measurement carries a quality flag: provisional, approved or estimated. A groundwater well's vertical datum is NAVD88 or NGVD29 if one is entered.
- **Record addresses.** Eleven kinds of record have addresses ending `/id/<kind>/<number>/`, including use areas, wells, points of diversion and water systems. The ending stays fixed. The start follows the "Where your record addresses are published" setting. A browser that opens an address goes to the record's page, which requires a sign-in. A program that asks for JSON-LD receives schema.org JSON-LD. A site on the public internet can register its records that have a location with the Internet of Water's Geoconnex index.
- **Conformance check.** `check_conformance` exits with an error when a kind of measurement lacks a UCUM unit. The test suite runs it on every change. No site runs it on a schedule.
- **Planned, not built.** Publishing through the OGC SensorThings API, as a Frictionless Data Package and in WaDE 2.0.

Another water-data platform can copy this design. The design has one list of kinds of measurement, a mapping of outside codes onto it and a check that every kind has a unit. The `standards/` folder is a working example that can be reused under the AGPL.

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

Each Django app has its own top-level folder, alongside the project configuration, templates, tests, guides and operator tools.

| Folder | What it holds |
| --- | --- |
| `config/` | The Django project: URL routing, settings (`base.py`, `local.py`, `production.py`) and the pages outside the apps |
| `core/` | Users, site settings, change history, corrections, the module registry, the demonstration commands and `seed_data` |
| `geography/` | Boundaries, zones, rivers and canals, the map |
| `parcels/` | Use areas, the Use Ledger's rows, fallow periods, irrigation methods |
| `wells/` | Wells |
| `measurements/` | Meters, meter readings, sensors, water measurements |
| `accounting/` | Water accounts, allocations, water years, the calculation and its methodology; the dashboard and the Use Ledger's pages |
| `surface/` | Water rights, points of diversion, diversion records, canal losses |
| `recharge/` | Recharge sites, events and measurements |
| `drinking/` | Water systems, facilities, sampling points, lab results, production, the sampling schedule |
| `datasync/` | Data sources and adapters, sync commands, monitoring stations, OpenET crop ET |
| `infrastructure/` | Add and Import pages for wells, points of diversion and recharge sites |
| `setup/` | The Setup Wizard |
| `reporting/` | GEARS and CalWATRS files; OpenH2O does not submit them to the state |
| `standards/` | Kinds of measurement, the source-code mapping |
| `health/` | Site Health |
| `feedback/` | The in-app Feedback button |
| `templates/` | Django templates: app folders, shared partials, sign-in, Help, base and error pages |
| `static/` | CSS, JavaScript (including the shared map code), images |
| `tests/` | The pytest suite, using pytest-django and factory_boy |
| `docs/` | The guides, listed in `docs/README.md` |
| `scripts/` | Operator and developer tools outside the running site: backup, restore, upgrade, the sync runner, git hooks |
| `data/` | `merced/`: the demonstration's files; `demo/`: checks run against the demonstration |
| `.github/` | Workflows for tests, deploy checks and a clean install |
| `error-pages/` | `503.html`, shown by Caddy when the web app cannot be reached |
| `backups/` | Empty in git; receives nightly backups from `scripts/backup.sh` |
| `secrets/` | Empty in git; key files such as the Earth Engine key |

`core`, `geography`, `measurements` and `standards` are always on. The use area model is still named `Parcel`. See [ARCHITECTURE.md](ARCHITECTURE.md) for the modules.

## Cost to run

| Item | Cost |
|---|---|
| OpenH2O | Free software under the GNU AGPL, version 3 or later |
| Server | An office computer, a rented server at about $15 a month, or your own data center; designed for 2 to 4 GB of memory |
| CDEC, USGS, DWR Water Data Library, SGMA Portal | No key needed |
| CIMIS, NOAA Climate Data Online | A key each, set in `.env` |
| OpenET (default setting) | A key, free from etdata.org |
| Google Earth Engine (optional) | Limited plan: no plan fee, $0.40 per EECU-hour; other plans from $500 a month |
| Password-reset email | A mail server from any SMTP provider |

OpenET's first tier, as of November 2026, allows 100 requests a month with 100 fields in each. The monthly OpenET run asks for every OpenET field that overlaps a use area, 99 fields to a request. A first run also spends requests finding and outlining those fields. The next run continues where it stopped if the allowance runs out.

Google Earth Engine is an optional way to read OpenET's crop ET and the rain. Its reads do not count against the OpenET allowance. A water agency or district needs Earth Engine's paid version. A year of monthly ET for 50,000 parcels of about 70 acres is estimated at about 26 cents on the Limited plan. That plan is offered to self-serve customers whose work is occasional and not business-critical, so a public agency should ask Google which plan applies. [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md) covers Earth Engine, including the Google service-account key file it uses instead of the OpenET key. [DEPLOY.md](DEPLOY.md) covers the keys and email setup.

## Testing

```sh
make test
make test T=tests/<file>.py
```

`make test` runs the pytest suite in `tests/` inside the web container, with every module on and one worker per CPU. `T=` names one file or test, and a run of one file is serial. The suite is pinned to the local settings (`--ds=config.settings.local`) because the production settings refuse to start with an empty or stock database password, or with an empty `ALLOWED_HOSTS`.

Release tests, marked `release`, take many minutes each, so `make test` leaves them out. Run them with `make test-release`. GitHub's deploy-checks workflow runs them before each release and every Monday. A release test fails if a change moves a figure that the demonstration's water-year pages print, and it keeps failing until the stored figures file matches. `make figures-moved` lists every figure that moved.

`make test-droppable` checks that each optional module can be left out. The remaining pages must still render, the dropped routes must return 404, and the sidebar must have no dead links.

GitHub runs the following on every push to `main` and every pull request:

- the lint check
- the suite, without the release tests and the tests that reach outside services
- a clean-install check that a fresh install holds no demonstration data

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Contributing

Report bugs and suggest ideas in a [GitHub issue](https://github.com/Open-H2O/openh2o/issues). Say what you expected and what happened. Include the steps to reproduce a bug.

Report security problems privately, not in a public issue. Use GitHub's private vulnerability reporting: open the Security tab, then choose Report a vulnerability. [SECURITY.md](SECURITY.md) describes the process.

[CONTRIBUTING.md](CONTRIBUTING.md) covers getting set up, the ground rules for a change and adding a data adapter. You agree to license a contribution under AGPL-3.0-or-later by submitting it.

## License

OpenH2O is licensed under the GNU Affero General Public License, version 3 or later. The full text is in [LICENSE](LICENSE) and the notice is in [NOTICE](NOTICE).

Section 13 of the AGPL applies to anyone who runs a modified version and lets people use it over a network. They must offer those users its source code. OpenH2O's page footer and About page link to the source. A site running a modified version sets `SOURCE_CODE_URL`, which points the footer's Source code link at that site's own published source.

Libraries OpenH2O depends on carry their own licenses, including psycopg (LGPL-3.0) and GEOS (LGPL-2.1). [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) lists them.

## Acknowledgments

OpenH2O independently reimplements the methodology of the Groundwater Accounting Platform. The California Water Data Consortium stewards that platform, and ESA developed it. OpenH2O's design most closely parallels the platform's Qanat community release. It also draws on the earlier Rio implementation (Rosedale-Rio Bravo) and on the Zybach sibling deployment (Natural Resources Districts, Nebraska). OpenH2O is original code, written from scratch in Python, in a different language and stack.

Thanks to ESA and the California Water Data Consortium for their work on the Groundwater Accounting Platform.
