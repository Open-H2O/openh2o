<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

<p align="center"><img src="static/img/favicon-192.png" alt="OpenH2O" width="110"></p>

# OpenH2O (Open Water Accounting Platform)

OpenH2O stores a water manager's records of wells and meters, surface-water diversions, recharge and drinking-water quality. Each month it calculates every [use area](#a-note-on-terms)'s water balance from that area's meter readings and diversion records, the month's rainfall and crop evapotranspiration from OpenET. It is open source under the GNU Affero General Public License, version 3 or later.

OpenH2O runs on an office computer, on an organization's own servers or on a rented server. To install it with an AI agent, follow [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md), which is written for the agent or the person directing one. To work through the installation yourself, follow [DEPLOY.md](DEPLOY.md), which gives every command for installing with Docker.

## Who this is for

OpenH2O is for anyone who keeps water records: engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. Each site holds one organization's records.

Some parts cover California only: the basin and parcel downloads in setup; the CIMIS and CDEC station sources; the California Department of Water Resources' Water Data Library and SGMA Portal sources; the Division of Drinking Water's sampling schedule and electronic Annual Report production layout; and the GEARS and CalWATRS report layouts.

For land outside California, a site skips those setup downloads and loads its own boundary and use areas instead: the boundary through the Setup Wizard or the `import_boundary` command, the use areas through the Import use areas screen or the `import_parcels` command. Sections 2 and 3 of [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) explain both.

### A note on terms

- **Use area**: OpenH2O's record of one parcel's land, with its parcel number, owner, area in acres and outline on the map. In an imported file, outlines that share a parcel number become one use area, so a use area can cover several pieces of land.

## Three ways to deploy

All three paths run OpenH2O with Docker, as three containers: the database, the web application and Caddy. Choose by who installs and who needs to reach the site.

| Path | Who installs | Who can reach the site | Guide |
|---|---|---|---|
| AI-assisted | An AI agent | This computer only, an office network, or the public internet | [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) |
| Manual | A person | This computer only, an office network, or the public internet | [DEPLOY.md](DEPLOY.md) |
| Quick start | A person | Anything that can reach this computer | [Quick start](#quick-start-single-computer) below |

Only a site on the public internet needs a domain name and HTTPS.

As shipped, `docker-compose.yml` opens the site's ports on every network the computer is connected to, so anything that can reach the computer can reach the site.

To install without Docker, follow [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md). It installs OpenH2O directly on a Linux computer, with commands written for Ubuntu 24.04 LTS, for a site reached from that computer or an office network. It does not cover people outside the office.

### Quick start (single computer)

The quick start uses the development settings, which are for work on the code. A site that holds an organization's real records uses the production settings in [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) Phase 2 instead.

```bash
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
cp .env.example .env
# Set these two lines in .env:
#   SECRET_KEY=<any-random-string>
#   DJANGO_SETTINGS_MODULE=config.settings.local
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_data
docker compose exec web python manage.py load_demonstration
docker compose exec web python manage.py createsuperuser
```

Sign in with the superuser account the last command creates. A new site keeps sign-up closed through the `ACCESS_CONTROL_ENFORCED` setting. The public demonstration at openh2o.com turns that setting off.

`load_demonstration` loads the same demonstration that openh2o.com shows: a real groundwater basin's published records with invented sample data, all labeled as demonstration data. It reads files in the repository, so it does not need a key or a network. To take it out:

```bash
docker compose exec web python manage.py remove_demonstration
```

`run_accounting` calculates a site's monthly figures and needs a calculation method. `seed_calculation_plan` creates one for a site's own records, as `load_demonstration` did for the demonstration. Crop ET comes from OpenET with an OpenET key, or through Google Earth Engine ([docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md)).

## Running the site with an AI agent

[docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) takes an AI agent from a bare computer to a running OpenH2O site, stopping at each checkpoint to confirm with the person it works for. Setup is done when staff can sign in and manage the organization's records without the agent.

Before loading any records, the agent reads the organization's files and asks how its records are kept. OpenH2O is built to import records in the organization's current form, though the agent converts a few first, such as deliveries in miner's inches. [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) describes each import.

The agent also installs a schedule. Each night the site calculates every reporting period not yet finalized and backs up. Every 6 hours it runs health checks. The schedule also syncs the monitoring stations that are switched on, including CIMIS and NOAA stations once their keys are set. On Windows, all of this stops while the installing account is signed out.

When asked later to look at the site, the agent uses the guide to fix failing checks on the site itself: its server, schedule and stored data. When a check flags the organization's own records, its card links to a page where staff can review the records.

## What it looks like

These screenshots come from the demonstration at [openh2o.com](https://openh2o.com). Each page shown carries the demonstration banner, which notes that the demonstration mixes invented sample data with real published records.

**The dashboard** shows the water year's recorded supplies and uses by account and zone. Uses are crop ET, which is OpenET's satellite estimate, and pumped water not consumed. The balance is supplies minus uses.

![Dashboard water balance panel showing supplies by source, with surface water and groundwater marked metered, estimated or unknown; uses; the balance; and how many accounts are in surplus and in deficit.](docs/screenshots/dashboard.png)

**The map** opens on aerial imagery. Use areas, wells, points of diversion, recharge sites and drinking-water facilities each have a layer and a page of their own. Clicking one on the map gives a link to its page. The map needs a sign-in under the default setting. With `ACCESS_CONTROL_ENFORCED` off, as on an open demonstration such as openh2o.com, it opens without one.

![Map on aerial imagery with the Layers panel open, grouping layers as Areas, Waterways, Crop ET, Records and Monitoring stations.](docs/screenshots/map.jpg)

**The Water systems page**, under Drinking water, shows each public water system on the site and labels where its figures came from.

![Water systems page giving a public water system's PWSID, status, system type, state classification, owner type, primary source, regulating agency, population served and service connections, with identity and population sections labeled "Source: EPA Envirofacts (SDWIS)".](docs/screenshots/drinking-water.png)

## What it does

OpenH2O is built from modules: use areas, the water accounting, wells, surface water, recharge, drinking water, data from public sources, reporting, Site Health and others. The `OPENH2O_MODULES` setting names the modules a site runs; when it is not set, a site runs every module except reporting.

- **The calculation.** Each use area's month is a chain of steps: crop water use, less effective rain, less surface water delivered times its irrigation efficiency, with a floor at zero. The Methodology Settings page turns steps on and off and sets their order. The calculation runs every night for each reporting period not finalized, and again when someone saves a ledger entry, meter reading, surface-water record or fallow period, or voids or corrects one of those records.
- **Corrections.** A wrong record, such as a meter reading, ledger entry or lab result, is voided, not deleted. A wrong figure is replaced by a new, correcting record, and the page shows the old record struck through. Change history logs changes to tracked records and the user or command that made each change. No scheduled job prunes its entries.
- **Finalized years.** The nightly run and the Run the calculation button refuse a finalized water year. With access control on (the default), only an administrator can correct or void a record in that year, with a typed reason that Change history keeps.
- **Public data.** USGS, CDEC, and the Department of Water Resources' Water Data Library and SGMA Portal do not need a key. CIMIS, NOAA and OpenET's monthly crop ET sync once their keys are set. CNRFC is off because it publishes forecasts, not readings. Readings for stations that no source covers can be typed by hand.
- **Drinking water.** A site keeps the records of one water system. The Add a water system page looks up the system's PWSID in EPA's Envirofacts records and saves the system and its facilities. Lab results, monthly production and the Division of Drinking Water's sampling schedule are imported from files described in [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md).
- **Reporting** is under development and off by default. It writes CSV files in California's reporting format, for GEARS and CalWATRS. OpenH2O does not submit reports to the state.
- **Site Health** runs 16 checks every 6 hours on the database, disk space, the HTTPS certificate, migrations, backups, the calculation, how current the syncing data sources are, and the records themselves.

## Data standards & interoperability

OpenH2O keeps one list of eighteen kinds of measurement, such as stream discharge or depth to groundwater. Each kind has a UCUM unit.

- **Source codes.** Codes from seven outside sources and from hand entry map onto that list, so USGS `00060`, CDEC `20` and CNRFC `streamflow` are all recorded as stream discharge. The mapping is published as [docs/crosswalk.csv](docs/crosswalk.csv).
- **Quality and datum.** Meter readings and sensor measurements are flagged provisional, approved or estimated. When a well's vertical datum is entered, it is NAVD88 or NGVD29.
- **Record addresses.** Records of eleven types, among them wells, points of diversion and water systems, have addresses ending `/id/<type>/<number>/`. The start of each address follows the site's "Where your record addresses are published" setting. A browser that opens an address is sent to the record's page, which needs a sign-in. A program that asks the address for JSON-LD gets schema.org JSON-LD. This lets a site on the public internet register its records that have a location with the Internet of Water's Geoconnex index.
- **Planned, not built.** Publishing through the OGC SensorThings API, as a Frictionless Data Package and in WaDE 2.0.

Another water-data platform can copy this design: one list of kinds of measurement, a mapping of outside sources' codes onto it, and a check that every kind has a unit. OpenH2O's check is `check_conformance`, which exits with an error when a kind lacks a UCUM unit. The test suite runs it on every change, but no site runs it on a schedule. The `standards/` folder is a working example that can be reused under the AGPL. See [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md).

## Tech stack

| Component | Technology |
| --- | --- |
| Language | Python 3.12 |
| Web framework | Django 5.2 with GeoDjango |
| Database | PostgreSQL 16 with PostGIS 3.4 |
| Application server | Gunicorn |
| Web server and HTTPS | Caddy |
| Containers | Docker Compose: `db`, `web`, `caddy` |
| Styling | Tailwind CSS (standalone binary) |
| Browser libraries | htmx, MapLibre GL JS, Chart.js |
| Change history | django-pghistory |
| Scheduled work | cron (`crontab.txt`) |

There is no Node.js build step. The image build compiles Tailwind CSS with its standalone binary, so building the site needs only Docker and a network connection. Visitors' browsers load htmx and MapLibre GL JS from unpkg, Chart.js from jsDelivr, the Public Sans font from Google Fonts, and map tiles from OpenFreeMap and ArcGIS Online.

The platform is designed for a small server with 2 to 4 GB of memory, so there is no Celery and no Redis. Work that would outlast a web request, such as the calculation, runs as its own `manage.py` process. Scheduled work runs from cron.

Caddy answers at the address in `OPENH2O_SITE_ADDRESS`. Left unset, it serves plain HTTP on port 80. That suits a site behind a service that handles HTTPS, or one reached only from its own computer or the office network, which also sets `OPENH2O_FORWARDED_PROTO=http`. Set to a bare domain name, Caddy obtains a certificate for that domain.

django-pghistory database triggers record each insert, update and delete on every tracked model, whether it came from a form, the admin, a management command or raw SQL. The history leaves out geometry columns and a few others, such as `updated_at`. See [ARCHITECTURE.md](ARCHITECTURE.md) for the full design.

## Repository layout

Each Django app has its own top-level folder, alongside the project settings, templates, tests, guides and tools.

| Folder | What it holds |
|---|---|
| `config/` | Django project: URL routing, settings (base, local, production), pages outside the apps (home, Help, About, Settings, search) |
| `core/` | Users, site settings, change history, corrections, the module registry, the demonstration and seed commands |
| `geography/` | Boundaries, zones, rivers and canals, the map |
| `parcels/` | Use areas, Use Ledger rows, fallow periods, irrigation methods |
| `wells/` | Wells |
| `measurements/` | Meters, meter readings, sensors, water measurements |
| `accounting/` | Water accounts, allocations, water years, the calculation, the dashboard, the Use Ledger and settings pages |
| `surface/` | Water rights, points of diversion, diversion records, canal losses |
| `recharge/` | Recharge sites, events, measurements |
| `drinking/` | Water systems, facilities, sampling points, lab results, production, the sampling schedule |
| `datasync/` | Data sources and their adapters, sync commands, monitoring stations, OpenET crop ET |
| `infrastructure/` | Add and Import pages for wells, points of diversion, recharge sites |
| `setup/` | Setup Wizard |
| `reporting/` | GEARS and CalWATRS files, off by default (OpenH2O does not submit reports to the state) |
| `standards/` | Kinds of measurement, source-code mapping |
| `health/` | Site Health |
| `feedback/` | In-app Feedback button |
| `templates/` | Django templates, shared partials, sign-in, Help, base and error pages |
| `static/` | CSS, JavaScript (including the shared map code), images |
| `tests/` | The pytest suite (pytest-django, factory_boy) |
| `docs/` | Guides, listed in docs/README.md |
| `scripts/` | Operator and developer tools outside the running site: backup, restore, upgrade, sync runner, git hooks and others |
| `data/` | The demonstration's files and the checks run against it |
| `error-pages/` | The page Caddy shows when the site does not answer |
| `backups/`, `secrets/` | Kept empty in git: a site's backups and key files |
| `.github/workflows/` | GitHub checks: tests, deploy checks, clean install |

Each app is its own module in `core/modules.py`. Core, geography, measurements and standards are always on, and the other twelve can be switched off, some only together ([ARCHITECTURE.md](ARCHITECTURE.md) has the details). The use area model is still named `Parcel`, so use areas and the Use Ledger's rows live in `parcels/`, while the Use Ledger's pages live in `accounting/`.

## Cost to run

| Item | Cost |
|---|---|
| OpenH2O | Free software, GNU AGPL version 3 or later |
| Server | Office computer, rented server (about $15 a month) or own data center; 2 to 4 GB memory |
| CDEC, USGS, DWR Water Data Library, SGMA Portal | No key |
| CIMIS, NOAA Climate Data Online | A key each, set in `.env` |
| OpenET (default setting) | Free key from etdata.org |
| Google Earth Engine (optional) | Paid version; Limited plan $0.40 per EECU-hour |
| Password-reset email | Any SMTP provider |

In November 2026, OpenET's first tier allowed 100 requests a month and 100 fields in each request. OpenH2O's monthly OpenET run spends these requests. It asks for every field that overlaps a use area, 99 to a request, and a first run also spends requests finding those fields. When the month's allowance runs out, the next run continues where it stopped.

Google Earth Engine is optional. It reads OpenET's crop ET and gridMET rainfall with a Google service-account key file, and its reads do not count against the OpenET allowance. Earth Engine's paid version is required for most government and business use. Its Limited plan has no plan fee and charges only for computing time. A year of monthly ET for 50,000 parcels of about 70 acres is estimated at about 26 cents. Google offers Limited to self-serve customers with occasional, non-business-critical work. Other plans start at $500 a month, so a public agency should ask Google which applies. See [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md).

[DEPLOY.md](DEPLOY.md) covers the keys and connecting to an SMTP provider.

## Testing

```sh
make test
make test T=tests/<file>.py
```

`make test` runs the pytest suite in `tests/` inside the web container with every module on, in parallel with one worker per CPU; `T=` names one file or test, which runs serially. It uses the local settings (`--ds=config.settings.local`) because the production settings refuse to start with an empty or stock database password or an empty `ALLOWED_HOSTS`.

Tests marked `release` take many minutes each and are left out of `make test`; `make test-release` runs them, as does GitHub's deploy-checks workflow before a release and every Monday. One compares the figures the demonstration's water-year pages print with a stored figures file, so a change that moves any of those figures fails that test until the file matches; `make figures-moved` lists every figure that moved.

`make test-droppable` checks that each optional module can be left out: the remaining pages still render, the dropped routes return 404 and the sidebar has no dead links.

On every push to `main` and every pull request, GitHub runs:

- the lint check
- the suite, without the release tests and the tests that reach outside services
- a clean-install check that a fresh install does not hold demonstration data

Before opening a pull request, read [CONTRIBUTING.md](CONTRIBUTING.md).

## Contributing

Report bugs and ideas in a [GitHub issue](https://github.com/Open-H2O/openh2o/issues). Describe what you expected and what happened. For a bug, also give the steps that reproduce the problem. Report a security problem privately through GitHub's private vulnerability reporting (Security tab, then Report a vulnerability), never in a public issue, as [SECURITY.md](SECURITY.md) describes.

[CONTRIBUTING.md](CONTRIBUTING.md) covers getting set up, the ground rules for a change and adding a data adapter. By submitting a contribution, you agree to license it under AGPL-3.0-or-later.

## License

OpenH2O is licensed under the GNU Affero General Public License, version 3 or later. The full text is in [LICENSE](LICENSE) and the notice is in [NOTICE](NOTICE).

Section 13 of the AGPL applies if you run a modified version and let people use it over a network. You must then offer those users its source code. The page footer and the About page link to OpenH2O's own source, so on a modified site, set `SOURCE_CODE_URL` to point the footer's Source code link at your published source.

Libraries that OpenH2O depends on carry their own licenses, including psycopg (LGPL-3.0) and GEOS (LGPL-2.1). [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) lists psycopg and GEOS with their licenses.

## Acknowledgments

OpenH2O reimplements the methodology of the Groundwater Accounting Platform from scratch, in Python. The Groundwater Accounting Platform is stewarded by the California Water Data Consortium and developed by ESA. OpenH2O's design most closely parallels the platform's Qanat community release. OpenH2O also draws on the earlier Rio implementation (Rosedale-Rio Bravo) and on the Zybach sibling deployment (Natural Resources Districts, Nebraska).

Thanks to ESA and the California Water Data Consortium for their work on the Groundwater Accounting Platform.
