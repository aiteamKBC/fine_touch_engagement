"""System checks that make missing cloud infrastructure visible (T016 rev. 2026-12-12).

They run with every management command, so a disabled dependency is never silent.
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.core.checks import Error, Warning, register

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})


@register()
def environment_checks(app_configs, **kwargs):
    issues = []
    if settings.FTEC_ENVIRONMENT not in {"development", "test"}:
        issues.append(
            Error(
                "No supported environment is selected.",
                hint="Set DJANGO_SETTINGS_MODULE to config.settings.development or "
                "config.settings.test. Production settings do not exist yet (B016, T016).",
                id="core.E001",
            )
        )
    if settings.FTEC_ENVIRONMENT == "development":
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
        if settings.REDIS_URL is None:
            issues.append(
                Warning(
                    "FTEC_REDIS_URL is not configured: WebSocket channel layers and Celery "
                    "background tasks are disabled.",
                    hint="Provision cloud Redis (T010) and set FTEC_REDIS_URL. "
                    "There is intentionally no local fallback.",
                    id="core.W001",
                )
            )
        elif urlsplit(settings.REDIS_URL).scheme != "rediss":
            issues.append(
                Warning(
                    "FTEC_REDIS_URL is not encrypted (redis://).",
                    hint="Use rediss:// unless Redis is reachable only on the server's private "
                    "network (T014).",
                    id="core.W002",
                )
            )
    return issues
