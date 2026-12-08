# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Base settings for OpenH2O.

All secrets loaded from environment via django-environ.
"""

import os
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

from core.modules import (
    enabled_module_names,
    installed_apps_for,
    module_names_from_env,
)

# -- Paths -------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent.parent
env = environ.Env()

# Read .env file if it exists (local development)
env_file = BASE_DIR / ".env"
if env_file.exists():
    env.read_env(str(env_file))

# -- Security ----------------------------------------------------------------

SECRET_KEY = env("SECRET_KEY")

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])

# -- Sessions ---------------------------------------------------------------
# Store sessions in a SIGNED COOKIE, not the database. The demo is reset on every
# deploy by scripts/reset-demo.sh, which DROPs and restores the whole database
# from the golden snapshot — that restore replaces the `django_session` table,
# so DB-backed sessions are destroyed on each deploy and EVERY logged-in user is
# logged out (a recurring incident). Cookie sessions live in the
# browser, signed by the pinned SECRET_KEY, so they survive a DB restore AND a
# container rebuild. Behaviour stays correct: the session still carries the auth
# hash, so a real password change (or a wiped/restored admin row whose hash
# differs) still invalidates it via SessionAuthenticationMiddleware; a visitor
# whose user row is wiped by the reset simply resolves to AnonymousUser. Nothing
# in this codebase reads the session table directly, and session payloads are
# tiny (auth + flash messages), well under the ~4 KB cookie limit.
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"

# -- Modules -----------------------------------------------------------------
# Which OpenH2O domains this deployment runs. A "flavor" of the platform — a
# district that carries drinking water but not recharge, say — is a SETTING, not
# a code edit, so an agency stays on upstream forever instead of forking its
# install and breaking `git pull`.
#
# Omitting a module means its tables are never migrated, its URLs are never
# registered (its paths genuinely 404), and its nav never renders. See
# core/modules.py for the registry, the required modules, and the dependency
# rules — all of which are validated below and fail LOUDLY at startup rather
# than silently dropping a domain someone notices weeks later.
#
# Unset means DEFAULT_MODULE_NAMES: every module except `reporting`, which is
# off unless a site names it (2026-10-12). `all` runs every module, which is
# what the test suite does.
OPENH2O_MODULES = module_names_from_env(os.environ.get("OPENH2O_MODULES", ""))

# Validates and normalises to registry order; raises ImproperlyConfigured on an
# unknown name, an omitted required module, or an unmet dependency.
OPENH2O_MODULES = list(enabled_module_names(OPENH2O_MODULES))

# -- Application definition -------------------------------------------------
# The Django contrib and third-party blocks stay fixed literals — only the local
# tail is composed from the registry. App order affects template and static-file
# resolution, so composing only the tail keeps the change surface small and the
# ordering provably identical to the pre-registry list.

INSTALLED_APPS = [
    # Django's admin with a site that refuses to delete voidable records.
    "core.apps.AdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.gis",
    "django.contrib.sites",
    # Third-party
    "django_extensions",
    "django_htmx",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    # Change history by Postgres trigger. See core/history.py.
    "pgtrigger",
    "pghistory",
    # Local — composed from OPENH2O_MODULES via the registry. Note this is
    # `installed_apps_for`, not the enabled-module list: a SCHEMA-RESIDENT module
    # that an operator switched off still appears here, so its tables keep
    # existing while its URLs, nav and seeds disappear. See core/modules.py.
] + installed_apps_for(OPENH2O_MODULES)

SITE_ID = 1

# Django's debug page hides settings and environment values whose names look secret; a
# DSN carries a key, so it is hidden too (core/error_reports.py).
DEFAULT_EXCEPTION_REPORTER_FILTER = "core.error_reports.HidingDsnFilter"

MIDDLEWARE = [
    # First, so it is the last to see a view's exception: reports a 500 to a
    # Sentry-protocol server when SENTRY_DSN is set, and does nothing otherwise
    # (core/error_reports.py).
    "core.error_reports.ReportExceptionsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Attaches the signed-in user and the request path to every change the
    # request makes (core/history.py).
    "pghistory.middleware.HistoryMiddleware",
    # Refuses every unsafe request from a Viewer (read-only) account, on every
    # route, whatever ACCESS_CONTROL_ENFORCED says (core/access.py).
    "core.access.ReadOnlyMiddleware",
    # Sends a person whose password an administrator set to Choose a new
    # password until they have (core/access.py).
    "core.access.MustChoosePasswordMiddleware",
    # Turns a write refused by the finalized-period lock into the 409 page in
    # plain words instead of a 500 (accounting/locks.py).
    "accounting.locks.FinalizedPeriodMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site_config",
                "core.context_processors.google_sign_in",
                "core.context_processors.analytics",
                "core.context_processors.feedback",
                "core.context_processors.access_flags",
                "core.context_processors.as_of_flags",
                "core.context_processors.modules",
                "core.context_processors.setup_status",
                "core.context_processors.app_version",
                "core.context_processors.source_code",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Build version stamp (git describe), baked into the image at build time by the
# Dockerfile ARG/ENV. Surfaced in the footer so any bug report can name the exact
# build. "dev" on an un-stamped local build.
APP_VERSION = os.environ.get("APP_VERSION", "dev")

# -- Database ----------------------------------------------------------------

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgis://openh2o:openh2o@db:5432/openh2o",
        engine="django.contrib.gis.db.backends.postgis",
    )
}

# -- Cache -------------------------------------------------------------------
# DatabaseCache, NOT the default per-process LocMemCache, so the feedback
# rate-limit counter is shared across all gunicorn workers and survives a
# restart. With LocMemCache each of the N workers keeps its own counter, so the
# real ceiling is N x the configured limit and it resets on every deploy. No
# Redis (the platform deliberately targets a 2-4GB server). The cache table is
# created by `manage.py createcachetable` — run in the container boot CMD and
# again after every demo reset (scripts/reset-demo.sh), so it survives the
# nightly DB restore. LOCATION is the table name.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "feedback_cache",
    }
}

# -- Auth --------------------------------------------------------------------

AUTH_USER_MODEL = "core.User"

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "core.password_validation.MinimumLengthValidator"},
    {"NAME": "core.password_validation.CommonPasswordValidator"},
    {"NAME": "core.password_validation.NumericPasswordValidator"},
]

# -- Internationalization ----------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", default="America/Los_Angeles")
USE_I18N = True
USE_TZ = True

# -- Static files ------------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    # Default file storage for user uploads (feedback screenshots, SiteConfig
    # logo). Overriding STORAGES replaces it wholesale — Django does NOT backfill
    # the "default" key, so it must be declared explicitly or every FileField/
    # ImageField save raises "Could not find config for 'default'".
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# -- Media files (user-uploaded / generated reports) -------------------------

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# -- Upload limits -----------------------------------------------------------
# Bound request bodies so a multi-GB or zip-bomb upload can't exhaust the small
# target VPS (2-4GB). DATA_UPLOAD_MAX_MEMORY_SIZE caps non-file POST bodies. No
# rows travel in a form any more: a bulk import saves the uploaded file once and
# its pages post only a token and the page's settings (core/pending_imports.py),
# so 10 MB is far more than any form here needs and still bounds the body.
# FILE_UPLOAD_MAX_MEMORY_SIZE is the threshold above which an uploaded file
# spools to a temp file instead of RAM.
# These do NOT cap the uploaded FILE size itself; that hard ceiling lives in
# core.geofiles (MAX_UPLOAD_BYTES / MAX_EXTRACTED_BYTES), shared by the bulk
# importer and the Setup Wizard.
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5 MB

# -- Default primary key field type ------------------------------------------

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# -- django-allauth ----------------------------------------------------------

ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
# ACCOUNT_EMAIL_VERIFICATION is set below, under "-- Email", because it is
# derived from EMAIL_HOST and must be read after it.
# Closes public signup when ACCESS_CONTROL_ENFORCED is ON (the default); set it
# OFF only on an open demo where self-registration should stay open. See
# core.adapters.
ACCOUNT_ADAPTER = "core.adapters.AccessControlledAccountAdapter"
# OpenH2O's sentences on allauth's password forms (core/account_forms.py).
ACCOUNT_FORMS = {
    "change_password": "core.account_forms.ChangePasswordForm",
    "set_password": "core.account_forms.SetPasswordForm",
    "reset_password_from_key": "core.account_forms.ResetPasswordKeyForm",
    "signup": "core.account_forms.SignupForm",
}
# One email address per person. The page
# that added a second one is gone (config/urls.py); this holds the rule for
# any allauth path that could still add one.
ACCOUNT_MAX_EMAIL_ADDRESSES = 1
# No email goes to an address that has no account.
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = False
# Confirming who you are again is by password only. allauth 65.22 added an
# emailed code by default, with pages OpenH2O never offered or worded; this
# keeps the sign-in screens as they were (its code pages answer 403).
ACCOUNT_REAUTHENTICATION_METHODS = ("password",)
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"
SOCIALACCOUNT_PROVIDERS = {}

# -- Access control (two-tier model) --------------------------------
# Master switch for the Administrator vs Operator access model.
#   ON (default) = secure posture for a real agency: enforce admin_required
#       gates (Setup Wizard, Methodology) and close public self-signup, so a
#       district that just stands the platform up isn't left open to the world.
#       A superuser (createsuperuser) is already an administrator, so the
#       deployer is never locked out — see core.access.is_administrator.
#   OFF = open-demo posture: any logged-in user reaches every screen and public
#       self-registration is open. Set ACCESS_CONTROL_ENFORCED=False only on a
#       demo/eval deployment (our hosted demo does exactly this).
# See core.access for the switch-aware decorator.
ACCESS_CONTROL_ENFORCED = env.bool("ACCESS_CONTROL_ENFORCED", default=True)

# -- Email -------------------------------------------------------------------

EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend",
)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@localhost")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")

# -- Signup email verification -------------------------------------
# What allauth does with each value, and which deployment wants which:
#   "none"      = create the account and sign the user straight in. The only
#       posture that works with no mail server, so it is what a single office
#       computer running the console email backend gets.
#   "optional"  = send the confirmation email, but let the user in without it.
#   "mandatory" = block login until the address is confirmed. The safe posture
#       for a public agency deployment, and the one this setting exists to make
#       reachable at all -- before this, the value was a hardcoded "none" that
#       no operator could change without editing Python.
#
# DERIVED when the operator sets nothing, keyed on EMAIL_HOST: a deployment that
# has configured a mail server gets "mandatory" for free, and one that has not
# gets "none" and so can never lock its own operator out of an instance that is
# physically unable to send the confirmation. That is the platform's core value
# -- where OpenH2O runs must not matter -- expressed in one setting.
#
# Keyed on EMAIL_HOST and NOT on EMAIL_BACKEND on purpose: production sets the
# SMTP backend unconditionally, so EMAIL_BACKEND cannot tell "mail is
# configured" apart from "mail is merely intended".
#
# An explicitly set ACCOUNT_EMAIL_VERIFICATION always wins over the derivation,
# in either direction. A public demonstration site pins "none" for exactly that
# reason: it has mail configured and open self-registration, and a demonstration
# must never ask a casual visitor to confirm an address.
#
# An unrecognised value is refused at boot rather than silently falling back,
# because a silent fallback to "none" would present to the operator as
# "verification is on" while sending nothing at all.

ACCOUNT_EMAIL_VERIFICATION_CHOICES = ("none", "optional", "mandatory")


def resolve_email_verification(raw, email_host):
    """Resolve ACCOUNT_EMAIL_VERIFICATION.

    `raw` is the operator's explicit value ("" or None when unset); `email_host`
    is the resolved EMAIL_HOST. Returns one of
    ACCOUNT_EMAIL_VERIFICATION_CHOICES, or raises ImproperlyConfigured naming
    the bad value and the legal ones.
    """
    if raw is None or not str(raw).strip():
        return "mandatory" if str(email_host).strip() else "none"

    value = str(raw).strip().lower()
    if value not in ACCOUNT_EMAIL_VERIFICATION_CHOICES:
        legal = ", ".join(repr(c) for c in ACCOUNT_EMAIL_VERIFICATION_CHOICES)
        raise ImproperlyConfigured(
            f"ACCOUNT_EMAIL_VERIFICATION is set to {raw!r}, which is not a "
            f"value django-allauth understands. Legal values are: {legal}. "
            f"Leave it unset to derive it from EMAIL_HOST -- 'mandatory' when a "
            f"mail server is configured, 'none' when there is not one."
        )
    return value


ACCOUNT_EMAIL_VERIFICATION = resolve_email_verification(
    env("ACCOUNT_EMAIL_VERIFICATION", default=""),
    EMAIL_HOST,
)

# -- Google OAuth (optional) -------------------------------------------------

_google_client_id = env("GOOGLE_OAUTH_CLIENT_ID", default="")
_google_client_secret = env("GOOGLE_OAUTH_CLIENT_SECRET", default="")

# -- Backup status -----------------------------------------------------------
# The folder holding last-backup.json and last-backup-failure.json, written by
# scripts/backup.sh. The Backup card on Site health reads these files (never a
# database row, which a restore would roll back). docker-compose.yml mounts the
# checkout's backups/ folder here, read-only.
OPENH2O_BACKUP_STATUS_DIR = os.environ.get("OPENH2O_BACKUP_STATUS_DIR", "/backups")

# -- Datasync ----------------------------------------------------------------

DATASYNC_MOCK_MODE = env.bool("DATASYNC_MOCK_MODE", default=False)
OPENET_CACHE_DAYS = int(os.environ.get("OPENET_CACHE_DAYS", "30"))
# THIS IS THE FALLBACK, NOT THE ANSWER. The allowance is read from OpenET
# itself — `OpenETAdapter.account_status()` calls the provider's own quota
# endpoint and the monitoring dashboard shows which of the two figures it is
# displaying. This number is what that read falls back to when there is no key,
# no network, or an unreadable reply.
#
# 100 is Tier 1: what a new account gets, and what this platform's own account
# turned out to hold. It used to be 400, which is Tier 2 (that tier requires
# linking an Earth Engine account) — so every Tier 1 deployment ran a guard set
# to four times the allowance it was guarding, and it could not fire until the
# operator had already spent twice what they had.
#
# A fallback must fail toward the SMALLER allowance. This is not a spending cap
# — OpenET does not bill per call — it is a scarce fixed allowance that resets
# on the 1st, so guessing high does not risk money, it risks arriving at the
# 20th of the month with nothing left and no warning having fired. A value above
# the real quota is not a bigger budget, it is a disabled guard.
#
# Ensemble-spread collection costs up to 4 calls per parcel-window instead of 1
# (one variable per call), so it is opt-in rather than automatic: at 76 parcels
# it consumes ~304 calls, which OVERSPENDS a Tier 1 allowance three times over.
# A Tier 2 deployment should raise this to 400 — from the provider's own
# `/account/status`, not from memory.
OPENET_MONTHLY_BUDGET = int(os.environ.get("OPENET_MONTHLY_BUDGET", "100"))

# Field numbers OpenET takes in one request. 100 is OpenET's published first
# tier; an account linked to a Google Cloud project gets 400. Set it from the
# account's own status ("Max Field IDS"), not from memory. OpenET refuses a
# request carrying exactly that figure, so a request carries one fewer
# (datasync.field_list.per_request).
OPENET_FIELDS_PER_REQUEST = int(os.environ.get("OPENET_FIELDS_PER_REQUEST", "100"))

# OpenET source selection: "fields" = OpenET's field list (crop ET and rain
# for OpenET's own fields, the default); "api" = one request per use area;
# "gee" = pull the same OpenET Ensemble collection directly from Google Earth
# Engine (opt-in, for large districts). See docs/earth-engine-tier-setup.md.
OPENET_MODE = env("OPENET_MODE", default="fields")
GEE_PROJECT = env("GEE_PROJECT", default="")
GEE_SERVICE_ACCOUNT_EMAIL = env("GEE_SERVICE_ACCOUNT_EMAIL", default="")

# -- Health dashboard --------------------------------------------------------
# HEALTH_DEMO_MODE marks an instance whose database is restored from a frozen
# golden snapshot every night (a public demonstration site). On such a box,
# external-feed timestamps and demo-seeded zero-amount ledger rows are static by
# design, so the sync-freshness and zero-amount-ledger checks would otherwise
# alarm forever on a non-fault. When True, those two checks report green (the
# data is still shown, just not raised as a problem); every other health check is
# unaffected. Leave False on a real agency deployment, where stale data and
# zero-amount entries are genuine signals worth surfacing.
HEALTH_DEMO_MODE = env.bool("HEALTH_DEMO_MODE", default=False)


# -- Analytics ---------------------------------------------------------------
# Umami visitor statistics are optional, and each site uses its own Umami server.
# Both settings are blank by default, and the tracking <script> renders only when
# both are set (see core.context_processors.analytics and the base templates).
# A site that sets them also adds the script's origin to CSP_EXTRA_ORIGINS, which
# the Caddyfile's Content-Security-Policy reads.
UMAMI_WEBSITE_ID = env("UMAMI_WEBSITE_ID", default="")
UMAMI_SCRIPT_URL = env("UMAMI_SCRIPT_URL", default="")

# -- Source code link --------------------------------------------------------
# The footer's "Source code" link. The platform is AGPL-3.0-or-later, so a site
# that runs a modified copy points visitors at its own copy by setting
# SOURCE_CODE_URL. A value that is not an http:// or https:// address is reported
# by the openh2o.W003 check and the footer keeps the default (see
# core.context_processors.source_code).
SOURCE_CODE_URL_DEFAULT = "https://github.com/Open-H2O/openh2o"
SOURCE_CODE_URL = env("SOURCE_CODE_URL", default=SOURCE_CODE_URL_DEFAULT)

# -- In-app feedback widget --------------------------------------------------
# The widget now POSTs to the platform's OWN intake endpoint (feedback.views.
# submit), so every report is stored locally first — durable on any deployment,
# including a self-hosted clone. FEEDBACK_ENABLED renders the button (OFF by
# default — a fresh district isn't asked to run a feedback inbox it has no one to
# read; set FEEDBACK_ENABLED=True to turn it on, e.g. on our demo and managed
# deployments). FEEDBACK_ENDPOINT is an OPTIONAL downstream forward target: when
# set, each stored submission is also POSTed (best-effort, with image bytes) to
# that URL — our n8n triage pipeline. Blank = store-only, phone home to no one.
FEEDBACK_ENABLED = env.bool("FEEDBACK_ENABLED", default=False)
FEEDBACK_ENDPOINT = env("FEEDBACK_ENDPOINT", default="")
FEEDBACK_MAX_ATTACHMENTS = env.int("FEEDBACK_MAX_ATTACHMENTS", default=5)
FEEDBACK_MAX_ATTACHMENT_BYTES = env.int(
    "FEEDBACK_MAX_ATTACHMENT_BYTES", default=8 * 1024 * 1024
)
FEEDBACK_MAX_MESSAGE_CHARS = env.int("FEEDBACK_MAX_MESSAGE_CHARS", default=5000)
FEEDBACK_MAX_DIAGNOSTICS_BYTES = env.int(
    "FEEDBACK_MAX_DIAGNOSTICS_BYTES", default=64 * 1024
)
FEEDBACK_RATE_LIMIT_PER_HOUR = env.int("FEEDBACK_RATE_LIMIT_PER_HOUR", default=20)
GEE_SERVICE_ACCOUNT_KEY_FILE = env("GEE_SERVICE_ACCOUNT_KEY_FILE", default="")

if _google_client_id and _google_client_secret:
    SOCIALACCOUNT_PROVIDERS = {
        "google": {
            "APP": {
                "client_id": _google_client_id,
                "secret": _google_client_secret,
            },
            "SCOPE": ["profile", "email"],
            "AUTH_PARAMS": {"access_type": "online"},
        }
    }

# One-click Google sign-in: skip allauth intermediate confirm page
SOCIALACCOUNT_LOGIN_ON_GET = True

# When Google vouches for a verified email that matches an existing account,
# sign into that account and link the social login (instead of erroring on the
# email collision). Safe because the provider verifies the email.
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
