<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

<p align="center"><img src="static/img/favicon-192.png" alt="OpenH2O" width="110"></p>

# OpenH2O (Open Water Accounting Platform)

OpenH2O keeps a water organization's records and water accounts: wells and meters, surface-water diversions, recharge and drinking-water quality. It estimates crop water use from OpenET's satellite evapotranspiration (ET). It accounts for surface water and groundwater, separately or together, and for active recharge. Each site keeps the records of one organization: a district, an agency, a farm or a ditch company.

OpenH2O runs on an office computer, on an organization's own servers or on a rented server. An organization can install it with an AI agent following [the operator guide](docs/AI-OPERATOR-GUIDE.md), or have an engineering firm or consultant install it following [DEPLOY.md](DEPLOY.md). OpenH2O and the software it runs on are open source, so any organization, or an engineering firm working for one, can run it, read it and improve it.

> **Live demo:** [openh2o.com](https://openh2o.com) · **License:** [AGPL-3.0-or-later](#license) · **Install:** [three ways](#three-ways-to-deploy)

---

## Who this is for

OpenH2O is for anyone who keeps water records, anywhere in the United States: engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators.

Some parts cover California only:
- the basin and parcel downloads in setup;
- the station sources of the California Irrigation Management Information System (CIMIS) and the California Data Exchange Center (CDEC);
- the California Department of Water Resources' (DWR) Water Data Library, and its portal for the Sustainable Groundwater Management Act (SGMA);
- the lab exports and sampling schedule of the State Water Board's Division of Drinking Water (DDW).

For land outside California, a site loads its own boundary as [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md) section 2 describes, through the Setup Wizard or `import_boundary`. It loads its own [use areas](#a-note-on-terms) as section 3 describes, through the Import use areas screen or `import_parcels`.

### A note on terms

- **Use area**: OpenH2O's record of the land under one Assessor Parcel Number (APN), with its owner, area in acres and outline on the map. A file import joins outlines that share a parcel number into one use area, so a use area can be several pieces of land. The parcel download in setup adds one use area for each APN and keeps the first outline of a number that repeats.

---

## Three ways to deploy

| Path | Who installs it | Who can reach the site | Start here |
|------|-----------------|------------------------|------------|
| **AI-operated** | An AI agent, for an organization with no software staff | The computer itself, an office network or the internet | [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) |
| **Manual deploy** | An engineering firm, a consultant or the organization's own staff | The computer itself, an office network or the internet | [DEPLOY.md](DEPLOY.md) |
| **Quick start** | Anyone who wants to look around | Anything that can reach the computer, because the site's ports open on every network the computer is connected to | [Quick start](#quick-start-single-computer) below |

All three paths install the same software. Only a site on the internet needs a domain name and encryption. Each path normally uses Docker, and OpenH2O runs as three containers.

### Quick start (single computer)

These settings are for looking around. An organization's real records need the production settings in [docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md), Phase 2.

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

Open `http://localhost` and sign in with the superuser you just created. Most pages need a sign-in. A new site keeps sign-up closed through the `ACCESS_CONTROL_ENFORCED` setting, which the public demo at openh2o.com turns off.

A new installation starts with an empty database, and `load_demonstration` loads the same demonstration that runs at [openh2o.com](https://openh2o.com). The demonstration is a real groundwater basin with published records and invented sample data, and it is labeled as demonstration data wherever it appears. Its streams, monitoring stations, readings, satellite ET, water rights, deliveries, parcels and ledger entries ship with OpenH2O, so loading it does not need a key. The usual next step is to take it out with `remove_demonstration` and load your organization's own basin.

`run_accounting` calculates a site's monthly figures. Its crop-water-use and groundwater step, `run_calculations`, needs a calculation method: `load_demonstration` creates one for the demonstration, and `seed_calculation_plan` creates one for your own site. The demonstration's consumptive-use figures come from its stored satellite ET. For your own records, the default OpenET settings need an OpenET key, free from [etdata.org](https://etdata.org). The Earth Engine tier reads OpenET's figures through Google Earth Engine instead, as [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md) describes.

---

## Running the site with an AI agent

[docs/AI-OPERATOR-GUIDE.md](docs/AI-OPERATOR-GUIDE.md) takes an AI agent such as Claude Code through the installation, then through running the site and explaining it to staff. It covers:

- **Loading existing records.** The agent takes the records you already have, such as a county assessor's parcel export, spreadsheets or an export from an older program. It matches their columns to OpenH2O's importers, several of which accept your own column names, and loads the records. An import screen shows a preview and saves nothing until you confirm; the Use Ledger's Upload CSV page is the exception and imports at once unless Dry run is ticked. If an outline cannot be read, a parcel cannot be saved or the file names a headgate that is not on the site, `import_parcels` does not import any use area. See [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md).
- **Routine work.** Running the monthly data updates and removing monitoring stations that have stopped reporting. Reading the health check on a schedule and explaining what each result means.
- **Troubleshooting.** Reading the logs and the deployment guide to find a problem and fix it.

---

## What it looks like

These screenshots show the demonstration, the same records as the live demo at [openh2o.com](https://openh2o.com). Invented sample data carries a *Demo* label and appears beside the real published records.

**The dashboard** shows the water balance for the water year: supplies by source, uses (crop ET and pumped water not consumed), the balance between them, and how many accounts are in surplus or in deficit.

![The OpenH2O dashboard for water year 2025-2026, showing supplies of 15,846.63 acre-feet by source, uses of 17,515.96 acre-feet (crop ET of 16,209.28 plus pumped water not consumed of 1,306.68) and a balance of -1,669.32 acre-feet](docs/screenshots/dashboard.png)

**The map** shows each of the following as its own layer: the boundary, management areas, subbasins and other areas, rivers and canals, points of diversion, use areas, wells, recharge sites and drinking-water facilities. On the demo, anyone can open the map without signing in.

![The OpenH2O map as first opened, crop ET off, over aerial imagery of farmland, showing the Merced Subbasin boundary in white, management areas as pale sand-coloured lines, blue rivers, gold wells, teal points of diversion and a right-hand Layers panel with Areas, Waterways, Crop ET and Records sections](docs/screenshots/map.jpg)

**The drinking-water page** shows each public water system under its EPA Public Water System Identification number (PWSID) and names the source of every figure.

![The OpenH2O drinking-water page for a city's water system, showing its PWSID, system type, owner type and population served, each labeled with its EPA Envirofacts source](docs/screenshots/drinking-water.png)

---

## What it does

- **Parcels and wells**, with their locations, boundaries and well inventories.
- **A water ledger** of supplies, use and allocations by water type and zone.
- **Surface-water rights**, with points of diversion and diversion records.
- **Managed aquifer recharge** sites and events.
- **Drinking-water quality.** A site keeps the records of one water system: its facilities and sampling points under its PWSID. OpenH2O imports DDW lab exports, the state's sampling schedule and the system's monthly production. Enter the PWSID on the Add a water system page, and OpenH2O fills in the system's details from EPA's records. Quality and quantity records live in the same site.
- **Data from public sources**, listed below.
- **Reporting (under development, off by default):** OpenH2O's figures written in California's reporting format, the file layouts of GEARS and CalWATRS. OpenH2O does not submit reports to the state.
- **A health dashboard** that shows how current each data source is.
- **Interactive maps** built with MapLibre GL JS. They open on aerial imagery, with a dark basemap one click away.
- **In-app feedback (optional, off by default).** A form for bug reports, ideas and questions. Turn it on with `FEEDBACK_ENABLED=True` on a site where someone will read the reports.

Planned work is listed in [docs/ROADMAP.md](docs/ROADMAP.md).

### Data sources

| Source | What it supplies | Key | Source on at setup |
|--------|------------------|-----|--------------------|
| USGS | Stream flow, gage height, water temperature and groundwater levels | None; an optional free key raises the request allowance | Yes |
| CDEC | Reservoir storage, river stage, flow and precipitation | None | Yes |
| DWR Water Data Library and SGMA Portal | DWR's periodic groundwater level measurements, from the California Natural Resources Agency's open data portal | None | Yes |
| CIMIS | Weather station readings, including reference evapotranspiration | A key; register at [cimis.water.ca.gov](https://cimis.water.ca.gov) | Yes |
| NOAA's National Centers for Environmental Information (NOAA NCEI) | Precipitation, snowfall and temperature | A Climate Data Online token | Yes |
| California Nevada River Forecast Center (CNRFC) | Streamflow and precipitation forecasts | None | No |
| OpenET | Crop ET and rain | Free key from [etdata.org](https://etdata.org) | Read by a scheduled job on the 8th of each month |

A source switched on at setup still fetches nothing until you switch on its stations.

---

## Data standards & interoperability

- The **ObservedProperty registry** links each measured quantity to a **UCUM unit**. Where one exists, it also links the quantity to its **USGS parameter code** and **EPA WQX characteristic name**.
- A **SourceParameter crosswalk** maps each source's own codes to that vocabulary. USGS code `00060`, CDEC code `20` and a CNRFC streamflow forecast all resolve to `discharge`.
- Meter readings and sensor measurements carry **quality flags** (provisional, approved or estimated), and a well can record a **vertical datum** (NAVD88 or NGVD29). Both follow OGC SensorThings conventions.
- `python manage.py check_conformance` lists each kind of measurement that lacks a unit or a USGS code and counts the stored meter readings, sensor measurements and water measurements not linked to a kind. It exits with an error when a kind lacks a unit.

The full crosswalk, the standards roadmap and a machine-readable export are in **[docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md)**. If you run another water-data platform, you can reuse the registry and the crosswalk directly.

---

## Tech stack

| Component | Technology | Why |
|-----------|------------|-----|
| Framework | Django 5 + GeoDjango | Built-in map support, all in Python |
| Database | PostgreSQL 16 + PostGIS 3.4 | The standard open-source database for spatial data |
| Frontend | HTMX + Tailwind (standalone binary) | No Node.js tools to maintain |
| Maps | MapLibre GL JS | Open vector maps with no API key |
| Reverse proxy | Caddy | Automatic HTTPS with almost no setup |
| Background work | Django management commands + cron | Fits 2–4 GB of memory without Celery or Redis |
| Packaging | Docker Compose | One command starts everything |

---

## Repository layout

```
openh2o/
  config/        Django project + settings (base / local / production)
  core/          User model, roles, site config, seed commands
  geography/     Boundaries, management zones and basins
  parcels/       Parcel registry and the accounting ledger
  wells/         Well inventory and meters
  measurements/  Meter readings, sensors, quality flags
  accounting/    Water accounts, allocations, reporting periods
  surface/       Surface-water rights, points of diversion, diversions
  recharge/      Managed aquifer recharge sites and events
  drinking/      Drinking-water systems, facilities, sampling points, lab results, production and the sampling schedule
  infrastructure/ Adding and importing wells, points of diversion and recharge sites
  datasync/      External data adapters (7 sources + OpenET)
  setup/         First-run setup wizard (watershed, sources, imports)
  reporting/     Report file writers
  standards/     Canonical vocabulary, crosswalk, conformance gate
  health/        Health checks and data pruning
  feedback/      In-app feedback widget intake (stores + optional forward)
  templates/     Django templates (HTMX partials)
  static/        Design tokens, compiled CSS, map toolkit
  tests/         pytest suite (factory_boy fixtures)
  docs/          Deployment, AI operator, data standards and Earth Engine tier guides
```

## Cost to run

| Item | Cost |
|------|------|
| Rented server | About $15 a month |
| OpenET key (default OpenET settings) | Free from [etdata.org](https://etdata.org) |
| USGS key (optional) | Free |
| Email for password resets | Your SMTP provider's price: Gmail, or a transactional email provider such as Resend, Postmark or Amazon SES |
| Google Earth Engine (optional) | Set out in [docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md) |
| AI agent (one way to install) | The agent's own subscription |

The data sources table above shows which other sources need a key or token.

## Testing

```bash
make test     # pytest, pinned to local settings
```

The tests use pytest, pytest-django and factory_boy and live in [tests/](tests/). `make test` runs with `--ds=config.settings.local` because the production settings refuse an empty `ALLOWED_HOSTS` and a database password that is empty, `openh2o`, `postgres`, `password` or `changeme`. `make help` lists every shortcut command.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Because OpenH2O is licensed under the AGPL, contributions are made under the same license.

## License

OpenH2O is licensed under the **GNU Affero General Public License, version 3 or later (AGPL-3.0-or-later)**. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The AGPL is written for software that people use over a network. Its **Section 13** applies if you run a modified version of OpenH2O and let people use it over a network: you must offer those users the source code of your version. Any organization or vendor that improves OpenH2O and hosts it therefore has to offer its users the improved code.

## Acknowledgments

OpenH2O builds on earlier work. Its idea and much of its accounting method come from the **Groundwater Accounting Platform**. That open-source software is developed by **ESA (formerly Sitka Technology Group)** and stewarded by the **California Water Data Consortium**. The Groundwater Accounting Platform is also released under the AGPL.

OpenH2O was written from scratch in Python and does not use any of the Groundwater Accounting Platform's code. We studied how the Groundwater Accounting Platform works, and we are grateful to the people who built it.
