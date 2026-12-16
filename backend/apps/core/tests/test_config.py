"""Offline tests for cloud-first configuration safety (T006/T015/T016 rev. 2026-12-12).

No network, database or Redis is used: these run on any developer machine.
"""

from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.core import checks
from config.celery import app as celery_app
from config.env import database_from_url, is_pooled_host, neon_endpoint_id, redis_from_url
from config.settings.base import configure_redis
from config.test_runner import IsolatedTestRunner

EP = "ep-example-123456"
POOLED = f"postgresql://role:secret-pw@{EP}-pooler.eu-central-1.aws.neon.tech/appdb?sslmode=require&channel_binding=require"
DIRECT = POOLED.replace("-pooler", "")


def build(url=POOLED, **kwargs):
    return database_from_url(url, variable="TEST_URL", expected_endpoint=EP, **kwargs)


class NeonUrlParsingTests(SimpleTestCase):
    def test_pooled_url(self):
        db = build()
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual((db["NAME"], db["USER"], db["PORT"]), ("appdb", "role", 5432))
        self.assertEqual(db["OPTIONS"]["sslmode"], "require")
        self.assertEqual(db["OPTIONS"]["channel_binding"], "require")
        self.assertEqual(db["OPTIONS"]["connect_timeout"], 10)
        self.assertTrue(db["DISABLE_SERVER_SIDE_CURSORS"], "required behind PgBouncer")
        self.assertEqual(db["CONN_MAX_AGE"], 0)

    def test_direct_url_for_migrations(self):
        db = build(DIRECT, require_direct=True)
        self.assertFalse(db["DISABLE_SERVER_SIDE_CURSORS"])

    def test_migration_url_must_be_direct(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "direct (non-pooled)"):
            build(POOLED, require_direct=True)

    def test_endpoint_helpers(self):
        self.assertEqual(neon_endpoint_id(f"{EP}-pooler.x.neon.tech"), EP)
        self.assertTrue(is_pooled_host(f"{EP}-pooler.x.neon.tech"))
        self.assertFalse(is_pooled_host(f"{EP}.x.neon.tech"))

    def test_refuses_unrelated_endpoint(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "unrelated Neon project"):
            build(POOLED.replace(EP, "ep-other-999999"))

    def test_refuses_non_neon_hosts(self):
        for host in ("127.0.0.1:54318", "localhost", "db.example.com"):
            with (
                self.subTest(host=host),
                self.assertRaisesMessage(ImproperlyConfigured, "Neon host"),
            ):
                build(f"postgresql://u:p@{host}/d?sslmode=require")

    def test_refuses_unencrypted_or_unknown_parameters(self):
        for query in ("", "sslmode=disable", "sslmode=prefer", "sslmode=allow"):
            with (
                self.subTest(query=query),
                self.assertRaisesMessage(ImproperlyConfigured, "sslmode"),
            ):
                build(DIRECT.split("?")[0] + "?" + query)
        with self.assertRaisesMessage(ImproperlyConfigured, "unsupported parameters: options"):
            build(DIRECT + "&options=-csearch_path%3Dother")

    def test_refuses_other_schemes_and_missing_parts(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "postgresql://"):
            build("sqlite:///db.sqlite3")
        with self.assertRaisesMessage(ImproperlyConfigured, "user, password and database"):
            build(f"postgresql://{EP}.x.neon.tech/appdb?sslmode=require")

    def test_errors_never_echo_the_secret(self):
        for url in (POOLED.replace(EP, "ep-other-1"), DIRECT + "&x=1", "mysql://u:secret-pw@h/d"):
            with self.assertRaises(ImproperlyConfigured) as ctx:
                build(url)
            self.assertNotIn("secret-pw", str(ctx.exception))


class RedisConfigurationTests(SimpleTestCase):
    def test_unset_disables_instead_of_falling_back(self):
        self.assertIsNone(redis_from_url(None, variable="R"))
        disabled = configure_redis(None, "ftec")
        self.assertEqual(disabled["CHANNEL_LAYERS"], {})
        self.assertIsNone(disabled["CELERY_BROKER_URL"])

    def test_tls_url_requires_certificate_verification(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "ssl_cert_reqs"):
            redis_from_url("rediss://:pw@redis.example.com:6380/0", variable="R")
        url = "rediss://:pw@redis.example.com:6380/0?ssl_cert_reqs=required"
        self.assertEqual(redis_from_url(url, variable="R"), url)

    def test_rejects_other_schemes(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "redis://"):
            redis_from_url("http://redis.example.com", variable="R")

    def test_shared_redis_uses_key_prefixes(self):
        conf = configure_redis("rediss://:pw@r.example.com:6380/0?ssl_cert_reqs=required", "ftec")
        self.assertEqual(conf["CHANNEL_LAYERS"]["default"]["CONFIG"]["prefix"], "ftec")
        self.assertEqual(conf["CELERY_BROKER_TRANSPORT_OPTIONS"], {"global_keyprefix": "ftec:"})


class CeleryBrokerGuardTests(SimpleTestCase):
    def test_publishing_without_broker_fails_explicitly(self):
        from apps.core.tasks import ping

        with (
            mock.patch.dict(celery_app.conf, {"task_always_eager": False, "broker_url": None}),
            self.assertRaisesMessage(ImproperlyConfigured, "no local fallback"),
        ):
            ping.delay()


class EnvironmentGuardTests(SimpleTestCase):
    @override_settings(FTEC_ENVIRONMENT="development")
    def test_runner_refuses_non_test_environment(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "config.settings.test"):
            IsolatedTestRunner().setup_test_environment()

    @override_settings(FTEC_TEST_DATABASE_CONFIGURED=False)
    def test_database_tests_blocked_without_isolated_database(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "BLOCKED"):
            IsolatedTestRunner().setup_databases(aliases={"default"})

    @override_settings(FTEC_ENVIRONMENT="")
    def test_missing_environment_is_an_error(self):
        self.assertEqual([i.id for i in checks.environment_checks(None)], ["core.E001"])

    # Development defaults: secure cookies (core.E003 covers the HTTP-preview case separately).
    @override_settings(FTEC_ENVIRONMENT="development", REDIS_URL=None, SESSION_COOKIE_SECURE=True)
    def test_missing_cloud_redis_is_reported(self):
        self.assertEqual([i.id for i in checks.environment_checks(None)], ["core.W001"])


PRODUCTION_OK = {
    "FTEC_ENVIRONMENT": "production",
    "FTEC_MFA_ENCRYPTION_KEY": "configured",
    "SESSION_COOKIE_SECURE": True,
    "ALLOWED_HOSTS": ["engagement.example.com"],
    "CSRF_TRUSTED_ORIGINS": ["https://engagement.example.com"],
    "RECORDING_STORAGE": "disabled",
    "FTEC_TRUSTED_PROXY_COUNT": 1,
    "REDIS_URL": "redis://127.0.0.1:6379/0",
}


class ProductionChecksTests(SimpleTestCase):
    """Production configuration checks (2026-12-14, "Final Pre-Deployment Preparation")."""

    def ids(self, **overrides):
        with override_settings(**{**PRODUCTION_OK, **overrides}):
            return [i.id for i in checks.environment_checks(None)]

    def test_complete_production_configuration_has_no_issues(self):
        # Redis on the VPS loopback needs no TLS (no core.W002).
        self.assertEqual(self.ids(), [])

    def test_hosts_and_origins_must_be_explicit_https(self):
        self.assertIn("core.E004", self.ids(ALLOWED_HOSTS=[]))
        self.assertIn("core.E004", self.ids(ALLOWED_HOSTS=["*"]))
        self.assertIn("core.E005", self.ids(CSRF_TRUSTED_ORIGINS=["http://engagement.example.com"]))

    def test_mfa_key_is_required(self):
        self.assertIn("core.E002", self.ids(FTEC_MFA_ENCRYPTION_KEY=None))

    def test_recording_storage_stays_disabled(self):
        self.assertIn("core.E006", self.ids(RECORDING_STORAGE="filesystem"))

    def test_missing_proxy_count_and_redis_are_reported(self):
        self.assertEqual(self.ids(FTEC_TRUSTED_PROXY_COUNT=0), ["core.W003"])
        self.assertEqual(self.ids(REDIS_URL=None), ["core.W001"])

    def test_remote_plain_redis_is_warned(self):
        self.assertEqual(self.ids(REDIS_URL="redis://10.0.0.5:6379/0"), ["core.W002"])
