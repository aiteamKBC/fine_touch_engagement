"""Shared cloud development environment (T016 rev. 2026-12-12, cloud-first).

Database: the central CRM database (B034, revised 2026-12-12: the same Fine Touch Neon database
as production). Writes are authorised per task only.
  - FTEC_DATABASE_URL            pooled Neon URL, used by the running application
  - FTEC_DATABASE_MIGRATION_URL  direct Neon URL, used only with FTEC_DATABASE_ACCESS=migration
  - FTEC_DATABASE_NEON_*_ID      expected project/branch/endpoint; anything else is refused
Redis: FTEC_REDIS_URL (cloud). Unset = real-time and background features disabled, reported.

Never run tests with these settings: the test runner refuses (config.test_runner).
"""

from config.env import neon_database

from .base import *  # noqa: F403
from .base import FTEC_DATABASE_ACCESS

FTEC_ENVIRONMENT = "development"

# Development shares the production database (B034), so the test adapter is no longer the
# default (O-01, 2026-12-18): it must be chosen explicitly (FTEC_TELEPHONY_PROVIDER=simulated)
# for an authorised test session. Test calls and callbacks are then kept apart from real work
# (apps.calls.scope); production refuses the test adapter (apps.telephony.registry).
TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "none"  # noqa: F405

_default, FTEC_DATABASE_TARGET = neon_database("FTEC_DATABASE", access=FTEC_DATABASE_ACCESS)
DATABASES = {"default": _default}
