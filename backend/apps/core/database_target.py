"""Verify that a database connection reaches the expected Neon project/branch/endpoint.

Read-only: one SELECT of Neon's server settings. Used before migrations (T006 rev. 2026-12-12)
and by `manage.py verify_database_target`. Never returns credentials or host names.
"""

from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections

IDENTITY_SQL = """
SELECT current_setting('neon.project_id', true),
       current_setting('neon.branch_id', true),
       current_setting('neon.endpoint_id', true),
       current_database(),
       current_user,
       current_setting('server_version')
"""


@dataclass(frozen=True)
class TargetIdentity:
    project_id: str | None
    branch_id: str | None
    endpoint_id: str | None
    database: str
    role: str
    server_version: str


def inspect_target(using: str = "default") -> TargetIdentity:
    with connections[using].cursor() as cursor:
        cursor.execute(IDENTITY_SQL)
        return TargetIdentity(*cursor.fetchone())


def verify_target(using: str = "default") -> TargetIdentity:
    expected = settings.FTEC_DATABASE_TARGET
    if expected is None:
        raise ImproperlyConfigured(
            "No expected database target is configured for this environment."
        )
    actual = inspect_target(using)
    mismatches = [
        name
        for name in ("project_id", "branch_id", "endpoint_id")
        if getattr(actual, name) != getattr(expected, name)
    ]
    if mismatches:
        raise ImproperlyConfigured(
            "Database target verification failed (mismatch: "
            f"{', '.join(mismatches)}). Refusing to continue against an unexpected database."
        )
    return actual
