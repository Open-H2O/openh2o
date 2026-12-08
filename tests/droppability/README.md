# The droppability test

`OPENH2O_MODULES` names the modules a site runs, and a site may leave any optional module out. This test proves that a site still works when it does.

OpenH2O has sixteen modules. Four are always on: `core`, `geography`, `measurements` and `standards`. The other twelve are optional.

The test is spread over four files:

- `tests/test_droppability_acceptance.py` starts one process per case.
- `tests/droppability/checks.py` holds the checks that run inside each process.
- `tests/droppability/crawl.py` is the link crawl.
- `tests/droppability/fixture.py` seeds the rows.

## Running it

Run every case with:

```
make test-droppable
```

`make test` also runs it, because `tests/test_droppability_acceptance.py` matches `test_*.py`. The tests workflow on GitHub runs it as two of its parallel jobs.

Put a case's id inside the brackets to run that one case. One case takes about a minute:

```
make test T='tests/test_droppability_acceptance.py::test_module_can_be_dropped[without-surface+recharge]'
```

Build the web container from your working tree first:

```
docker compose up -d --build web
```

`make test` refuses to run against a stale image.

## The cases

There is one case for each optional module. Each case drops its module together with every optional module that requires it, either directly or through another module. This set is the module's requires-closure.

A case has to drop the whole closure. `validate_module_names` would refuse the module list at start-up if the case dropped a module while a module that needs it stayed on, and the case would only test the refusal.

`parcels` and `accounting` require each other, so they share one case. That case drops both of them, together with `wells`, `datasync`, `surface`, `recharge` and `reporting`. Dropping `surface` also drops `recharge`, which requires it.

That gives eleven distinct cases. A twelfth case drops every optional module at once.

Case ids take the form `without-<module>`. A case that drops more than one module lists every module it drops, joined by `+`, for example `without-surface+recharge`. The twelfth case is `all-optional-dropped`.

Two tests guard the cases themselves:

- `test_case_is_the_exact_requires_closure_and_validates` checks that each case drops exactly its closure and that its module list passes `validate_module_names`.
- `TestDropClosure.test_todays_registry_closes_over_single_modules` lists the closures larger than one module. A change to `requires` that changes those closures makes it fail.

## Reading a failure

A failing case starts with `Dropping <case id> broke the platform.`. Next comes the case's `OPENH2O_MODULES`, and after that the child process's full output.

Near the end of the child's output is its own pytest summary, with one `FAILED` line for each failing check. The exception and its traceback appear above that summary.

A crawl failure names the path, its status, the page that linked to it and the exception raised.

A vocabulary failure names the page, the word and the text around it.

Here is an example. Take `templates/wells/list.html`'s Import wells link to `infrastructure:import` and remove its `'infrastructure' in enabled_modules` guard. Then run `make test-droppable`, and the `without-infrastructure` case fails. Six checks fail:

- the wells page in all three database states,
- the wells page with rows,
- the crawl,
- the check that no kept page links into `infrastructure`.

Each failure reports `NoReverseMatch: 'infrastructure' is not a registered namespace`. The output below is from that run.

```
FAILED tests/droppability/checks.py::test_kept_page_renders_on_a_fresh_instance[/wells/]
FAILED tests/droppability/checks.py::test_kept_page_renders_on_a_configured_but_empty_instance[/wells/]
FAILED tests/droppability/checks.py::test_kept_page_renders_on_a_populated_instance[/wells/]
FAILED tests/droppability/checks.py::test_kept_list_page_renders_with_rows[/wells/-WellFactory]
FAILED tests/droppability/checks.py::test_no_kept_page_reachable_by_a_link_returns_5xx
FAILED tests/droppability/checks.py::test_nav_carries_no_link_into_a_dropped_module[infrastructure]

django.urls.exceptions.NoReverseMatch: 'infrastructure' is not a registered namespace
```

## What every case checks

`test_this_run_has_something_to_prove` fails when a run drops nothing.

For each dropped module:

- its navigation URL names do not reverse,
- its URL prefix returns 404, because a dropped module is absent, not protected.

The markup of a kept page must not carry an `href` into a dropped module's prefix. A label that is hidden but still has its link in the markup fails this check.

Three signed-out pages are checked: `/`, `/about/` and `/health/`. Each must render 200 without a session, and must not link to or name a dropped module.

The sidebar must have no Settings section and no mode switch.

The Settings page must list every row of the modules that are kept. Nothing on it may link into a dropped prefix.

No kept page may name a Help page that the configuration hides.

The Drinking water sidebar has its own checks:

- The Drinking water group is open on Home, there is no "Water accounting" heading, and Home, Map and Zones sit in the top block when `drinking` is kept and `accounting` is dropped.
- The group starts closed when both modules are kept.

Some modules are removed entirely when dropped. These are the modules with `schema_resident=False`: `surface`, `recharge`, `reporting`, `health`, `setup`, `infrastructure`, `feedback` and `drinking`. A removed module must be absent from Django's app registry, and its tables must be gone from the database.

The other optional modules are schema-resident: `wells`, `datasync`, `parcels` and `accounting`. When one of these is dropped:

- its app stays installed,
- its tables are present and empty,
- its seed commands do not run.

Their tables stay because references from kept modules point into them. Those references are recorded in `SCHEMA_EXCEPTIONS` in `core/modules.py`. The references would dangle without the tables, and `migrate` would fail.

One table is filled by its migration: `parcels_irrigationmethod`. It has rows on every site and is listed in `MIGRATION_SEEDED_TABLES`. Every other table of a switched-off module stays empty.

## The pages it opens

The page table is `_PAGES` in `tests/droppability/checks.py`. Each row pairs a path with the module that owns it:

- `None` marks a page that every site serves.
- A tuple marks a page that is served only when every module in the tuple runs.

`KEPT_PAGES` holds the rows whose owner this case runs.

The owner is written in the row. It is never worked out from the URL prefix, because a prefix match breaks as soon as two modules share a prefix or a module serves a page outside its prefix.

A page without a row gets no 200 render check and no vocabulary read. The crawl can still open it from a link, but checks it only for a 5xx. Every page the sidebar can reach needs a row for this reason.

Every kept page must render 200 in each of three database states:

1. A fresh database, which shows the setup wizard's branch of `_empty_onboarding.html`.
2. A configured but empty database with a `Boundary` row, which shows the other branch.
3. A database with rows.

`test_both_empty_state_branches_are_actually_reached` checks that the two empty states render different branches.

`_LIST_PAGES` pairs each list page with the factory that puts a row on it. Each list page must render 200 with that row in place.

One detail page is also opened with a row: the diversion detail page at `/surface/diversion/<pk>/`, which links into other modules.

The crawl runs on the database with rows. It follows every in-app link on every kept page, then every link on each page it reaches, until every link has been followed. It sends GET requests only and visits the same pages in the same order on every run.

Any 5xx response fails the crawl, while 404 and 403 are allowed. A dropped route should return 404, and a permission wall should return 403.

The crawl skips these paths:

- `/admin/`.
- `/accounts/logout/`, which would end the crawl's own session.
- Paths ending in `/export/`, `/download/` or `/template/`, which stream files.

The crawl stops after 400 pages. It prints the paths it did not visit if it stops early.

## Words a kept page may not say

`_FORBIDDEN_VOCABULARY` in `tests/droppability/checks.py` lists, for each module, the words a kept page may not say when that module is dropped. For example:

- `wells` forbids "well", "wells", "groundwater extraction" and "GEARS".
- `datasync` forbids "monitoring station".
- `recharge` forbids "recharge" and "recharge basins".
- `drinking` forbids "drinking water" and "PWSID".

Matching works on whole words and ignores capitals. The check reads the page's visible text and its prose attributes, and leaves out scripts, styles and HTML comments.

`_IDIOMS` holds English phrases such as "as well as" and "injection well", whose words mean something other than a dropped domain. An idiom entry does not excuse a real mention of a dropped domain.

The glossary page, `/help/glossary/`, is listed in `VOCABULARY_EXEMPT_PAGES` because it defines water-data terms, so naming a domain there claims nothing about the site. An operator who meets a term in a state document needs to look it up, and a dictionary that defines only known words is not a dictionary. The exemption covers the forbidden-word check only: the page still renders in every set, its definitions drop "See Help" pointers whose target is hidden, and a stale row in the list fails a test.

Every optional module needs a row in the table, and `test_every_dropped_module_declares_a_vocabulary` fails without one. The row may be empty.

The words are checked on the empty database, so the check reads prose only. Table headers, row labels and counts go unread.

Two things are out of scope:

- The "Well" column on `/drinking/`, which the design keeps when `wells` is off.
- The message on `/health/` saying that a check does not apply, which names the missing module.

`test_the_fixture_axis_is_what_we_think` keeps this split in place by failing if rows reach the vocabulary checks.

## The rows it seeds

`seed_droppable_fixture()` in `tests/droppability/fixture.py` seeds:

- a few rows for each kept domain,
- a `Boundary`,
- a row behind each kept list page,
- one generated CalWATRS report row when the site runs `reporting` and `accounting`.

Each block is guarded by `core.modules.is_enabled`, so a switched-off schema-resident module stays empty. The fixture does not use the network. It seeds the same rows on every run, using fixed dates and explicit identifiers.

## What it does not check

The test sends GET requests only. A form is shown to render but is never submitted.

Query strings are dropped, so `/accounting/ledger/?period=3` and `/accounting/ledger/` count as one visit. `reporting.views.report_generate` reads `?type=`, so only one of its two shapes is crawled.

The test uses a few seeded rows per domain, never an organization's own records. It never tests a site that ran a module and then switched it off.

A view that reads rows from an optional module needs its own test with those rows present.

## Usual fixes

- A link or tag: wrap it in `{% if '<module>' in enabled_modules %}`, as `templates/wells/list.html` does for its import link.
- A word: change the page's words. Do not add a new idiom entry for a real mention.
- A new page: add one row to `_PAGES` with its owner. Do not edit the checks below the table.
- Any failure: read the child's output, which names what failed. Do not re-baseline it.

## Adding an optional module

1. Register the module in `core/modules.py` with `required=False`. Add `schema_resident=True` as well if its tables must stay. The cases come from `OPTIONAL_MODULE_NAMES`, so nothing here needs editing.
2. Give each of its pages a row in `_PAGES`, and each list page a row in `_LIST_PAGES`. Give the module a row in `_FORBIDDEN_VOCABULARY`.
3. Update `tests/test_modules.py::TestDroppabilityPromise` and `tests/test_module_template_guards.py::test_optional_module_names_is_what_we_think`. Both list the optional modules, so both change with the flag.
4. Put its factories in `tests/factories.py` behind an `is_enabled()` block if the module is removed when dropped, as `surface`, `recharge` and `drinking` do. A schema-resident module's model stays installed, so its factories do not need a guard.

The guard on the factories matters because a factory resolves its model through the app registry when the class is defined. An unguarded factory for a removed module breaks `import tests.factories`, and every check fails with it.

## Why each case is a separate process

`OPENH2O_MODULES` is read when settings are imported, and it composes `INSTALLED_APPS`. Django builds its app registry and URLs once, at start-up. `override_settings` would only change a value that nothing reads again.

So `test_module_can_be_dropped` starts `python -m pytest tests/droppability/checks.py` for each case. The child process gets the case's `OPENH2O_MODULES` and its own test database. Each case is allowed 300 seconds.

`checks.py` matches no `python_files` pattern in `pyproject.toml`, so pytest does not collect it directly. It would have nothing to check with every module on.

Keep the separate processes. An in-process version would stay green and prove nothing.
