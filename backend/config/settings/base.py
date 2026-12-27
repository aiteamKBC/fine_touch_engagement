"""Base settings shared by every environment. Never used directly: select an environment
module explicitly with DJANGO_SETTINGS_MODULE (config.settings.production |
config.settings.development | config.settings.test).

Governing decisions: T001 (stack), T004 (auth scope accepted 2026-12-12), T006 (database,
Neon rev. 2026-12-12), T009/T010 (Channels/Celery foundation config), T016 (cloud-first,
rev. 2026-12-12), T018 (same origin), T017 + B009 (Arabic default), B010 (UTC storage).
"""

from pathlib import Path

from celery.schedules import crontab
from django.utils.translation import gettext_lazy as _

from config.env import (
    env_bool,
    env_choice,
    env_int,
    env_list,
    env_optional,
    env_str,
    load_dotenv,
    redis_from_url,
)

BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
REPO_ROOT = BASE_DIR.parent
load_dotenv(REPO_ROOT / ".env")

# Set by each environment module. There is deliberately no default environment.
FTEC_ENVIRONMENT: str = ""

APP_VERSION = "0.1.0"

# --- Core security -----------------------------------------------------------------------
SECRET_KEY = env_str("DJANGO_SECRET_KEY")  # no default: never ship a known key
DEBUG = env_bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# --- Applications ------------------------------------------------------------------------
INSTALLED_APPS = [
    "daphne",  # ASGI server; provides the ASGI-aware `runserver` (T009)
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    # Project modules (T002) — see Engineering/ARCHITECTURE.md
    "apps.core",
    "apps.accounts",
    "apps.audit",
    # Phase 3A operations (T021): telephony boundary, calls, agent presence
    "apps.telephony",
    "apps.calls",
    "apps.presence",
    "apps.crm",  # interim customer directory, PostgreSQL schema `crm` (B035/T022; B038)
    "apps.customer_directory",  # customer-directory boundary (B038/T025)
    "apps.leads",  # sales opportunities, enquiries and follow-ups (B036/T023; T025)
    "apps.recordings",  # recording metadata, storage and processing boundary (T026)
    "apps.quality",  # quality evaluations of calls (T026)
    # Historical customers and sales imported into the central CRM database (B039/T027,
    # 2026-12-15; restored from the B037 implementation parked by B038).
    "apps.sales_history",
    # Unified multi-channel central CRM (B040/T028, approved 2026-12-15): local copies of the
    # Kent WNL and Kent Fine Touch databases, synchronisation state, unified read views.
    "apps.channel_mirror",
    "apps.channel_sync",
    "apps.unified",
    "apps.business",
    # Native Engagement Center sales and customer service (B041/T029, owner prompt "Complete
    # Business Capability Implementation", 2026-12-27).
    "apps.orders",
]

# --- Telephony (T011/T021/T025) -----------------------------------------------------------
# Adapter code, validated by apps.telephony.registry against the environment (owner decisions
# 2026-12-14): production defaults to "none" (not configured; call operations refused, everything
# else works) and never uses the test adapter ("simulated"); development and test default to the
# test adapter in their own settings modules. "" = not set. A real provider needs its adapter and
# approval (B018).
TELEPHONY_PROVIDER = env_optional("FTEC_TELEPHONY_PROVIDER") or ""
# Shared secret for provider-event requests. Unset = the provider-event endpoint does not exist.
TELEPHONY_WEBHOOK_SECRET = env_optional("FTEC_TELEPHONY_WEBHOOK_SECRET") or ""

# --- Call-centre operating rules (T025 §7.8; owner defaults 2026-12-14) ---------------------
CALL_CENTER = {
    # Simultaneous customer calls (queued, ringing or connected). Set from the telecom contract.
    "max_concurrent_calls": env_int("FTEC_CC_MAX_CONCURRENT_CALLS", 3),
    "queue_max_length": env_int("FTEC_CC_QUEUE_MAX_LENGTH", 20),
    "queue_max_wait_seconds": env_int("FTEC_CC_QUEUE_MAX_WAIT_SECONDS", 300),
    "offer_timeout_seconds": env_int("FTEC_CC_OFFER_TIMEOUT_SECONDS", 30),
    "wrap_up_seconds": env_int("FTEC_CC_WRAP_UP_SECONDS", 60),
    "wrap_up_after_unanswered": env_bool("FTEC_CC_WRAP_UP_AFTER_UNANSWERED", default=False),
    "wrap_up_ends_on_outcome": env_bool("FTEC_CC_WRAP_UP_ENDS_ON_OUTCOME", default=True),
    "routing_requires_ready_device": env_bool("FTEC_CC_ROUTING_REQUIRES_READY_DEVICE", False),
    "callback_auto_create": env_bool("FTEC_CC_CALLBACK_AUTO_CREATE", default=True),
    "callback_reservation_seconds": env_int("FTEC_CC_CALLBACK_RESERVATION_SECONDS", 300),
    # Only preview dialling is approved: the agent sees the record and places each call.
    "dialing_mode": env_choice("FTEC_CC_DIALING_MODE", ("preview",), "preview"),
}

# --- Website purchase stages of the customer lifecycle (owner decision 2026-12-16) -------------
# Off by default. Activation needs migration crm.0008 applied (separate owner approval) and then
# this switch; until both, the qualification only evaluates and writes nothing
# (apps.business.lifecycle).
CRM_CHANNEL_LIFECYCLE_ENABLED = env_bool("FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED", default=False)

# --- Native sales discount ceiling (B041 BD-5; owner prompt "Final Release Closure", 2026-12-27)
# Whole percent of a quotation's, reservation's or order's list value that discounts and agreed
# prices below the catalogue price may remove together (apps.orders.pricing). 0, the default,
# allows no reduction by anyone until the owner approves a figure. Values outside 0-100 are refused.
FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT = env_int("FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT", 0)
if not 0 <= FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT <= 100:
    raise ValueError("FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT must be a whole number from 0 to 100")

# --- Customer directory (B038/T025 §7.6) ---------------------------------------------------
# "local_crm": the interim directory in schema `crm`; "none": not configured (leads are kept
# with registration pending). The e-commerce adapter is added with its integration contract.
CUSTOMER_DIRECTORY = env_choice("FTEC_CUSTOMER_DIRECTORY", ("local_crm", "none"), "local_crm")

# --- Recordings, transcription and AI (T026; B024/B025/B026/B016 open) -------------------
# Capture policy: "off" until B024 decides coverage and consent. Nothing asks a provider to record.
RECORDING_POLICY = env_choice("FTEC_RECORDING_POLICY", ("off",), "off")
# Storage: "disabled" until B016/T012 approve a location; "filesystem" stores under
# FTEC_RECORDING_STORAGE_DIR on the application server.
RECORDING_STORAGE = env_choice("FTEC_RECORDING_STORAGE", ("disabled", "filesystem"), "disabled")
RECORDING_STORAGE_DIR = env_optional("FTEC_RECORDING_STORAGE_DIR") or ""
# Speech-to-text and summary engines: none approved (B026). No external AI service is called.
TRANSCRIPTION_ENGINE = env_choice("FTEC_TRANSCRIPTION_ENGINE", ("disabled",), "disabled")
SUMMARY_ENGINE = env_choice("FTEC_SUMMARY_ENGINE", ("disabled",), "disabled")
# Django admin is intentionally NOT installed (B011; T019 option A, approved 2026-12-12):
# users are managed in the application; break-glass access uses audited management commands.

MIDDLEWARE = [
    "apps.core.request_context.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.SessionEnforcementMiddleware",  # B013 single session + timeouts
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

# --- Database (T006 rev. 2026-12-12): Neon PostgreSQL, defined by the environment module ----
# Empty here on purpose: no local PostgreSQL or SQLite fallback exists. Without an environment
# module Django's dummy backend raises on first use.
DATABASES: dict = {}
# "app" = pooled URL for normal runtime; "migration" = direct URL, required by `migrate`.
FTEC_DATABASE_ACCESS = env_choice("FTEC_DATABASE_ACCESS", ("app", "migration"), "app")
# Expected Neon identity of the configured database (verified before migrations).
FTEC_DATABASE_TARGET = None
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Identity (T004 accepted scope) ------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Database-backed sessions; HttpOnly + SameSite=Lax cookies. Project-prefixed cookie names
# avoid collisions with other applications served on `localhost`.
# Session policy (B013 option A, approved 2026-12-12) is enforced per role by
# apps.accounts.middleware.SessionEnforcementMiddleware (values in apps/accounts/policy.py).
# The cookie lifetime equals the absolute limit (12 h); idle limits are checked server-side.
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_NAME = "ftec_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", default=True)
CSRF_COOKIE_NAME = "ftec_csrftoken"
CSRF_COOKIE_HTTPONLY = False  # the SPA reads it and echoes it in X-CSRFToken (T004)
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Internationalisation (T017, B009) and time (B010) -------------------------------------
LANGUAGE_CODE = "ar"
LANGUAGES = [("ar", _("Arabic")), ("en", _("English"))]
USE_I18N = True
TIME_ZONE = "Africa/Cairo"  # display/business default; storage is UTC
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Client IP behind reverse proxies (T018; review finding B1, fixed 2026-12-12) ----------
# Number of trusted reverse proxies in front of Django. 0 (default, local preview): ignore
# X-Forwarded-For entirely. On the server set it to the real count (1 for a single nginx that
# appends with $proxy_add_x_forwarded_for). Used by the audit log and by rate limiting.
FTEC_TRUSTED_PROXY_COUNT = env_int("FTEC_TRUSTED_PROXY_COUNT", 0)

# --- API (T003/T007; T008 conventions approved 2026-12-12) ------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],  # deny by default
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "apps.core.api.exceptions.api_exception_handler",
    # Only views that declare `throttle_scope` are throttled. Clients are identified by the
    # trusted client IP (apps.core.request_context.client_ip), never by raw X-Forwarded-For.
    "DEFAULT_THROTTLE_CLASSES": ["apps.core.api.throttling.ClientIpScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        # Shared office network (owner decision 2026-12-18): one public address is used by many
        # employees, so the per-address ceiling of the sign-in endpoints allows normal concurrent
        # use; guessing is bounded per account and address (`auth_account`) and by the B013
        # lockout (per account and source, plus account-wide).
        "auth": env_optional("FTEC_AUTH_IP_RATE") or "120/min",
        "auth_account": env_optional("FTEC_AUTH_ACCOUNT_RATE") or "10/min",
        # Signed provider events (T025 §7.1): generous for a call centre, bounded against floods.
        "telephony_webhook": env_optional("FTEC_TELEPHONY_WEBHOOK_RATE") or "600/min",
    },
    "NUM_PROXIES": FTEC_TRUSTED_PROXY_COUNT,  # defence in depth for any stock DRF throttle
}

# Throttle counters use Django's cache. Until the server's Redis exists this is the in-process
# memory cache, so per-IP throttling is per process. The authoritative brute-force control is
# the database-backed account lockout (B013), which does not depend on the cache.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- MFA (B014 option C, approved 2026-12-12) -------------------------------------------
# Fernet key encrypting TOTP secrets at rest. Required for MFA; no fallback (system check E002).
FTEC_MFA_ENCRYPTION_KEY = env_optional("FTEC_MFA_ENCRYPTION_KEY")
# Optional public origin used only to print full links from management commands.
FTEC_APP_BASE_URL = env_optional("FTEC_APP_BASE_URL") or ""

# --- Redis (cloud, T009/T010 rev. 2026-12-12) ------------------------------------------
# One URL. Managed Redis often exposes only logical DB 0, so concerns are separated by key
# prefix instead of DB number. When unset, real-time and background features are DISABLED and
# reported (system check core.W001, health "not_configured"); there is no local fallback.
REDIS_URL = redis_from_url(env_optional("FTEC_REDIS_URL"), variable="FTEC_REDIS_URL")
REDIS_KEY_PREFIX = "ftec"


def configure_redis(url: str | None, prefix: str) -> dict:
    """Channels and Celery settings for one Redis URL, or explicitly disabled when None."""
    keyprefix = {"global_keyprefix": f"{prefix}:"} if url else {}
    layers = (
        {
            "default": {
                "BACKEND": "channels_redis.core.RedisChannelLayer",
                "CONFIG": {"hosts": [url], "prefix": prefix},
            }
        }
        if url
        else {}
    )
    return {
        "CHANNEL_LAYERS": layers,
        "CELERY_BROKER_URL": url,
        "CELERY_RESULT_BACKEND": url,
        "CELERY_BROKER_TRANSPORT_OPTIONS": keyprefix,
        "CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS": keyprefix,
    }


_redis = configure_redis(REDIS_URL, REDIS_KEY_PREFIX)
CHANNEL_LAYERS = _redis["CHANNEL_LAYERS"]
CELERY_BROKER_URL = _redis["CELERY_BROKER_URL"]
CELERY_RESULT_BACKEND = _redis["CELERY_RESULT_BACKEND"]
CELERY_BROKER_TRANSPORT_OPTIONS = _redis["CELERY_BROKER_TRANSPORT_OPTIONS"]
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = _redis["CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_ENABLE_UTC = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_DEFAULT_QUEUE = "ftec"
# Call-centre maintenance (T025 §7.5): sweeps, timeouts and routing. Runs only where a worker and
# beat exist (Linux cloud server with Redis); requests trigger the same work as a fallback.
CELERY_BEAT_SCHEDULE = {
    "calls-maintenance": {"task": "calls.run_maintenance", "schedule": 5.0},
    # Central CRM channel synchronisation (B040 / T028): near-real-time change consumption and
    # periodic reconciliation. Both do nothing for a channel that is not enabled and live.
    # Entries expire before the next one is due, so a stopped worker never replays a backlog.
    "channel-sync": {
        "task": "channel_sync.consume_all",
        "schedule": 10.0,
        "options": {"expires": 9.0},
    },
    "channel-reconcile": {
        "task": "channel_sync.reconcile_all",
        "schedule": 3600.0,
        "options": {"expires": 3000.0},
    },
    # Native sales (B041 R-1, owner prompt "Final Release Closure", 2026-12-27): once a day at
    # 00:15 Cairo time (CELERY_TIMEZONE), expire sent quotations past their validity date and
    # reservations past their end time. Idempotent; same work as `manage.py orders_expire`.
    "orders-expire": {
        "task": "orders.expire_due",
        "schedule": crontab(hour=0, minute=15),
        "options": {"expires": 6 * 3600.0},
    },
}

# --- Central CRM channel synchronisation (B040 / T028 rev. 2026-12-15) --------------------
# Recurring synchronisation connects only with the dedicated read-only reader of each channel
# database (role crm_sync_reader, request E1); without it a channel cannot go live. The owner
# connections below are used only by an explicitly confirmed one-time snapshot (owner
# authorisation 2026-12-15, "Integrated CRM Implementation" §1), always in READ ONLY
# transactions, and never by the recurring worker.
FTEC_CHANNEL_SYNC_URLS = {
    "kent_wnl": env_optional("FTEC_KENT_WNL_SYNC_URL") or "",
    "kent_fine_touch": env_optional("FTEC_KENT_FINE_TOUCH_SYNC_URL") or "",
}
FTEC_CHANNEL_SNAPSHOT_URLS = {
    "kent_wnl": env_optional("FTEC_ECOMMERCE_DATABASE_URL") or "",
    "kent_fine_touch": env_optional("FTEC_PRODUCTS_DATABASE_URL") or "",
}
# The media base URL of a channel (request E2) is data: sync.source.media_base_url.

# --- Tests (T015 rev. 2026-12-12): refuse to run outside the isolated test environment ---
TEST_RUNNER = "config.test_runner.IsolatedTestRunner"

# --- Logging -----------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    # Daphne's access log: one handler, no propagation to root (avoids duplicate lines).
    "loggers": {
        "django.channels.server": {"handlers": ["console"], "level": "INFO", "propagate": False}
    },
}
