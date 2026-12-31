# SPDX-License-Identifier: AGPL-3.0-or-later
"""Module registry: which domains a deployment runs, and what each one contributes.

A "flavor" of OpenH2O — a district that carries drinking water but not recharge,
say — used to be expressible only by editing code, which forks that district's
install and breaks ``git pull``. This module makes the flavor a *setting*: the
``OPENH2O_MODULES`` list names the enabled modules, and ``INSTALLED_APPS``, the
URL map, and the sidebar are all composed from the registry below.

**This file is imported from ``config/settings/base.py``.** It therefore must not
import Django models, apps, or anything that touches the app registry — doing so
deadlocks app loading. Only ``dataclasses``, ``typing``, and
``django.core.exceptions`` are safe here, and ``import core.modules`` must
succeed with ``DJANGO_SETTINGS_MODULE`` unset.

Three orderings are encoded, and they are genuinely different from one another:

* **App order** — the order of ``MODULE_REGISTRY`` itself, which becomes the
  local tail of ``INSTALLED_APPS``. Load-bearing: first app wins for duplicate
  template and static-file paths.
* **URL order** — ``ModuleSpec.url_order``. Load-bearing in principle (first
  matching pattern wins), though today's 13 prefixes are disjoint.
* **Nav order** — ``NavEntry.order``, scoped within a section. Purely
  presentational, but it is what the sidebar reads top to bottom.

Order values are spaced by 10 so a later module can be inserted without
renumbering its neighbours.

The composition rule
--------------------

OpenH2O only keeps its promise — run the domains you have, leave the rest out —
if the code respects two constraints. Neither used to be written down
anywhere, which is exactly how eight of them came to be broken by people each
doing something perfectly reasonable:

1. **A module everybody gets may not point at a module they might not have.** A
   module that is standard (``required=True``) or schema-resident may never hold
   a database reference into a truly-optional one, which leaves
   ``INSTALLED_APPS`` when it is left out. When it does, omitting the
   optional module leaves a dangling foreign key and ``migrate`` dies building
   the migration graph, before a single table is created.
2. **Every real cross-module dependency must be declared in ``requires``.** The
   ``requires`` tuples are what tell an operator — and the droppability harness —
   that dropping X validly takes Y with it. An undeclared edge is a dependency
   nobody can see until it breaks a deployment.

``tests/test_composition_rule.py`` enforces both. It derives the real edge set
from Django's live app registry and the migration graph, never from grep — grep
has already missed a reverse accessor and a multi-line field declaration in this
codebase. That test lives in ``tests/`` rather than here precisely
because it needs the live registry, which this file must never touch.

Ten pre-existing relationships are tolerated only as the written, reasoned
records in ``SCHEMA_EXCEPTIONS`` below. Every one points into an optional module
that is schema-resident, so its tables stay when a site leaves it out. Six start
in a module every site runs (measurements, standards, geography): the shape rule
1 forbids, tolerated because the target keeps its tables. The other four join
two optional modules: three start in parcels or accounting, which are
schema-resident, and one in drinking, which is not. Only rule 2 applies to
those four, and two of them (parcels to accounting) are declared in
``requires`` as well. The tripwire fails on an eleventh, and equally on an
exception record that has outlived the code it excused, so the allowlist can
never quietly become fiction.

Two independent axes
--------------------

A module's ``required`` flag and its ``schema_resident`` flag answer different
questions, and a module can be either, both, or neither:

* ``required`` — can an operator leave this out of ``OPENH2O_MODULES`` at all?
* ``schema_resident`` — when it IS left out, do its tables still exist?

``schema_resident=True`` means "when disabled, stay installed model-only": the
app remains in ``INSTALLED_APPS``, its migrations run and its tables sit empty,
but it contributes no URLs, no nav, no seed commands and no pages. Everything an
operator can see is gone; only the schema stays. This is the class
``measurements`` and ``standards`` have always belonged to informally, now said
out loud. It is a live mechanism: ``wells``, ``datasync``, ``parcels`` and
``accounting`` are optional AND schema-resident at the same time, which is the
combination the tier exists for. True
removal (tables gone too) would first need each schema exception into the
module turned around.

The standard set today: ``core`` and ``geography``, plus the invisible
vocabularies ``measurements`` and ``standards``. **Every water domain is a
choice.** ``parcels`` and ``accounting`` are optional as an
inseparable PAIR: ``accounting.requires`` names ``parcels`` and
``parcels.requires`` names ``accounting``, so turning either off
turns both off and the one-sided configuration is refused at boot. The reason:
``parcels/views.py`` builds the Use Areas detail page out
of Accounting, so the unpaired shape would ship a page with its content removed.

They stay schema-resident rather than being removed because the arrows point the
wrong way: ``geography.ParcelZone.parcel`` reaches into ``parcels`` from a module
everybody gets, and two ``ParcelLedger`` columns reach into ``accounting``. All
three are ``SCHEMA_EXCEPTIONS`` records that price what turning them around would
cost.

**Switching this pair off takes five more sections with it** —  ``wells``,
``datasync``, ``surface``, ``recharge`` and ``reporting`` each declare that they
need one of the two. What is left is a login, a map and Drinking Water, and that
is not a broken install: it is the drinking-water utility flavor.

**A module need not be decoupled from module-scope imports to be optional.**
Demoted model-only, the app stays in ``INSTALLED_APPS`` and every such import
keeps resolving: ``manage.py check`` is clean with ``wells`` and ``datasync``
switched off, and equally clean with the whole seven-module
``parcels``/``accounting`` closure switched off, in both cases without moving
any import. What breaks under demotion is what the operator can SEE: routes,
nav, seeds, counts and words. A clean ``manage.py check`` proves nothing here;
``make test-droppable`` is the only thing that looks.

**And know what even that cannot see: it renders against an EMPTY database.**
A reduced module set pointed at a copy of the real demo data can fail where the
empty-database run passes: a surviving CalWATRS filing can reach
``reporting.views`` code that imports from ``surface``, which is why those
imports are local and guarded. A green run means a reduced deployment works for
a brand-new agency with no data. The realistic case is an agency that has been
USING the platform and then switches a module off, where old rows reach code
paths whose module is gone, and nothing in the harness exercises it.

Droppable today: ``reporting``, ``health``, ``setup``, ``infrastructure``,
``feedback``, ``drinking``, ``recharge``, ``surface`` (removed outright, tables
included), ``wells`` and ``datasync`` (schema-resident), and ``parcels`` and
``accounting`` (schema-resident, as a pair). The four schema-resident ones are
the distinction the two-tier semantic exists for: switched off but
schema-resident, because backwards arrows (``SCHEMA_EXCEPTIONS``) point into
them.

**Keep these paragraphs current.** A stale docstring here does not throw; it just
gets believed.
"""

from dataclasses import dataclass, replace
from typing import Optional

from django.core.exceptions import ImproperlyConfigured

# -- Nav sections ------------------------------------------------------------
# Display order of the sidebar's section headings, grouped by what the records
# are about. `settings` is never drawn in the sidebar: its entries are the rows
# of the Settings page (`settings_entries_for`), opened from the top bar. An
# entry's own `visibility` is an additional predicate applied inside its
# section.

SECTION_OVERVIEW = "overview"
SECTION_WATER_ACCOUNTING = "water_accounting"
SECTION_SOURCES_MONITORING = "sources_monitoring"
SECTION_DRINKING_WATER = "drinking_water"
SECTION_REPORTING = "reporting"
SECTION_SETTINGS = "settings"
SECTION_HELP = "help"

# Per-entry visibility predicates.
VISIBILITY_ALWAYS = "always"  # no extra predicate
VISIBILITY_AGENCY_ADMIN = "agency_admin"  # {% if user_is_admin %}
VISIBILITY_SETUP_GATE = "setup_gate"  # {% if not access_enforced or user_is_admin %}

VALID_VISIBILITIES = frozenset(
    {
        VISIBILITY_ALWAYS,
        VISIBILITY_AGENCY_ADMIN,
        VISIBILITY_SETUP_GATE,
    }
)


@dataclass(frozen=True)
class NavSection:
    """A section heading plus the entries resolved into it.

    `in_sidebar` is False for the settings section, which the sidebar never
    draws. `collapsible` marks a group the sidebar draws as a `<details>`
    block the reader can open and close.
    """

    key: str
    label: str
    in_sidebar: bool = True
    collapsible: bool = False
    entries: tuple = ()

    def with_entries(self, entries) -> "NavSection":
        return replace(self, entries=tuple(entries))


# Ordered. `overview` deliberately carries an empty label: it renders with no
# section heading.
NAV_SECTIONS: tuple = (
    NavSection(SECTION_OVERVIEW, ""),
    NavSection(SECTION_WATER_ACCOUNTING, "Water accounting"),
    NavSection(SECTION_SOURCES_MONITORING, "Sources and monitoring"),
    NavSection(SECTION_DRINKING_WATER, "Drinking water", collapsible=True),
    NavSection(SECTION_REPORTING, "Reporting"),
    NavSection(SECTION_SETTINGS, "Settings", in_sidebar=False),
    NavSection(SECTION_HELP, "Help"),
)

VALID_SECTIONS = frozenset(s.key for s in NAV_SECTIONS)


@dataclass(frozen=True)
class NavEntry:
    """One sidebar link contributed by a module.

    `active_match` / `active_excludes` reproduce today's path-substring active
    state. An exclude is needed whenever a section landing page's prefix is also
    a prefix of its own sub-pages: Surface Diversions matches ``/surface/`` but
    must NOT light up on ``/surface/rights``, which is its own entry.

    **`active_excludes` is a tuple, not a single string.** The Water Systems
    entry needs several: ``/drinking/`` is a prefix of both ``/drinking/results/``
    and ``/drinking/sampling-points/``, and there is no single substring that
    covers both. A one-element tuple is exactly as expressive as a lone string.

    `icon` is a short stable key that `_nav_icon.html` maps to an icon partial.

    `writes` marks an entry that opens a write flow; the sidebar hides it from
    a read-only (viewer) account.

    `starts_group` draws a hairline rule ABOVE this entry, splitting a section
    into visual blocks. It is a property of the ENTRY, so the rule belongs to
    the module that owns the entry and disappears with it; the sidebar
    suppresses it on the first entry of a section. No entry sets it today.

    `section_without` is a pair ``(module_name, section_key)``: when that
    module is not enabled, the entry belongs to that section instead of
    `section`. Zones belongs to Water accounting, and to the unlabelled top
    block on a site that does not run it.

    `needs` names modules besides the owner that the entry is useless without;
    the entry is left out when any of them is not enabled. Reporting Settings
    holds the GEARS correspondence ID, and only a site with wells makes a GEARS
    file.
    """

    url_name: str
    label: str
    icon: str
    section: str
    order: int
    active_match: str
    active_excludes: tuple = ()
    visibility: str = VISIBILITY_ALWAYS
    starts_group: bool = False
    #: Further path prefixes this entry owns besides `active_match`.
    #: A page with no entry of its own names the entry it is reached from here,
    #: so it lights that one: the calculation receipt lights Dashboard, the
    #: monitoring page lights Monitoring Stations.
    also_matches: tuple = ()
    writes: bool = False
    section_without: tuple = ()
    needs: tuple = ()

    def owned_prefix_length(self, path: str) -> int:
        """Length of the longest prefix of `path` this entry owns, or -1.

        The lighting rule: an entry owns its `active_match` and
        every `also_matches` prefix, except where one of its `active_excludes`
        is a prefix of the path. `"/"` is owned exactly, never as a prefix of
        everything. `lit_entry` picks the entry with the longest owned prefix.
        """
        if any(path.startswith(exclude) for exclude in self.active_excludes):
            return -1
        best = -1
        for prefix in (self.active_match, *self.also_matches):
            if prefix == "/":
                if path == "/":
                    best = max(best, 1)
            elif path.startswith(prefix):
                best = max(best, len(prefix))
        return best

    def is_active(self, path: str) -> bool:
        """Whether this entry should render as the active link for `path`.

        Pure string work on purpose — no request object, no reverse(), nothing
        that would drag Django's app registry into a module imported from
        settings. `core/templatetags/nav.py` is the thin filter that lets a
        template ask this question.
        """
        if self.active_match not in path:
            return False
        return not any(exclude in path for exclude in self.active_excludes)


def lit_entry(path: str, entries) -> Optional[NavEntry]:
    """The ONE sidebar entry a page at `path` lights, or None.

    The entry owning the longest prefix of `path` wins (see
    `NavEntry.owned_prefix_length`), so `/map/zones/4/` lights Zones and not
    Map, and `/surface/rights/` lights Water Rights and not Surface
    Diversions. The result does not depend on the order of `entries`: two
    entries owning the same prefix are a registry fault
    (`tests/test_sidebar_lighting.py` holds the registry to none), and the
    url_name breaks such a tie only so that the answer is stable.
    """
    best, best_key = None, None
    for entry in entries:
        length = entry.owned_prefix_length(path)
        if length < 0:
            continue
        key = (length, entry.url_name)
        if best_key is None or key > best_key:
            best, best_key = entry, key
    return best


@dataclass(frozen=True)
class ModuleSpec:
    """One domain a deployment can switch on or off.

    `url_prefix` and `url_module` are both None for model-only apps (today:
    `measurements` and `standards`, which are vocabulary tables other modules FK
    into and own no views).
    """

    name: str
    label: str
    apps: tuple
    url_prefix: Optional[str] = None
    url_module: Optional[str] = None
    url_order: int = 0
    nav: tuple = ()
    #: Template partial paths this module contributes to the overview dashboard,
    #: e.g. ``("drinking/partials/_dashboard_card.html",)``. Empty for every
    #: module except the drinking-water module; see `dashboard_cards_for` for why
    #: that is the right answer and not an omission.
    dashboard_cards: tuple = ()
    seed_commands: tuple = ()
    required: bool = False
    #: Why this module cannot be disabled. Surfaced verbatim in the startup
    #: error, so an operator is told the actual reason rather than left to
    #: reverse-engineer it.
    required_reason: str = ""
    requires: tuple = ()
    #: Stay installed model-only when disabled. A schema-resident module that is
    #: NOT in ``OPENH2O_MODULES`` keeps its apps in ``INSTALLED_APPS`` — its
    #: migrations run and its tables exist and sit empty — while contributing no
    #: URLs, no nav entries, no seed commands and no pages. Everything the
    #: operator can see is gone; only the schema stays.
    #:
    #: **Independent of ``required``.** ``measurements`` and ``standards`` are
    #: both: standard (nobody may omit them) AND schema-resident, so the flag
    #: does no work on either. It starts doing work when a module is optional
    #: and schema-resident at the same time, as ``wells``, ``datasync``,
    #: ``parcels`` and ``accounting`` are. The composition path below is live, and
    #: ``make test-droppable`` exercises it in the ``without-wells`` and
    #: ``without-datasync`` cases.
    schema_resident: bool = False
    #: Switched on when ``OPENH2O_MODULES`` is unset. False leaves the module
    #: out of a default deployment; a site still runs it by naming it in
    #: ``OPENH2O_MODULES`` (or ``OPENH2O_MODULES=all``). Only ``reporting`` is
    #: off by default (the filing pages read as a working path to the state,
    #: which OpenH2O is not).
    on_by_default: bool = True


@dataclass(frozen=True)
class SchemaException:
    """One tolerated violation of rule 1, with its reasoning and its price.

    A record here says: *this* module holds *this* database reference into a
    module that is supposed to be optional, we know, here is why we are living
    with it, and here is what turning the arrow around would actually cost.

    It is not a comment. ``tests/test_composition_rule.py`` matches every record
    against the live relation graph, so a record that stops describing real code
    fails the build rather than sitting there as folklore — and an arrow with no
    record fails it too.
    """

    #: Registry module that holds the reference.
    holder: str
    #: Model class name inside that module.
    model: str
    #: Field name on that model.
    field: str
    #: Registry module the reference points at.
    target: str
    #: ``app/models.py:LINE`` of the field declaration. Verified against the live
    #: tree by the tripwire, so it cannot rot into a wrong number quietly.
    where: str
    #: Why this is tolerated, in product terms.
    why: str
    #: What turning the arrow around would actually take.
    reversing_it: str


# -- The registry ------------------------------------------------------------
# Ordered by app order. The concatenated `apps` values MUST reproduce today's
# 15-entry local block of INSTALLED_APPS exactly — tests/test_modules.py asserts
# this against a literal.
#
# `seed_commands` records only the six commands that core's `seed_data` umbrella
# actually runs today. `standards` also ships `seed_observed_properties`, but it
# is deliberately NOT listed: it is not part of the umbrella seed, and listing it
# would change behavior the moment a consumer composes `seed_data` from the
# registry. This plan changes no seeding behavior.

MODULE_REGISTRY: dict = {
    "core": ModuleSpec(
        name="core",
        label="Core",
        apps=("core",),
        url_prefix="users/",
        url_module="core.urls",
        url_order=120,
        nav=(
            # No sidebar entry: /changes/ is reachable from the Users page only. See
            # templates/core/users_list.html.
            NavEntry(
                url_name="core:users_list",
                label="Users",
                icon="users",
                section=SECTION_SETTINGS,
                order=30,
                active_match="/users/",
                visibility=VISIBILITY_AGENCY_ADMIN,
            ),
        ),
        # AUTH_USER_MODEL = 'core.User'. Disabling core is not a configuration,
        # it is a broken install.
        required=True,
        required_reason=(
            "core owns AUTH_USER_MODEL; disabling it is a broken install, not a configuration"
        ),
    ),
    "geography": ModuleSpec(
        name="geography",
        label="Geography",
        apps=("geography",),
        url_prefix="map/",
        url_module="geography.urls",
        url_order=60,
        nav=(
            NavEntry(
                url_name="geography:map",
                label="Map",
                icon="map",
                section=SECTION_OVERVIEW,
                order=30,
                active_match="/map/",
                # An OpenET field's own page is reached from the Map page's crop ET layer.
                also_matches=("/datasync/openet-fields/",),
            ),
            NavEntry(
                url_name="geography:zone_list",
                label="Zones",
                icon="zone",
                section=SECTION_WATER_ACCOUNTING,
                order=40,
                active_match="/map/zones",
                visibility=VISIBILITY_ALWAYS,
                section_without=("accounting", SECTION_OVERVIEW),
            ),
        ),
        # Owns the boundary/zone spine every spatial model and the map lean on.
        required=True,
        required_reason=(
            "geography owns the boundary/zone spine the map and every spatial model lean on"
        ),
    ),
    "parcels": ModuleSpec(
        name="parcels",
        label="Use Areas",
        apps=("parcels",),
        url_prefix="parcels/",
        url_module="parcels.urls",
        url_order=20,
        nav=(
            NavEntry(
                url_name="parcels:list",
                label="Use Areas",
                icon="parcel",
                section=SECTION_WATER_ACCOUNTING,
                order=30,
                active_match="/parcels/",
            ),
        ),
        # `core` for ParcelLedger.created_by.
        #
        # `accounting` is declared here on purpose.
        # A requires-edge from a module nobody may omit would pin its target on
        # forever, but `parcels` is optional, so the edge pins nothing: it makes
        # the pair inseparable. `accounting.requires` names `parcels`; this
        # completes the cycle, so turning either off turns both off and the
        # one-sided configuration is refused at boot.
        #
        # The reason is that `parcels/views.py`
        # builds the Use Areas detail page out of Accounting (water balance,
        # recent ledger, resolved reporting period). Shipping `parcels` without
        # `accounting` would ship a page with its content removed.
        #
        # The two ParcelLedger arrows into `accounting` keep their
        # SCHEMA_EXCEPTIONS records. Those document the schema shape; `requires`
        # documents the operator contract. They are different claims about the
        # same code and neither substitutes for the other.
        requires=("core", "geography", "accounting"),
        # Optional but schema-resident (demoted model-only, not removed), like
        # `wells` and `datasync`. Module-scope imports are not the barrier: a
        # schema-resident module stays in INSTALLED_APPS and every one of those
        # imports keeps resolving. `manage.py check` is clean with the whole
        # seven-module closure omitted.
        #
        # What actually pinned `parcels` is the other direction, and it is the
        # one arrow that cannot be turned around cheaply:
        # `geography.ParcelZone.parcel` reaches in from a module EVERYBODY gets
        # (SCHEMA_EXCEPTIONS records it, and prices the fix at moving the
        # ParcelZone model itself into `parcels`). Its tables therefore stay in
        # every configuration so that reference cannot dangle; everything the
        # operator can see goes.
        required=False,
        schema_resident=True,
    ),
    "wells": ModuleSpec(
        name="wells",
        label="Wells",
        apps=("wells",),
        url_prefix="wells/",
        url_module="wells.urls",
        url_order=30,
        nav=(
            NavEntry(
                url_name="wells:list",
                label="Wells",
                icon="well",
                section=SECTION_SOURCES_MONITORING,
                order=10,
                active_match="/wells/",
            ),
        ),
        seed_commands=("seed_well_types",),
        # `parcels` for WellIrrigatedParcel.parcel, `measurements` for
        # WellMeter.meter — both measured, and both were once undeclared.
        requires=("geography", "parcels", "measurements"),
        # Optional but schema-resident (demoted model-only, not removed).
        # Module-scope imports are not the barrier: `manage.py check` is clean
        # with `wells` demoted, because a schema-resident module stays in
        # INSTALLED_APPS. What pins it is the other direction:
        # SCHEMA_EXCEPTIONS records point INTO `wells`
        # (measurements.Sensor.well, measurements.WaterMeasurement.well,
        # standards.Datastream.well, drinking.SystemFacility.well). Its tables therefore stay in every configuration so those
        # references cannot dangle; everything the operator can see goes.
        required=False,
        schema_resident=True,
    ),
    "measurements": ModuleSpec(
        name="measurements",
        label="Measurements",
        apps=("measurements",),
        # Model-only: no views, no nav.
        # `standards` for the three observed_property FKs, `core` for the two
        # user stamps. The arrows into `wells` and `parcels` are
        # SCHEMA_EXCEPTIONS, not requires — see the module docstring.
        requires=("core", "standards"),
        required=True,
        required_reason=(
            "measurements is a vocabulary table other modules FK into"
        ),
        schema_resident=True,
    ),
    "standards": ModuleSpec(
        name="standards",
        label="Standards",
        apps=("standards",),
        # Model-only: the observed-property vocabulary other modules FK into.
        # `measurements` for Datastream.sensor. That makes standards and
        # measurements mutually requiring, which is honest — they genuinely
        # reference each other, both are standard AND schema-resident, so
        # neither can ever be the one that is missing. Any code walking
        # `requires` transitively must therefore carry a visited set.
        requires=("measurements",),
        required=True,
        required_reason=(
            "standards is the observed-property vocabulary other modules FK into"
        ),
        schema_resident=True,
    ),
    "accounting": ModuleSpec(
        name="accounting",
        label="Accounting",
        apps=("accounting",),
        url_prefix="accounting/",
        url_module="accounting.urls",
        url_order=10,
        nav=(
            NavEntry(
                url_name="accounting:dashboard",
                label="Dashboard",
                icon="grid",
                section=SECTION_OVERVIEW,
                order=20,
                active_match="/accounting/dashboard",
                # The calculation receipt is reached from the
                # dashboard's figures and has no entry of its own.
                also_matches=("/accounting/calculation-run/",),
            ),
            NavEntry(
                url_name="accounting:ledger_list",
                label="Use Ledger",
                icon="ledger",
                section=SECTION_WATER_ACCOUNTING,
                order=10,
                active_match="/accounting/ledger",
            ),
            NavEntry(
                url_name="accounting:accounts_list",
                label="Accounts",
                icon="account",
                section=SECTION_WATER_ACCOUNTING,
                order=20,
                active_match="/accounting/accounts",
                visibility=VISIBILITY_ALWAYS,
            ),
            NavEntry(
                url_name="accounting:periods_list",
                label="Water Years",
                icon="calendar",
                section=SECTION_WATER_ACCOUNTING,
                order=60,
                active_match="/accounting/reporting-periods",
                visibility=VISIBILITY_ALWAYS,
            ),
            NavEntry(
                url_name="accounting:allocations_list",
                label="Allocations",
                icon="allocation",
                section=SECTION_WATER_ACCOUNTING,
                order=50,
                active_match="/accounting/allocations",
                visibility=VISIBILITY_ALWAYS,
            ),
            NavEntry(
                url_name="accounting:methodology_settings",
                label="Methodology Settings",
                icon="methodology",
                section=SECTION_SETTINGS,
                order=10,
                active_match="/accounting/methodology",
                visibility=VISIBILITY_AGENCY_ADMIN,
            ),
            NavEntry(
                url_name="accounting:delivery_settings",
                label="Delivery Settings",
                icon="delivery",
                section=SECTION_SETTINGS,
                order=20,
                active_match="/accounting/delivery-settings",
                visibility=VISIBILITY_AGENCY_ADMIN,
            ),
        ),
        seed_commands=("seed_water_types",),
        # `geography` for the two AllocationPlan/AllocationCarryover zone FKs,
        # `core` for ReportingPeriod.finalized_by.
        requires=("core", "geography", "parcels"),
        # Optional but schema-resident (demoted model-only), inseparably with
        # `parcels` — see that module's `requires` for the cycle and the reason
        # for it. Module-scope imports are not the barrier here either.
        #
        # What keeps it schema-resident: two SCHEMA_EXCEPTIONS records point
        # INTO it from `parcels` (ParcelLedger.water_type and
        # ParcelLedger.reporting_period), and `parcels` is itself schema-resident
        # — so its tables exist in every configuration and those columns would
        # dangle if `accounting`'s did not.
        required=False,
        schema_resident=True,
    ),
    "surface": ModuleSpec(
        name="surface",
        label="Surface Water",
        apps=("surface",),
        url_prefix="surface/",
        url_module="surface.urls",
        url_order=40,
        nav=(
            NavEntry(
                url_name="surface:pod_list",
                label="Surface Diversions",
                icon="diversion",
                section=SECTION_SOURCES_MONITORING,
                order=20,
                active_match="/surface/",
                # Must not light up on the Water Rights pages, which live
                # under the same prefix and own their own entry.
                active_excludes=("/surface/rights",),
            ),
            NavEntry(
                url_name="surface:water_rights_list",
                label="Water Rights",
                icon="water-right",
                section=SECTION_SOURCES_MONITORING,
                order=30,
                active_match="/surface/rights",
                visibility=VISIBILITY_ALWAYS,
            ),
        ),
        seed_commands=("seed_water_right_types",),
        # `accounting` for the two reporting_period FKs, `geography` for
        # PointOfDiversion.source_flowline, `core` for DiversionRecord.voided_by.
        requires=("core", "geography", "parcels", "accounting"),
        # Every cross-app `surface.models`
        # import runs at function scope, the kept templates that reach into
        # it are guarded, `seed_water_right_types` is module-gated, and
        # `make test-droppable` covers it. `surface` is TRULY removable — no
        # SCHEMA_EXCEPTIONS record targets it — so `schema_resident` stays at its
        # default False and its tables actually go, rather than merely hiding.
        # Dropping it validly drags `recharge` out too; see `recharge.requires`.
        required=False,
    ),
    "recharge": ModuleSpec(
        name="recharge",
        label="Recharge",
        apps=("recharge",),
        url_prefix="recharge/",
        url_module="recharge.urls",
        url_order=50,
        nav=(
            NavEntry(
                url_name="recharge:list",
                # One name for the record, the one the detail page,
                # the counts, the map card and the popup already use.
                label="Recharge Sites",
                icon="recharge",
                section=SECTION_SOURCES_MONITORING,
                order=40,
                active_match="/recharge/",
                active_excludes=("/recharge/flood/",),
            ),
            NavEntry(
                url_name="recharge:flood_list",
                label="Flood Diversions",
                icon="flood",
                section=SECTION_SOURCES_MONITORING,
                order=41,
                active_match="/recharge/flood/",
            ),
        ),
        # `surface` for RechargeSitePOD.point_of_diversion, `accounting` for
        # RechargeEvent.water_type, `geography` for RechargeSite.zone, `core`
        # for the voided_by of RechargeEvent and RechargeMeasurement. The
        # `surface` entry is the load-bearing one: it is what makes dropping
        # `surface` validly drag `recharge` out with it, and the droppability
        # harness computes that closure from exactly this tuple.
        requires=("core", "geography", "parcels", "accounting", "surface"),
        # Every cross-app `recharge.models`
        # import runs at function scope, the templates that reach into it are
        # guarded, and `make test-droppable` covers it.
        required=False,
    ),
    "datasync": ModuleSpec(
        name="datasync",
        label="Data Sync",
        apps=("datasync",),
        url_prefix="datasync/",
        url_module="datasync.urls",
        url_order=70,
        nav=(
            NavEntry(
                url_name="datasync:station_list",
                label="Monitoring Stations",
                icon="station",
                section=SECTION_SOURCES_MONITORING,
                order=50,
                active_match="/datasync/stations",
                # The station-health page is the stations' own.
                also_matches=("/datasync/monitoring/",),
            ),
        ),
        seed_commands=("seed_data_sources",),
        # `parcels` for OpenETCache.parcel, `core` for TypedReading.typed_by,
        # `accounting` for the upgrade that records each month's crop ET from
        # the depth its last calculation used (a migration that reads its runs).
        # No change in practice: `parcels` already brings `accounting` with it.
        requires=("core", "geography", "parcels", "accounting"),
        # Optional but schema-resident (demoted model-only), same shape as
        # `wells` above. Demotion keeps the app installed, so module-scope
        # imports never break. The
        # real pin is `standards.Datastream.monitored_station`, a
        # SCHEMA_EXCEPTIONS record pointing into it from a module every
        # deployment carries — so the tables stay and the routes, nav, seeds and
        # pages go.
        required=False,
        schema_resident=True,
    ),
    "reporting": ModuleSpec(
        name="reporting",
        label="Reporting",
        apps=("reporting",),
        url_prefix="reporting/",
        url_module="reporting.urls",
        url_order=80,
        nav=(
            NavEntry(
                url_name="reporting:report_list",
                label="Reports",
                icon="report",
                section=SECTION_REPORTING,
                order=10,
                active_match="/reporting/",
            ),
            NavEntry(
                url_name="reporting:reporting_settings",
                label="Reporting Settings",
                icon="filing",
                section=SECTION_SETTINGS,
                order=25,
                active_match="/reporting/settings/",
                visibility=VISIBILITY_AGENCY_ADMIN,
                needs=("wells",),
            ),
        ),
        seed_commands=("seed_report_templates",),
        # `core` for ReportSubmission.certified_by, `geography` for
        # ReportingProfile.boundary.
        requires=("core", "geography", "accounting"),
        # Off unless a site names it. With it off the sidebar shows Reports
        # greyed out as "Under development" (templates/partials/_sidebar.html).
        on_by_default=False,
    ),
    "health": ModuleSpec(
        name="health",
        label="Site Health",
        apps=("health",),
        url_prefix="health/",
        url_module="health.urls",
        url_order=90,
        nav=(
            NavEntry(
                url_name="health:dashboard",
                label="Site Health",
                icon="health",
                section=SECTION_SETTINGS,
                order=40,
                active_match="/health/",
                visibility=VISIBILITY_ALWAYS,
            ),
        ),
    ),
    "setup": ModuleSpec(
        name="setup",
        label="Setup",
        apps=("setup",),
        url_prefix="setup/",
        url_module="setup.urls",
        url_order=100,
        nav=(
            NavEntry(
                url_name="setup:wizard",
                label="Setup Wizard",
                icon="setup",
                section=SECTION_SETTINGS,
                order=50,
                active_match="/setup/",
                visibility=VISIBILITY_SETUP_GATE,
                writes=True,
            ),
        ),
        requires=("geography",),
    ),
    "infrastructure": ModuleSpec(
        name="infrastructure",
        label="Infrastructure",
        apps=("infrastructure",),
        url_prefix="infrastructure/",
        url_module="infrastructure.urls",
        url_order=110,
    ),
    "feedback": ModuleSpec(
        name="feedback",
        label="Feedback",
        apps=("feedback",),
        url_prefix="feedback/",
        url_module="feedback.urls",
        url_order=130,
        # Widget-driven; reached from the docked bar, not the sidebar.
        # `core` for Feedback.user.
        requires=("core",),
    ),
    "drinking": ModuleSpec(
        name="drinking",
        label="Drinking Water",
        apps=("drinking",),
        # Registered last in app order deliberately — a new domain must not
        # displace an existing app on a duplicate template or static path.
        url_prefix="drinking/",
        url_module="drinking.urls",
        # 140: the next free value after feedback's 130, spaced by 10.
        url_order=140,
        nav=(
            NavEntry(
                url_name="drinking:overview",
                label="Water Systems",
                icon="drinking",
                section=SECTION_DRINKING_WATER,
                order=10,
                active_match="/drinking/",
                # `/drinking/` is a prefix of every sub-page, each of which
                # owns its own entry below. Adding a sub-route without adding
                # its exclusion leaves Water Systems lit while the reader is
                # somewhere else. The facilities exclusion also moves the
                # facility DETAIL page's highlight to Facilities. The
                # onboarding and import pages have no entry of their own and
                # light Water Systems.
                active_excludes=(
                    "/drinking/facilities",
                    "/drinking/sampling-points",
                    "/drinking/results",
                    "/drinking/production",
                    "/drinking/schedule",
                ),
            ),
            NavEntry(
                url_name="drinking:facilities",
                label="Facilities",
                # Its own glyph, not a reuse. The plan called for `grid`, but
                # `accounting:dashboard` already owns that key and
                # `test_icon_keys_are_unique` holds one glyph to one
                # destination. `well` is another module's identity, so a
                # facility icon was drawn: two tanks on a ground line.
                icon="facility",
                section=SECTION_DRINKING_WATER,
                # 75: between overview's 70 and sampling points' 80.
                order=20,
                active_match="/drinking/facilities",
            ),
            NavEntry(
                url_name="drinking:sampling_points",
                label="Sampling Points",
                icon="sampling-point",
                section=SECTION_DRINKING_WATER,
                order=30,
                active_match="/drinking/sampling-points",
            ),
            NavEntry(
                url_name="drinking:results",
                label="Sample Results",
                icon="sample-result",
                section=SECTION_DRINKING_WATER,
                order=40,
                active_match="/drinking/results",
            ),
            NavEntry(
                url_name="drinking:production",
                label="Production",
                # Its own glyph, not a reuse -- `test_icon_keys_are_unique`
                # holds one to one. A simple axis-and-line chart: a month-by-
                # month figure is the whole point of the page it opens.
                icon="production",
                section=SECTION_DRINKING_WATER,
                # 95: between Sample Results (90) and Add a water system (100).
                order=50,
                active_match="/drinking/production",
            ),
            NavEntry(
                url_name="drinking:schedule",
                label="Schedule",
                # Its own glyph (`test_icon_keys_are_unique`): a clipboard
                # with one ticked line, the operator's checklist.
                icon="schedule",
                section=SECTION_DRINKING_WATER,
                # 97: after Production (95), before Add a water system (100).
                order=60,
                active_match="/drinking/schedule",
            ),
        ),
        # The first module to ship a dashboard card. It renders only when a
        # WaterSystem exists, so a deployment that carries the module but has
        # not started using it still sees the dashboard without the card.
        dashboard_cards=("drinking/partials/_dashboard_card.html",),
        seed_commands=("seed_drinking",),
        # `wells` is not required: no agency type is assumed in either
        # direction. A district can buy every drop wholesale and still have a
        # drinking-water system to track, so the module must not force a
        # groundwater section on. `drinking.SystemFacility.well` and its
        # matching migration dependency are a SCHEMA_EXCEPTIONS record instead,
        # which is legal because `wells` is schema-resident and therefore keeps
        # its tables in every valid configuration.
        #
        # This is also what keeps `drop_closure('wells')` from returning
        # `{wells, drinking}`: were the edge declared here, dropping Wells
        # would drag Drinking Water out with it. `core` is for the voided_by of
        # SampleResult and SystemProduction; core is never dropped.
        requires=("core", "standards"),
        # Droppable by construction: nothing outside `drinking/` imports it at
        # module scope.
        required=False,
    ),
}

#: Every module name, in app order. What ``OPENH2O_MODULES=all`` runs, and what
#: the test suite runs (Makefile ``test``, .github/workflows/tests.yml).
ALL_MODULE_NAMES: tuple = tuple(MODULE_REGISTRY.keys())

#: The default value of ``OPENH2O_MODULES``: every module except those marked
#: ``on_by_default=False`` (today only ``reporting``).
DEFAULT_MODULE_NAMES: tuple = tuple(
    name for name, spec in MODULE_REGISTRY.items() if spec.on_by_default
)


def module_names_from_env(raw: str) -> list:
    """The module list an ``OPENH2O_MODULES`` value asks for, before validation.

    Blank means ``DEFAULT_MODULE_NAMES``; ``all`` (any case) means every module;
    anything else is a comma-separated list, validated afterwards by
    ``enabled_module_names``.
    """
    raw = (raw or "").strip()
    if raw.lower() == "all":
        return list(ALL_MODULE_NAMES)
    return [m.strip() for m in raw.split(",") if m.strip()] or list(DEFAULT_MODULE_NAMES)

#: Modules that cannot be switched off — some structurally, some because they
#: are not yet decoupled. See the module docstring for the distinction.
REQUIRED_MODULE_NAMES: tuple = tuple(
    name for name, spec in MODULE_REGISTRY.items() if spec.required
)

#: Modules a deployment can genuinely omit today. This is the honest promise of
#: OPENH2O_MODULES, and tests/test_modules.py pins it.
OPTIONAL_MODULE_NAMES: tuple = tuple(
    name for name, spec in MODULE_REGISTRY.items() if not spec.required
)

#: Modules whose tables exist whether or not the module is switched on.
SCHEMA_RESIDENT_MODULE_NAMES: tuple = tuple(
    name for name, spec in MODULE_REGISTRY.items() if spec.schema_resident
)

#: Modules whose schema is present in EVERY valid configuration — either because
#: nobody may omit them, or because omitting them leaves the tables behind. A
#: reference into one of these can never dangle, which is what makes it a legal
#: target for a ``SchemaException``.
SCHEMA_PRESENT_MODULE_NAMES: tuple = tuple(
    name
    for name, spec in MODULE_REGISTRY.items()
    if spec.required or spec.schema_resident
)


# -- The tolerated backwards arrows ------------------------------------------
# Ten relationships are tolerated. Six run the wrong way: a module a deployment
# always gets holds a database reference into a module that is meant to be
# optional. The other four join two optional modules, where a missing
# `requires` entry is the only thing wrong; two of the four are declared and
# two are not. Every one was added by someone doing something reasonable, with
# no rule to stop them — which is the whole reason the rules in the module
# docstring now exist.
#
# They are not being turned around. Each record says why, and prices the
# reversal so a future decision is made on numbers rather than vibes. The
# mechanism that makes them survivable is schema-residency: the target keeps its
# tables in every configuration, so the reference cannot dangle. That is why the
# tripwire refuses an exception whose target is truly removable — such a record
# would be a contradiction wearing an excuse.
#
# `where` was re-verified against the live tree on 2026-07-21; its line numbers
# point at the field declaration itself, not at the quoted target below it.

SCHEMA_EXCEPTIONS: tuple = (
    SchemaException(
        holder="measurements",
        model="Sensor",
        field="well",
        target="wells",
        where="measurements/models.py:156",
        why=(
            "A sensor is physically installed in a well. Recording which one on "
            "the sensor is the natural place for it, and measurements is a "
            "vocabulary every deployment carries."
        ),
        reversing_it=(
            "Move the join to the optional side — a wells.WellSensor link table "
            "instead of measurements.Sensor.well — which costs a schema change "
            "plus a data migration over live staging and production rows."
        ),
    ),
    SchemaException(
        holder="measurements",
        model="WaterMeasurement",
        field="well",
        target="wells",
        where="measurements/models.py:229",
        why=(
            "A water measurement records where it was taken; for groundwater "
            "that is a well. Dropping the link would leave readings that cannot "
            "be attributed to anything."
        ),
        reversing_it=(
            "A wells.WellMeasurement link table plus a data migration over the "
            "largest table in the schema — the same shape as Sensor.well but on "
            "far more rows."
        ),
    ),
    SchemaException(
        holder="measurements",
        model="WaterMeasurement",
        field="parcel",
        target="parcels",
        where="measurements/models.py:226",
        why=(
            "The surface-water counterpart of the arrow above: a measurement "
            "taken on a use area rather than at a well."
        ),
        reversing_it=(
            "A parcels.ParcelMeasurement link table plus a data migration, on "
            "the same table as WaterMeasurement.well — so the two are one job, "
            "not two."
        ),
    ),
    SchemaException(
        holder="standards",
        model="Datastream",
        field="well",
        target="wells",
        where="standards/models.py:156",
        why=(
            "In the SensorThings mapping the platform adopted in v1.3, a "
            "Datastream names the Thing it observes. For a groundwater series "
            "that Thing is a well."
        ),
        reversing_it=(
            "A wells.WellDatastream link table, which also means the "
            "SensorThings serializer has to name the join in two places instead "
            "of following one field."
        ),
    ),
    SchemaException(
        holder="standards",
        model="Datastream",
        field="monitored_station",
        target="datasync",
        where="standards/models.py:165",
        why=(
            "The same Thing slot as the arrow above, for an external or surface "
            "telemetry series instead of a well. One of the two is populated "
            "per Datastream."
        ),
        reversing_it=(
            "A datasync.StationDatastream link table, with the same "
            "double-naming cost in the serializer — and it only makes sense "
            "done together with Datastream.well, not alone."
        ),
    ),
    SchemaException(
        holder="geography",
        model="ParcelZone",
        field="parcel",
        target="parcels",
        where="geography/models.py:149",
        why=(
            "ParcelZone is the use-area-to-zone join, and zoning is geography's "
            "job. geography is standard, so this arrow is what pins parcels "
            "into every deployment."
        ),
        reversing_it=(
            "Move the ParcelZone model itself into parcels — a table rename and "
            "an FK repoint on the spine every allocation calculation reads. "
            "This is the single arrow that pins parcels permanently; "
            "it is the reason 'any subset of the six' was "
            "never achievable."
        ),
    ),
    SchemaException(
        holder="parcels",
        model="ParcelLedger",
        field="water_type",
        target="accounting",
        where="parcels/models.py:126",
        why=(
            "A ledger row has to say which kind of water it moved, and that "
            "vocabulary belongs to accounting."
        ),
        reversing_it=(
            "Nothing on its own: parcels and accounting are migration-entangled "
            "in BOTH directions (parcels/0001 depends on accounting/0001_initial "
            "while accounting/0002 depends on parcels/0001), so neither arrow "
            "turns without moving models across both apps. The pair can only "
            "ever be demoted or enabled together."
        ),
    ),
    SchemaException(
        holder="drinking",
        model="SystemFacility",
        field="well",
        target="wells",
        where="drinking/models.py:358",
        why=(
            "A drinking-water facility very often IS a well — the same physical "
            "hole in the ground that the extraction ledger meters — so "
            "recording which one on the facility is the natural place for it. "
            "But a district can buy all of its water wholesale and own no wells "
            "at all, and it still has a system to sample and report on. The "
            "arrow has to be tolerated rather than declared, because declaring "
            "it in `requires` would force every drinking-water deployment to "
            "carry a groundwater section it may never use — which is exactly "
            "the single-agency-type assumption the platform is built to avoid."
        ),
        reversing_it=(
            "A wells.WellFacility link table plus a data migration over the "
            "existing SystemFacility rows, and the drinking overview's supply "
            "table would then have to join through it rather than follow one "
            "field. Same shape as measurements.Sensor.well, on far fewer rows — "
            "but it buys nothing while wells is schema-resident, because the "
            "reference cannot dangle."
        ),
    ),
    SchemaException(
        holder="parcels",
        model="ParcelLedger",
        field="reporting_period",
        target="accounting",
        where="parcels/models.py:131",
        why=(
            "A ledger row falls in a water year, and the water-year calendar "
            "belongs to accounting."
        ),
        reversing_it=(
            "Same entanglement as ParcelLedger.water_type above — the two are "
            "one job, and that job is a paired model move, not an FK edit."
        ),
    ),
    SchemaException(
        holder="accounting",
        model="WaterAccount",
        field="delivery_well",
        target="wells",
        where="accounting/models.py:161",
        why=(
            "An account delivered by groundwater names the well it draws "
            "from, and accounting is schema-resident so this arrow is safe: "
            "wells keeps its tables in every configuration. Declaring wells "
            "in accounting.requires instead would force every accounting "
            "deployment to carry the Wells module (shape 1 runs accounting "
            "and surface with no wells at all), which is exactly the "
            "single-agency-type assumption the platform is built to avoid; the same "
            "reasoning drinking.SystemFacility.well already stands on."
        ),
        reversing_it=(
            "A wells.WellDeliveryAccount link table plus a data migration "
            "over the existing WaterAccount.delivery_well values, and every "
            "reader of the field (the identity-card sentence, the account "
            "form) would join through it rather than follow one column. Same "
            "shape as drinking.SystemFacility.well, on far fewer rows."
        ),
    ),
)


# -- Validation --------------------------------------------------------------


def validate_module_names(names) -> tuple:
    """Validate a module-name list, returning it normalised to registry order.

    Fails closed, loudly, at import time. A silent fallback here would let a
    single typo quietly drop a whole domain from a production deployment — the
    operator would find out weeks later via a missing nav link, not at startup.
    """
    names = tuple(names)
    valid = ", ".join(ALL_MODULE_NAMES)

    seen = set()
    for name in names:
        if name not in MODULE_REGISTRY:
            raise ImproperlyConfigured(
                f"OPENH2O_MODULES names an unknown module {name!r}. "
                f"Valid modules are: {valid}."
            )
        if name in seen:
            raise ImproperlyConfigured(
                f"OPENH2O_MODULES lists module {name!r} more than once."
            )
        seen.add(name)

    for required in REQUIRED_MODULE_NAMES:
        if required not in seen:
            reason = MODULE_REGISTRY[required].required_reason
            because = f" ({reason})" if reason else ""
            raise ImproperlyConfigured(
                f"OPENH2O_MODULES omits required module {required!r}, which "
                f"cannot be disabled{because}. Modules that CAN be omitted: "
                f"{', '.join(OPTIONAL_MODULE_NAMES)}."
            )

    for name in names:
        for dependency in MODULE_REGISTRY[name].requires:
            if dependency not in seen:
                raise ImproperlyConfigured(
                    f"Module {name!r} requires module {dependency!r}, which is "
                    f"not in OPENH2O_MODULES. Valid modules are: {valid}."
                )

    # Normalise to registry order so callers never depend on the order an
    # operator happened to type into the env var.
    return tuple(n for n in ALL_MODULE_NAMES if n in seen)


# -- Resolvers ---------------------------------------------------------------
# All pure functions over a module list. `names=None` reads the live setting,
# which is correct at runtime but NOT during settings import — base.py passes
# its local list explicitly, because `settings.OPENH2O_MODULES` does not exist
# yet while base.py is still executing.


def _read_setting() -> tuple:
    from django.conf import settings

    return tuple(getattr(settings, "OPENH2O_MODULES", ALL_MODULE_NAMES))


def enabled_module_names(names=None) -> tuple:
    """Validated, registry-ordered module names."""
    return validate_module_names(_read_setting() if names is None else names)


def enabled_modules(names=None) -> tuple:
    """The ``ModuleSpec`` objects for the enabled modules, in registry order."""
    return tuple(MODULE_REGISTRY[n] for n in enabled_module_names(names))


def is_enabled(name: str, names=None) -> bool:
    return name in enabled_module_names(names)


def local_apps_for(modules) -> list:
    """The apps contributed by a given set of specs, in the order given.

    Takes specs rather than names, so it says nothing about schema-residency —
    ``installed_apps_for`` below is what settings actually calls.
    """
    apps: list = []
    for spec in modules:
        apps.extend(spec.apps)
    return apps


def installed_apps_for(names=None) -> list:
    """The local tail of ``INSTALLED_APPS`` for a module list, in app order.

    This is where the two tiers diverge, and it is the ONLY resolver where they
    do. A disabled schema-resident module still contributes its apps — that is
    what "stay installed model-only" means: migrations run, tables exist and sit
    empty. Every other resolver (``url_specs_for``, ``nav_sections_for``,
    ``dashboard_cards_for``, and anything reading ``spec.seed_commands``) is fed
    ``enabled_modules()``, which excludes it, so a disabled schema-resident
    module contributes no routes, no nav, no cards and no seeds.

    Registry order is preserved by iterating the registry rather than the caller's
    list, because app order is load-bearing: the first app wins for duplicate
    template and static-file paths.

    With every module enabled — the default deployment — this returns exactly what
    ``local_apps_for(enabled_modules())`` returns. ``tests/test_modules.py`` pins
    both against the same literal.
    """
    enabled = set(enabled_module_names(names))
    apps: list = []
    for name, spec in MODULE_REGISTRY.items():
        if name in enabled or spec.schema_resident:
            apps.extend(spec.apps)
    return apps


def url_specs_for(modules) -> list:
    """``(prefix, url_module)`` pairs in today's URL order.

    Model-only modules contribute nothing. A disabled module's routes are simply
    never registered, so its paths 404 for free — no catch-all, no "module
    disabled" page. A route that does not exist should not exist.
    """
    routed = [m for m in modules if m.url_prefix and m.url_module]
    routed.sort(key=lambda m: m.url_order)
    return [(m.url_prefix, m.url_module) for m in routed]


def dashboard_cards_for(modules) -> list:
    """Template partials the enabled modules contribute to the overview dashboard.

    Flat, in registry order, so the dashboard renders them with a plain
    ``{% include %}`` loop and never names a module.

    Empty when no enabled module contributes a card, and that is the correct
    answer rather than a gap: the overview's existing panels (the supply-vs-use rollup, the account
    table, the zone table) are accounting-domain summaries that belong to
    ``accounting``, not per-module tiles wearing a shared costume. Manufacturing
    a card for every module to make the list look populated would invent UI
    nobody asked for. The drinking-water module contributes the one genuine card.
    """
    cards: list = []
    for spec in modules:
        cards.extend(spec.dashboard_cards)
    return cards


#: The sidebar links that belong to no module: Home, and the Help section's
#: pages. `_sidebar.html` writes them out longhand (their icons and the
#: explainer gates live there); they are listed here only so that one
#: resolver, `lit_entry`, decides what lights on every page, never a
#: second matching mechanism in the template. `icon` is empty because the
#: template draws these icons inline.
FIXED_NAV_ENTRIES: tuple = (
    NavEntry(
        url_name="index", label="Home", icon="", section=SECTION_OVERVIEW,
        order=0, active_match="/",
    ),
    NavEntry(
        # The Settings page. Its entries (the settings section) light it, and
        # the sidebar never draws it: the header's Settings button does.
        url_name="settings", label="Settings", icon="",
        section=SECTION_SETTINGS, order=0, active_match="/settings/",
    ),
    NavEntry(
        url_name="getting_started", label="Getting started", icon="",
        section=SECTION_HELP, order=10, active_match="/help/getting-started/",
    ),
    NavEntry(
        url_name="water_balances", label="How water balances work", icon="",
        section=SECTION_HELP, order=20, active_match="/help/water-balances/",
    ),
    NavEntry(
        url_name="methods", label="Methods behind the numbers", icon="",
        section=SECTION_HELP, order=30, active_match="/help/methods/",
    ),
    NavEntry(
        url_name="settings_explained", label="Settings explained",
        icon="", section=SECTION_HELP, order=40, active_match="/help/settings/",
    ),
    NavEntry(
        url_name="budgets_allocations", label="Allocations & ceilings",
        icon="", section=SECTION_HELP, order=45,
        active_match="/help/budgets-allocations/",
    ),
    NavEntry(
        url_name="glossary", label="Glossary", icon="", section=SECTION_HELP,
        order=50, active_match="/help/glossary/",
    ),
    NavEntry(
        # Owns /about/demonstration-data/ too, by prefix.
        url_name="about", label="About", icon="", section=SECTION_HELP,
        order=60, active_match="/about/",
    ),
)


def _resolved(entry, names):
    """The entry as this deployment composes it.

    An entry carrying `section_without` moves to that section when the named
    module is not enabled. Resolved once, here, so lighting, the body class and
    the crumb root all read the section the sidebar draws.
    """
    if entry.section_without and entry.section_without[0] not in names:
        return replace(entry, section=entry.section_without[1])
    return entry


def _composed_entries(modules) -> list:
    """Every module-owned entry, resolved for the enabled modules."""
    names = {spec.name for spec in modules}
    return [
        _resolved(entry, names)
        for spec in modules
        for entry in spec.nav
        if all(name in names for name in entry.needs)
    ]


def sidebar_entries(modules) -> list:
    """Every link the page can light: the modules' entries and the fixed ones."""
    return _composed_entries(modules) + list(FIXED_NAV_ENTRIES)


def nav_sections_for(modules) -> list:
    """Sidebar sections in display order, each carrying its ordered entries.

    Sections with no entries are omitted, and so is the settings section, which
    the sidebar never draws. Visibility is NOT evaluated here: each entry carries
    its predicate key and the template applies it, which keeps this file free of
    any request or Django-model dependency.
    """
    by_section: dict = {}
    for entry in _composed_entries(modules):
        by_section.setdefault(entry.section, []).append(entry)

    sections = []
    for section in NAV_SECTIONS:
        entries = by_section.get(section.key, [])
        if not entries or not section.in_sidebar:
            continue
        entries.sort(key=lambda e: (e.order, e.url_name))
        sections.append(section.with_entries(entries))
    return sections


def settings_entries_for(modules) -> list:
    """The settings section's entries in order: the rows of the Settings page."""
    entries = [e for e in _composed_entries(modules) if e.section == SECTION_SETTINGS]
    entries.sort(key=lambda e: (e.order, e.url_name))
    return entries
