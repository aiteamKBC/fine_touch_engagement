"""Owner activation gate and disabled-integration guarantees (offline; validation 2026-12-29).

With every live switch at its default nothing can reach Meta or the automation platform: the
provider is `disabled`, the endpoints answer 404 and no network call is attempted. Outside the
test environment the Meta provider, the webhook/deletion endpoints and the automation endpoints
also need FTEC_MESSAGING_ACTIVATION_APPROVAL, whatever the other switches say.
"""

import socket
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.messaging import activation, automation, health, intake, registry

LIVE = {
    "FTEC_MESSAGING_PROVIDER": "meta",
    "FTEC_MESSAGING_WEBHOOKS_ENABLED": True,
    "FTEC_MESSAGING_LIVE_SENDING": True,
    "FTEC_META_APP_SECRET": "synthetic",
    "FTEC_META_WEBHOOK_VERIFY_TOKEN": "synthetic",
    "FTEC_MESSAGING_AUTOMATION_SECRET": "synthetic",
    "FTEC_MESSAGING_AUTOMATION_URL": "https://automation.invalid/hook",
}


class DefaultsTests(SimpleTestCase):
    def test_defaults_open_nothing(self):
        self.assertEqual(registry.provider_code(), "disabled")
        self.assertFalse(registry.sending_available())
        self.assertFalse(intake.endpoint_enabled())
        self.assertFalse(automation.endpoint_enabled())
        self.assertFalse(automation.outbox_enabled())
        self.assertFalse(activation.erasure_enabled())
        self.assertEqual(activation.message_retention_days(), 0)
        flags = health.global_flags()
        self.assertFalse(flags["sending_available"])
        self.assertFalse(flags["webhook_endpoint_open"])
        self.assertFalse(flags["erasure_enabled"])

    def test_disabled_provider_never_opens_a_socket(self):
        from apps.messaging.adapters.base import AccountRef

        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network")):
            provider = registry.get_provider()
            ref = AccountRef(
                platform="facebook", external_id="PAGE", credential_ref="", sending_enabled=True
            )
            self.assertFalse(provider.can_send(ref))


@override_settings(**LIVE, FTEC_ENVIRONMENT="production", FTEC_MESSAGING_ACTIVATION_APPROVAL="")
class GateClosedTests(SimpleTestCase):
    def test_every_live_path_stays_closed_without_approval(self):
        self.assertFalse(activation.approved())
        self.assertIsNotNone(registry.configuration_error("meta", "production"))
        with self.assertRaises(ImproperlyConfigured):
            registry.get_provider()
        self.assertFalse(registry.sending_available())
        self.assertFalse(intake.endpoint_enabled())
        self.assertFalse(automation.endpoint_enabled())
        self.assertFalse(automation.outbox_enabled())
        self.assertFalse(health.global_flags()["activation_approved"])


@override_settings(
    **LIVE, FTEC_ENVIRONMENT="production", FTEC_MESSAGING_ACTIVATION_APPROVAL="2027-01-01 owner"
)
class GateOpenTests(SimpleTestCase):
    def test_approval_opens_only_what_the_switches_open(self):
        self.assertTrue(activation.approved())
        self.assertIsNone(registry.configuration_error("meta", "production"))
        self.assertTrue(registry.sending_available())
        self.assertTrue(intake.endpoint_enabled())
        self.assertTrue(automation.endpoint_enabled())
        with override_settings(FTEC_MESSAGING_WEBHOOKS_ENABLED=False):
            self.assertFalse(intake.endpoint_enabled())

    def test_simulated_provider_is_still_refused_outside_test(self):
        self.assertIsNotNone(registry.configuration_error("simulated", "production"))


class StartupCheckTests(SimpleTestCase):
    def test_defaults_pass(self):
        from apps.messaging.checks import messaging_configuration

        self.assertEqual(messaging_configuration(), [])

    @override_settings(FTEC_ENVIRONMENT="production", FTEC_MESSAGING_PROVIDER="simulated")
    def test_simulated_provider_outside_test_is_reported_at_startup(self):
        from apps.messaging.checks import messaging_configuration

        self.assertEqual([e.id for e in messaging_configuration()], ["messaging.E001"])

    @override_settings(
        FTEC_ENVIRONMENT="production",
        FTEC_MESSAGING_PROVIDER="meta",
        FTEC_MESSAGING_ACTIVATION_APPROVAL="",
    )
    def test_meta_without_owner_approval_is_reported_at_startup(self):
        from apps.messaging.checks import messaging_configuration

        self.assertEqual([e.id for e in messaging_configuration()], ["messaging.E001"])

    @override_settings(FTEC_ENVIRONMENT="development", FTEC_MESSAGING_AI_ENGINE="simulated")
    def test_simulated_engine_outside_test_is_reported(self):
        from apps.messaging.checks import messaging_configuration

        self.assertEqual([e.id for e in messaging_configuration()], ["messaging.E002"])
