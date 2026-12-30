"""Isolated-database scenarios: inbound per channel, idempotency and statuses, intake endpoint,
retry, reprocessing and health (tag `cloud`; omnichannel-test-scenarios.md Part A: A1, A2, A9
except the data-deletion and retention scenarios, and DB-03/DB-78/DB-79 echoes).

Synthetic data only (fictional 1555 numbers, example.com addresses, fixtures/meta). These tests
create and roll back records: they run only against the isolated, disposable test database.
"""

import json
import os
from datetime import timedelta
from unittest import mock

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.business.models import CustomerInteraction
from apps.messaging import health, intake, services, signatures
from apps.messaging import vocabulary as v
from apps.messaging.models import (
    AiSuggestion,
    Attribution,
    ChannelAccount,
    ConsentRecord,
    Contact,
    Conversation,
    ConversationEvent,
    ConversationLink,
    Message,
    WebhookEvent,
)
from apps.messaging.tests.db_support import (
    SIMULATED,
    account,
    at,
    customer,
    feed_payload,
    payload,
    pin,
    variant,
)
from apps.messaging.tests.test_scenarios_db import feed

APP_SECRET = "synthetic-app-secret"
VERIFY_TOKEN = "synthetic-verify-token"
WEBHOOKS_ON = {
    **SIMULATED,
    "FTEC_MESSAGING_WEBHOOKS_ENABLED": True,
    "FTEC_META_APP_SECRET": APP_SECRET,
    "FTEC_META_WEBHOOK_VERIFY_TOKEN": VERIFY_TOKEN,
}
WEBHOOK_URL = "/api/v1/messaging/webhooks/meta/"


def _strip_promotion(body):
    for change in body["entry"][0]["changes"]:
        change["value"]["post"].pop("promotion_status", None)


@tag("cloud")
@override_settings(**SIMULATED)
class InboundPerChannelTests(TestCase):
    """A1 (DB-01..DB-12)."""

    def setUp(self):
        self.agent = make_user("full-in-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.ig = account(v.INSTAGRAM, "IG_5001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def test_db_01_messenger_text_full_record(self):
        status, event, _ = feed("messenger_text")
        self.assertEqual(status, v.E_PROCESSED)
        event.refresh_from_db()
        self.assertEqual(event.status, v.E_PROCESSED)
        contact = Contact.objects.get(channel_account=self.page, scoped_id="PSID_2001")
        self.assertEqual(contact.identity_state, v.UNLINKED)
        self.assertIsNone(contact.customer_id)
        conversation = Conversation.objects.get(channel=v.MESSENGER)
        self.assertEqual(conversation.status, v.OPEN)
        self.assertTrue(conversation.awaiting_reply)
        self.assertEqual(conversation.assigned_to_id, self.agent.pk)
        message = conversation.messages.get()
        self.assertEqual((message.direction, message.kind), (v.INBOUND, v.K_TEXT))
        interaction = CustomerInteraction.objects.get(
            source_reference=f"messaging:{conversation.pk}:1"
        )
        self.assertEqual(interaction.summary, "")
        self.assertEqual(interaction.channel, "facebook_messenger")
        self.assertIsNone(interaction.customer_id)
        self.assertEqual(interaction.platform_identity, "PAGE_1001:PSID_2001")

    def test_db_02_messenger_attachment_metadata_only(self):
        feed("messenger_attachment")
        message = Message.objects.get(provider_message_id="m_image_0002")
        self.assertEqual(message.kind, v.K_IMAGE)
        self.assertEqual(message.media_state, v.MEDIA_NOT_STORED)
        # The fixture carries only a URL: nothing else is kept and no file is fetched.
        self.assertEqual(message.media_mime, "")
        self.assertEqual(message.media_provider_id, "")
        self.assertNotIn("synthetic.jpg", message.body)

    def test_db_02_whatsapp_image_keeps_mime_and_provider_id(self):
        feed("whatsapp_image")
        message = Message.objects.get(provider_message_id="wamid.IMAGE0003")
        self.assertEqual(
            (message.media_mime, message.media_provider_id), ("image/jpeg", "MEDIA_IMAGE_1")
        )
        self.assertEqual(message.media_state, v.MEDIA_NOT_STORED)

    def test_db_04_comment_on_organic_post(self):
        status, *_ = feed_payload(variant("feed_comment_ad_post", _strip_promotion))
        self.assertEqual(status, v.E_PROCESSED)
        conversation = Conversation.objects.get(channel=v.FACEBOOK_COMMENT)
        self.assertEqual(conversation.thread_key, "POST_7_COMMENT_1")
        self.assertEqual(conversation.post_id, "PAGE_1001_POST_7")
        self.assertEqual(
            list(conversation.messages.values_list("kind", flat=True)), [v.K_COMMENT, v.K_COMMENT]
        )
        sources = list(conversation.attributions.values_list("source", flat=True))
        self.assertEqual(sources, [v.A_ORGANIC_COMMENT])

    def test_db_05_comment_on_known_ad_post_carries_ad_ids(self):
        # The post is known as an ad from an earlier click-to-message attribution and imported
        # insights; the comment webhook itself does not say the post is promoted.
        Attribution.objects.create(
            source=v.A_CLICK_TO_MESSAGE, ad_id="AD_3001", post_id="PAGE_1001_POST_7"
        )
        from apps.messaging import attribution

        attribution.record_insight(
            day=timezone.now().date(),
            ad_id="AD_3001",
            spend=0,
            campaign_id="CAMP_SYNTH_1",
            adset_id="ADSET_SYNTH_1",
        )
        feed_payload(variant("feed_comment_ad_post", _strip_promotion))
        conversation = Conversation.objects.get(channel=v.FACEBOOK_COMMENT)
        row = conversation.attributions.get()
        self.assertEqual(row.source, v.A_AD_COMMENT)
        self.assertEqual(row.ad_id, "AD_3001")
        self.assertEqual(row.campaign_id, "CAMP_SYNTH_1")

    def test_db_06_instagram_dm(self):
        feed("instagram_dm")
        conversation = Conversation.objects.get(channel=v.INSTAGRAM_DM)
        self.assertEqual(conversation.messages.get().body, "متاح باللون الأبيض؟")
        self.assertTrue(
            CustomerInteraction.objects.filter(
                source_reference=f"messaging:{conversation.pk}:1", channel="instagram"
            ).exists()
        )

    def test_db_08_instagram_comment_one_conversation_per_root(self):
        feed("instagram_comment")

        def second_root(body):
            value = body["entry"][0]["changes"][0]["value"]
            value["id"] = "IG_COMMENT_2"
            value["text"] = "Other model?"

        def reply_to_first(body):
            value = body["entry"][0]["changes"][0]["value"]
            value["id"] = "IG_COMMENT_3"
            value["parent_id"] = "IG_COMMENT_1"

        feed_payload(variant("instagram_comment", second_root))
        feed_payload(variant("instagram_comment", reply_to_first))
        rows = Conversation.objects.filter(channel=v.INSTAGRAM_COMMENT)
        self.assertEqual(
            sorted(rows.values_list("thread_key", flat=True)), ["IG_COMMENT_1", "IG_COMMENT_2"]
        )
        self.assertEqual(rows.get(thread_key="IG_COMMENT_1").messages.count(), 2)

    def test_db_09_whatsapp_text(self):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        self.assertEqual(conversation.contact.phone_e164, "+15550001111")
        message = conversation.messages.get()
        self.assertEqual((message.kind, message.body), (v.K_TEXT, "I want to order a bed"))

    def test_db_10_whatsapp_voice_and_image(self):
        feed("whatsapp_voice")
        feed("whatsapp_image")
        voice = Message.objects.get(provider_message_id="wamid.VOICE0002")
        image = Message.objects.get(provider_message_id="wamid.IMAGE0003")
        self.assertEqual((voice.kind, image.kind), (v.K_VOICE, v.K_IMAGE))
        self.assertEqual({voice.media_state, image.media_state}, {v.MEDIA_NOT_STORED})
        self.assertEqual(image.media_caption, "This model")
        self.assertEqual(Conversation.objects.filter(channel=v.WHATSAPP_CHANNEL).count(), 1)

    def test_db_11_whatsapp_user_without_wa_id(self):
        # Even a customer holding the business display number must not be matched.
        customer("+15550009999")
        feed("whatsapp_bsuid")
        contact = Contact.objects.get(channel_account=self.wa)
        self.assertEqual(contact.scoped_id, "EG.BSUID.000111")
        self.assertEqual(contact.phone_e164, "")
        self.assertEqual(contact.identity_state, v.UNLINKED)
        self.assertIsNone(contact.customer_id)

    def test_db_12_receive_disabled_account_is_ignored(self):
        ChannelAccount.objects.filter(pk=self.page.pk).update(receive_enabled=False)
        status, event, _ = feed("messenger_text")
        self.assertEqual(status, v.E_IGNORED)
        event.refresh_from_db()
        self.assertEqual(event.last_error, "unknown_account")
        self.assertFalse(Contact.objects.exists())
        self.assertFalse(Conversation.objects.exists())
        self.assertFalse(Message.objects.exists())


@tag("cloud")
@override_settings(**SIMULATED)
class IdempotencyAndStatusTests(TestCase):
    """A2 (DB-13..DB-18)."""

    def setUp(self):
        self.admin = make_user("full-st-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-st-agent@example.com", AGENT)
        self.other = make_user("full-st-agent2@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def _outbound(self, conversation, provider_id, *, sender, status=v.SENT, occurred_at=None):
        return Message.objects.create(
            conversation=conversation,
            channel_account=conversation.channel_account,
            direction=v.OUTBOUND,
            kind=v.K_TEXT,
            body="Synthetic reply",
            provider_message_id=provider_id,
            sender_user=sender,
            mode=v.M_REPLY,
            delivery_status=status,
            occurred_at=occurred_at or timezone.now(),
        )

    def test_db_14_same_message_id_in_two_bodies(self):
        feed("messenger_text")
        status, _, created = feed_payload(variant("messenger_text"))
        self.assertTrue(created)  # a distinct body is a distinct event
        self.assertEqual(status, v.E_PROCESSED)
        self.assertEqual(WebhookEvent.objects.count(), 2)
        self.assertEqual(Message.objects.filter(provider_message_id="m_text_0001").count(), 1)

    def test_db_15_messenger_watermarks_never_lower_the_status(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        out = self._outbound(conversation, "m_out_0100", sender=self.agent, occurred_at=at(30))
        feed("messenger_delivery_read")
        out.refresh_from_db()
        self.assertEqual(out.delivery_status, v.READ)

        def delivered_only(body):
            body["entry"][0]["messaging"] = body["entry"][0]["messaging"][:1]

        feed_payload(variant("messenger_delivery_read", delivered_only))
        out.refresh_from_db()
        self.assertEqual(out.delivery_status, v.READ)

    def test_db_16_failed_status_and_retry_rights(self):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        out = self._outbound(conversation, "wamid.OUT0101", sender=self.agent)
        feed("whatsapp_status_failed")
        out.refresh_from_db()
        self.assertEqual(out.delivery_status, v.FAILED)
        self.assertEqual(out.error_code, "131047")
        self.assertEqual(out.error_title, "Re-engagement message")
        # The conversation now belongs to another agent: neither may retry someone else's
        # message; a holder of view_all_conversations may (inside the 24-hour window).
        conversation.assigned_to = self.other
        conversation.save(update_fields=["assigned_to"])
        from apps.core.errors import NotFound

        with self.assertRaises(NotFound):
            services.retry_message(self.other, out.pk)
        with self.assertRaises(NotFound):
            services.retry_message(self.agent, out.pk)  # no longer sees the conversation
        pin(self, at(200 + 3600))
        retried = services.retry_message(self.admin, out.pk)
        self.assertEqual((retried.delivery_status, retried.error_code), (v.QUEUED, ""))
        self.assertTrue(AuditEvent.objects.filter(action="messaging.message_retried").exists())

    def test_db_16_sender_may_retry_own_message(self):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        conversation.assigned_to = self.agent
        conversation.save(update_fields=["assigned_to"])
        out = self._outbound(conversation, "wamid.OUT0101", sender=self.agent)
        feed("whatsapp_status_failed")
        pin(self, at(200 + 3600))
        self.assertEqual(services.retry_message(self.agent, out.pk).delivery_status, v.QUEUED)

    def test_db_17_links_consent_and_suggestions_are_append_only(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        link = ConversationLink.objects.create(
            conversation=conversation,
            kind=v.LINK_OPPORTUNITY,
            object_id=conversation.pk,  # any UUID: no foreign key
        )
        consent = ConsentRecord.objects.create(
            contact=conversation.contact,
            platform=v.FACEBOOK,
            purpose=v.P_SERVICE,
            state=v.GRANTED,
            source="staff_recorded",
            evidence="Synthetic",
        )
        suggestion = AiSuggestion.objects.create(
            conversation=conversation,
            kind="summary",
            engine="simulated",
            content={"x": 1},
            requested_by=self.agent,
        )
        for model, row, change in (
            (ConversationLink, link, {"kind": v.LINK_ORDER}),
            (ConsentRecord, consent, {"state": v.WITHDRAWN}),
            (AiSuggestion, suggestion, {"content": {"x": 2}}),
        ):
            with (
                self.subTest(model=model.__name__),
                self.assertRaises(DatabaseError),
                transaction.atomic(),
            ):
                model.objects.filter(pk=row.pk).update(**change)
            with (
                self.subTest(model=model.__name__, op="delete"),
                self.assertRaises(DatabaseError),
                transaction.atomic(),
            ):
                model.objects.filter(pk=row.pk).delete()
        event = WebhookEvent.objects.get()
        with self.assertRaises(DatabaseError), transaction.atomic():
            WebhookEvent.objects.filter(pk=event.pk).update(dedupe_key="0" * 64)
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("DELETE FROM messaging_webhook_event WHERE id = %s", [event.pk])

    def test_db_18_reopen_of_a_closed_conversation(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        conversation.first_response_at = timezone.now()
        conversation.save(update_fields=["first_response_at"])
        services.change_status(self.admin, conversation.pk, status=v.CLOSED)

        def later_message(body):
            item = body["entry"][0]["messaging"][0]
            item["timestamp"] = 1767090000000
            item["message"]["mid"] = "m_text_0099"
            item["message"]["text"] = "One more question"

        feed_payload(variant("messenger_text", later_message))
        conversation.refresh_from_db()
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual((conversation.cycle, conversation.status), (2, v.OPEN))
        self.assertIsNone(conversation.first_response_at)
        self.assertIsNone(conversation.closed_at)
        self.assertTrue(conversation.awaiting_reply)
        self.assertTrue(
            ConversationEvent.objects.filter(
                conversation=conversation, kind="reopened", to_value="2"
            ).exists()
        )
        references = set(
            CustomerInteraction.objects.filter(
                source_reference__startswith=f"messaging:{conversation.pk}:"
            ).values_list("source_reference", flat=True)
        )
        self.assertEqual(
            references, {f"messaging:{conversation.pk}:1", f"messaging:{conversation.pk}:2"}
        )


@tag("cloud")
@override_settings(**SIMULATED)
class EchoTests(TestCase):
    """DB-03, DB-78, DB-79."""

    def setUp(self):
        self.agent = make_user("full-echo-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        feed("messenger_text")
        self.conversation = Conversation.objects.get()

    @override_settings(FTEC_META_APP_ID="999000999")
    def test_db_03_db_79_other_apps_echo_recorded_once(self):
        status, *_ = feed("messenger_echo")
        self.assertEqual(status, v.E_PROCESSED)
        echo = Message.objects.get(provider_message_id="m_echo_0003")
        self.assertEqual(echo.direction, v.OUTBOUND)
        self.assertTrue(echo.sent_by_automation)
        self.assertIsNone(echo.sender_user_id)
        self.assertEqual(echo.delivery_status, v.SENT)
        self.conversation.refresh_from_db()
        self.assertFalse(self.conversation.awaiting_reply)
        # The same mid again (another delivery body): no duplicate, nothing sent.
        feed_payload(variant("messenger_echo"))
        self.assertEqual(Message.objects.filter(provider_message_id="m_echo_0003").count(), 1)
        self.assertEqual(Message.objects.filter(direction=v.OUTBOUND).count(), 1)

    @override_settings(FTEC_META_APP_ID="555000111")
    def test_db_78_own_echo_skipped(self):
        self.conversation.last_inbound_at = timezone.now()
        self.conversation.save(update_fields=["last_inbound_at"])
        sent, _ = services.send_message(
            self.agent,
            self.conversation.pk,
            {"request_key": "echo-1", "mode": v.M_REPLY, "body": "Thanks, we will reply"},
        )
        status, *_ = feed("messenger_echo")
        self.assertEqual(status, v.E_PROCESSED)
        self.assertEqual(Message.objects.filter(direction=v.OUTBOUND).count(), 1)
        self.assertFalse(Message.objects.filter(provider_message_id="m_echo_0003").exists())
        unchanged = Message.objects.get(pk=sent.pk)
        self.assertEqual((unchanged.body, unchanged.sent_by_automation), (sent.body, False))


@tag("cloud")
@override_settings(**WEBHOOKS_ON)
class IntakeEndpointTests(TestCase):
    """DB-13 (signed endpoint), DB-64, DB-65, DB-66."""

    def setUp(self):
        self.client = APIClient()
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def post(self, body: bytes, signature: str | None = None, **extra):
        headers = {}
        if signature is not None:
            headers["HTTP_X_HUB_SIGNATURE_256"] = signature
        return self.client.generic(
            "POST", WEBHOOK_URL, body, content_type="application/json", **headers, **extra
        )

    def test_db_13_identical_signed_body_twice(self):
        body = json.dumps(payload("messenger_text")).encode()
        first = self.post(body, signatures.sign(APP_SECRET, body))
        second = self.post(body, signatures.sign(APP_SECRET, body))
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(WebhookEvent.objects.count(), 1)

    def test_db_64_disabled_or_missing_secrets_answer_404(self):
        body = json.dumps(payload("messenger_text")).encode()
        for overrides in (
            {"FTEC_MESSAGING_WEBHOOKS_ENABLED": False},
            {"FTEC_META_APP_SECRET": ""},
            {"FTEC_META_WEBHOOK_VERIFY_TOKEN": ""},
        ):
            with self.subTest(**overrides), override_settings(**overrides):
                get = self.client.get(
                    WEBHOOK_URL,
                    {
                        "hub.mode": "subscribe",
                        "hub.verify_token": VERIFY_TOKEN,
                        "hub.challenge": "123",
                    },
                )
                post = self.post(body, signatures.sign(APP_SECRET, body))
                self.assertEqual((get.status_code, post.status_code), (404, 404))
        self.assertFalse(WebhookEvent.objects.exists())

    def test_db_65_verification_handshake(self):
        ok = self.client.get(
            WEBHOOK_URL,
            {"hub.mode": "subscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "c-42"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.content, b"c-42")
        self.assertTrue(ok["Content-Type"].startswith("text/plain"))
        wrong = self.client.get(
            WEBHOOK_URL,
            {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "c-42"},
        )
        self.assertEqual(wrong.status_code, 403)

    def test_db_66_signature_size_and_json_checks(self):
        body = json.dumps(payload("messenger_text")).encode()
        self.assertEqual(self.post(body, "sha256=" + "0" * 64).status_code, 401)
        self.assertEqual(self.post(body).status_code, 401)
        big = b'{"object":"page","pad":"' + b"x" * (1024 * 1024) + b'"}'
        self.assertEqual(self.post(big, signatures.sign(APP_SECRET, big)).status_code, 413)
        broken = b'{"object": "page", '
        self.assertEqual(self.post(broken, signatures.sign(APP_SECRET, broken)).status_code, 400)
        not_object = b'["page"]'
        self.assertEqual(
            self.post(not_object, signatures.sign(APP_SECRET, not_object)).status_code, 400
        )
        self.assertFalse(WebhookEvent.objects.exists())


@tag("cloud")
@override_settings(**SIMULATED)
class RetryReprocessAndHealthTests(TestCase):
    """DB-67, DB-68, DB-69."""

    def setUp(self):
        self.admin = make_user("full-ops-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-ops-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def _failing_event(self):
        body = variant("messenger_text")
        raw = json.dumps(body).encode()
        event, _ = intake.store("meta", body, signatures.body_digest(raw))
        return event

    def test_db_67_retry_with_backoff_then_terminal_failure(self):
        event = self._failing_event()
        clock = timezone.now()
        expected = [1, 5, 15, 60, 240]
        with mock.patch.object(intake, "apply", side_effect=RuntimeError("Hello private text")):
            with mock.patch("django.utils.timezone.now", return_value=clock):
                self.assertEqual(intake.process_event(event.pk), v.E_FAILED)
            for attempt, minutes in enumerate(expected, start=1):
                event.refresh_from_db()
                self.assertEqual(event.attempts, attempt)
                self.assertEqual(event.next_attempt_at, clock + timedelta(minutes=minutes))
                # Not due yet: nothing happens one second before the backoff ends.
                self.assertEqual(
                    intake.retry_due(now=event.next_attempt_at - timedelta(seconds=1)), 0
                )
                clock = event.next_attempt_at
                with mock.patch("django.utils.timezone.now", return_value=clock):
                    self.assertEqual(intake.retry_due(now=clock), 1)
            event.refresh_from_db()
            self.assertEqual(event.attempts, 6)
            self.assertEqual(event.status, v.E_FAILED)
            self.assertIsNone(event.next_attempt_at)
            self.assertEqual(event.last_error, "RuntimeError")  # a code, never the message
            self.assertEqual(intake.retry_due(now=clock + timedelta(days=1)), 0)
        self.assertFalse(Message.objects.exists())

    def test_db_68_reprocess_failed_event(self):
        event = self._failing_event()
        with mock.patch.object(intake, "apply", side_effect=RuntimeError("boom")):
            intake.process_event(event.pk)
        client = APIClient()
        client.force_authenticate(self.agent)
        url = f"/api/v1/messaging/webhook-events/{event.pk}/reprocess/"
        self.assertEqual(client.post(url, {}, format="json").status_code, 403)
        client.force_authenticate(self.admin)
        response = client.post(url, {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], v.E_PROCESSED)
        self.assertTrue(Message.objects.filter(provider_message_id="m_text_0001").exists())
        audit = AuditEvent.objects.get(action="messaging.event_reprocessed")
        self.assertEqual(audit.metadata["previous_status"], v.E_FAILED)
        self.assertEqual(client.post(url, {}, format="json").status_code, 409)

    def test_db_69_health_states_and_token_yes_no(self):
        now = timezone.now()
        quiet = account(v.INSTAGRAM, "IG_5001")  # never received anything
        stale = account(v.WHATSAPP, "PNID_7101")
        ChannelAccount.objects.filter(pk=stale.pk).update(last_event_at=now - timedelta(hours=25))
        ChannelAccount.objects.filter(pk=self.page.pk).update(
            last_event_at=now - timedelta(minutes=5),
            last_error_at=now - timedelta(minutes=10),
            last_error_code="meta_190",
            credential_ref="SYNTHPAGE",
        )
        health.refresh(now=now)
        with mock.patch.dict(os.environ, {"FTEC_META_TOKEN_SYNTHPAGE": "synthetic-token-value"}):
            snapshot = health.snapshot(now=now)
        states = {row["external_id"]: row for row in snapshot["accounts"]}
        self.assertEqual(states["IG_5001"]["health_state"], "unknown")
        self.assertEqual(states["PNID_7101"]["health_state"], "stale")
        self.assertEqual(states["PAGE_1001"]["health_state"], "failing")
        self.assertIs(states["PAGE_1001"]["token_configured"], True)
        self.assertIs(states["IG_5001"]["token_configured"], False)
        self.assertNotIn("synthetic-token-value", json.dumps(snapshot, default=str))
        self.assertTrue(quiet)
        # Five failed events in the last hour mark their own account failing (matched on the
        # account id in the payload; fixed 2026-12-29: failures used to count for every account).
        for _ in range(5):
            event = self._failing_event()
            with mock.patch.object(intake, "apply", side_effect=RuntimeError("x")):
                intake.process_event(event.pk)
        health.refresh(now=timezone.now())
        snapshot = health.snapshot()
        self.assertEqual(snapshot["events"]["failed"], 5)
        states = {row["external_id"]: row["health_state"] for row in snapshot["accounts"]}
        self.assertEqual(states["PAGE_1001"], "failing")
        self.assertEqual(states["IG_5001"], "unknown")
        self.assertEqual(states["PNID_7101"], "stale")
