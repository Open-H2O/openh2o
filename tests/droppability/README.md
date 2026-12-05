# Droppability acceptance harness

Run it: `make test-droppable`

## What this proves

`OPENH2O_MODULES` promises that a deployment can leave a module out. This harness tests that promise. For every module in `OPTIONAL_MODULE_NAMES`, and once more with all of them gone at the same time, it boots a Django process that never had the module and asserts:

**For every dropped module, whichever class it is in:**

- its nav `url_name`s raise `NoReverseMatch` and its URL prefix returns **404**; a 500 or a redirect to login fails, because a dropped module is *absent* and not *protected*;
- the rendered sidebar carries no `href` into the dropped module's prefix;
- every page a deployment *keeps* still renders 200 in three database states:
  pristine, configured-but-empty, and populated;
- a detail page renders too (`/surface/diversion/<pk>/`), because detail panes reach into other modules in ways list pages do not;
- **nothing a person can click their way to returns 5xx**: the crawl below
  follows every in-app link out of every kept page, and asserts `status < 500`
  on all of it;
- **the sidebar and the Settings page render.** The sidebar has one shape (the
  Operations/Admin switch is gone), so the crawl runs once. The settings
  entries (Methodology, Delivery Settings, Users, Site Health, Setup Wizard)
  are rows of the Settings page, which is a kept page in every configuration,
  so the crawl follows their links from there and a dropped module takes its
  row away;
- **the Drinking water group follows the deployment.** With water accounting
  dropped, the group renders `open` on Home with no cookie, the sidebar has no
  "Water accounting" heading, and Zones sits in the unlabelled top block with
  Home and Map. With water accounting kept, the group starts closed on Home.

The crawl's bar is only that no page returns a 5xx. A **404 passes**: a dropped module's route should return 404 and a permission wall should return 403, and other assertions in this file check each of them. No kept feature can correctly return a 5xx, so this bar never conflicts with one; a wider bar would fail on pages that are correct.

## Two assertion sets, chosen by the registry

Everything above is the half of the promise that is identical for every dropped
module: **what the operator can see is gone**. What happens to the *schema*
depends on which class the module is in, so the harness carries two sets and
picks per module from `spec.schema_resident` (declared by the owner, never
derived, like the page table below).

| | Truly removed (`schema_resident=False`) | Schema-resident (`schema_resident=True`) |
|---|---|---|
| App in the registry | **absent** | **present** |
| Its database tables | **absent** | **present and empty** |
| Seed commands | not run | not run |
| Routes / nav / pages | gone | gone |

Schema-residency is how a module gets switched off without breaking the references that point *into* it: the ten recorded in `core/modules.py::SCHEMA_EXCEPTIONS`. Its tables have to keep existing or the references dangle and `migrate` dies building the migration graph.

Four optional modules are schema-resident today: `parcels`, `wells`, `accounting` and `datasync`. When a run drops any of the four, the second set collects its cases. When a run keeps all four, `test_schema_resident_coverage_is_declared` skips with a message saying so, so that an empty set is reported and does not pass silently.

## Cases are dependency-closure-aware

A case does not drop one module; it drops that module's **requires-closure**:
the module plus every *optional* module that transitively requires it. Dropping
X while something that needs X stays enabled is not a droppability test at all:
the child would die in `validate_module_names` before rendering a page, and the
harness would be testing the validator while looking like a gate.
`test_case_is_the_exact_requires_closure_and_validates` pins exactly that, per
case.

Some closures hold more than one module. `recharge` requires `surface`, so dropping `surface` also drops `recharge`. `parcels` and `accounting` require each other, so dropping either drops both, and with them the five optional modules that require one of them (`wells`, `datasync`, `surface`, `recharge`, `reporting`). The harness generates every such configuration without an edit to any test file. `drop_closure()` carries a visited set because `requires` may contain cycles: `parcels` and `accounting` form one, and the required modules `measurements` and `standards` form another. Every other optional module closes over itself alone.

## The page list is owner-declared

`checks.py` does not carry a flat list of pages. It carries `_PAGES`, where every
path is paired with the module that **owns** it, and `KEPT_PAGES` is that table
filtered down to the modules the current process booted with:

    _PAGES = (
        ("/",          None),        # no module owns it; it must always render
        ("/map/",      "geography"),
        ("/recharge/", "recharge"),
        ...
    )

That filter is what lets a module join the gate by flag alone. Before it existed,
`/recharge/` was demanded unconditionally, so the moment `recharge` became
optional, the harness would have insisted a dropped module's own page return 200.

The owner is **declared, not derived from `url_prefix`**. Prefix matching would work today only because every prefix in `core/modules.py` is unique; it would break silently the day two modules shared a prefix or a module served a page outside its own. One declared line per page
cannot mis-attribute.

To add a page, append a row. Never edit the test logic below the table.

## Three database states, and the vocabulary gate wants the empty one

The harness renders pages against a database with rows as well as an empty one, because some code runs only when a row exists. A run against a copy of the demonstration database with some modules dropped once found **eight HTTP 500s** that every check against an empty database had missed: a CalWATRS `ReportSubmission` row outlived the `surface` module, and `reporting/views.py` chose its branch by the report's *type*, without checking whether the module was there. Without the row, the code did not crash and the checks did not find the fault.

So the harness runs on **two fixtures**, and the table below gives each kind of assertion its fixture and the reason:

| Assertion family | Fixture | Why that one |
|---|---|---|
| Route / 404 / nav-link / render (`test_kept_page_renders_on_a_populated_instance`, the list- and detail-page cases) | **seeded** (`seed_droppable_fixture()`) | A code path that only runs when a row exists is the path nothing had ever executed. |
| The pristine and configured-but-empty render cases | **empty** | These cases test the empty state itself: the two branches of `_empty_onboarding.html`. Seeding rows would remove the state they test. |
| Vocabulary (`test_kept_pages_never_name_a_dropped_module`, its anonymous twin, and the hidden-explainer gate) | **empty** | Reads page prose. On a populated database it would fire on text that is correct (see below). |

The vocabulary gate reads the empty database, and `checks.py::_DATA_DEPENDENT_TEXT_OUT_OF_SCOPE` records why: two pages where a populated database would make it fail on true sentences. On `/drinking/`, the facility table keeps its "Well" column header when `wells` is switched off and shows the well's name as plain text. On `/health/`, a skipped check reads "This site has turned off OpenH2O's use areas, so this check does not apply.", a message whose purpose is to name the missing module. A gate that failed on the two pages' sentences would get weakened, and a weakened `_FORBIDDEN_VOCABULARY` is the failure the comment in its own file warns about. `test_the_fixture_axis_is_what_we_think` fails if seeding ever reaches the vocabulary checks, so the two fixtures stay apart.

`tests/droppability/fixture.py` seeds **one row per surviving domain**: a `Boundary` so that `needs_setup` is False, one row behind each kept list page, and one CalWATRS submission when `reporting` and `accounting` both survive. It asks `core.modules.is_enabled` for each block, without a module list of its own, makes **zero network calls**, and uses fixed dates and explicit identifiers so that two runs produce the same rows. It runs once for every test that uses `seeded_client`, inside that test's rolled-back transaction, which is why it is a small fixture built for the harness and does not load the demonstration data.

A copy of the real demonstration database is checked separately: `scripts/render_crawl.py` runs this crawl against a restored copy of it. `seed_merced` reaches outside services, so a check built on it inside this harness would depend on the network. A green run here proves that a reduced deployment survives *a* row in every domain; it does not prove that it survives *Merced's* rows.

## It follows the links now, not just the declared pages

`_PAGES` is a list of front doors. Before the crawl was added, the harness opened each door and checked the sidebar's `href`s for dead links, but it never followed a link. The two views that once crashed sat **two links** past a declared page (`/reporting/reports/` → `report_detail` → `calwatrs_worksheet` / `report_prefill`), where no check that stops one link away could reach them.

`tests/droppability/crawl.py` walks the app the way a person clicking through it does. From every `KEPT_PAGES` seed it follows each in-app `<a href>`, then every link on the pages it reaches, until every link it has found has been visited (**frontier exhaustion**: a `seen` set and a queue). It does not limit the depth, because any fixed depth would miss a view the day it moved one link further out.

Measured on a full 16-module deployment with the 90-01 fixture (2026-07-22): 33
seeds reach **59 paths**, all 200, in about 0.6 s. Two consecutive runs visit the
same set; the queue drains in sorted order precisely so that stays true.

**What it does not open**, each row carrying its reason in
`crawl.py`'s `SKIPPED_*` tables:

| Skipped | Why |
|---|---|
| `/admin/` | Django's own admin renders from `ModelAdmin`, not these templates, and its delete confirmations sit one form-post from the fixture the rest of the crawl is reading. |
| `/accounts/logout/` | Ends the crawl's own session. Every later page becomes a redirect to the login wall, and the run still finishes green having proved nothing. |
| `*/export/`, `*/download/`, `*/template/` | These stream a file's bytes and do not render a template, so they cannot show whether a page renders. |

**Two stated limits:** the crawl sends only GET requests and never a POST, so it proves that a form renders and does not prove that it submits. It also counts each path once, so query strings collapse: `/accounting/ledger/?period=3` and `/accounting/ledger/` are one visit. One view in this codebase branches on its query (`reporting.views.report_generate` reads `?type=`), so the crawl covers `report_generate` in one of its two shapes. Crawling a capped number of query variants is possible; it was not done because the bar this check serves is zero 5xx and the collapsed paths reach every view.

`crawl()` takes `max_pages` (default 400) and returns the unvisited remainder with the visited set, and prints it, so that a crawl that stopped early can never read like a crawl that finished.

`crawl()` **returns its result and does not assert**, so the assertion lives in `checks.py` and the function can be reused: `scripts/render_crawl.py` calls it against a restored copy of the demonstration database, where the bar is the same and the fixture is not.

## Why it spawns a subprocess

`OPENH2O_MODULES` is read from the environment at settings *import* time and
composes `INSTALLED_APPS`. Django populates its app registry exactly once, at
startup, and builds the URLconf from whatever was installed then. By the time a
test body runs, the apps are loaded, the routes are registered and the tables
exist, so `override_settings(INSTALLED_APPS=...)` changes a value nothing reads
again.

So the only honest way to prove a module can be dropped is to boot a process that
never had it. **Do not "simplify" this into an in-process test.** It would stay
green and stop proving anything.

## The two files

| File | Role | Collected by `pytest tests/`? |
|---|---|---|
| `tests/test_droppability_acceptance.py` | The spawner. One case per optional module, plus all-dropped. | **Yes**: it matches `test_*.py`, so `make test` carries it. |
| `tests/droppability/checks.py` | The body of the proof. Runs *inside* the reduced process. | **No**: `checks.py` does not match any of `pyproject.toml`'s `python_files` patterns. |

This difference has a reason. Run with every module enabled, `checks.py` has
nothing to assert; if the default suite collected it, it would be a permanently
green no-op that looks like coverage. A guard test inside it fails loudly if the
dropped set turns out to be empty.

## Adding a module to the gate (Phases 87-89)

To bring a newly decoupled module under this harness, set `required=False` in `core/modules.py`, and also `schema_resident=True` if the module keeps its tables when it is switched off. The harness reads `OPTIONAL_MODULE_NAMES`
and `spec.schema_resident` and picks the module up with no edit to any assertion
here. If it owns a page the gate does not yet cover, append one row to `_PAGES`
with the module as its owner. That is the whole extension point.

Two tests hold the droppable set, and both must change with the flag: `tests/test_modules.py::TestDroppabilityPromise` and `tests/test_module_template_guards.py::test_optional_module_names_is_what_we_think`. Changing only one makes the other fail.

tests/fixtures/real_map_files/README.md, the note on the real map files used as test fixtures

Two things to carry with you when you do:

- **Move that module's factories in `tests/factories.py` behind an
  `is_enabled()` guard.** A `DjangoModelFactory` resolves its `Meta.model` string
  through the app registry at class-definition time, so an unguarded factory for
  a dropped module turns `import tests.factories` itself into an error and takes
  down every check at once. The `drinking` block at the bottom of that file is
  the pattern.
- **Read the red output; do not re-baseline it.** The spawner puts the child's
  full stdout and stderr into the assertion message precisely so a failure tells
  you which page broke and which URL could not reverse.

## What a real failure looks like

Moving one `{% url 'infrastructure:import' %}` outside its
`{% if 'infrastructure' in enabled_modules %}` guard produces:

    FAILED tests/droppability/checks.py::test_kept_page_renders_on_a_fresh_instance[/wells/]
    FAILED tests/droppability/checks.py::test_kept_page_renders_on_a_configured_but_empty_instance[/wells/]
    FAILED tests/droppability/checks.py::test_kept_list_page_renders_with_rows[/wells/-WellFactory]
    FAILED tests/droppability/checks.py::test_nav_carries_no_link_into_a_dropped_module[infrastructure]

    django.urls.exceptions.NoReverseMatch: 'infrastructure' is not a registered namespace

The page and the namespace are both named, which is the whole point.
