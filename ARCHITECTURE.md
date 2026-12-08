<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# How the OpenH2O code fits together

This guide is for a programmer opening the OpenH2O repository for the first time. It explains how the code fits together and names the files to open for each part of the system. Read [`README.md`](README.md) to learn what the product does and who it is for. Read [`DEPLOY.md`](DEPLOY.md) to install it.

## What OpenH2O is

OpenH2O is a Django 5 application that runs on PostgreSQL with PostGIS. One site keeps the water records of one organization. Those records are measurements, deliveries, wells, surface diversions, recharge and drinking-water results. The site also does the water accounting, which turns those records into a monthly balance per use area and per account.

Each organization runs its own copy of OpenH2O, and there is no tenant model. The site-wide settings are one `SiteConfig` row, defined in `core/models.py`. `AUTH_USER_MODEL` is `core.User`, set in `config/settings/base.py`.

## The stack and its limits

The site runs under Docker Compose, defined in `docker-compose.yml`. A web container runs Gunicorn, a db container runs PostGIS, and a caddy container sits in front.

Building the site needs only Docker, and there is no Node.js build step. The `Dockerfile` compiles Tailwind CSS with its standalone binary while the image builds. htmx and MapLibre load from a CDN.

`config/settings/base.py` states that OpenH2O is designed for a small server with 2 to 4 GB of memory. There is no background job queue such as Celery, and there is no Redis. Any work that would outlast a web request runs as its own `manage.py` process. The calculation is one example, described under "The calculation".

The `run_pending_import` command, in `core/management/commands/run_pending_import.py`, runs three kinds of work:

- committing a file import
- finalizing a water year
- the Setup Wizard's parcel, stream and station steps

The command's worker is `run()` in `core/pending_imports.py`. Each run has one `PendingImport` row, which holds the run's status and result. An import page and the Setup Wizard read the result from that row. The water year page reads `ReportingPeriod.is_finalized` once the run ends.

Scheduled work runs from cron. The schedule is in `crontab.txt`, and `make install-cron` installs it.

Caddy is the web server in front, configured in the `Caddyfile`. It answers at the address in `OPENH2O_SITE_ADDRESS`, which it reads from `.env`. The `Caddyfile` itself does not need editing. Caddy serves port 80 at any address over plain HTTP if `OPENH2O_SITE_ADDRESS` is unset. That setup suits a site reached only from this computer or the office network, or one behind a service that handles HTTPS, such as a tunnel. Caddy gets its own certificate for that name if `OPENH2O_SITE_ADDRESS` is set to a bare domain name.

## How a request is served

1. `config/urls.py` holds the site-wide routes: admin, sign-in, the help and about pages, and search. It then adds the routes of each switched-on module from `core/modules.py` through `url_specs_for`.
2. Each app's `urls.py` maps a path to a view.
3. The view gathers rows from the models, often through the app's `services.py`. It then renders a template from `templates/<app>/`.
4. Lists, filters and forms update in place with htmx, using `django_htmx` as configured in `config/settings/base.py`. Some views check the HX-Request header and return only the part of the page that changes.
5. Styling comes from three places: `static/css/tokens.css` holds the colour and spacing tokens, `static/css/app.css` holds the shared components, and Tailwind is compiled from `static/css/input.css` while the image builds.

The two apps with the most view code keep one view module per screen:

- The `accounting/views/` modules are `dashboard`, `ledger`, `periods`, `allocations`, `accounts`, `account_import`, `calculation_runs` and `settings_pages`.
- The `drinking/views/` modules are `overview`, `facilities`, `sampling_points`, `results`, `lab_import`, `onboard`, `production`, `schedule` and `schedule_import`.

Each of the two packages has a `common.py` with the helpers that two or more of its screens share. The Methodology Settings module, `settings_pages.py`, also borrows two helpers from `calculation_runs.py`. `accounting/urls.py` names every view by its module, so `periods.period_detail` is in `accounting/views/periods.py`.

Some views exist only to answer htmx requests, and they always return a part of a page. The names of partial templates start with an underscore. Partial templates live under `templates/<app>/partials/` and `templates/partials/`, and those folders also hold plain includes.

htmx loads from a CDN in `templates/base.html`. Each page with a map loads MapLibre in its own template. `DESIGN.md` describes the design system.

## Apps and modules

Each water domain is a Django app, and each app belongs to a module in the registry, `MODULE_REGISTRY` in `core/modules.py`. A site runs only the domains it has.

Four modules are always present: `core`, `geography`, `measurements` and `standards`. The optional modules are `parcels`, `accounting`, `wells`, `datasync`, `surface`, `recharge`, `health`, `setup`, `infrastructure`, `feedback`, `drinking` and `reporting`.

`OPENH2O_MODULES` lists the modules a site runs, and `config/settings/base.py` reads it. The value "all" runs every module. The site runs every module except `reporting` if the setting is unset, and `reporting` stays off unless a site names it.

`core/modules.py` turns that list into `INSTALLED_APPS`, the URL list and the sidebar. The routes of a switched-off module are never registered, so they return 404. Four mistakes stop the site at startup with `ImproperlyConfigured`:

- an unknown module name
- a module listed twice
- a missing required module
- an unmet dependency

Two rules govern references between modules. The two rules are quoted here in the wording of `core/modules.py`:

- "A module that is standard (required=True) or schema-resident may never hold a database reference into a truly-optional one." A database reference is a foreign key, a one-to-one, a many-to-many or a migration dependency.
- "Every real cross-module dependency must be declared in requires." Each module's entry has a tuple named requires for this.

`tests/test_composition_rule.py` reads every reference between modules. It takes field references from Django's app registry and migration dependencies from the migration graph. The test fails in several cases, including these:

- a reference that is neither declared in requires nor recorded as an exception
- an exception record that no longer matches the code
- an exception record that points into a module that is neither required nor schema-resident

The exceptions are the ten records in `SCHEMA_EXCEPTIONS` in `core/modules.py`, and each record gives its reason. `tests/test_modules.py` checks that the always-present modules require only other always-present modules.

Four optional modules are schema-resident because of those exception records: `parcels`, `accounting`, `wells` and `datasync`. A schema-resident module's app stays installed with its tables but shows nothing when the module is switched off. A table that a migration fills, such as `parcels_irrigationmethod`, has rows on every site. The other tables hold only what was written while the site ran the module, meaning what the site entered, what OpenH2O calculated and what it fetched. `parcels` and `accounting` each require the other, so they are on or off together.

The other optional modules leave `INSTALLED_APPS` when switched off. Most code outside such a module therefore imports the module's models inside the function that uses them. Imports of a schema-resident module's models may sit at the top of a file, because those apps stay installed. `core/modules.py` explains this.

`make test-droppable` runs `tests/test_droppability_acceptance.py`. The test boots the site once for each optional module, leaving out that module together with every module that requires it, directly or through another module. It then boots the site once more with every optional module left out. `parcels` and `accounting` share one case, because each requires the other. Each boot checks three things:

- the remaining pages render
- the dropped routes return 404
- the sidebar has only live links

[`tests/droppability/README.md`](tests/droppability/README.md) explains the test.

## The calculation

The calculation turns each use area's crop ET, rain, deliveries and well records into a month's ledger. The work is queued and run by `accounting/engine_run.py`, and each use area is calculated by `accounting/management/commands/run_calculations.py`.

Six things start a calculation request:

- The nightly cron job in `crontab.txt`, which runs `manage.py run_accounting --open-periods --trigger schedule`.
- The Run the calculation button on a water year's page, which operators and administrators can press, handled by `period_calculate` in `accounting/views/periods.py`. In a finalized year the view refuses the press with the finalized-year message and does not create a request. It otherwise first calls `end_interrupted`, which ends every `running` request that no worker is running, so a run whose worker died never blocks the button. The press does not create a second request or cancel anything if a request for the period is then `queued` or `running`. The view calls `restart_if_stranded`, which starts a worker for the oldest queued request only when no worker holds the calculation lock, and redirects to the water year page, which shows the request under way. The view creates a request for the period's whole span with trigger `screen` and starts a worker with `start_calculation` if no request is waiting or running.
- Saving certain records, through `engine_run.request_for_months`. These are ledger entries in `accounting/views/ledger.py`, surface records in `surface/views.py`, a well's meter reading in `wells/views.py`, and a use area's fallow period in `parcels/views.py`.
- Voiding a record in `core/corrections_views.py`, which uses the `record_voided` trigger.
- Correcting a record in `core/corrections_views.py`, which uses the `record_corrected` trigger. Accepting OpenET's newer crop ET figure through `crop_et_accept` in `accounting/views/calculation_runs.py` also starts a `record_corrected` recalculation. In a finalized year only an administrator may correct a record.
- `run_accounting` run by hand.

A start creates a `CalculationRequest` in `accounting/models.py` for each reporting period it covers, and `run_accounting --month` creates one for all its months. Four create none: a press of the button in a finalized year, a second press while a request for the year waits or runs, a saved record whose months all fall in finalized years without an administrator's reason, and `run_accounting --request`, which runs a request that already exists. `run_queue` in `accounting/engine_run.py` takes a database lock, so only one calculation runs at a time. A request made from a screen goes through `start_calculation`. That function starts `run_accounting --request <pk>` as its own process, and the request returns at once.

`engine_run.run_month` calculates one month inside one transaction. It calculates each use area first. It then divides each point of diversion's water among the use areas that point serves, using `surface/services.py`, and calculates each use area again with the divided water, when the surface module is on.

`run_calculations.py` runs the methodology chain for one use area through `evaluate_chain` in `accounting/calculation.py`. The steps are functions registered in `STEP_REGISTRY` in `accounting/steps.py`:

- Gross crop ET, which is 0 in any month the use area is marked fallow.
- Less effective precipitation.
- Less surface water.
- A floor at zero.

Which steps run, and in what order, is data held in `CalculationPlan` and `CalculationStep` rows in `accounting/models.py`. The Methodology Settings page, in `accounting/views/settings_pages.py`, turns steps on and off and reorders them. It also edits the settings of two steps: effective precipitation and the floor. The page gives an administrator a button that loads the default plan when the site lacks an active plan. The button calls `methodology_load_default`, which runs `seed_calculation_plan`.

A run writes the following:

- A `CalculationRun` per use area and month, with each step's result.
- Calculated `ParcelLedger` rows.
- Each use area's share of a well's meter readings, as a meter ledger row.
- The canal and delivery tables in `surface/`, when surface is on. The canal division also writes `AccountCredit` rows through `_store_seepage_credits` in `surface/services.py` if Delivery Settings credit canal seepage to a water account.
- The request's status and notes.
- A Site Health result, stored afterwards by `check_calculation` in `health/checks.py`, when the health module is on.

A run reads its site-wide settings from the one `SiteConfig` row in `core/models.py`. `water_year_start_month` defaults to 10 and decides which water year every month belongs to. Python code reads it through `core/water_year.py`. The finalized-year lock in `accounting/locks.py` reads the same column in SQL.

`SiteConfig.over_delivery_treatment` in `core/models.py` decides what is done with surface water in excess of ETAW. The floor step works out that amount: the amount by which the month's running figure falls below the floor, less the part that rain alone accounts for (effective precipitation above crop ET). When the chain has no effective precipitation figure, the whole surplus counts as rain and the amount is 0. Every run records that amount as `over_delivery_af` under either value. The default, `not_credited` ("Not credited to anyone"), leaves the amount on the run and does nothing else with it. `named_line` ("Shown on the use area's page as its own line") prints the period's amount as its own line on the use area's page, neither credited nor charged. `parcel_over_delivery_shown` in `accounting/services.py` builds that line by summing `over_delivery_af` over the use area's runs stamped `named_line`, so a run stamped `not_credited` adds nothing to it. The engine writes no `recharge` ledger row and no basin-pool deposit under either value, and it credits the amount to no account, so the use area's water balance is the same under both values. `run_calculations.py` reads the setting once per run and saves it as `CalculationRun.over_delivery_treatment`, so a later change does not move a figure until the month is calculated again. The setting is edited on the Delivery Settings page, in the radio group titled "Surface water in excess of ETAW". That group shows only when the `surface` module is on, and a submission of the page without the group keeps the stored value.

The default method for effective precipitation is USDA-SCS, in `accounting/precip_math.py`. It works in millimetres. P is the month's rain, ET is the month's crop ET, and D is the soil storage in inches, 3.0 by default:

```
SF = 0.531747 + 0.295164 D - 0.057697 D^2 + 0.003804 D^3
Effective rain = SF x (1.25 x P^0.824 - 2.93) x 10^(0.000955 x ET)
```

The formula is evaluated in ordinary binary floating point, and P^0.824 is taken as 0 when P is 0. The result is capped at the smaller of P and ET, then floored at 0.

`subtract_effective_precip` in `accounting/steps.py` reads rain only from the month's records. Those records are the OpenET fields kept on the crop ET record, or the month's own rain record (precip, GRIDMET). A later answer from OpenET changes nothing until a person accepts the newer figure. The step handles two kinds of month:

- The method is applied to each OpenET field on its own if the month's record holds OpenET fields (`CropETFigure.fields`). P and ET are that field's own rain and crop ET, recorded from the same OpenET answer as the use area's crop ET (`datasync/crop_et.py`), so the cap is the field's crop ET. Each field's result is converted to acre-feet over that field's acres inside the use area, and the results are added. Rain outside the OpenET fields counts as zero. The step counts zero rain for the whole month if any OpenET field's rain or crop ET is missing.
- The step reads the month's recorded rain (variable precip, model GRIDMET) over the whole use area if the month's record holds zero OpenET fields.

Every acre-foot figure that the ledger and the runs store is quantized to four decimal places in Python's default `Decimal` context, which rounds half to even. For example, 2.50285 is stored as 2.5028. Irrigation efficiencies are stored to three places, in `parcels/models.py`. Pages that print two places round half up through Django's `floatformat` filter in `templates/`, and this changes only the printed figure.

Rounding happens in a fixed order. The chain carries gross crop ET and effective precipitation unrounded. `subtract_surface_water` in `accounting/steps.py` rounds the canal water counted once, which is the delivery times the use area's efficiency. That step sets any running figure within 0.0001 of 0 to 0 when it has subtracted canal water. `run_calculations.py` stores these figures, each rounded to four places:

- crop ET, `gross_et_af`: the chain's gross figure.
- effective precipitation, `effective_precip_af`: blank when the step did not run.
- ETAW, `net_consumptive_use_af`: the stored crop ET minus the stored effective precipitation (0 if blank), rounded again.
- ETAW met by groundwater, `final_af`: the chain's last figure, stored on every run. Only on a run for a use area with a well and no meter does the calculated ledger row hold this amount, with the opposite sign.
- groundwater extraction (estimated), `gw_extracted_af`: the stored `final_af` divided by the irrigation efficiency. It is stored only for a use area with a well and no meter, and it is blank on a metered run and on a run with no well.
- pumped water not consumed, `deep_percolation_gw_af`: the stored extraction minus the stored `final_af`, stored on the same runs as the extraction.
- surface water in excess of ETAW, `over_delivery_af`: the floor step's `incidental_recharge_af`, on every run.
- water use recorded, no supply reported, `unmet_demand_af`: the larger of 0 and the chain's last figure on a use area with no well and no meter reading that month, and 0 elsewhere.

The stored surface water is the full delivery times efficiency, even where it exceeds the crop's need. The delivery is stored as 0.0000 and the efficiency is left blank in a month without canal water, with the surface water step on. A step that did not run stores a blank (NULL).

`_split_record` in `surface/services.py` divides a headgate's water among its use areas, and the point's `division_method` picks the rule. Use areas with their own recorded delivery are set aside first, in `_allocate_month`. A diversion record counts in its own month, whatever day it is dated.

The default rule divides by shares. `shares_else_acreage` in `surface/services.py` is called with `exact=True`. It calls `exact_shared_supply` in `accounting/allocation_math.py`, which returns the weights, and the water is multiplied out in `_fraction_rows`. The weights work as follows:

- The weights are the shares entered if any use area has a share other than the default 1.0.
- Otherwise the water is divided by acreage.
- The water is divided evenly if every use area lacks an acreage.

A use area marked fallow that month gets a share of zero. Each use area's amount is the water times its exact weight, rounded to four places. The use area with the largest amount takes what is left of the water, with ties going to the lower use area number, in `place_leftover`.

The other rule divides by crop need, in `allocate_by_demand`. It caps each use area at its need divided by its efficiency, rounded to four places, and works in three cases:

- It fills the caps if the water covers every cap.
- The water is shared by need if it falls below the caps. Any use area that would pass its cap is held at the cap and the rest is re-shared, repeating until every use area is at or below its cap.
- The crop need rule divides by the shares rule instead if every use area has zero need that month.

The rounding difference goes to the use area with the most room below its cap under the crop need rule. Ties go to the key that sorts first as text. The rest spills to the next use area when one use area cannot take the whole difference.

A point with no use area to serve keeps the water left after canal losses. That water is stored as `CanalMonthLoss.unserved_af` in `surface/models.py` and is not credited to anyone. A remainder of 0 writes zero rows. A divided row sits where an undivided row would sit, and it carries the diversion record's own date and reporting period.

## Change history

Every tracked model is decorated with `track_changes` from `core/history.py`, which installs django-pghistory database triggers on its table. A change is recorded however it was written (a form save, `bulk_create`, `QuerySet.update()`, the admin, a management command or raw SQL) because a trigger does the recording. Geometry columns and `updated_at` are left out of history. The record of who made a change comes from context. `pghistory.middleware.HistoryMiddleware`, set in `config/settings/base.py`, records the signed-in user for a web request. `command_context()` in `core/history.py` names the management command. The few commands in `UNATTRIBUTED_COMMANDS`, such as `migrate`, go unnamed. `change_note()` adds a reason to a change. The Change history page at `/changes/` is `change_history` in `core/views.py`, and it reads the records back through `core/changes.py`.

### The event tables

The event tables are append-only, and history is never pruned. `track_changes` passes `append_only=True` to `pghistory.track`, and that puts a pgtrigger `Protect` trigger named `append_only` on every event table. The trigger refuses every UPDATE and DELETE while it is in force, whether the write comes from a form, the shell, `/admin/` or raw SQL. Inserts are untouched, so recording works as before. A new tracked model is locked once its migration is made and applied, so there is no list to keep up.

The lock can be passed four ways:

- Code that names the trigger in `pgtrigger.ignore`.
- A SQL session that sets `pgtrigger.ignore`.
- The owner of the tables.
- A TRUNCATE, which fires zero row triggers.

The `pghistory_context` table records who made a change. It refuses DELETE only. Its lock is a pgtrigger `Protect` trigger on `core.models.ChangeContext`. That model is a proxy of pghistory's model, so the trigger has a migration in core. Its URI is `core.history.CONTEXT_LOCK_URI`. UPDATE stays open on this table because pghistory updates a context row when a nested context adds metadata, as `change_note()` does, and a lock on UPDATE would refuse the note. This leaves one gap: anyone who can write to the database can still change who a change is attributed to, though they cannot remove the row.

History has two exceptions to the rule that it is never pruned. The first is `clear_change_history --golden-build`, in `core/management/commands/clear_change_history.py`. It uses TRUNCATE to empty the tables for the demonstration's golden build, and the command refuses to run without that flag. The second is `forget_events` in `core/demonstration.py`, the only code that deletes single history rows past the lock. It deletes the history entries written by the demonstration's load steps and by its removal, inside `pgtrigger.ignore(*history_lock_uris())`. `history_lock_uris` builds the URIs from the registered event models, so every URI is generated and none is typed by hand. While `forget_events` deletes the event rows, the context table's `no_delete` trigger (`CONTEXT_LOCK_URI`) stays in force, because `pgtrigger.ignore(*history_lock_uris())` switches off only the event tables' `append_only` triggers. The context lock is lifted only afterwards, in its own `pgtrigger.ignore(CONTEXT_LOCK_URI)` block, to delete the one context row once the event rows naming it are gone. The load's `pghistory.context(action="load_demonstration")` sits outside both blocks and encloses them, so the triggers that record keep their context. `override` is arranged the same way, and the code cites django-pghistory issue #237 for it.

### Voided records

A wrong record is voided and kept. `core/corrections.py` holds the rule. Eleven kinds can be voided, and all but use areas can also be corrected. They are the records a person enters that a figure or a list reads: meter readings, water levels, ledger entries, fallow periods, use areas, diversion records, recharge events and measurements, lab results, production records, and typed station readings. All eleven inherit the abstract `CorrectableRecord`, which adds the columns `voided_at`, `voided_by`, `void_reason`, `replaces`, `change_reason` and `replaced_at`.

`CorrectableQuerySet` is the default manager of these kinds. Its `current()` keeps only the rows that are neither voided nor replaced. A model's `current_through` names relations on the model, and `current()` applies the same two conditions through each one. A ledger row is therefore current only while its use area is current. The following all read through `current()`, so a voided record can be entered again correctly:

- Every calculation.
- Every total of a figure.
- The duplicate checks of the forms and imports.
- The map layers.

In two places a voided record still counts. A use area keeps its number, so a new use area cannot take it. The counts of records on file, on the home page and on the Use Areas list, also include it. A page that lists records reads every row and draws a voided one struck through, with one line under it, using `templates/partials/_record_marks.html`.

`tests/test_current_records_01.py` guards the rule. It reads the source of the calculation and reporting code. It fails on any read of a covered model that does not use `.current()` and is not on the test's list of page reads, where each entry gives its reason.

The `KINDS` registry has one entry per kind, each with about a dozen hooks. These include each kind's page words, the months a void recalculates, `can_void` and `correct_fields`. Rows that OpenH2O writes itself stay unvoidable through `can_void`, because the next run would write them again. The void and correct view is in `core/corrections_views.py`. A person reaches it from the three-dot actions menu at the end of a row, and it requests the recalculation.

### Corrected records

A wrong figure gets a new record. The old row is kept as it was, and `replaced_at` is its only change. `correct()` in `core/corrections.py` does the work in four steps:

- It copies the old row.
- It applies the changed fields that the kind's `correct_fields` allows.
- It writes `replaced_at` on the old row before the new row is saved, because the one-current-row unique index reads that column.
- It sets `replaces` and `change_reason` on the new row, saves it and runs the kind's `on_correct`.

The `replaces` column is a one-to-one link to the row that a correction replaces, and its reverse name is `replaced_by`. The reason for an edit goes into the Change history note through `change_note()`. The old row stays visible on its page, struck through, with one line naming what replaced it.

Two kinds keep one current row per key with a partial unique index: diversion records per point, month and type, and production records per key. An index reads only its own row, so the old row carries `replaced_at` itself.

Corrections form chains, and only the newest row of a chain can be corrected or voided. Use areas are kept out of `correct()`. A use area's number is unique, and every ledger row, link and calculation points at its own row, so a use area's acres are edited with a reason instead. A correction to a meter reading recalculates the next reading, and so does a void.

A correction may carry one photo or PDF as a `core.RecordAttachment`. The file is stored under `MEDIA_ROOT/corrections/` with a random name, and `core/record_attachments.py` stores and checks it. `record_attachment` in `core/corrections_views.py`, at the `core:record_attachment` route, serves an attachment only to a signed-in person.

### A finalized year

Only an administrator can correct or void a record inside a finalized water year. The view opens `accounting.locks.override(reason)` with the reason the administrator typed, around both the write and the recalculation request. The request stores that reason in the `override_reason` field of `CalculationRequest`. `run_accounting --request` (`accounting/management/commands/run_accounting.py`) runs the request, and `_run` in `accounting/engine_run.py` opens the same override for those months. Every resulting change shows `override=True` and the reason in Change history.

Two other things a person does in the browser open the override:

- The Load and Remove buttons on the Demonstration data page.
- An administrator accepting OpenET's newer crop ET figure in a finalized year, through `crop_et_accept` in `accounting/views/calculation_runs.py`.

The nightly run and Run the calculation still refuse a finalized year.

`override_open()` is true inside the override. The Python-side refusals then stand aside, as the database lock does. These include `refuse_if_finalized`, `refuse_if_period_finalized`, and the finalized-year row errors of the water level, lab result and production imports. The diversion and ledger imports, `surface/diversion_import.py` and `accounting/ledger_import.py`, refuse a finalized-year row even inside the override.

The lock itself is `LOCKED_MODELS` in `accounting/locks.py`. It covers nineteen tables:

- The ledger, allocations, credits and calculation results.
- Every kind of record a person enters that feeds a figure, except use areas.
- The two tables of filed figures.

The recorded crop ET, `datasync.CropETFigure`, is locked differently from the 19 tables in `LOCKED_MODELS`. It is the only table in `FIRST_ROW_OPEN_MODELS`, and it carries the same `finalized_period_lock` trigger on its `month` column, built with `first_row_open=True`. The trigger lets in, inside a finalized year, an INSERT whose `replaces_id` is empty, which is a month's first figure. It refuses an INSERT that replaces a row, any UPDATE and any DELETE, as on any locked table. The first row is left open because crop ET for a month is recorded the first time it is fetched, and a month of a closed year may be fetched for the first time after the year is finalized. That figure moves nothing until the month is calculated again, which in a finalized year happens only through an administrator's correction, void or accepted figure, or `run_calculations --force`. An administrator replaces a figure by accepting a newer one through `crop_et_accept`, which works inside the override, and the override switches off the lock triggers of both tuples. Beside it, `datasync.OpenETCache`, `datasync.OpenETFieldMonth` and settings such as irrigation methods do not carry a finalized-year lock.

Three kinds take the lock's date from somewhere other than a single date column. A lab result reads its sample event's date. A production record reads its own year and month columns. A fallow period counts in every month its span covers, and a running fallow period can still be ended after the year.

The lock reads date-and-time columns as the site's calendar day. Each Django connection sets the session setting `openh2o.time_zone` to `TIME_ZONE`, and the trigger reads it. The setter is `accounting.locks.set_session_time_zone`, connected in `core/apps.py`, so the lock follows the site's own zone with zero migrations. A session that never set the value, such as `psql` run by hand, reads America/Los_Angeles.

### Figures as filed

Finalizing a water year writes down the year's figures as they stood at that moment, so later reads can be compared with them. `accounting/statements.py` takes the figures of each use area with a Water use card, each active account, each zone, and all active accounts together.

A statement is stored in two models in `accounting/models.py`. A `PeriodStatement` records the period, its kind (filed or restated), when it was taken and by whom. Each `PeriodStatementRow` records one figure: its scope (`use_area`, `account`, `zone` or `site`), the place's id and printed name, the month (or none for the year), a key from `FIGURES` and the value to four places. The row also records the plan name and settings code when a figure is read from a calculation run, but only if every run behind the place used the same plan and settings.

One collector reads the rows from the same functions the pages call. It calls `parcels.views.water_use_for` and the balance line, `_account_summary_row` and `account_groundwater_budget`, `_zone_summary_rows` and `_zone_budget_row`, and `_account_rollup`. `figures_now` reads the same set of figures without saving it.

Finalizing takes three steps:

1. The Finalize water year button posts to `period_finalize` in `accounting/views/periods.py`, which saves a `PendingImport` of kind finalize and starts the `run_pending_import` command.
2. That process calls `run_stored_finalize` in `accounting/finalize.py`.
3. `run_stored_finalize` locks the year's `ReportingPeriod` row, writes the statement, marks the year finalized and writes the year's code in one transaction.

The transaction rolls back and the year stays open if any step fails. The process checks that the year is still open after it acquires the lock, so a second run does not write a second statement. `period_finalize` also refuses to start while a finalize import for the year is waiting or running.

The water year view tries the lock with `select_for_update(nowait=True)` to tell a stopped process from a slow one. The process has stopped when three things hold: the view acquires the lock, the year is still open, and the import has been waiting or running for more than a minute. The view then marks the import failed.

Reopening a year keeps every statement, and finalizing it again writes a restated one. A correction or void in a finalized year (`core/corrections_views.py`) does not take a statement. Both statement tables are in `LOCKED_MODELS` in `accounting/locks.py`, each locked on its own period column. Both also refuse every `UPDATE`, even inside override, because a statement is never edited.

A demonstration load (`core/demonstration.py`) finalizes WY 2024-2025 with `finalize_year` in `accounting/finalize.py`. `run_stored_finalize` calls the same function.

The water year page has a Figures as filed card, which loads its comparison from `accounting:period_figures`. Reading every figure takes seconds, so the result is cached. The cache key is the statement ids plus a change token. The token is the newest history id of each table in `_FIGURE_MODELS` and of each correction kind, plus the newest calculation request and the newest statement. Each group of moved figures names the corrections and voids made since the oldest statement to records that touch its use areas, found through the `use_areas` hook in `core/corrections.py`. The account pages (`accounting/views/accounts.py`) and the use area pages (`parcels/views.py`) compare the figures they already computed with the newest statement's.

`take_statement` runs `SET CONSTRAINTS ALL IMMEDIATE` before its inserts. Django creates foreign keys DEFERRABLE INITIALLY DEFERRED, so their checks wait in Postgres' deferred-trigger queue until the commit. Each insert into `accounting_periodstatementrow` fires two triggers: the finalized-year lock and the change-history insert trigger. Both read `pgtrigger.ignore` inside a block that catches the error Postgres raises for a setting that was never set. Postgres rescans the deferred-trigger queue after every caught error, so without the immediate checks each row would cost more than the one before. The setting stays in force for the rest of the transaction. A write that relies on a deferred check therefore cannot follow `take_statement` in the same transaction.

### The year's code

The water year page shows the year's code on its "Changes to this year's records" card (`templates/accounting/period_detail.html`). `core/fingerprint.py` computes one SHA-256 code for each part of a water year and one for the whole year.

The parts are every table in `LOCKED_MODELS`, plus the use areas with a ledger row or calculation in the year, plus the Change history of those rows with each entry's context. Rows are chosen by the same rule the lock reads, are read through the default managers, and include voided and replaced rows.

Each row is hashed as a JSON array of its columns in the stored order. Keys inside a JSON column are sorted, a `Decimal` becomes normalized text, a `float` becomes its `repr`, and dates are written in ISO. Rows are hashed in key order. The module raises if it meets an unknown column type.

`run_stored_finalize` writes the statement, then computes and saves the year's code. Both happen in one transaction under one change note, and the lock on the period row is held throughout. A demonstration load calls `forget_events` once, after its last step and before `finalize_year`, so the year's Change history then holds only the entries `finalize_year` wrote. Right after a load, Check for changes reads that history and finds the year unchanged.

`ReportingPeriod` keeps the code, when it was issued, and `fingerprint_parts`, which holds each part's code and row count and the columns read from each table. Reopening the year keeps the code. Finalizing again takes a new code and keeps the first. A correction or void leaves the code as it was.

Check for changes (`accounting/fingerprints.py`) recomputes the code over exactly the stored tables and columns. It does not change any record, so a viewer may press it. An older code ignores any column or table a later version adds. A stored column or table that has since gone is reported as a part OpenH2O can no longer read, never as a change. "No changes found" means that what the code covers is the same as when the code was issued. It says nothing about whether the records were right.

Anything outside the parts is left out, so ordinary work leaves the code unchanged. The part for a use area reads only the use area's number and its marking columns. Its acres and other details are left out, and so is its Change history. The code also leaves out a fallow period's end month when it falls after the year's end, along with that table's Change history, and the stored OpenET figures in `datasync.OpenETCache`.

Some tables have no part. These include links and settings that feed figures and are unlocked, and the two crop ET tables, which Check for changes does not cover:

- `geography.ParcelZone`
- `geography.Zone`
- `accounting.WaterAccount`
- `wells.WellIrrigatedParcel`
- `wells.WellMeter`
- `surface.PointOfDiversionParcel`
- `core.SiteConfig`
- `datasync.OpenETFieldMonth`, where the field list keeps its figures
- `datasync.CropETFigure`, where every route records crop ET

A change to one of these links or settings can move the Figures as filed card and leave the code as it was, because these tables have no part. Some are read when a page opens: a zone membership, a well link, an account's status and the site settings. Others reach the ledger at recalculation (`accounting/engine_run.py`): a meter link and a point of diversion's use areas.

Check for changes runs inside OpenH2O. It cannot catch a change to the software, or someone who rewrites the records and the stored code together. That rewrite is caught by comparing the downloaded page by hand with the code on screen. The screen and the page print the first 20 characters (`short_code` in `core/fingerprint.py`), and the page also prints all 64 (`templates/accounting/`). Twenty hexadecimal characters are 80 bits. Matching a code already on file takes about 2^80 tries. Preparing two versions of the records with the same 20 characters before finalizing takes about 2^40.

Check for changes prints a count of the corrections recorded since the code was issued. It then prints "Look at:" followed only by the parts those corrections do not explain. A correction explains its own kind's part and Change history. Some corrections start a recalculation: those to a meter reading, a ledger entry, a fallow period, a use area or a diversion record. These also explain what a recalculation writes, which `RECALCULATION_PARTS` lists. That list is read from `engine_run.run_month`, `run_calculations` and `allocate_district_delivery`, and it includes the parts canal seepage moves: carry-over and account credits. A recharge event's correction explains the credit and pool deposit it rewrites.

The use area part is explained by a use area's own correction or void on record. Otherwise, it is explained only when a recalculation ran and the part's row count grew. The row count is the test because a recalculation adds a use area to the part only by giving it its first row, and a recalculation never edits a use area. An unrecorded change in a part explained by a correction reads as the correction alone, and the downloaded text file says so.

### Reading the records as of a date

`core/as_of.py` is the only code that rebuilds rows for a date. `reading_as_of(day)` opens one transaction, creates a temporary table of the same name for each table in `AS_OF_TABLES`, sets the transaction read-only and always rolls back. `AS_OF_TABLES` lists the thirteen tables that move a printed figure.

This works because Postgres searches temporary tables first. Every existing query therefore reads the past and every calculation runs unchanged, so the arithmetic has one path and a balance function never takes a date.

The set holds a use area's own number, owner, acres and status. Account, zone, well and canal names, a water year's finalized status, settings and shapes sit outside the set and are read as they are today. Today's software adds up the page's totals.

A row's first Change history event after the moment decides which version of the row is read:

- A `before_update` or `delete` event carries the row as it was.
- An `insert` means the row did not exist yet.
- A row with no later event is the live row.

`created_at` is on seven of the thirteen tables, and on those tables it must be at or before the moment in every case.

Read-only refuses a write to a table outside the set, and the rollback throws away a write to a temporary copy.

`reads_as_of` in `core/as_of_views.py` wraps the Ledger, account, use area and ledger export views. For each of these views it does three things:

- It renders the page inside the as-of block, so the page's lazy queries also run inside the block.
- It makes `user_can_write` False.
- It builds the line that says what the page shows.

An export made as of a date carries the date in its first row in place of that line. The import in `accounting/ledger_import.py` refuses such a file. It would compare the file's rows with today's, and a row corrected since would come back as a new entry.

`Reading.changed_count` compares the rows as they were with the rows now. It works on current rows and matches them by what a person calls the same record:

- A ledger row matches by use area, date, source and water type, and the count compares its amount and description.
- A calculation matches by use area and month, and the count compares every column but its id, creation time and breakdown.

The count compares rows, not events. A record changed and then changed back also leaves history events, but those events change zero figures and stay out of the count.

The count covers the page's use areas and water year, plus the other tables that move a figure the page prints:

- An account page adds the account's links, credits and its zones' allocations.
- A use area page adds the use area's own row and fallow periods.

Generated reports are read only as they are now, because a report is already kept as a file.

The time to fill the temporary tables grows with the history on file, even for a recent date.

### Labels in Change history

A tracked field without a `verbose_name` prints the name Django makes from the field's name, such as "Gross et af". The labelling code is in `core/changes.py`. Give such a field a `verbose_name` in the words a page uses for the same figure.

The label test, `tests/test_change_labels_07.py`, fails for a tracked field that has neither a written label nor a place on its list of labels that already read as plain words.

## Data sources

External data arrives through adapters in `datasync/adapters/`. The data includes stream gauges, weather stations, groundwater levels and satellite evapotranspiration. Each adapter subclasses `BaseAdapter` in `datasync/adapters/base.py`, either directly or through another adapter. `BaseAdapter` requires `fetch`, `parse`, `validate` and `discover_stations`.

Each adapter registers itself with `register_adapter` in `datasync/adapters/__init__.py`. The exception is the field-list adapter in `openet_fields.py`, which skips `register_adapter` because `sync_openet_parcels` calls `datasync/field_list.py` directly. Most adapters define a `PARAMETER_MAP` that names their measurements. The three OpenET adapters lack one.

`manage.py sync_source` runs one source, and the sync cron jobs call `scripts/run-sync.sh`. The Update readings now button on a station page runs `sync_source` for that one station in its own process. The code is in `datasync/fetch_now.py`.

Each reading's statistic is the daily statistic its source names, such as the USGS daily high or daily average.

The Entered by hand source has no adapter. An Operator or Administrator types the readings for this source on the station's page, and the code for typed readings is `datasync/typed_readings.py`.

Follow "Adding a data adapter" in [`CONTRIBUTING.md`](CONTRIBUTING.md) to add a source.

A source can change a reading that the source has already published. Every reading from a source goes through one write path, `datasync/revisions.py`, which keys each reading by station, parameter, statistic and observation date. A key not yet stored becomes a new row.

The path compares values for a stored key after rounding to the column's four places. A changed value becomes a new row that replaces the old one and carries `change_reason`. The old row gets `replaced_at` and nothing else. Two cases count as unchanged:

- A blank leaves a stored figure in place.
- Another unit label with the same value is the same reading.

Code that reads published readings reads them through `current()`, and `tests/test_current_records_01.py` guards that rule in the code it scans.

The chart and the Current readings card on the station page draw the current value. The Readings card shows the first value struck through under the current value. The templates are in `templates/datasync/`.

The revised list at `/datasync/stations/<id>/revised/` shows three things for each revision:

- each earlier value
- the date OpenH2O received the new value
- the date the source puts on the new value, for a source that dates its values (USGS)

Calculations leave these rows unread, so a revision leaves every water figure as it was.

The readings table has no change history and no Void or Correct control. A source's reading belongs to the source, not to a person's records, and the replaced row keeps the earlier value.

A USGS sync given neither `--start` nor `--end` asks for what USGS changed in the last 7 days, using `last_modified=P7D` in place of a date range. The USGS answer holds every reading of those 7 days, plus any older value that USGS changed during the 7 days. A value that OpenH2O lacks and that is dated before the 7 days is ignored.

The other sources keep their date ranges and go through the same comparison.

The date on a USGS revision is the date USGS puts on the value, which is the row's last change at USGS. A USGS reading dated today is left out until the day is over. USGS reissues a day's high and low as the day goes on, and without this rule each reissue would read as a revision.

## Maps

Eight list pages draw a map of the records the list shows. Six overview-map partials draw seven of the eight maps. For example, `templates/surface/partials/_pods_overview_map.html` draws the diversion points map, and `templates/drinking/partials/_drinking_overview_map.html` serves both the facilities page and the sampling points page. The station list's map is `templates/datasync/partials/_freshness_map.html`.

The shared drawing code is `static/js/map-core.js`. Its `OH2O` object holds the colours, the layer paint, `OH2O.addDetailLabel` and `OH2O.followResults`.

The diversion points map works in three steps:

1. The view in `surface/views.py` puts the primary keys of the whole filtered list, taken before paging, in the context as `result_pks`.
2. The results partial, `templates/surface/partials/_pod_list_results.html`, writes the keys into the page with `json_script`.
3. The map partial fetches every point once from the app's GeoJSON view and calls `OH2O.followResults`.

`OH2O.followResults` filters the layers to those keys. It runs again each time htmx swaps the results block, and the filtering happens in the browser.

The other list maps work the same way. The sampling points map, set up in `drinking/views/sampling_points.py`, shows the facilities behind the listed points. The partials stay separate because each keeps its own data source and popup.

Seven of the maps have a count line and key above them, drawn by the shared `templates/partials/_map_card_head.html`. The station list has its own, `templates/datasync/partials/_stations_map_card_head.html`.

## Tests

The suite runs on pytest with pytest-django and factory_boy. It lives in `tests/`, with factories in `tests/factories.py`, fixtures in `tests/fixtures/` and golden files in `tests/golden/`.

`make test` runs the whole suite with every module on (`OPENH2O_MODULES=all`) and with `--ds=config.settings.local`. It uses the local settings because `config/settings/production.py` refuses to start with a known default database password or an empty `ALLOWED_HOSTS`. It leaves out the tests marked release, which take many minutes each. `make test-release` runs those tests. Use `make test T=tests/test_name.py` to run one file or one test. T takes a pytest path or node id.

The web image copies the code when it is built. It has a source mount only when `docker-compose.dev.yml` is in use. Run `docker compose up -d --build web` after you add or change a file and before testing. `make dev-up` also starts the stack with `docker-compose.dev.yml`, which mounts the checkout over `/app`. It first compiles `static/css/output.css` into the checkout, so an edit takes effect with no rebuild. `docker-compose.dev.yml` does not appear in any deploy, upgrade or release script.

`make test` asks Docker whether `/app` is mounted before it runs. The freshness check is skipped when `/app` is mounted. `scripts/assert-image-fresh.sh` runs first when `/app` is not mounted. The script compares the container with the files the image is built from, both tracked and not yet tracked, across nine file types covering Python, templates and data files. It does not catch an edited JavaScript, CSS or Markdown file.

`make test` and `ruff check .` must both pass before a pull request.

The tests workflow, `.github/workflows/tests.yml`, runs on every push to `main`, on every pull request and on a manual dispatch. A newer push to the same branch cancels the older run. It runs three kinds of job:

- `lint` runs `ruff check .` with ruff pinned to 0.16.10, `scripts/check_colour_literals.py` and a git-only script tests step. On pushes it also runs a commit-message check.
- `pytest` is a matrix of five parts run at once with `fail-fast` off. Each part runs inside the web container against PostGIS with `OPENH2O_MODULES=all`, `--ds=config.settings.local`, `-n auto` and the marker filter `not network and not release`. The filter leaves out the tests marked `network`, which `make test` runs, and the tests marked `release`, which `deploy-checks.yml` runs. Parts `1`, `2` and `3` share every test module except the module-drop file, dealt out by `scripts/ci_parts.py` from the measured seconds in `tests/ci_durations.tsv`. `drop-1` and `drop-2` each take half of `tests/test_droppability_acceptance.py`, because the module-drop proof is about a third of the run. The workflow passes only when all five parts pass, and `make deploy` reads whether it passed through `scripts/ci_gate.py`.
- `release-check-ahead` runs after `lint` and `pytest`, and only on pushes to `main`. It starts `deploy-checks.yml` for the commit unless the commit is live or older than the live one, already has a deploy-checks run, or the live commit cannot be read. A failure to start is a warning, never red.

The clean-install workflow, `.github/workflows/clean-install.yml`, checks that every migration is made. It also checks that a fresh install migrates and seeds with zero demonstration content. A third check confirms that the Merced seed sequence names zero real organizations. That sequence is `seed_merced`, one step of `load_demonstration`.

`.github/workflows/deploy-checks.yml` runs the candidate's tests marked release before a release, and `deploy.sh` waits for it to finish. The workflow also runs every Monday.

Some tests check the code and the documents themselves and leave the site unstarted:

- `tests/test_composition_rule.py` and `tests/test_modules.py` check the module rules described under "Apps and modules".
- `tests/test_template_hygiene.py` checks the mechanical parts of `DESIGN.md` and `WRITING.md`.
- `tests/test_domain_vocabulary.py` enforces the rule that screens explain the software and leave water to the reader. It counts the on-screen sentences that match its pattern for defining a water term. It fails when a screen's count rises above the count recorded for that screen.
- `tests/test_writing_shapes.py` and `tests/test_screen_text_shapes.py` keep counts of sentence shapes, and those counts may only go down.
- `tests/document_sources.toml`, together with `tests/test_document_sources.py` and `tests/test_guide_names.py`, lists for each section of the guides and help pages the code its sentences rest on. Every command, make target and setting that a guide writes in code formatting must exist, and so must every label the sources file lists. `scripts/guide_reread.py` lists the sections whose code has changed since they were last read.
- `tests/test_no_planning_references.py` rejects issue, phase and plan numbers, planning record names and review-row tags. It scans the product code, its configuration files and the programmer documents. It looks for only two shapes in `tests/`, the migrations and the GitHub workflow files: a first name and a decision number.

## Adding a page

These steps use a new page in the accounting app as the example.

1. Write the view in the module for its screen under `accounting/views/`, or in a new module in that folder.
2. Add the route in `accounting/urls.py`.
3. Put the template in `templates/accounting/`, and put any htmx part in `templates/accounting/partials/`.
4. Add a `NavEntry` to the module's entry in `core/modules.py` if the page needs a sidebar link. Give the entry `writes=True` for a write-flow page so that a viewer's sidebar leaves the link out. `tests/test_modules.py` pins the number of module nav entries, including the Settings page's rows, so update that count as well. The entry takes `section=SECTION_SETTINGS` for a page that serves the whole site. The page is then listed on the Settings page, which sits behind the Settings button in the top bar, and it does not appear in the sidebar.
5. Add a test in `tests/`.
6. Name the page's path in the "Option B" section of [`docs/AI-OPERATOR-GUIDE.md`](docs/AI-OPERATOR-GUIDE.md) if it is an import page, meaning its URL name contains import or onboard. `tests/test_ai_operator_guide_names_every_door.py` fails until the guide names that path.

## Where decisions are written

The reason for a piece of product code is written in the comment beside it. [`CONTRIBUTING.md`](CONTRIBUTING.md) names three of the tests that guard the wording on screens and explains what each one's failure means.
