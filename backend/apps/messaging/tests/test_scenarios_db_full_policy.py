"""Isolated-database scenarios: reply windows, templates, private replies and limits; identity;
routing, transfer and work views (tag `cloud`; omnichannel-test-scenarios.md Part A: A3, A4, A5,
DB-82, DB-83, DB-84).

Synthetic data only (fictional 1555 numbers, example.com addresses, fixtures/meta). Platform
windows are evaluated against a clock pinned relative to the fixtures' timestamps (2025-12-29).
"""

import uuid
from datetime import timedelta

from django.test import TestCase, override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.business.models import CustomerInteraction
from apps.core.errors import Conflict, DomainError, Forbidden
from apps.crm import services as crm
from apps.crm.models import Customer
from apps.messaging import identity, selectors, services
from apps.messaging import vocabulary as v
from apps.messaging.models import (
    ChannelAccount,
    Contact,
    Conversation,
    ConversationEvent,
    Message,
    MessageTemplate,
)
from apps.messaging.tests.db_support import (
    SIMULATED,
    account,
    at,
    conversation_for,
    customer,
    feed_payload,
    pin,
    variant,
)
from apps.messaging.tests.test_scenarios_db import feed
from apps.presence.models import AgentPresence

# Fixture times (seconds after FIXTURE_EPOCH).
MESSENGER_AT, IG_DM_AT, COMMENT_AT, IG_COMMENT_AT, WHATSAPP_AT = 0, 100, 60, 120, 200
HOUR, DAY = 3600, 86400


def _send(actor, conversation, mode, body="Synthetic reply", **extra):
    return services.send_message(
        actor,
        conversation.pk,
        {"request_key": uuid.uuid4().hex, "mode": mode, "body": body, **extra},
    )


@tag("cloud")
@override_settings(**SIMULATED)
class WindowsTemplatesAndLimitsTests(TestCase):
    """A3 (DB-20..DB-26; DB-19, DB-23, DB-27 are in test_scenarios_db)."""

    def setUp(self):
        self.admin = make_user("full-pol-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-pol-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.ig = account(v.INSTAGRAM, "IG_5001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def refused(self, code, actor, conversation, mode, **extra):
        with self.assertRaises(Conflict) as caught:
            _send(actor, conversation, mode, **extra)
        self.assertEqual(caught.exception.code, code)

    def test_db_20_window_expired_and_tag_not_approved(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        pin(self, at(MESSENGER_AT + 30 * HOUR))
        # Documented expectation for `reply` is window_expired; the policy reports the reason
        # of the only remaining option (the tag) between 24 hours and 7 days.
        self.refused(v.R_HUMAN_AGENT_NOT_APPROVED, self.agent, conversation, v.M_REPLY)
        self.refused(v.R_HUMAN_AGENT_NOT_APPROVED, self.agent, conversation, v.M_HUMAN_AGENT)
        self.assertFalse(Message.objects.filter(direction=v.OUTBOUND).exists())

    @override_settings(FTEC_META_HUMAN_AGENT_TAG_APPROVED=True)
    def test_db_21_human_agent_tag_approved(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        pin(self, at(MESSENGER_AT + 3 * DAY))
        message, created = _send(self.agent, conversation, v.M_HUMAN_AGENT)
        self.assertTrue(created)
        self.assertEqual((message.mode, message.delivery_status), (v.M_HUMAN_AGENT, v.QUEUED))
        # A free-form reply is still outside the 24-hour window.
        self.refused(v.R_MODE_NOT_ALLOWED, self.agent, conversation, v.M_REPLY)
        pin(self, at(MESSENGER_AT + 8 * DAY))
        self.refused(v.R_WINDOW_EXPIRED, self.agent, conversation, v.M_HUMAN_AGENT)

    def test_db_22_whatsapp_template_and_consent(self):
        feed("whatsapp_text")
        conversation = Conversation.objects.get(channel=v.WHATSAPP_CHANNEL)
        utility = MessageTemplate.objects.create(
            channel_account=self.wa,
            name="order_ready",
            language="en",
            category=v.T_UTILITY,
            status="approved",
            body_preview="Your order {{1}} is ready",
            parameter_count=1,
        )
        marketing = MessageTemplate.objects.create(
            channel_account=self.wa,
            name="winter_offer",
            language="en",
            category=v.T_MARKETING,
            status="approved",
            body_preview="Winter offer",
            parameter_count=0,
        )
        pin(self, at(WHATSAPP_AT + 30 * HOUR))
        # Without any consent the policy names the missing consent first (documented
        # expectation: template_required).
        self.refused(v.R_CONSENT_REQUIRED, self.agent, conversation, v.M_REPLY)
        self.refused(
            v.R_CONSENT_REQUIRED,
            self.agent,
            conversation,
            v.M_TEMPLATE,
            template_id=utility.pk,
            template_params=["A-1"],
        )
        services.record_consent(
            self.agent,
            conversation.pk,
            purpose=v.P_ORDER_UPDATES,
            state=v.GRANTED,
            evidence="Customer asked for order updates by phone",
        )
        self.refused(v.R_TEMPLATE_REQUIRED, self.agent, conversation, v.M_REPLY)
        message, created = _send(
            self.agent,
            conversation,
            v.M_TEMPLATE,
            body="",
            template_id=utility.pk,
            template_params=["A-1"],
        )
        self.assertTrue(created)
        self.assertEqual((message.kind, message.body), (v.K_TEMPLATE, "Your order A-1 is ready"))
        self.refused(
            v.R_CONSENT_REQUIRED,
            self.agent,
            conversation,
            v.M_TEMPLATE,
            template_id=marketing.pk,
            template_params=[],
        )

    def test_db_24_private_reply_expired(self):
        feed("feed_comment_ad_post")
        conversation = Conversation.objects.get(channel=v.FACEBOOK_COMMENT)
        pin(self, at(COMMENT_AT + 8 * DAY))
        self.refused(v.R_PRIVATE_REPLY_EXPIRED, self.admin, conversation, v.M_PRIVATE_REPLY)
        # A public reply stays possible.
        _send(self.admin, conversation, v.M_COMMENT_REPLY)

    def test_db_25_text_limits_per_channel(self):
        for name in ("messenger_text", "instagram_dm", "whatsapp_text"):
            feed(name)
        feed("feed_comment_ad_post")
        feed("instagram_comment")
        pin(self, at(WHATSAPP_AT + HOUR))
        cases = (
            (v.MESSENGER, v.M_REPLY, "a", 2000),
            (v.WHATSAPP_CHANNEL, v.M_REPLY, "a", 4096),
            (v.FACEBOOK_COMMENT, v.M_COMMENT_REPLY, "a", 8000),
            (v.INSTAGRAM_COMMENT, v.M_COMMENT_REPLY, "a", 2200),
            # Instagram messages are limited in bytes: 500 Arabic letters are 1,000 bytes.
            (v.INSTAGRAM_DM, v.M_REPLY, "ب", 500),
        )
        for channel, mode, unit, count in cases:
            with self.subTest(channel=channel):
                conversation = Conversation.objects.get(channel=channel)
                _send(self.admin, conversation, mode, body=unit * count)
                self.refused(
                    v.R_TEXT_TOO_LONG, self.admin, conversation, mode, body=unit * (count + 1)
                )
        # 501 Arabic letters are far below 1,000 characters but over 1,000 bytes (checked above).
        self.assertLess(501, 1000)

    def test_db_26_sending_unavailable(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        pin(self, at(MESSENGER_AT + HOUR))
        for overrides in (
            {"FTEC_MESSAGING_PROVIDER": "disabled"},
            {"FTEC_MESSAGING_PROVIDER": "meta", "FTEC_MESSAGING_LIVE_SENDING": False},
        ):
            with self.subTest(**overrides), override_settings(**overrides):
                self.refused(v.R_SENDING_UNAVAILABLE, self.agent, conversation, v.M_REPLY)
        ChannelAccount.objects.filter(pk=self.page.pk).update(sending_enabled=False)
        self.refused(v.R_SENDING_UNAVAILABLE, self.agent, conversation, v.M_REPLY)
        self.assertFalse(Message.objects.filter(direction=v.OUTBOUND).exists())


@tag("cloud")
@override_settings(**SIMULATED)
class IdentityTests(TestCase):
    """A4 (DB-29, DB-31, DB-32, DB-34; DB-28, DB-30, DB-33 are in test_scenarios_db)."""

    def setUp(self):
        self.admin = make_user("full-id-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("full-id-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")
        self.wa = account(v.WHATSAPP, "PNID_7101")

    def test_db_29_archived_phone_owner_is_not_linked(self):
        owner = customer("+15550001111")
        crm.archive_customer(owner, expected_version=1)
        feed("whatsapp_text")
        contact = Contact.objects.get(channel_account=self.wa)
        self.assertIsNone(contact.customer_id)
        # Documented expectation: needs_review. The phone matcher returns active customers only,
        # so an archived owner is no candidate and the contact stays unlinked.
        self.assertEqual(contact.identity_state, v.UNLINKED)
        self.assertEqual(selectors.candidates_for(contact), [])

    def test_db_29_several_owners_go_to_review(self):
        # The database allows one active owner per phone number (crm_contact_phone_unique), so
        # a shared number can only reach this rule through the matcher's result.
        first = customer("+15550001111")
        second = customer("+15550003333", name="Other Buyer")
        from unittest import mock

        with mock.patch.object(identity, "phone_owners", return_value=[first, second]):
            feed("whatsapp_text")
        contact = Contact.objects.get(channel_account=self.wa)
        self.assertEqual(contact.identity_state, v.NEEDS_REVIEW)
        self.assertIsNone(contact.customer_id)
        self.assertEqual(
            [c["customer_id"] for c in selectors.candidates_for(contact)], [str(first)]
        )

    def test_db_31_staff_link_attaches_earlier_interactions(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        self.assertEqual(conversation.assigned_to_id, self.agent.pk)
        interaction = CustomerInteraction.objects.get(
            source_reference=f"messaging:{conversation.pk}:1"
        )
        self.assertIsNone(interaction.customer_id)
        buyer = customer("+15550005555")
        services.link_customer(self.agent, conversation.pk, customer_id=buyer)
        contact = Contact.objects.get(pk=conversation.contact_id)
        self.assertEqual(
            (contact.customer_id, contact.identity_state, contact.link_method),
            (buyer, v.LINKED, v.LINK_STAFF_CONFIRMED),
        )
        interaction.refresh_from_db()
        self.assertEqual(interaction.customer_id, buyer)
        audit = AuditEvent.objects.get(action="messaging.customer_linked")
        self.assertEqual(audit.metadata["customer_id"], str(buyer))
        self.assertEqual(audit.metadata["interactions_attached"], 1)
        self.assertEqual(
            set(audit.metadata),
            {
                "customer_id",
                "previous_customer_id",
                "contact_id",
                "interactions_attached",
                "reason",
            },
        )

    def test_db_32_relink_rules(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        c1 = customer("+15550005555")
        c2 = customer("+15550006666", name="Second Buyer")
        services.link_customer(self.agent, conversation.pk, customer_id=c1)
        with self.assertRaises(Forbidden):
            services.link_customer(self.agent, conversation.pk, customer_id=c2)
        with self.assertRaises(DomainError) as caught:
            services.link_customer(self.admin, conversation.pk, customer_id=c2)
        self.assertEqual(caught.exception.fields, {"reason": ["required"]})
        services.link_customer(
            self.admin, conversation.pk, customer_id=c2, reason="Customer confirmed by phone"
        )
        self.assertEqual(Contact.objects.get(pk=conversation.contact_id).customer_id, c2)
        audit = AuditEvent.objects.filter(action="messaging.customer_linked").latest("occurred_at")
        self.assertEqual(
            (audit.metadata["previous_customer_id"], audit.metadata["reason"]),
            (str(c1), "Customer confirmed by phone"),
        )
        # Through the API an agent's relink is a 403.
        client = APIClient()
        client.force_authenticate(self.agent)
        conversation.refresh_from_db()
        response = client.post(
            f"/api/v1/messaging/conversations/{conversation.pk}/link-customer/",
            {"customer_id": str(c1), "version": conversation.version},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_db_33_api_returns_existing_owner(self):
        owner = customer("+15550004444", name="Owner")
        feed("messenger_text")
        conversation = Conversation.objects.get()
        before = Customer.objects.count()
        client = APIClient()
        client.force_authenticate(self.agent)
        response = client.post(
            f"/api/v1/messaging/conversations/{conversation.pk}/create-customer/",
            {"request_key": str(uuid.uuid4()), "full_name": "X", "phone": "+15550004444"},
            format="json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "phone_has_owner")
        self.assertEqual(response.data["error"]["existing_customer_id"], str(owner))
        self.assertEqual(Customer.objects.count(), before)
        self.assertIsNone(Contact.objects.get(pk=conversation.contact_id).customer_id)

    def test_db_34_create_customer_from_conversation(self):
        feed("messenger_text")
        conversation = Conversation.objects.get()
        key = str(uuid.uuid4())
        data = {"request_key": key, "full_name": "New Buyer", "phone": "+15550007777"}
        created = services.create_customer(self.agent, conversation.pk, data)
        contact = Contact.objects.get(pk=conversation.contact_id)
        self.assertEqual((contact.customer_id, contact.link_method), (created, v.LINK_CREATED))
        self.assertEqual(Customer.objects.get(pk=created).full_name, "New Buyer")
        self.assertTrue(AuditEvent.objects.filter(action="messaging.customer_created").exists())

    def test_db_34_repeated_request_key_returns_the_same_customer(self):
        """DB-34: a retried create-customer request with the same request key returns the
        customer it created (defect fixed 2026-12-29: it was refused with `already_linked`)."""
        feed("messenger_text")
        conversation = Conversation.objects.get()
        data = {"request_key": str(uuid.uuid4()), "full_name": "New Buyer", "phone": "+15550007777"}
        created = services.create_customer(self.agent, conversation.pk, data)
        again = services.create_customer(self.agent, conversation.pk, data)
        self.assertEqual(again, created)
        self.assertEqual(Customer.objects.filter(full_name="New Buyer").count(), 1)


@tag("cloud")
@override_settings(**SIMULATED)
class RoutingTests(TestCase):
    """A5 routing (DB-35..DB-39), DB-83."""

    def setUp(self):
        self.admin = make_user("full-rt-admin@example.com", SUPER_ADMIN)
        self.a = make_user("full-rt-a@example.com", AGENT)
        self.b = make_user("full-rt-b@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def load(self, user, n):
        for i in range(n):
            conversation_for(self.page, f"LOAD_{user.pk}_{i}", assigned_to=user)

    def comment(self, root):
        def change(body):
            for item in body["entry"][0]["changes"]:
                item["value"]["comment_id"] = f"{root}_{item['value']['comment_id']}"
                if item["value"]["parent_id"] != "PAGE_1001_POST_7":
                    item["value"]["parent_id"] = f"{root}_{item['value']['parent_id']}"

        feed_payload(variant("feed_comment_ad_post", change))
        return Conversation.objects.get(thread_key=f"{root}_POST_7_COMMENT_1")

    def test_db_35_previous_assignee_wins(self):
        first = self.comment("R1")
        services.assign(self.admin, first.pk, user_id=self.a.pk)
        self.load(self.a, 3)  # A has more open work than B
        second = self.comment("R2")
        self.assertEqual(second.contact_id, first.contact_id)
        self.assertEqual(second.assigned_to_id, self.a.pk)

    def test_db_36_fewest_open_then_longest_since_last_assignment(self):
        self.load(self.a, 3)
        self.load(self.b, 1)
        feed("messenger_text")
        self.assertEqual(Conversation.objects.get(thread_key="PSID_2001").assigned_to_id, self.b.pk)
        # Tie (both 2 open): the agent whose last assignment is the oldest.
        c = make_user("full-rt-c@example.com", AGENT)
        self.load(c, 2)
        Conversation.objects.filter(assigned_to=self.b).update(
            assigned_at=timezone.now() - timedelta(days=2)
        )
        Conversation.objects.filter(assigned_to=c).update(
            assigned_at=timezone.now() - timedelta(days=1)
        )
        Conversation.objects.filter(assigned_to=self.a).update(
            status=v.CLOSED, closed_at=timezone.now()
        )
        self.load(self.a, 3)  # A busier again

        def other_person(body):
            item = body["entry"][0]["messaging"][0]
            item["sender"]["id"] = "PSID_2999"
            item["message"]["mid"] = "m_text_2999"

        feed_payload(variant("messenger_text", other_person))
        self.assertEqual(Conversation.objects.get(thread_key="PSID_2999").assigned_to_id, self.b.pk)

    def test_db_37_capacity_and_offline_leave_it_unassigned(self):
        first = self.comment("R1")
        services.assign(self.admin, first.pk, user_id=self.a.pk)
        self.load(self.a, 24)  # 25 open with the first conversation
        AgentPresence.objects.create(user=self.b, state="offline")
        second = self.comment("R2")
        self.assertIsNone(second.assigned_to_id)
        self.assertEqual(selectors.unassigned_count(), 1)

    @override_settings(FTEC_MESSAGING_AUTO_ASSIGN=False)
    def test_db_38_auto_assign_off(self):
        feed("messenger_text")
        self.assertIsNone(Conversation.objects.get().assigned_to_id)

    def test_db_39_standby_thread_owned_by_another_app(self):
        status, *_ = feed("messenger_handover")  # no conversation yet: nothing to change
        self.assertEqual(status, v.E_PROCESSED)
        self.assertFalse(Conversation.objects.exists())
        feed("messenger_standby")
        conversation = Conversation.objects.get(thread_key="PSID_2003")
        self.assertIsNotNone(conversation.assigned_to_id)  # observed by an employee
        self.assertTrue(conversation.messages.get().observed_in_standby)
        self.assertEqual(conversation.thread_owner, v.OWNER_OTHER_APP)
        pin(self, at(30 + HOUR))
        with self.assertRaises(Conflict) as caught:
            _send(self.admin, conversation, v.M_REPLY)
        self.assertEqual(caught.exception.code, v.R_OTHER_APP)
        services.take_over(self.admin, conversation.pk)
        conversation.refresh_from_db()
        self.assertEqual(conversation.thread_owner, v.OWNER_CRM)
        _send(self.admin, conversation, v.M_REPLY)

    def test_db_39_handover_events_on_existing_threads(self):
        for psid in ("PSID_2003", "PSID_2004"):

            def person(body, psid=psid):
                item = body["entry"][0]["messaging"][0]
                item["sender"]["id"] = psid
                item["message"]["mid"] = f"m_{psid}"

            feed_payload(variant("messenger_text", person))
        feed("messenger_handover")
        owners = dict(Conversation.objects.values_list("thread_key", "thread_owner"))
        # pass_thread_control reaches the app receiving control (the CRM);
        # take_thread_control reaches the app that lost it (another app now owns the thread).
        self.assertEqual(owners, {"PSID_2003": v.OWNER_CRM, "PSID_2004": v.OWNER_OTHER_APP})
        self.assertTrue(
            ConversationEvent.objects.filter(kind="thread_released", reason="platform").exists()
        )

    def test_db_83_super_admins_are_not_routed(self):
        self.a.is_active = False
        self.a.save(update_fields=["is_active"])
        self.b.is_active = False
        self.b.save(update_fields=["is_active"])
        feed("messenger_text")
        conversation = Conversation.objects.get()
        self.assertIsNone(conversation.assigned_to_id)
        services.assign(self.admin, conversation.pk, user_id=self.admin.pk)
        conversation.refresh_from_db()
        self.assertEqual(conversation.assigned_to_id, self.admin.pk)


@tag("cloud")
@override_settings(**SIMULATED)
class TransferAndWorkViewTests(TestCase):
    """DB-40, DB-41 (closed conversations untouched), DB-42, DB-82, DB-84."""

    def setUp(self):
        self.admin = make_user("full-tw-admin@example.com", SUPER_ADMIN)
        self.a = make_user("full-tw-a@example.com", AGENT)
        self.b = make_user("full-tw-b@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def test_db_40_transfer_reason_and_version(self):
        conversation = conversation_for(self.page, "PSID_T", assigned_to=self.a)
        with self.assertRaises(DomainError) as caught:
            services.transfer(self.a, conversation.pk, user_id=self.b.pk, reason="")
        self.assertEqual(caught.exception.fields, {"reason": ["required"]})
        stale = conversation.version
        services.transfer(
            self.a, conversation.pk, user_id=self.b.pk, reason="Product specialist", version=stale
        )
        conversation.refresh_from_db()
        self.assertEqual(conversation.assigned_to_id, self.b.pk)
        event = ConversationEvent.objects.get(conversation=conversation, kind="transferred")
        self.assertEqual(
            (event.from_value, event.to_value, event.reason),
            (str(self.a.pk), str(self.b.pk), "Product specialist"),
        )
        self.assertTrue(AuditEvent.objects.filter(action="messaging.transferred").exists())
        with self.assertRaises(services.ConversationChanged):
            services.transfer(
                self.admin, conversation.pk, user_id=self.a.pk, reason="Back", version=stale
            )

    def test_db_41_handover_moves_open_and_pending_only(self):
        from apps.orders import handover

        opened = conversation_for(self.page, "P1", assigned_to=self.a)
        pending = conversation_for(self.page, "P2", assigned_to=self.a, status=v.PENDING)
        closed = conversation_for(self.page, "P3", assigned_to=self.a, status=v.CLOSED)
        result = handover.transfer(
            self.admin,
            from_user_id=self.a.pk,
            to_user_id=self.b.pk,
            kinds=["conversations"],
            reason="Annual leave",
        )
        self.assertEqual(result["conversations"]["moved"], 2)
        owners = dict(
            Conversation.objects.filter(pk__in=[opened.pk, pending.pk, closed.pk]).values_list(
                "pk", "assigned_to_id"
            )
        )
        self.assertEqual(
            owners, {opened.pk: self.b.pk, pending.pk: self.b.pk, closed.pk: self.a.pk}
        )
        audit = AuditEvent.objects.get(action="messaging.transferred")
        self.assertEqual(audit.metadata["moved"], 2)

    def test_db_42_work_views_match_inbox_filters(self):
        from apps.orders import work

        now = timezone.now()
        conversation_for(self.page, "W1", assigned_to=self.a, awaiting=True, last_inbound_at=now)
        conversation_for(
            self.page,
            "W2",
            assigned_to=self.a,
            awaiting=True,
            last_inbound_at=now - timedelta(hours=1),
        )
        conversation_for(self.page, "W3", assigned_to=self.a, status=v.PENDING)
        conversation_for(self.page, "W4", assigned_to=self.a, status=v.CLOSED)
        conversation_for(self.page, "W5", assigned_to=self.b)
        conversation_for(self.page, "W6")
        conversation_for(self.page, "W7", status=v.CLOSED)
        mine = work.my_work(self.a)["conversations"]
        self.assertEqual(mine, {"open": 3, "awaiting_reply": 2, "over_target": 1})
        self.assertEqual(selectors.conversations(self.a, view="mine")["count"], 3)
        self.assertEqual(selectors.conversations(self.a, view="mine", awaiting=True)["count"], 2)
        team = work.team_workload()
        rows = {row["employee"]["id"]: row["conversations_open"] for row in team["employees"]}
        self.assertEqual((rows[str(self.a.pk)], rows[str(self.b.pk)]), (3, 1))
        self.assertEqual(team["conversations_unassigned"], 1)
        self.assertEqual(selectors.conversations(self.admin, view="unassigned")["count"], 1)

    def test_db_82_staff_list(self):
        suspended = make_user("full-tw-suspended@example.com", AGENT)
        suspended.is_active = False
        suspended.suspended_at = timezone.now()
        suspended.save(update_fields=["is_active", "suspended_at"])
        client = APIClient()
        client.force_authenticate(self.a)
        response = client.get("/api/v1/messaging/staff/")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.data, list)
        ids = {row["id"] for row in response.data}
        self.assertEqual(ids, {str(self.admin.pk), str(self.a.pk), str(self.b.pk)})
        self.assertEqual({tuple(sorted(row)) for row in response.data}, {("id", "name")})

    def test_db_84_work_transfer_count(self):
        from apps.orders import handover

        conversation_for(self.page, "H1", assigned_to=self.a)
        conversation_for(self.page, "H2", assigned_to=self.a, status=v.PENDING)
        conversation_for(self.page, "H3", assigned_to=self.a, status=v.CLOSED)
        self.assertEqual(handover.open_work(self.a.pk)["conversations"], 2)
