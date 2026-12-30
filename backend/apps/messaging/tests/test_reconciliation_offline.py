"""Offline checks of the integration fixes made while reconciling the omnichannel work
(no database): echoes of the CRM's own sends are never recorded twice, and the facebook /
instagram lead sources are used only once the messaging migrations (and leads.0005) exist."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.messaging import intake
from apps.messaging import vocabulary as v
from apps.orders import vocabulary as ov
from apps.orders import workspace


def echo(app_id):
    return SimpleNamespace(
        direction=v.OUTBOUND,
        from_app_id=app_id,
        platform="facebook",
        account_external_id="p1",
        scoped_id="u1",
    )


class OwnEchoTests(SimpleTestCase):
    @override_settings(FTEC_META_APP_ID="111")
    def test_own_echo_is_skipped_before_any_database_access(self):
        with mock.patch.object(intake, "_account") as account:
            self.assertEqual(intake.apply_message(echo("111")), "own_echo")
        account.assert_not_called()

    @override_settings(FTEC_META_APP_ID="111")
    def test_echo_from_another_app_is_still_recorded(self):
        with (
            mock.patch.object(intake, "_account", side_effect=RuntimeError("reached")),
            self.assertRaisesMessage(RuntimeError, "reached"),
        ):
            intake.apply_message(echo("222"))

    @override_settings(FTEC_META_APP_ID="")
    def test_without_own_app_id_every_echo_is_recorded(self):
        with (
            mock.patch.object(intake, "_account", side_effect=RuntimeError("reached")),
            self.assertRaises(RuntimeError),
        ):
            intake.apply_message(echo("111"))


class SocialLeadSourceTests(SimpleTestCase):
    def test_before_migration_social_outcomes_keep_source_other(self):
        with mock.patch("apps.messaging.selectors.available", return_value=False):
            self.assertEqual(workspace.opportunity_source(ov.CHANNEL_FACEBOOK, "inbound"), "other")
            self.assertEqual(workspace.opportunity_source(ov.CHANNEL_INSTAGRAM, "inbound"), "other")

    def test_after_migration_social_outcomes_use_their_channel(self):
        with mock.patch("apps.messaging.selectors.available", return_value=True):
            self.assertEqual(
                workspace.opportunity_source(ov.CHANNEL_FACEBOOK, "inbound"), "facebook"
            )
            self.assertEqual(
                workspace.opportunity_source(ov.CHANNEL_INSTAGRAM, "inbound"), "instagram"
            )

    def test_existing_mappings_unchanged(self):
        self.assertEqual(workspace.opportunity_source(ov.CHANNEL_WHATSAPP, "inbound"), "whatsapp")
        self.assertEqual(
            workspace.opportunity_source(ov.CHANNEL_PHONE, "outbound"), "outbound_call"
        )
