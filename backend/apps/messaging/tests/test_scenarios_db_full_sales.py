"""Isolated-database scenarios: sales, service and lead handoffs; Lead Ads, attribution and
reports; AI assistance and automation; permissions and production safety (tag `cloud`;
omnichannel-test-scenarios.md Part A: A6, A7, A8, A10 except the activation-approval and
data-deletion scenarios, DB-80, DB-81, DB-85).

Synthetic data only (fictional 1555 numbers, example.com addresses, fixtures/meta).
"""

import json
import os
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TestCase, override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.core.errors import NotFound
from apps.crm.models import Customer
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.messaging import analytics, assist, attribution, leadads, registry, selectors, services
from apps.messaging import vocabulary as v
from apps.messaging.adapters.simulated import SimulatedProvider
from apps.messaging.models import (
    AiSuggestion,
    Attribution,
    AutomationDelivery,
    ChannelAccount,
    Conversation,
    ConversationEvent,
    ConversationLink,
    LeadAdSubmission,
    Message,
    WebhookEvent,
)
from apps.messaging.tests.db_support import (
    FIXTURE_EPOCH,
    SIMULATED,
    account,
    at,
    conversation_for,
    customer,
    feed_payload,
    grant,
    pin,
    variant,
)
from apps.messaging.tests.test_scenarios_db import feed
from apps.orders import services as order_services
from apps.orders import vocabulary as ov
from apps.orders import workspace
from apps.orders.models import Order, Payment, SalesInteraction

AUTOMATION_SECRET = "synthetic-automation-secret"
AUTOMATION_URL = "/api/v1/messaging/automation/events/"


class hidden_conversation_table:
    """Inside the test transaction, make messaging_conversation absent (as before migration
    messaging.0001), then roll the rename back. PostgreSQL DDL is transactional."""

    class _Rollback(Exception):
        pass

    def __enter__(self):
        self._atomic = transaction.atomic()
        self._atomic.__enter__()
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE messaging_conversation RENAME TO messaging_conversation_x")
        return self

    def __exit__(self, exc_type, exc, tb):
        self._atomic.__exit__(self._Rollback, self._Rollback(), None)
        return False


def order_data(customer_id, **extra):
    return {
        "request_key": uuid.uuid4(),
        "customer_id": customer_id,
        "sales_channel": ov.CHANNEL_WHATSAPP,
        "lines": [{"title": "Custom wardrobe", "quantity": 1, "unit_price": Decimal("1000")}],
        "delivery_charge": Decimal("100"),
        **extra,
    }


def outcome(customer_id, name, conversation=None, **extra):
    data = {
        "request_key": uuid.uuid4(),
        "customer_id": customer_id,
        "outcome": name,
        "sales_channel": ov.CHANNEL_WHATSAPP,
        "direction": "inbound",
        "notes": "Synthetic conversation",
        **extra,
    }
    if conversation is not None:
        data["conversation_id"] = conversation.pk
    return data


@tag("cloud")
@override_settings(**SIMULATED)
class HandoffTests(TestCase):
    """A6 (DB-43 repeat key, DB-44..DB-48), DB-80, DB-85."""

    def setUp(self):
        self.admin = make_user("full-ho-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-ho-agent@example.com", AGENT)
        self.other = make_user("full-ho-agent2@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def whatsapp(self, assigned_to=None):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        if assigned_to is not None:
            conversation.assigned_to = assigned_to
            conversation.save(update_fields=["assigned_to"])
        return conversation

    def test_db_43_db_85_lead_is_idempotent_and_audited_without_content(self):
        c1 = customer("+15550001111")
        conversation = self.whatsapp(assigned_to=self.agent)
        self.assertEqual(conversation.contact.customer_id, c1)
        key = uuid.uuid4()
        data = {"request_key": key, "kind": "enquiry", "interest_summary": "Wardrobe 2 m"}
        first, created = services.open_lead(self.agent, conversation.pk, data)
        again, created_again = services.open_lead(self.agent, conversation.pk, data)
        self.assertEqual((created, created_again, again.pk), (True, False, first.pk))
        self.assertEqual(
            (first.source_channel, first.customer_id, first.registration),
            ("whatsapp", c1, lv.REGISTERED),
        )
        self.assertEqual(
            ConversationLink.objects.filter(kind=v.LINK_OPPORTUNITY, object_id=first.pk).count(),
            1,
        )
        audit = AuditEvent.objects.get(action="messaging.lead_created")
        text = json.dumps(audit.metadata)
        self.assertNotIn("Wardrobe", text)
        self.assertNotIn("15550001111", text)
        self.assertNotIn("I want to order a bed", text)
        self.assertEqual(audit.target_id, str(first.pk))

    def test_db_44_lead_for_an_unlinked_contact(self):
        conversation = self.whatsapp(assigned_to=self.agent)
        self.assertIsNone(conversation.contact.customer_id)
        before = Customer.objects.count()
        opportunity, _ = services.open_lead(
            self.agent, conversation.pk, {"request_key": uuid.uuid4(), "kind": "enquiry"}
        )
        self.assertIsNone(opportunity.customer_id)
        self.assertEqual(opportunity.registration, lv.PENDING)
        self.assertEqual(opportunity.contact_e164, "+15550001111")
        self.assertEqual(opportunity.contact_name, "Sample Buyer")
        self.assertEqual(Customer.objects.count(), before)

    def test_db_45_service_case_from_a_linked_conversation(self):
        c1 = customer("+15550001111")
        conversation = self.whatsapp()
        order, _ = order_services.create_order(self.admin, order_data(c1))
        case, created = services.open_case(
            self.admin,
            conversation.pk,
            {
                "request_key": uuid.uuid4(),
                "category": "delivery_issue",
                "subject": "Late delivery",
                "order_id": order.pk,
            },
        )
        self.assertTrue(created)
        self.assertEqual((case.customer_id, case.order_id), (c1, order.pk))
        self.assertTrue(
            ConversationLink.objects.filter(
                conversation=conversation, kind=v.LINK_CASE, object_id=case.pk
            ).exists()
        )

    def test_db_46_order_outcome_links_and_rolls_back_together(self):
        c1 = customer("+15550001111")
        conversation = self.whatsapp()
        row, created = workspace.save_outcome(
            self.admin,
            outcome(
                c1,
                "order",
                conversation,
                lines=[{"title": "Custom bed", "quantity": 1, "unit_price": Decimal("2000")}],
            ),
        )
        self.assertTrue(created)
        self.assertIsNotNone(row.order_id)
        self.assertTrue(
            ConversationLink.objects.filter(
                conversation=conversation, kind=v.LINK_ORDER, object_id=row.order_id
            ).exists()
        )
        # A failure while linking rolls back the outcome, the order and the interaction.
        orders_before = Order.objects.count()
        rows_before = SalesInteraction.objects.count()
        with (
            mock.patch.object(services, "link_workspace_outcome", side_effect=RuntimeError("x")),
            self.assertRaises(RuntimeError),
        ):
            workspace.save_outcome(
                self.admin,
                outcome(
                    c1,
                    "order",
                    conversation,
                    lines=[{"title": "Custom bed", "quantity": 1, "unit_price": Decimal("2000")}],
                ),
            )
        self.assertEqual(Order.objects.count(), orders_before)
        self.assertEqual(SalesInteraction.objects.count(), rows_before)

    def test_db_47_inaccessible_conversation_is_refused(self):
        c1 = customer("+15550001111")
        conversation = self.whatsapp(assigned_to=self.other)
        with self.assertRaises(NotFound):
            workspace.save_outcome(self.agent, outcome(c1, "lead", conversation))
        self.assertFalse(SalesInteraction.objects.exists())
        self.assertFalse(Opportunity.objects.exists())
        self.assertFalse(ConversationLink.objects.exists())

    def test_db_48_outcomes_change_no_lifecycle_payment_or_delivery(self):
        c1 = customer("+15550001111")
        conversation = self.whatsapp(assigned_to=self.agent)
        stage = Customer.objects.get(pk=c1).lifecycle_stage
        workspace.save_outcome(self.agent, outcome(c1, "lead", conversation))
        row, _ = workspace.save_outcome(
            self.admin,
            outcome(
                c1,
                "order",
                conversation,
                lines=[{"title": "Custom bed", "quantity": 1, "unit_price": Decimal("2000")}],
            ),
        )
        order = Order.objects.get(pk=row.order_id)
        self.assertEqual(Customer.objects.get(pk=c1).lifecycle_stage, stage)
        self.assertEqual(order.status, ov.O_CONFIRMED)
        self.assertIsNone(order.delivered_at)
        self.assertFalse(Payment.objects.filter(order=order).exists())

    def test_db_80_social_lead_source_guard(self):
        c1 = customer("+15550001111")
        with hidden_conversation_table():
            self.assertFalse(selectors.available())
            before, _ = workspace.save_outcome(
                self.agent, outcome(c1, "lead", sales_channel=ov.CHANNEL_FACEBOOK)
            )
            self.assertEqual(before.opportunity.source_channel, lv.CHANNEL_OTHER)
        self.assertTrue(selectors.available())
        after, _ = workspace.save_outcome(
            self.agent, outcome(c1, "lead", sales_channel=ov.CHANNEL_FACEBOOK)
        )
        self.assertEqual(after.opportunity.source_channel, "facebook")


@tag("cloud")
@override_settings(**SIMULATED)
class LeadAdsAndAttributionTests(TestCase):
    """A7 (DB-49..DB-55), DB-81."""

    def setUp(self):
        self.admin = make_user("full-la-admin@example.com", SUPER_ADMIN)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def agent(self, email="full-la-agent@example.com"):
        return make_user(email, AGENT)

    @override_settings(FTEC_MESSAGING_PROVIDER="meta", FTEC_META_LEADS_RETRIEVAL_APPROVED=False)
    def test_db_49_retrieval_not_approved_then_retried(self):
        self.agent()
        ChannelAccount.objects.filter(pk=self.page.pk).update(credential_ref="SYNTHPAGE")
        feed("leadgen")
        submission = LeadAdSubmission.objects.get(leadgen_id="LEAD_0000001")
        self.assertEqual(submission.status, v.L_NOT_APPROVED)
        self.assertEqual(submission.field_data, {})
        response = {
            "field_data": [
                {"name": "full_name", "values": ["Sample Lead"]},
                {"name": "email", "values": ["lead@example.com"]},
            ],
            "campaign_id": "CAMP_SYNTH_9",
            "ad_id": "AD_3003",
        }
        with (
            override_settings(FTEC_META_LEADS_RETRIEVAL_APPROVED=True),
            mock.patch.dict(os.environ, {"FTEC_META_TOKEN_SYNTHPAGE": "synthetic-token"}),
            mock.patch("apps.messaging.adapters.meta._call", return_value=(200, response)) as call,
        ):
            self.assertEqual(leadads.retry_waiting(), 1)
        self.assertEqual(call.call_count, 1)
        submission.refresh_from_db()
        self.assertEqual(submission.status, v.L_PROCESSED)
        self.assertEqual(submission.campaign_id, "CAMP_SYNTH_9")

    def test_db_50_single_phone_owner_and_follow_up_target(self):
        agent = self.agent()
        c1 = customer("+15550008888")
        fields = [
            {"name": "full_name", "values": ["Sample Lead"]},
            {"name": "phone_number", "values": ["+15550008888"]},
            {"name": "email", "values": ["lead@example.com"]},
            {"name": "date_of_birth", "values": ["1990-01-01"]},
            {"name": "which_size", "values": ["King"]},
        ]
        fetched = SimulatedProvider().fetch_lead(None, "LEAD_0000001")
        fetched = type(fetched)(ok=True, field_data=fields, campaign_id="sim-campaign")
        clock = timezone.now()
        with (
            mock.patch.object(SimulatedProvider, "fetch_lead", return_value=fetched),
            mock.patch("django.utils.timezone.now", return_value=clock),
        ):
            feed("leadgen")
        submission = LeadAdSubmission.objects.get()
        self.assertEqual(submission.status, v.L_PROCESSED)
        self.assertEqual(
            submission.field_data,
            {
                "full_name": "Sample Lead",
                "phone": "+15550008888",
                "email": "lead@example.com",
                "answers": {"which_size": "King"},
            },
        )
        self.assertEqual(submission.customer_id, c1)
        opportunity = submission.opportunity
        self.assertEqual(
            (opportunity.source_channel, opportunity.customer_id, opportunity.owner_id),
            ("meta_lead_ad", c1, agent.pk),
        )
        self.assertEqual(opportunity.follow_up_due_at, clock + timedelta(minutes=15))
        attribution_row = Attribution.objects.get(pk=submission.attribution_id)
        self.assertEqual(
            (attribution_row.source, attribution_row.ad_id, attribution_row.opportunity_id),
            (v.A_LEAD_AD, "AD_3003", opportunity.pk),
        )

    def test_db_51_db_81_waiting_lead_and_assignment_permissions(self):
        feed("leadgen")  # no eligible agent: Super Admins are not routed
        submission = LeadAdSubmission.objects.get()
        self.assertEqual(submission.status, v.L_AWAITING_ASSIGNMENT)
        self.assertIsNone(submission.opportunity_id)
        marketer = make_user("full-la-marketer@example.com", AGENT)
        grant(marketer, "messaging", "view_marketing")
        self.assertTrue(marketer.has_perm("messaging.view_marketing"))
        client = APIClient()
        client.force_authenticate(marketer)
        url = f"/api/v1/messaging/lead-ads/{submission.pk}/assign/"
        self.assertEqual(
            client.post(url, {"user_id": str(marketer.pk)}, format="json").status_code, 403
        )
        self.assertEqual(client.get("/api/v1/messaging/lead-ads/").status_code, 200)
        client.force_authenticate(self.admin)
        response = client.post(url, {"user_id": str(self.admin.pk)}, format="json")
        self.assertEqual(response.status_code, 200)
        submission.refresh_from_db()
        self.assertEqual(submission.status, v.L_PROCESSED)
        self.assertEqual(str(submission.opportunity_id), response.data["opportunity_id"])
        self.assertEqual(submission.opportunity.owner_id, self.admin.pk)
        self.assertTrue(
            AuditEvent.objects.filter(action="messaging.lead_assigned", actor=self.admin).exists()
        )

    def test_db_52_duplicate_leadgen_id(self):
        self.agent()
        feed("leadgen")
        status, _, created = feed_payload(variant("leadgen"))
        self.assertTrue(created)
        self.assertEqual(status, v.E_PROCESSED)
        self.assertEqual(LeadAdSubmission.objects.count(), 1)
        self.assertEqual(Opportunity.objects.count(), 1)

    def test_db_53_click_to_message_referrals(self):
        self.agent()
        feed("whatsapp_referral")
        wa = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        self.assertEqual(wa.window_basis, v.WINDOW_CLICK_TO_MESSAGE)
        row = wa.referral_attribution
        self.assertEqual(
            (row.source, row.ad_id, row.ctwa_clid),
            (v.A_CLICK_TO_MESSAGE, "AD_3002", "CTWA_CLID_SYNTH_1"),
        )
        feed("messenger_referral")
        messenger = Conversation.objects.get(channel=v.MESSENGER)
        self.assertEqual(messenger.window_basis, v.WINDOW_CLICK_TO_MESSAGE)
        self.assertEqual(messenger.referral_attribution.source, v.A_CLICK_TO_MESSAGE)
        # The referral event and the message's referral describe the same ad click.
        self.assertEqual(
            Attribution.objects.filter(conversation=messenger, source=v.A_CLICK_TO_MESSAGE).count(),
            1,
        )

    def test_db_54_conversion_report_basis(self):
        agent = self.agent()
        buyer = customer("+15550002222", name="Ad Visitor")
        feed("whatsapp_referral")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        self.assertEqual(conversation.contact.customer_id, buyer)
        attribution.record_insight(
            day=timezone.now().date(),
            ad_id="AD_3002",
            spend=Decimal("500.00"),
            campaign_id="CAMP_SYNTH_1",
            campaign_name="Sofa sale",
        )
        LeadAdSubmission.objects.create(
            channel_account=self.page,
            leadgen_id="LEAD_SYNTH_54",
            campaign_id="CAMP_SYNTH_1",
            status=v.L_AWAITING_ASSIGNMENT,
        )
        delivered, _ = order_services.create_order(self.admin, order_data(buyer))
        order_services.change_order_status(
            self.admin, delivered.pk, status=ov.O_DELIVERED, expected_version=delivered.version
        )
        order_services.create_order(self.admin, order_data(buyer))  # confirmed only
        cancelled, _ = order_services.create_order(self.admin, order_data(buyer))
        order_services.change_order_status(
            self.admin,
            cancelled.pk,
            status=ov.O_CANCELLED,
            expected_version=cancelled.version,
            reason="Customer changed mind",
        )
        now = timezone.now()
        report = analytics.marketing(
            date_from=now - timedelta(days=1), date_to=now + timedelta(days=1)
        )
        self.assertEqual(report["revenue_basis"], "native_delivered_completed")
        row = next(r for r in report["campaigns"] if r["campaign_id"] == "CAMP_SYNTH_1")
        self.assertEqual(
            (row["spend"], row["leads"], row["orders"], row["revenue"]),
            ("500.00", 1, 3, "1100.00"),
        )
        self.assertEqual((row["cost_per_lead"], row["return_on_spend"]), ("500.00", "2.20"))
        self.assertEqual(row["conversations"], 1)
        # Outside the attribution window only orders linked to the conversation count.
        with override_settings(FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS=0):
            report = analytics.marketing(
                date_from=now - timedelta(days=1), date_to=now + timedelta(days=1)
            )
            row = next(r for r in report["campaigns"] if r["campaign_id"] == "CAMP_SYNTH_1")
            self.assertEqual((row["orders"], row["revenue"]), (0, "0.00"))
            ConversationLink.objects.create(
                conversation=conversation, kind=v.LINK_ORDER, object_id=delivered.pk
            )
            report = analytics.marketing(
                date_from=now - timedelta(days=1), date_to=now + timedelta(days=1)
            )
            row = next(r for r in report["campaigns"] if r["campaign_id"] == "CAMP_SYNTH_1")
            self.assertEqual((row["orders"], row["revenue"]), (1, "1100.00"))
        self.assertTrue(agent)

    def test_db_55_marketing_needs_view_marketing(self):
        agent = self.agent()
        client = APIClient()
        client.force_authenticate(agent)
        for url in ("/api/v1/messaging/analytics/marketing/", "/api/v1/messaging/lead-ads/"):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 403)
        client.force_authenticate(self.admin)
        self.assertEqual(client.get("/api/v1/messaging/analytics/marketing/").status_code, 200)


@tag("cloud")
@override_settings(**SIMULATED)
class ConversationAnalyticsTests(TestCase):
    """DB-56."""

    def setUp(self):
        self.admin = make_user("full-an-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-an-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def reply(self, conversation, when):
        with mock.patch("django.utils.timezone.now", return_value=when):
            services.send_message(
                self.agent,
                conversation.pk,
                {"request_key": uuid.uuid4().hex, "mode": v.M_REPLY, "body": "Hello"},
            )

    def test_db_56_overview_employees_and_my_stats(self):
        feed("messenger_text")
        feed("whatsapp_text")
        messenger = Conversation.objects.get(channel=v.MESSENGER)
        whatsapp = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        self.reply(messenger, at(0 + 600))  # 10 minutes: within the 15-minute target
        self.reply(whatsapp, at(200 + 1800))  # 30 minutes: over the target
        start, end = FIXTURE_EPOCH - timedelta(days=1), timezone.now() + timedelta(days=1)
        data = analytics.overview(date_from=start, date_to=end)
        self.assertEqual(
            (
                data["totals"]["first_response_avg_seconds"],
                data["totals"]["first_response_median_seconds"],
                data["totals"]["within_target_pct"],
            ),
            (1200, 1200, 50.0),
        )
        self.assertEqual((data["totals"]["inbound"], data["totals"]["outbound"]), (2, 2))
        rows = {r["channel"]: r for r in data["channels"]}
        self.assertEqual(rows[v.MESSENGER]["first_response_avg_seconds"], 600)
        self.assertEqual(rows[v.WHATSAPP_CHANNEL]["within_target_pct"], 0.0)
        people = analytics.employees(date_from=start, date_to=end)["employees"]
        mine = next(r for r in people if r["employee"]["id"] == str(self.agent.pk))
        self.assertEqual(
            (mine["messages_sent"], mine["replied_conversations"], mine["within_target_pct"]),
            (2, 2, 50.0),
        )
        client = APIClient()
        client.force_authenticate(self.agent)
        params = {"date_from": start.isoformat(), "date_to": end.isoformat()}
        stats = client.get("/api/v1/messaging/my-stats/", params)
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.data["first_response_avg_seconds"], 1200)
        for url in (
            "/api/v1/messaging/analytics/overview/",
            "/api/v1/messaging/analytics/employees/",
        ):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 403)
        client.force_authenticate(self.admin)
        self.assertEqual(client.get("/api/v1/messaging/analytics/overview/").status_code, 200)


@tag("cloud")
@override_settings(**SIMULATED)
class AssistantAndAutomationTests(TestCase):
    """A8 (DB-57..DB-63)."""

    def setUp(self):
        self.admin = make_user("full-ai-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-ai-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.client = APIClient()

    def assist(self, conversation, kind):
        self.client.force_authenticate(self.agent)
        return self.client.post(
            f"/api/v1/messaging/conversations/{conversation.pk}/assist/",
            {"kind": kind},
            format="json",
        )

    @override_settings(FTEC_MESSAGING_AI_ENGINE="disabled")
    def test_db_57_assistant_disabled(self):
        feed("messenger_text")
        response = self.assist(Conversation.objects.get(), "summary")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "ai_unavailable")
        self.assertFalse(AiSuggestion.objects.exists())

    @override_settings(FTEC_MESSAGING_AI_ENGINE="simulated")
    def test_db_58_assistant_simulated_sends_nothing(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        results = {}
        for kind in ("summary", "classification", "suggested_reply"):
            response = self.assist(conversation, kind)
            self.assertEqual(response.status_code, 201)
            results[kind] = response.data["content"]
        self.assertEqual(results["summary"]["inbound_count"], 1)
        self.assertEqual(results["classification"], {"intent": "price", "sentiment": "neu"})
        self.assertEqual(results["suggested_reply"]["intent"], "price")
        self.assertEqual(AiSuggestion.objects.filter(conversation=conversation).count(), 3)
        self.assertEqual(AuditEvent.objects.filter(action="messaging.ai_requested").count(), 3)
        self.assertFalse(Message.objects.filter(direction=v.OUTBOUND).exists())

    def automation(self, body: dict, *, timestamp=None, signature=None):
        from apps.messaging import signatures

        raw = json.dumps(body).encode()
        ts = int(time.time()) if timestamp is None else timestamp
        sig = signature or signatures.sign_automation(AUTOMATION_SECRET, ts, raw)
        return self.client.generic(
            "POST",
            AUTOMATION_URL,
            raw,
            content_type="application/json",
            HTTP_X_FTEC_TIMESTAMP=str(ts),
            HTTP_X_FTEC_SIGNATURE=sig,
        )

    def bot_message(self, event_id="evt-1", provider_id="m_bot_0001"):
        return {
            "type": "bot_message_recorded",
            "event_id": event_id,
            "platform": "facebook",
            "account_external_id": "PAGE_1001",
            "scoped_id": "PSID_2001",
            "provider_message_id": provider_id,
            "text": "Our team will contact you",
            "occurred_at": 1767000005,
        }

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET="")
    def test_db_59_automation_closed_without_secret(self):
        self.assertEqual(self.automation(self.bot_message()).status_code, 404)
        self.assertFalse(WebhookEvent.objects.exists())

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET=AUTOMATION_SECRET)
    def test_db_60_db_62_signature_replay_and_bot_message(self):
        feed("messenger_text")
        body = self.bot_message()
        self.assertEqual(self.automation(body, signature="sha256=" + "0" * 64).status_code, 401)
        self.assertEqual(self.automation(body, timestamp=int(time.time()) - 301).status_code, 401)
        ok = self.automation(body)
        self.assertEqual(ok.status_code, 200)
        self.assertIs(ok.data["duplicate"], False)
        stored = WebhookEvent.objects.get(source="automation")
        self.assertEqual(stored.status, v.E_PROCESSED)
        again = self.automation(body)
        self.assertEqual((again.status_code, again.data["duplicate"]), (200, True))
        bot = Message.objects.get(provider_message_id="m_bot_0001")
        self.assertEqual(
            (bot.direction, bot.sent_by_automation, bot.delivery_status),
            (v.OUTBOUND, True, v.SENT),
        )
        # Another event carrying the same provider message ID changes nothing.
        self.assertEqual(self.automation(self.bot_message(event_id="evt-2")).status_code, 200)
        self.assertEqual(Message.objects.filter(provider_message_id="m_bot_0001").count(), 1)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(WebhookEvent.objects.filter(source="automation").count(), 2)

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET=AUTOMATION_SECRET)
    def test_db_60_response_reports_the_processed_status(self):
        """DB-60: the response reports the processed status (defect fixed 2026-12-29: it
        returned the instance read before processing, `received`)."""
        feed("messenger_text")
        self.assertEqual(self.automation(self.bot_message()).data["status"], v.E_PROCESSED)

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET=AUTOMATION_SECRET)
    def test_db_61_handoff_requested(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        Conversation.objects.filter(pk=conversation.pk).update(
            thread_owner=v.OWNER_OTHER_APP, assigned_to=None, awaiting_reply=False
        )
        body = {
            "type": "handoff_requested",
            "event_id": "evt-handoff-1",
            "platform": "facebook",
            "account_external_id": "PAGE_1001",
            "scoped_id": "PSID_2001",
            "reason": "customer_asked_for_agent",
        }
        self.assertEqual(self.automation(body).status_code, 200)
        conversation.refresh_from_db()
        self.assertEqual(conversation.thread_owner, v.OWNER_CRM)
        self.assertEqual(conversation.assigned_to_id, self.agent.pk)
        self.assertTrue(conversation.awaiting_reply)
        event = ConversationEvent.objects.get(conversation=conversation, kind="thread_taken")
        self.assertEqual(event.reason, "customer_asked_for_agent")

    def test_db_63_outbox_only_when_configured(self):
        with override_settings(FTEC_MESSAGING_AUTOMATION_URL=""):
            feed("messenger_text")
        self.assertFalse(AutomationDelivery.objects.exists())

        def second(body):
            item = body["entry"][0]["messaging"][0]
            item["message"]["mid"] = "m_text_0063"
            item["message"]["text"] = "Private synthetic text 0063"

        with override_settings(FTEC_MESSAGING_AUTOMATION_URL="https://automation.example.com/hook"):
            feed_payload(variant("messenger_text", second))
        row = AutomationDelivery.objects.get()
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.payload["type"], "conversation_message")
        self.assertEqual(row.payload["conversation_id"], str(Conversation.objects.get().pk))
        self.assertNotIn("Private synthetic text", json.dumps(row.payload))


@tag("cloud")
@override_settings(**SIMULATED)
class PermissionsAndSafetyTests(TestCase):
    """A10 (DB-72..DB-77; the activation-approval checks are the coordinator's)."""

    def setUp(self):
        self.admin = make_user("full-pm-admin@example.com", SUPER_ADMIN)
        self.a = make_user("full-pm-a@example.com", AGENT)
        self.b = make_user("full-pm-b@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_db_72_agent_visibility(self):
        c1 = customer("+15550001111")
        own = conversation_for(self.wa, "A1", assigned_to=self.a)
        others = conversation_for(self.wa, "B1", assigned_to=self.b)
        conversation_for(self.wa, "U1")
        for row in (own, others):
            row.contact.customer_id = c1
            row.contact.identity_state = v.LINKED
            row.contact.link_method = v.LINK_STAFF_CONFIRMED
            row.contact.save(update_fields=["customer", "identity_state", "link_method"])
        client = self.client_for(self.a)
        mine = client.get("/api/v1/messaging/conversations/", {"view": "mine"})
        self.assertEqual([r["id"] for r in mine.data["results"]], [str(own.pk)])
        for view in ("unassigned", "all"):
            with self.subTest(view=view):
                self.assertEqual(
                    client.get("/api/v1/messaging/conversations/", {"view": view}).status_code,
                    403,
                )
        self.assertEqual(
            client.get(f"/api/v1/messaging/conversations/{others.pk}/").status_code, 404
        )
        self.assertEqual(
            client.get(f"/api/v1/messaging/conversations/{others.pk}/timeline/").status_code, 404
        )
        listing = client.get(f"/api/v1/messaging/customers/{c1}/conversations/")
        self.assertEqual([r["id"] for r in listing.data["results"]], [str(own.pk)])
        self.assertEqual(listing.data["count_hidden"], 1)

    def test_db_73_super_admin_sees_and_acts_on_everything(self):
        own = conversation_for(self.wa, "A1", assigned_to=self.a)
        conversation_for(self.wa, "U1")
        conversation_for(self.wa, "C1", status=v.CLOSED)
        client = self.client_for(self.admin)
        counts = {
            view: client.get("/api/v1/messaging/conversations/", {"view": view}).data["count"]
            for view in ("all", "unassigned", "closed")
        }
        self.assertEqual(counts, {"all": 3, "unassigned": 1, "closed": 1})
        response = client.post(
            f"/api/v1/messaging/conversations/{own.pk}/status/",
            {"status": v.PENDING, "version": own.version},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        audit = AuditEvent.objects.get(action="messaging.status_changed")
        self.assertEqual((audit.actor_id, audit.target_id), (self.admin.pk, str(own.pk)))

    @override_settings(FTEC_MESSAGING_PROVIDER="meta", FTEC_MESSAGING_LIVE_SENDING=False)
    def test_db_74_channel_administration(self):
        agent = self.client_for(self.a)
        urls = (
            "/api/v1/messaging/channel-accounts/",
            "/api/v1/messaging/templates/",
            "/api/v1/messaging/health/",
            "/api/v1/messaging/webhook-events/",
        )
        for url in urls:
            with self.subTest(url=url, who="agent"):
                self.assertEqual(agent.get(url).status_code, 403)
        admin = self.client_for(self.admin)
        for url in urls:
            with self.subTest(url=url, who="admin"):
                self.assertEqual(admin.get(url).status_code, 200)
        rows = admin.get("/api/v1/messaging/channel-accounts/").data["results"]
        page = next(r for r in rows if r["external_id"] == "PAGE_1001")
        self.assertIs(page["sending_enabled"], True)
        self.assertIs(page["effective_sending"], False)

    def test_db_75_audit_metadata_has_no_content(self):
        c1 = customer("+15550001111")
        feed("whatsapp_text")
        conversation = Conversation.objects.get()
        conversation.assigned_to = self.a
        conversation.save(update_fields=["assigned_to"])
        ChannelAccount.objects.filter(pk=self.wa.pk).update(credential_ref="SYNTHWA")
        pin(self, at(200 + 3600))
        with mock.patch.dict(os.environ, {"FTEC_META_TOKEN_SYNTHWA": "synthetic-token-value"}):
            services.send_message(
                self.a,
                conversation.pk,
                {"request_key": "audit-1", "mode": v.M_REPLY, "body": "Secret synthetic body"},
            )
            services.record_consent(
                self.a,
                conversation.pk,
                purpose=v.P_ORDER_UPDATES,
                state=v.GRANTED,
                evidence="Evidence synthetic text",
            )
            services.add_note(self.a, conversation.pk, body="Note synthetic text")
        other = customer("+15550006666", name="Second Buyer")
        services.link_customer(self.admin, conversation.pk, customer_id=other, reason="Checked")
        text = json.dumps(
            list(
                AuditEvent.objects.filter(action__startswith="messaging.").values_list(
                    "metadata", flat=True
                )
            )
        )
        for secret in (
            "Secret synthetic body",
            "Evidence synthetic",
            "Note synthetic",
            "15550001111",
            "+15550006666",
            "synthetic-token-value",
            "I want to order a bed",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, text)
        self.assertIn(str(c1), text)

    def test_db_76_simulated_components_refused_outside_test(self):
        for environment in ("development", "production"):
            with (
                self.subTest(environment=environment),
                override_settings(
                    FTEC_ENVIRONMENT=environment,
                    FTEC_MESSAGING_PROVIDER="simulated",
                    FTEC_MESSAGING_AI_ENGINE="simulated",
                ),
            ):
                with self.assertRaises(ImproperlyConfigured):
                    registry.get_provider()
                with self.assertRaises(ImproperlyConfigured):
                    assist.get_engine()
                self.assertFalse(registry.sending_available())
                self.assertFalse(registry.can_send(self.page))
                self.assertFalse(assist.engine_available())
        self.assertIsInstance(registry.get_provider(), SimulatedProvider)
        for overrides in (
            {"FTEC_ENVIRONMENT": "development"},
            {"FTEC_TEST_DATABASE_CONFIGURED": False},
            {"FTEC_MESSAGING_PROVIDER": "disabled"},
        ):
            with (
                self.subTest(**overrides),
                override_settings(**overrides),
                self.assertRaises(CommandError),
            ):
                call_command("messaging_simulate", "--fixture", "messenger_text.json")
        self.assertFalse(WebhookEvent.objects.exists())

    def test_db_77_before_migration_nothing_breaks(self):
        from apps.orders import handover, work

        conversation_for(self.page, "X1", assigned_to=self.a)
        with hidden_conversation_table():
            self.assertFalse(selectors.available())
            self.assertIsNone(work.my_work(self.a)["conversations"])
            team = work.team_workload()
            self.assertIsNone(team["conversations_unassigned"])
            self.assertEqual({row["conversations_open"] for row in team["employees"]}, {0})
            self.assertEqual(handover.open_work(self.a.pk)["conversations"], 0)
            result = handover.transfer(
                self.admin,
                from_user_id=self.a.pk,
                to_user_id=self.b.pk,
                kinds=["conversations"],
                reason="Annual leave",
            )
            self.assertNotIn("conversations", result)
        self.assertEqual(handover.open_work(self.a.pk)["conversations"], 1)
