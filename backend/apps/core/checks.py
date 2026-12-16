"""System checks that make missing or unsafe infrastructure configuration visible
(T016 rev. 2026-12-12; production added 2026-12-14, owner prompt "Final Pre-Deployment
Preparation").

They run with every management command, so a disabled dependency is never silent.
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.checks import Error, Warning, register

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})
SERVER_ENVIRONMENTS = frozenset({"development", "production"})


def _production_issues() -> list:
    issues = []
    hosts = [h for h in settings.ALLOWED_HOSTS if h != "*"]
    if not hosts or len(hosts) != len(settings.ALLOWED_HOSTS):
        issues.append(
            Error(
                "DJANGO_ALLOWED_HOSTS must list the public host name(s) explicitly.",
                hint="For example DJANGO_ALLOWED_HOSTS=engagement.example.com (deploy/README.md).",
                id="core.E004",
            )
        )
    origins = settings.CSRF_TRUSTED_ORIGINS
    if not origins or any(not origin.startswith("https://") for origin in origins):
        issues.append(
            Error(
                "DJANGO_CSRF_TRUSTED_ORIGINS must list the public https:// origin(s).",
                hint="For example DJANGO_CSRF_TRUSTED_ORIGINS=https://engagement.example.com.",
                id="core.E005",
            )
        )
    if settings.RECORDING_STORAGE != "disabled":
        issues.append(
            Error(
                "Recording storage must stay disabled in production until the storage location "
                "and residency are approved (B016, T012).",
                hint="Set FTEC_RECORDING_STORAGE=disabled (or leave it unset).",
                id="core.E006",
            )
        )
    if settings.FTEC_TRUSTED_PROXY_COUNT < 1:
        issues.append(
            Warning(
                "FTEC_TRUSTED_PROXY_COUNT is 0: behind nginx every request appears to come from "
                "the proxy, so the audit log and rate limiting cannot see client addresses.",
                hint="Set FTEC_TRUSTED_PROXY_COUNT=1 for a single nginx in front of Daphne.",
                id="core.W003",
            )
        )
    return issues


@register()
def environment_checks(app_configs, **kwargs):
    issues = []
    environment = settings.FTEC_ENVIRONMENT
    if environment not in SERVER_ENVIRONMENTS | {"test"}:
        issues.append(
            Error(
                "No supported environment is selected.",
                hint="Set DJANGO_SETTINGS_MODULE to config.settings.production, "
                "config.settings.development or config.settings.test.",
                id="core.E001",
            )
        )
    if environment not in SERVER_ENVIRONMENTS:
        return issues
    if not settings.FTEC_MFA_ENCRYPTION_KEY:
        issues.append(
            Error(
                "FTEC_MFA_ENCRYPTION_KEY is not configured: Super Admin MFA cannot work.",
                hint="Generate a Fernet key and store it only in .env or the server's "
                "secret store (Engineering/ENVIRONMENTS.md §2). There is no fallback.",
                id="core.E002",
            )
        )
    if not settings.SESSION_COOKIE_SECURE:
        exposed = [h for h in settings.ALLOWED_HOSTS if h not in LOOPBACK_HOSTS]
        if exposed or not settings.ALLOWED_HOSTS:
            issues.append(
                Error(
                    "Insecure (HTTP) cookies are enabled for non-loopback hosts.",
                    hint="DJANGO_SECURE_COOKIES=false is allowed only for the local preview, "
                    "with DJANGO_ALLOWED_HOSTS limited to localhost/127.0.0.1 "
                    "(Engineering/ENVIRONMENTS.md section 5a).",
                    id="core.E003",
                )
            )
    if environment == "production":
        issues.extend(_production_issues())
    if settings.REDIS_URL is None:
        issues.append(
            Warning(
                "FTEC_REDIS_URL is not configured: WebSocket channel layers and Celery "
                "background tasks are disabled.",
                hint="Set FTEC_REDIS_URL to the server's Redis (T010). "
                "There is intentionally no local fallback.",
                id="core.W001",
            )
        )
    else:
        parts = urlsplit(settings.REDIS_URL)
        if parts.scheme != "rediss" and parts.hostname not in LOOPBACK_HOSTS:
            issues.append(
                Warning(
                    "FTEC_REDIS_URL is not encrypted (redis://) and not on loopback.",
                    hint="Use rediss://, or bind Redis to 127.0.0.1 on the application server "
                    "(T014).",
                    id="core.W002",
                )
            )
    return issues
