"""Dependency-free environment configuration helpers (T001: no django-environ / dj-database-url).

Values come from real environment variables first. A `.env` file at the repository root
fills in only what is not already set; it is a developer convenience and is git-ignored.
On the cloud server, variables are injected by the server's secret store, not by `.env`.

Cloud-first (T016 rev. 2026-12-12): there are no local defaults for any service. A missing
or malformed value raises ImproperlyConfigured instead of silently falling back.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

REPO_ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path = REPO_ROOT / ".env") -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def env_str(key: str, default: str | None = None) -> str:
    value = os.environ.get(key, default)
    if value is None or value == "":
        raise ImproperlyConfigured(f"Required environment variable {key} is not set.")
    return value


def env_optional(key: str) -> str | None:
    value = os.environ.get(key, "").strip()
    return value or None


def env_bool(key: str, default: bool = False) -> bool:
    value = os.environ.get(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(key: str, default: int) -> int:
    value = os.environ.get(key)
    return default if value in (None, "") else int(value)


def env_list(key: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(key, default).split(",") if item.strip()]


def env_choice(key: str, choices: tuple[str, ...], default: str) -> str:
    value = os.environ.get(key, default).strip()
    if value not in choices:
        raise ImproperlyConfigured(f"{key} must be one of {', '.join(choices)}.")
    return value


# --- PostgreSQL / Neon (T006 rev. 2026-12-12) ----------------------------------------------

POOLER_SUFFIX = "-pooler"
SECURE_SSLMODES = ("require", "verify-ca", "verify-full")
# libpq parameters accepted from a URL. Anything else is rejected so that a pasted URL cannot
# silently change behaviour (e.g. `sslmode=disable`, `target_session_attrs`, `options`).
ALLOWED_DB_PARAMS = {"sslmode", "channel_binding", "sslrootcert", "connect_timeout"}


@dataclass(frozen=True)
class NeonTarget:
    """Expected identity of one Neon database (all three IDs are non-secret identifiers)."""

    project_id: str
    branch_id: str
    endpoint_id: str


def neon_endpoint_id(host: str) -> str:
    """`ep-name-123-pooler.region.aws.neon.tech` → `ep-name-123`."""
    label = host.split(".", 1)[0]
    return label.removesuffix(POOLER_SUFFIX)


def is_pooled_host(host: str) -> bool:
    return host.split(".", 1)[0].endswith(POOLER_SUFFIX)


def database_from_url(
    url: str, *, variable: str, expected_endpoint: str, require_direct: bool = False
) -> dict:
    """Build a Django DATABASES entry from a Neon PostgreSQL URL, refusing unsafe targets.

    Errors name the variable but never echo its value (it contains a password).
    """
    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured(f"{variable} must be a postgresql:// URL.")
    host = parts.hostname or ""
    if not host.endswith(".neon.tech"):
        raise ImproperlyConfigured(f"{variable} must point at a Neon host (*.neon.tech).")
    if neon_endpoint_id(host) != expected_endpoint:
        raise ImproperlyConfigured(
            f"{variable} does not point at the expected Neon endpoint for this environment. "
            "Refusing to connect to an unrelated Neon project or branch."
        )
    if require_direct and is_pooled_host(host):
        raise ImproperlyConfigured(
            f"{variable} must use the direct (non-pooled) Neon host for migrations."
        )
    name = unquote(parts.path.lstrip("/"))
    if not (parts.username and parts.password and name):
        raise ImproperlyConfigured(f"{variable} must include a user, password and database name.")

    params = dict(parse_qsl(parts.query, keep_blank_values=True))
    unknown = set(params) - ALLOWED_DB_PARAMS
    if unknown:
        raise ImproperlyConfigured(
            f"{variable} contains unsupported parameters: {', '.join(sorted(unknown))}."
        )
    if params.get("sslmode") not in SECURE_SSLMODES:
        raise ImproperlyConfigured(
            f"{variable} must set sslmode to one of {', '.join(SECURE_SSLMODES)} (encrypted)."
        )
    options = {**params, "connect_timeout": int(params.get("connect_timeout", 10))}

    pooled = is_pooled_host(host)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": name,
        "USER": unquote(parts.username),
        "PASSWORD": unquote(parts.password),
        "HOST": host,
        "PORT": parts.port or 5432,
        "OPTIONS": options,
        # Neon's pooler (PgBouncer, transaction mode) owns connection reuse.
        "CONN_MAX_AGE": 0,
        # Server-side cursors do not survive transaction-mode pooling (Django docs).
        "DISABLE_SERVER_SIDE_CURSORS": pooled,
    }


def neon_database(prefix: str, *, access: str) -> tuple[dict, NeonTarget]:
    """Read `<prefix>_URL` (pooled, application) or `<prefix>_MIGRATION_URL` (direct) and
    the expected identity `<prefix>_NEON_PROJECT_ID|BRANCH_ID|ENDPOINT_ID`."""
    target = NeonTarget(
        project_id=env_str(f"{prefix}_NEON_PROJECT_ID"),
        branch_id=env_str(f"{prefix}_NEON_BRANCH_ID"),
        endpoint_id=env_str(f"{prefix}_NEON_ENDPOINT_ID"),
    )
    variable = f"{prefix}_MIGRATION_URL" if access == "migration" else f"{prefix}_URL"
    config = database_from_url(
        env_str(variable),
        variable=variable,
        expected_endpoint=target.endpoint_id,
        require_direct=access == "migration",
    )
    return config, target


# --- Redis (T009/T010 rev. 2026-12-12) ----------------------------------------------------


def redis_from_url(url: str | None, *, variable: str) -> str | None:
    """Validate a cloud Redis URL. Returns None when unset (Redis features are then disabled
    and reported, never redirected to a local Redis)."""
    if url is None:
        return None
    parts = urlsplit(url)
    if parts.scheme not in {"redis", "rediss"}:
        raise ImproperlyConfigured(f"{variable} must be a redis:// or rediss:// URL.")
    if not parts.hostname:
        raise ImproperlyConfigured(f"{variable} must include a host.")
    if parts.scheme == "rediss" and "ssl_cert_reqs" not in dict(parse_qsl(parts.query)):
        # Celery refuses rediss:// without it; make the requirement explicit up front.
        raise ImproperlyConfigured(f"{variable} uses TLS and must set ssl_cert_reqs=required.")
    return url
