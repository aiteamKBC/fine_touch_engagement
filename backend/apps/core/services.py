"""Core business/service layer (T003): system health use case.

Services take plain arguments and return plain data; they never see HTTP objects.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

import redis
from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)

OK = "ok"
UNAVAILABLE = "unavailable"
NOT_CONFIGURED = "not_configured"  # cloud dependency not provisioned yet (T016 rev. 2026-12-12)


@dataclass(frozen=True)
class HealthReport:
    checks: dict[str, str]
    version: str
    time: datetime

    @property
    def healthy(self) -> bool:
        return all(state == OK for state in self.checks.values())

    def as_public_dict(self) -> dict:
        """Minimal probe body for infrastructure monitoring: overall state only."""
        return {"status": "ok" if self.healthy else "degraded"}

    def as_dict(self) -> dict:
        """Detailed diagnostics: restricted to MFA-verified Super Admins (system status)."""
        return {
            "status": "ok" if self.healthy else "degraded",
            "checks": dict(self.checks),
            "version": self.version,
            # Always UTC on the wire (B010); clients render in Africa/Cairo.
            "time": self.time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        }


def _check_database() -> str:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        logger.exception("Health check: database unavailable")
        return UNAVAILABLE
    return OK


def _check_redis() -> str:
    if settings.REDIS_URL is None:
        return NOT_CONFIGURED
    try:
        client = redis.Redis.from_url(
            settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2
        )
        try:
            client.ping()
        finally:
            client.close()
    except Exception:
        logger.exception("Health check: redis unavailable")
        return UNAVAILABLE
    return OK


def check_health() -> HealthReport:
    """Report liveness of the backend's own dependencies. Reveals no hosts or credentials."""
    return HealthReport(
        checks={"database": _check_database(), "redis": _check_redis()},
        version=settings.APP_VERSION,
        time=datetime.now(UTC),
    )
