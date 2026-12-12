"""Test runner that enforces environment isolation (T015 rev. 2026-12-12).

- Refuses to run unless the settings module is the isolated test environment, so tests can
  never touch the shared development database or a future production database.
- When no isolated test database is configured, database-backed tests are BLOCKED: the run
  stops with an explicit message instead of falling back to a local database.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test.runner import DiscoverRunner


class IsolatedTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        if settings.FTEC_ENVIRONMENT != "test":
            raise ImproperlyConfigured(
                "Tests run only with DJANGO_SETTINGS_MODULE=config.settings.test "
                f"(current environment: {settings.FTEC_ENVIRONMENT or 'none'})."
            )
        super().setup_test_environment(**kwargs)

    def setup_databases(self, **kwargs):
        if kwargs.get("aliases") and not getattr(settings, "FTEC_TEST_DATABASE_CONFIGURED", False):
            raise ImproperlyConfigured(
                "BLOCKED: the selected tests need a database, but no isolated cloud test "
                "database is configured (FTEC_TEST_DATABASE_URL). Run the offline subset with "
                "`--exclude-tag=cloud`, or provision an approved Neon test branch (T015)."
            )
        return super().setup_databases(**kwargs)
