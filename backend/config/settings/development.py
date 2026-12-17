"""Shared cloud development environment (T016 rev. 2026-12-12, cloud-first).

Database: the dedicated Fine Touch Neon development branch, synthetic data only.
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

# Development and tests may run without a telephone network: the test adapter is the default
# here only (never in production; apps.telephony.registry enforces it).
TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "simulated"  # noqa: F405

_default, FTEC_DATABASE_TARGET = neon_database("FTEC_DATABASE", access=FTEC_DATABASE_ACCESS)
DATABASES = {"default": _default}
