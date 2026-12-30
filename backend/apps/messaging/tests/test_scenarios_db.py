"""Database-backed journeys of omnichannel conversations (tag `cloud`; B045-B048 / T033-T036).

Synthetic data only (fictional 1555 numbers, example.com addresses). They create and roll back
records, so they run only against an isolated, disposable test database; without one they are
reported BLOCKED. Never run them against the shared database.

Covered: inbound -> conversation -> automatic assignment -> reply -> delivery status; webhook and
send idempotency; append-only triggers; identity auto-link by WhatsApp phone; lead ad ->
opportunity; sales workspace conversation link; work handover kind; analytics numbers.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.crm import services as crm
from apps.leads.models import Opportunity
from apps.messaging import analytics, intake, outbound, services, signatures
from apps.messaging import vocabulary as v
from apps.messaging.models import (
    ChannelAccount,
    Conversation,
    ConversationEvent,
    ConversationLink,
    ConversationNote,
    LeadAdSubmission,
    Message,
    WebhookEvent,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "meta"
# The fixtures carry fixed platform timestamps (2025-12-29, epoch 1767000000..1767000400). Tests
# whose outcome depends on platform windows pin "now" relative to them instead of the wall clock.
FIXTURE_EPOCH = datetime.fromtimestamp(1767000000, tz=UTC)
SIMULATED = {
    "FTEC_MESSAGING_PROVIDER": "simulated",
    "FTEC_ENVIRONMENT": "test",
    "FTEC_MESSAGING_AUTO_ASSIGN": True,
}


def payload(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def feed(name):
    body = json.dumps(payload(name)).encode()
    event, created = intake.store("meta", payload(name), signatures.body_digest(body))
    return intake.process_event(event.pk), event, created


def account(platform, external_id):
    return ChannelAccount.objects.create(
        platform=platform,
        external_id=external_id,
        display_name=f"Sample {platform}",
        status=v.ACCOUNT_ACTIVE,
        receive_enabled=True,
        sending_enabled=True,
    )


@tag("cloud")
@override_settings(**SIMULATED)
class InboundToReplyJourneyTests(TestCase):
    def setUp(self):
        self.admin = make_user("msg-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("msg-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def test_inbound_assign_reply_status(self):
        status, *_ = feed("messenger_text")
        self.assertEqual(status, v.E_PROCESSED)
        conversation = Conversation.objects.get(channel=v.MESSENGER)
        self.assertEqual(conversation.assigned_to_id, self.agent.pk)  # the only eligible agent
        self.assertTrue(conversation.awaiting_reply)
        self.assertTrue(
            ConversationEvent.objects.filter(conversation=conversation, kind="opened").exists()
        )
        # Agents send only inside the window; the simulated adapter delivers.
        conversation.last_inbound_at = timezone.now()
        conversation.save(update_fields=["last_inbound_at"])
        message, created = services.send_message(
            self.agent, conversation.pk, {"request_key": "k-1", "mode": v.M_REPLY, "body": "Hello"}
        )
        self.assertTrue(created)
        self.assertEqual(outbound.deliver(message.pk), v.SENT)
        message.refresh_from_db()
        self.assertTrue(message.provider_message_id)
        conversation.refresh_from_db()
        self.assertFalse(conversation.awaiting_reply)
        self.assertIsNotNone(conversation.first_response_at)
        self.assertTrue(
            ConversationEvent.objects.filter(
                conversation=conversation, kind="first_response"
            ).exists()
        )
        services.change_status(
            self.agent, conversation.pk, status=v.CLOSED, version=conversation.version
        )

    def test_replies_are_idempotent_per_request_key(self):
        feed("messenger_text")
        conversation = Conversation.objects.get(channel=v.MESSENGER)
        conversation.last_inbound_at = timezone.now()
        conversation.save(update_fields=["last_inbound_at"])
        first, _ = services.send_message(
            self.agent, conversation.pk, {"request_key": "k", "mode": "reply", "body": "A"}
        )
        again, created = services.send_message(
            self.agent, conversation.pk, {"request_key": "k", "mode": "reply", "body": "A"}
        )
        self.assertFalse(created)
        self.assertEqual(first.pk, again.pk)

    def test_repeated_webhook_creates_nothing_new(self):
        feed("whatsapp_text")
        _, event, created = feed("whatsapp_text")
        self.assertFalse(created)
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(Message.objects.filter(provider_message_id="wamid.TEXT0001").count(), 1)

    def test_out_of_order_statuses_end_at_read(self):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        Message.objects.create(
            conversation=conversation,
            channel_account=self.wa,
            direction=v.OUTBOUND,
            kind=v.K_TEXT,
            body="x",
            provider_message_id="wamid.OUT0100",
            sender_user=self.agent,
            mode=v.M_REPLY,
            delivery_status=v.SENT,
        )
        feed("whatsapp_status_out_of_order")
        self.assertEqual(
            Message.objects.get(provider_message_id="wamid.OUT0100").delivery_status, v.READ
        )

    def test_unknown_account_is_ignored_and_kept(self):
        status, event, _ = feed("instagram_dm")
        self.assertEqual(status, v.E_IGNORED)
        event.refresh_from_db()
        self.assertEqual(event.last_error, "unknown_account")

    def test_story_media_is_never_stored(self):
        account(v.INSTAGRAM, "IG_5001")
        feed("instagram_story_mention")
        mention = Message.objects.get(provider_message_id="ig_mid_0002")
        self.assertEqual(mention.media_state, v.MEDIA_NOT_STORED_POLICY)

    def test_ad_comment_and_private_reply_once(self):
        feed("feed_comment_ad_post")
        conversation = Conversation.objects.get(channel=v.FACEBOOK_COMMENT)
        self.assertEqual(conversation.messages.count(), 2)
        self.assertTrue(conversation.attributions.filter(source=v.A_AD_COMMENT).exists())
        # One hour after the comment: inside Meta's 7-day private-reply window.
        pinned = mock.patch(
            "django.utils.timezone.now", return_value=FIXTURE_EPOCH + timedelta(hours=1)
        )
        pinned.start()
        self.addCleanup(pinned.stop)
        services.send_message(
            self.admin,
            conversation.pk,
            {"request_key": "p1", "mode": v.M_PRIVATE_REPLY, "body": "DM"},
        )
        from apps.core.errors import Conflict

        with self.assertRaises(Conflict):
            services.send_message(
                self.admin,
                conversation.pk,
                {"request_key": "p2", "mode": v.M_PRIVATE_REPLY, "body": "DM"},
            )


@tag("cloud")
@override_settings(**SIMULATED)
class IntegrityTests(TestCase):
    def setUp(self):
        self.agent = make_user("msg-agent2@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        feed("messenger_text")
        self.conversation = Conversation.objects.get()

    def test_messages_are_append_only(self):
        message = Message.objects.get()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Message.objects.filter(pk=message.pk).update(body="changed")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Message.objects.filter(pk=message.pk).delete()
        Message.objects.filter(pk=message.pk).update(media_state=v.MEDIA_EXPIRED)  # allowed

    def test_provider_id_written_once(self):
        message = Message.objects.get()
        with self.assertRaises(DatabaseError), transaction.atomic():
            Message.objects.filter(pk=message.pk).update(provider_message_id="other")

    def test_notes_and_events_are_append_only(self):
        note = ConversationNote.objects.create(
            conversation=self.conversation, author=self.agent, body="n"
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            ConversationNote.objects.filter(pk=note.pk).update(body="x")
        event = ConversationEvent.objects.first()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ConversationEvent.objects.filter(pk=event.pk).delete()

    def test_conversations_are_never_deleted(self):
        with self.assertRaises(DatabaseError), transaction.atomic():
            Conversation.objects.filter(pk=self.conversation.pk).delete()


@tag("cloud")
@override_settings(**SIMULATED)
class IdentityAndSalesTests(TestCase):
    def setUp(self):
        self.admin = make_user("msg-admin3@example.com", SUPER_ADMIN)
        self.agent = make_user("msg-agent3@example.com", AGENT)
        self.wa = account(v.WHATSAPP, "PNID_7101")
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def test_single_phone_owner_is_linked_automatically(self):
        customer = crm.register_customer(
            idempotency_key=f"t-{uuid.uuid4()}", full_name="Sample Buyer", phone="+15550001111"
        ).customer_id
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        self.assertEqual(conversation.contact.customer_id, customer)
        self.assertEqual(conversation.contact.link_method, v.LINK_PHONE_MATCH)

    def test_facebook_identity_is_never_matched_automatically(self):
        feed("messenger_text")
        self.assertEqual(Conversation.objects.get().contact.identity_state, v.UNLINKED)

    def test_create_customer_refuses_an_owned_phone(self):
        crm.register_customer(
            idempotency_key=f"t-{uuid.uuid4()}", full_name="Owner", phone="+15550004444"
        )
        feed("messenger_text")
        conversation = Conversation.objects.get()
        with self.assertRaises(services.PhoneHasOwner):
            services.create_customer(
                self.admin,
                conversation.pk,
                {"request_key": str(uuid.uuid4()), "full_name": "X", "phone": "+15550004444"},
            )

    def test_lead_from_conversation(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        opportunity, created = services.open_lead(
            self.admin,
            conversation.pk,
            {"request_key": uuid.uuid4(), "kind": "enquiry", "interest_summary": "Wardrobe"},
        )
        self.assertTrue(created)
        self.assertEqual(opportunity.source_channel, "facebook")
        self.assertTrue(
            ConversationLink.objects.filter(
                kind=v.LINK_OPPORTUNITY, object_id=opportunity.pk
            ).exists()
        )

    def test_lead_ad_becomes_an_opportunity(self):
        feed("leadgen")
        submission = LeadAdSubmission.objects.get(leadgen_id="LEAD_0000001")
        self.assertEqual(submission.status, v.L_PROCESSED)
        self.assertEqual(submission.opportunity.source_channel, "meta_lead_ad")
        self.assertNotIn("date_of_birth", json.dumps(submission.field_data))

    def test_workspace_outcome_links_the_conversation(self):
        from apps.orders import workspace

        customer = crm.register_customer(
            idempotency_key=f"t-{uuid.uuid4()}", full_name="Sample Buyer", phone="+15550001111"
        ).customer_id
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        # Opportunity outcomes need calls.handle_calls (agents; B043), and agents act only on the
        # conversations assigned to them.
        conversation.assigned_to = self.agent
        conversation.save(update_fields=["assigned_to"])
        row, _ = workspace.save_outcome(
            self.agent,
            {
                "request_key": uuid.uuid4(),
                "customer_id": customer,
                "outcome": "lead",
                "sales_channel": "whatsapp",
                "direction": "inbound",
                "notes": "Synthetic",
                "conversation_id": conversation.pk,
            },
        )
        self.assertTrue(
            ConversationLink.objects.filter(
                conversation=conversation, object_id=row.opportunity_id
            ).exists()
        )

    def test_handover_moves_conversations(self):
        from apps.orders import handover

        other = make_user("msg-agent4@example.com", AGENT)
        feed("messenger_text")
        conversation = Conversation.objects.get()
        conversation.assigned_to = self.agent
        conversation.save(update_fields=["assigned_to"])
        result = handover.transfer(
            self.admin,
            from_user_id=self.agent.pk,
            to_user_id=other.pk,
            kinds=["conversations"],
            reason="Annual leave",
        )
        self.assertEqual(result["conversations"]["moved"], 1)
        self.assertEqual(handover.open_work(other.pk)["conversations"], 1)

    def test_analytics_counts(self):
        feed("messenger_text")
        feed("whatsapp_text")
        # Messages carry the fixtures' platform times; events are recorded now.
        data = analytics.overview(
            date_from=FIXTURE_EPOCH - timedelta(days=1),
            date_to=timezone.now() + timedelta(minutes=1),
        )
        rows = {r["channel"]: r for r in data["channels"]}
        self.assertEqual(rows[v.MESSENGER]["inbound"], 1)
        self.assertEqual(rows[v.WHATSAPP_CHANNEL]["opened"], 1)
        self.assertEqual(data["totals"]["inbound"], 2)
        self.assertEqual(Opportunity.objects.count(), 0)
