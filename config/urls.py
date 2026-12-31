# SPDX-License-Identifier: AGPL-3.0-or-later
from django.conf import settings
from django.contrib import admin
from django.http import Http404
from django.shortcuts import redirect
from django.urls import include, path

from core.modules import enabled_modules, url_specs_for
from core.views import change_history, choose_password, persistent_identifier, saved_imports_page
from core.oauth import (
    google_callback_guard,
    google_login_by_token_guard,
    google_login_guard,
)

from config.views import about, demonstration_data, index, getting_started, glossary, budgets_allocations, surface_deliveries, water_balances, methods, settings_explained, profile, settings_page, global_search

# Module-owned routes, composed from OPENH2O_MODULES via the registry, in the
# same prefix order the hand-written list used. A DISABLED module's paths are
# simply never registered, so they 404 for free — there is deliberately no
# catch-all and no friendly "module disabled" page. A route that does not exist
# should not exist.
_module_urls = [
    path(prefix, include(url_module))
    for prefix, url_module in url_specs_for(enabled_modules())
]


def _removed_page(request, *args, **kwargs):
    raise Http404


def _accounts_root(request):
    return redirect("profile" if request.user.is_authenticated else "account_login")


# Everything below is hand-written and NOT module-owned: the Django admin,
# allauth, the root index, the static help/about pages, the Settings page and
# global search.
urlpatterns = [
    path("admin/", admin.site.urls),
    # Google sign-in exists only where the per-agency flag is ON *and* the
    # credentials are configured (core.oauth.google_sign_in_available, the same
    # predicate the login and sign-up templates read). While either half is
    # missing these three routes 404, for the reason recorded above: a route
    # that does not exist should not exist, and a 403 would confirm the endpoint
    # is real. Before this guard the flag hid the button and nothing else, so a
    # plain GET here still handed the visitor to Google and could clear an
    # existing account's password on the way back.
    #
    # Declared BEFORE allauth's mount on purpose: Django resolves patterns in
    # declaration order, so these win over `allauth.urls`. They are deliberately
    # left unnamed — allauth registers `google_login`/`google_callback`/
    # `google_login_by_token` on the identical paths, and shadowing those names
    # in the reverse table would buy nothing while making `reverse()` ambiguous.
    path("accounts/google/login/", google_login_guard),
    path("accounts/google/login/callback/", google_callback_guard),
    path("accounts/google/login/token/", google_login_by_token_guard),
    # allauth's email page is removed (one
    # address per person, and only an administrator changes it, on the Users
    # page). Declared before allauth's mount for the same reason as the guards
    # above, and unnamed for the same reason.
    path("accounts/email/", _removed_page),
    # allauth's own /accounts/ sent a signed-in person to the removed email page.
    path("accounts/", _accounts_root),
    path("accounts/", include("allauth.urls")),
] + _module_urls + [
    path("about/", about, name="about"),
    # Reachable regardless of demonstration_mode: a link shared in answer to
    # "this data is fake" must not 404 once the flag is off.
    path(
        "about/demonstration-data/",
        demonstration_data,
        name="demonstration_data",
    ),
    path("help/getting-started/", getting_started, name="getting_started"),
    path("help/glossary/", glossary, name="glossary"),
    path("help/budgets-allocations/", budgets_allocations, name="budgets_allocations"),
    path("help/surface-deliveries/", surface_deliveries, name="surface_deliveries"),
    path("help/water-balances/", water_balances, name="water_balances"),
    path("help/methods/", methods, name="methods"),
    path("help/settings/", settings_explained, name="settings_explained"),
    path("profile/", profile, name="profile"),
    path("profile/choose-password/", choose_password, name="choose_password"),
    path("settings/", settings_page, name="settings"),
    path("search/", global_search, name="global_search"),
    # Persistent identifiers. Top-level rather than under
    # core's own `users/` prefix, and hand-written rather than module-owned:
    # `core` is the one module every deployment runs, so the address always
    # exists and answers for itself when a kind's module is switched off
    # ("this deployment does not run the wells module"), instead of the
    # generic 404 a never-registered route gives.
    path(
        "id/<slug:kind>/<int:pk>/",
        persistent_identifier,
        name="persistent_identifier",
    ),
    # Change history. Top-level for the same reason as /id/ above:
    # `core` is in every deployment, and every signed-in role reads it.
    path("changes/", change_history, name="change_history"),
    # How each file is loaded. In every deployment, and every signed-in role reads it.
    # The route name leaves out "import", which marks a page a viewer may not open
    # (core/access.py).
    path("saved-imports/", saved_imports_page, name="saved_loads"),
    path("", index, name="index"),
]

if settings.DEBUG:
    from django.conf.urls.static import static
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
