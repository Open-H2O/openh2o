# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kept templates must not hard-link into a module a deployment can switch off.

77-01 made `OPENH2O_MODULES` compose `INSTALLED_APPS` and the URL map, so an
omitted module's routes simply never register. That is the right behaviour — and
it is exactly what breaks a template that still says `{% url 'reporting:...' %}`.
Django raises `NoReverseMatch`, which is a 500 on a page that has nothing to do
with reporting.

So every reference from a *kept* template into an *optional* module has to sit
behind a `{% if '<module>' in enabled_modules %}` guard. (`enabled_modules` comes
from the `modules` context processor and is a list of names.)

Templates living inside an optional module's own directory are exempt: they only
ever render while that module is enabled.

This is a coarse check — it asserts the guard token is present in the file, not
that it wraps the specific line. The precise wrapping is proven at runtime by
actually booting with a reduced module list. What this catches is the common
regression: someone adds a link to an optional module and guards nothing at all.
"""
import re
from pathlib import Path

import pytest

from core.modules import MODULE_REGISTRY, OPTIONAL_MODULE_NAMES

TEMPLATES = Path(__file__).parent.parent / "templates"

#: Template subdirectories owned by an optional module. A file under one of
#: these renders only when its module is on, so it needs no guard.
OWNED_DIRS = {name: TEMPLATES / name for name in OPTIONAL_MODULE_NAMES}

#: Templates that live outside their module's directory but are still only ever
#: reached while that module is enabled. Each needs a reason, and the reason has
#: to be a guard somewhere else — not "it's probably fine".
EXEMPT = {
    # base.html includes this only inside {% if 'feedback' in enabled_modules %},
    # and that include is its single call site.
    ("feedback", "partials/_feedback_widget.html"),
    # Phase 87. `recharge` requires `surface` (core/modules.py), so this template
    # only renders in configurations that have both; `drop_closure` drops them
    # together. A `'surface' in enabled_modules` guard here would be a condition
    # that cannot be false — dead code that reads as if the case were live.
    ("surface", "recharge/partials/_detail_pane.html"),
    # The flood record's points and parcels, inside recharge's own pages:
    # recharge.requires names both surface and parcels.
    ("surface", "recharge/flood/partials/_points.html"),
    ("parcels", "recharge/flood/partials/_parcels.html"),
    # Phase 89. Seven more of the same call, all inside the parcels/accounting
    # drop closure. Each line names the requires-edge that makes the guard's
    # condition unfalsifiable — that edge is the exemption's whole warrant, so
    # if one is ever broken, delete the entry rather than widen it.
    #
    # Into `parcels`, from templates owned by a module that leaves with it:
    ("parcels", "accounting/partials/_account_balances.html"),  # accounting.requires names parcels
    ("parcels", "accounting/partials/_ledger_list_results.html"),  # accounting.requires names parcels
    ("parcels", "accounting/partials/_parcel_assignment.html"),  # accounting.requires names parcels
    ("parcels", "reporting/shared_supply_check.html"),  # reporting.requires names parcels
    ("parcels", "surface/partials/_detail_pane.html"),  # surface.requires names parcels
    ("parcels", "wells/partials/_detail_pane.html"),  # wells.requires names parcels
    # 146-02 D3. Only ever included from _places_of_use.html, which DOES carry
    # the guard around the whole panel -- this chip-list fragment is the part
    # that re-renders alone on assign/remove, so it has no wrapping `{% if %}`
    # of its own. surface.requires already names parcels, the same exemption
    # as the two entries just above.
    ("parcels", "surface/partials/_places_of_use_list.html"),
    # ...and the one arrow back the other way, which only exists because Phase 89
    # made the pair mutual: parcels.requires now names accounting, so a template
    # under parcels/ can never render in a deployment without Accounting.
    ("accounting", "parcels/partials/_detail_pane.html"),
    # 143-12 (R-093). `reporting` does not `requires=("surface",)` -- a
    # surface-less deployment still files GEARS -- so this is not a
    # requires-edge exemption like the ones above. The guard instead sits in
    # Python: calwatrs_worksheet() (reporting/views.py) calls
    # report_type_is_available(report_type), whose owner for calwatrs_a1/a2 is
    # `surface`, and raises Http404 before this template is ever rendered.
    # Wrapping the two `{% url 'surface:...' %}` calls in
    # `{% if 'surface' in enabled_modules %}` here would be dead code: the
    # branch cannot be False by the time this template renders.
    ("surface", "reporting/calwatrs_worksheet.html"),
    # 150-03 (ISS-182). The "No water year on record." line names and links
    # Administration > Water Years. Its only call sites are the water right and
    # point of diversion panes (surface.requires names accounting) and the
    # recharge site pane (recharge.requires names accounting), so a guard here
    # could never be False.
    ("accounting", "partials/_no_water_year.html"),
    # Settings explained names `accounting` as its subject (config/views.py
    # EXPLAINER_MODULES), so the view answers 404 before this template renders on
    # a site without it.
    ("accounting", "help/settings_explained.html"),
}


def _kept_templates():
    for path in sorted(TEMPLATES.rglob("*.html")):
        yield path


@pytest.mark.parametrize("module", OPTIONAL_MODULE_NAMES)
def test_optional_module_links_are_guarded(module):
    pattern = re.compile(r"\{%\s*url\s*['\"]" + re.escape(module) + r":")
    guard = f"'{module}' in enabled_modules"

    unguarded = []
    for path in _kept_templates():
        # Skip the module's own templates — they imply the module is enabled.
        try:
            path.relative_to(OWNED_DIRS[module])
            continue
        except ValueError:
            pass

        rel = str(path.relative_to(TEMPLATES))
        if (module, rel) in EXEMPT:
            continue

        text = path.read_text(encoding="utf-8")
        if pattern.search(text) and guard not in text:
            unguarded.append(rel)

    assert not unguarded, (
        f"These templates link into the optional module {module!r} with no "
        f"\"{guard}\" guard. Dropping {module} would raise NoReverseMatch on "
        f"every page that renders them: {unguarded}"
    )


def test_optional_module_names_is_what_we_think():
    """Pin the droppable set, so this file's premise cannot drift silently.

    If a module becomes droppable (the ISS-072 decoupling work), it lands here
    and the guard test above immediately starts covering it.
    """
    assert set(OPTIONAL_MODULE_NAMES) == {
        "reporting", "health", "setup", "infrastructure", "feedback",
        # Phase 88 (2026-07-21). DEMOTED model-only rather than removed: the
        # apps stay in INSTALLED_APPS and the tables stay, so no import moved
        # and nothing crashed — which is exactly why the template guards are the
        # whole visible failure surface, and why this file's coverage of them
        # matters more here than it did for `surface`. Eleven kept-template
        # sites needed a guard (the twelfth, drinking/overview.html, was already
        # guarded by Phase 77-02).
        "wells", "datasync",
        # Phase 78. Droppable from the day it lands, by construction rather
        # than by later decoupling — nothing outside `drinking/` imports it.
        "drinking",
        # Phase 82 (2026-07-20). The first module decoupled rather than born
        # droppable, so it is also the first to make the guard test above do
        # real work: five kept templates linked into `recharge` unguarded until
        # that phase, and this file could not see them while it was required.
        "recharge",
        # Phase 87 (2026-07-21). Five kept templates linked into `surface`
        # unguarded, plus one EXEMPT entry above for the recharge detail pane,
        # which can only render where surface is present anyway.
        "surface",
        # Phase 89 (2026-07-21). The last two water domains, demoted as an
        # inseparable pair. Twelve kept-module templates needed a real guard
        # across the two namespaces (23 link sites), plus seven EXEMPT entries
        # above — six into `parcels` from templates the same closure drops, and
        # one back the other way that only became possible when the pair went
        # mutual. A thirteenth template, `geography/partials/
        # _zone_detail_pane.html`, was guarded too: it holds no `{% url %}` into
        # either module, so this test could never have named it, and guarding
        # the link one level down inside `_zone_parcels.html` left an "Assigned
        # Use Areas" heading standing over nothing. That is the standing limit
        # of this file — it finds crashes, not orphans.
        "parcels", "accounting",
    }
    assert all(not MODULE_REGISTRY[n].required for n in OPTIONAL_MODULE_NAMES)


def test_ledger_source_owners_still_describe_real_source_types():
    """A row in ``LEDGER_SOURCE_TYPE_OWNERS`` cannot outlive its choice.

    The table filters the ledger's Source dropdown down to the row types this
    deployment can actually produce (90-02). A row naming a source type that no
    longer exists would sit there looking like a considered decision while gating
    nothing — the same failure shape ``_VOCABULARY_EXEMPT_PAGES`` and
    ``SCHEMA_EXCEPTIONS`` are pinned against.

    The reverse direction is deliberately NOT asserted: a source type with no row
    is offered in every configuration, which is the safe way for this table to be
    incomplete.
    """
    from accounting.views.ledger import LEDGER_SOURCE_TYPE_OWNERS
    from parcels.models import ParcelLedger

    known = {value for value, _ in ParcelLedger.SOURCE_TYPE_CHOICES}
    stale = sorted(set(LEDGER_SOURCE_TYPE_OWNERS) - known)
    assert not stale, (
        f"These ledger source types are owner-gated but no longer exist in "
        f"ParcelLedger.SOURCE_TYPE_CHOICES: {stale}. Drop the rows or restore "
        f"the choices."
    )
    unknown_modules = sorted(
        set(LEDGER_SOURCE_TYPE_OWNERS.values()) - set(MODULE_REGISTRY)
    )
    assert not unknown_modules, (
        f"LEDGER_SOURCE_TYPE_OWNERS names modules the registry does not know: "
        f"{unknown_modules}."
    )
