"""Isolated automated-test environment (T015 rev. 2026-12-12, cloud-first).

Tests must never run against the shared development database or a future production database.
Database-backed tests need a dedicated, disposable Neon test branch:
  - FTEC_TEST_DATABASE_URL, FTEC_TEST_DATABASE_NEON_PROJECT_ID|BRANCH_ID|ENDPOINT_ID
    (the endpoint and branch must differ from the development ones)
  - FTEC_TEST_REDIS_URL for Redis-backed tests (optional; those tests are skipped as BLOCKED).
Until those exist, only tests that need no database run; the runner reports the rest as BLOCKED.
Django's runner creates and destroys a `test_<name>` database on the test branch.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from config.env import env_optional, neon_database, redis_from_url

from .base import *  # noqa: F403
from .base import configure_redis

FTEC_ENVIRONMENT = "test"

# Development and tests may run without a telephone network: the test adapter is the default
# here only (never in production; apps.telephony.registry enforces it).
TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "simulated"  # noqa: F405
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

FTEC_TEST_DATABASE_CONFIGURED = bool(env_optional("FTEC_TEST_DATABASE_URL"))
if FTEC_TEST_DATABASE_CONFIGURED:
    _default, FTEC_DATABASE_TARGET = neon_database("FTEC_TEST_DATABASE", access="app")
    _dev_ids = {
        os.environ.get("FTEC_DATABASE_NEON_BRANCH_ID"),
        os.environ.get("FTEC_DATABASE_NEON_ENDPOINT_ID"),
    }
    if {FTEC_DATABASE_TARGET.branch_id, FTEC_DATABASE_TARGET.endpoint_id} & _dev_ids:
        raise ImproperlyConfigured(
            "The test database must be a separate Neon branch, never the development branch."
        )
    DATABASES = {"default": _default}
else:
    DATABASES = {}  # dummy backend: any database use fails loudly (runner reports BLOCKED)

# --- Channel databases (synchronisation integration suite, tag `integration`) ----------------
# Tests never use the shared channel databases: only disposable, isolated copies built for the
# suite (one Neon test project or branch per channel, database `neondb`). Owner URL: creates the
# synthetic channel schema and installs the capture SQL there; sync URL: the crm_sync_reader
# login of that same isolated database. Unset → the integration tests are BLOCKED.
_CHANNEL_ENV = {"kent_wnl": "KENT_WNL", "kent_fine_touch": "KENT_FINE_TOUCH"}
FTEC_CHANNEL_SNAPSHOT_URLS = {
    code: env_optional(f"FTEC_TEST_{name}_OWNER_URL") or "" for code, name in _CHANNEL_ENV.items()
}
FTEC_CHANNEL_SYNC_URLS = {
    code: env_optional(f"FTEC_TEST_{name}_SYNC_URL") or "" for code, name in _CHANNEL_ENV.items()
}


def _endpoint(url: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(url).hostname or "").replace("-pooler", "")


_shared_endpoints = {
    _endpoint(os.environ.get(key, ""))
    for key in (
        "FTEC_ECOMMERCE_DATABASE_URL",
        "FTEC_PRODUCTS_DATABASE_URL",
        "FTEC_KENT_WNL_SYNC_URL",
        "FTEC_KENT_FINE_TOUCH_SYNC_URL",
        "FTEC_DATABASE_URL",
        "FTEC_DATABASE_MIGRATION_URL",
    )
} - {""}
for _url in [*FTEC_CHANNEL_SNAPSHOT_URLS.values(), *FTEC_CHANNEL_SYNC_URLS.values()]:
    if _url and _endpoint(_url) in _shared_endpoints:
        raise ImproperlyConfigured(
            "A test channel database must be an isolated copy, never a shared channel or CRM "
            "database endpoint."
        )
FTEC_TEST_CHANNELS_CONFIGURED = all(FTEC_CHANNEL_SNAPSHOT_URLS.values()) and all(
    FTEC_CHANNEL_SYNC_URLS.values()
)

REDIS_URL = redis_from_url(env_optional("FTEC_TEST_REDIS_URL"), variable="FTEC_TEST_REDIS_URL")
_redis = configure_redis(REDIS_URL, "ftec-test")
CHANNEL_LAYERS = _redis["CHANNEL_LAYERS"]

# Celery runs tasks in-process during tests: no worker or broker traffic.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"

LOGGING = {"version": 1, "disable_existing_loggers": False, "root": {"level": "WARNING"}}

# A throwaway MFA encryption key per test run (never the development key).
from cryptography.fernet import Fernet  # noqa: E402

FTEC_MFA_ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")
