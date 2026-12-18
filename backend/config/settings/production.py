"""Production on the Fine Touch VPS (owner prompt "Final Pre-Deployment Preparation", 2026-12-14).

Topology (T018): nginx terminates HTTPS, serves the built SPA and forwards /api and /ws to
Daphne on loopback. Redis, the Celery worker and Celery beat run on the same VPS.
Database: the existing Fine Touch Neon database (B034), the same FTEC_DATABASE_* variables as the
shared environment (pooled URL at runtime, direct URL only for `migrate`).

Hard rules, independent of environment variables:
- DEBUG is off and session/CSRF cookies are HTTPS-only.
- Telephony defaults to "none" (not configured): the application works, telephony reports
  "not configured" and every call operation is refused. The test adapter is refused
  (system check telephony.E001). See apps.telephony.registry.
- Recording stays off; storage and AI engines accept only their disabled values until
  B016/B024/B025/B026 are decided (base settings).
Deployment guide: deploy/README.md.
"""

from config.env import env_int, neon_database

from .base import *  # noqa: F403
from .base import FTEC_DATABASE_ACCESS, REDIS_KEY_PREFIX, REDIS_URL

FTEC_ENVIRONMENT = "production"

# No telephone provider is integrated yet (B018): "not configured" unless set explicitly.
TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "none"  # noqa: F405

DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# nginx terminates TLS and sets X-Forwarded-Proto; it also redirects HTTP to HTTPS.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = False  # done by nginx; loopback health probes stay plain HTTP
# HSTS: start low and raise to 31536000 once HTTPS is confirmed stable (deploy/README.md §6).
# S-06 (2026-12-18): raising it is a deployment step (DJANGO_HSTS_SECONDS and the nginx header
# together) once the server's HTTPS is confirmed; it is not raised by default.
SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 3600)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
# security.W008 (no SSL redirect in Django) is expected: nginx redirects HTTP to HTTPS.
# security.W005/W021 (HSTS subdomains/preload) stay visible: that is a domain-owner decision.
SILENCED_SYSTEM_CHECKS = ["security.W008"]

_default, FTEC_DATABASE_TARGET = neon_database("FTEC_DATABASE", access=FTEC_DATABASE_ACCESS)
DATABASES = {"default": _default}

# With Redis on the VPS, the cache is shared by Daphne, the worker and beat, so throttling,
# the telephony status and maintenance locks are consistent across processes. Without Redis
# (misconfiguration, warned by core.W001) the per-process memory cache from base remains.
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": f"{REDIS_KEY_PREFIX}:cache",
        }
    }

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # Access lines are already logged by nginx.
        "django.channels.server": {"handlers": ["console"], "level": "WARNING", "propagate": False}
    },
}
