"""Offline checks of the omnichannel API and integrations (no database; SimpleTestCase).

URL resolution, permission gating with fake users, serializers, the public intake endpoints
(404 when disabled, 401 bad signature, 413 too large, 400 malformed, 200 with the store mocked),
the automation endpoint, the create-customer conflict envelope, the work-view integration
guarded by `messaging.selectors.available()`, and the conversation row payload.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import resolve
from rest_framework.test import APIRequestFactory

from apps.messaging import automation, intake, selectors, services, signatures
from apps.messaging import permissions as p
from apps.messaging import vocabulary as v
from apps.messaging.api import serializers as s
from apps.messaging.api import views

ENABLED = {
    "FTEC_MESSAGING_WEBHOOKS_ENABLED": True,
    "FTEC_META_APP_SECRET": "app-secret",
    "FTEC_META_WEBHOOK_VERIFY_TOKEN": "verify-token",
}
URL = "/api/v1/messaging/webhooks/meta/"


class FakeUser(SimpleNamespace):
    def __init__(self, *perms, pk="u1"):
        super().__init__(
            pk=pk,
            perms=set(perms),
            is_superuser=False,
            is_staff=False,
            is_authenticated=True,
            full_name="Sample Employee",
        )

    def has_perm(self, perm):
        return perm in self.perms


def allowed(view_class, user) -> bool:
    request = SimpleNamespace(user=user, method="GET")
    return all(perm().has_permission(request, None) for perm in view_class.permission_classes)


class RouteTests(SimpleTestCase):
    def test_every_route_resolves(self):
        cid = uuid.uuid4()
        routes = {
            "vocabulary/": views.VocabularyView,
            "staff/": views.StaffView,
            "conversations/": views.ConversationsView,
            f"conversations/{cid}/": views.ConversationDetailView,
            f"conversations/{cid}/timeline/": views.TimelineView,
            f"conversations/{cid}/messages/": views.MessagesView,
            f"conversations/{cid}/notes/": views.NotesView,
            f"conversations/{cid}/assign/": views.AssignView,
            f"conversations/{cid}/transfer/": views.TransferView,
            f"conversations/{cid}/status/": views.StatusView,
            f"conversations/{cid}/link-customer/": views.LinkCustomerView,
            f"conversations/{cid}/create-customer/": views.CreateCustomerView,
            f"conversations/{cid}/lead/": views.LeadView,
            f"conversations/{cid}/case/": views.CaseView,
            f"conversations/{cid}/consent/": views.ConsentView,
            f"conversations/{cid}/take-over/": views.TakeOverView,
            f"conversations/{cid}/release/": views.ReleaseView,
            f"conversations/{cid}/assist/": views.AssistView,
            f"messages/{cid}/retry/": views.MessageRetryView,
            f"customers/{cid}/conversations/": views.CustomerConversationsView,
            "my-stats/": views.MyStatsView,
            "channel-accounts/": views.ChannelAccountsView,
            f"channel-accounts/{cid}/": views.ChannelAccountDetailView,
            "health/": views.HealthView,
            "webhook-events/": views.WebhookEventsView,
            f"webhook-events/{cid}/reprocess/": views.WebhookEventReprocessView,
            "templates/": views.TemplatesView,
            f"templates/{cid}/": views.TemplateDetailView,
            "lead-ads/": views.LeadAdsView,
            f"lead-ads/{cid}/assign/": views.LeadAdAssignView,
            f"lead-ads/{cid}/retry/": views.LeadAdRetryView,
            "analytics/overview/": views.OverviewView,
            "analytics/employees/": views.EmployeesView,
            "analytics/marketing/": views.MarketingView,
            "webhooks/meta/": views.MetaWebhookView,
            "webhooks/meta/data-deletion/": views.DataDeletionView,
            "automation/events/": views.AutomationEventsView,
        }
        for path, view in routes.items():
            match = resolve(f"/api/v1/messaging/{path}")
            self.assertIs(match.func.view_class, view, path)

    def test_workspace_accepts_a_conversation(self):
        from apps.orders.api.serializers import WorkspaceOutcomeIn

        self.assertIn("conversation_id", WorkspaceOutcomeIn().fields)


class PermissionGatingTests(SimpleTestCase):
    AGENT = FakeUser(p.HANDLE)
    ADMIN = FakeUser(*p.ALL, "orders.supervise_work")
    NOBODY = FakeUser("orders.manage_orders")

    def test_inbox_needs_handle_or_view_all(self):
        for view in (
            views.ConversationsView,
            views.MessagesView,
            views.LeadView,
            views.CaseView,
            views.CreateCustomerView,
            views.CustomerConversationsView,
            views.MyStatsView,
        ):
            self.assertTrue(allowed(view, self.AGENT), view)
            self.assertTrue(allowed(view, FakeUser(p.VIEW_ALL)), view)
            self.assertFalse(allowed(view, self.NOBODY), view)

    def test_admin_screens(self):
        for view in (
            views.ChannelAccountsView,
            views.HealthView,
            views.WebhookEventsView,
            views.TemplatesView,
            views.WebhookEventReprocessView,
        ):
            self.assertFalse(allowed(view, self.AGENT), view)
            self.assertTrue(allowed(view, FakeUser(p.MANAGE_CHANNELS)), view)

    def test_assignment_and_analytics(self):
        self.assertFalse(allowed(views.AssignView, self.AGENT))
        self.assertTrue(allowed(views.AssignView, FakeUser(p.ASSIGN)))
        for view in (views.OverviewView, views.EmployeesView):
            self.assertFalse(allowed(view, self.AGENT))
            self.assertTrue(allowed(view, FakeUser(p.VIEW_ALL)))
        self.assertFalse(allowed(views.MarketingView, FakeUser(p.VIEW_ALL)))
        self.assertTrue(allowed(views.MarketingView, FakeUser(p.VIEW_MARKETING)))

    def test_lead_assignment_needs_marketing_and_supervision(self):
        self.assertFalse(allowed(views.LeadAdAssignView, FakeUser(p.VIEW_MARKETING)))
        self.assertFalse(allowed(views.LeadAdAssignView, FakeUser("orders.supervise_work")))
        self.assertTrue(
            allowed(views.LeadAdAssignView, FakeUser(p.VIEW_MARKETING, "orders.supervise_work"))
        )
        self.assertTrue(allowed(views.LeadAdsView, FakeUser(p.VIEW_MARKETING)))

    def test_native_superusers_are_never_allowed(self):
        root = FakeUser(*p.ALL)
        root.is_superuser = True
        self.assertFalse(allowed(views.ConversationsView, root))
        self.assertFalse(allowed(views.HealthView, root))

    def test_agents_access_only_assigned_conversations(self):
        mine = SimpleNamespace(assigned_to_id="u1")
        other = SimpleNamespace(assigned_to_id="u2")
        self.assertTrue(p.can_access(self.AGENT, mine))
        self.assertFalse(p.can_access(self.AGENT, other))
        self.assertTrue(p.can_access(FakeUser(p.VIEW_ALL), other))
        self.assertFalse(p.can_access(self.NOBODY, mine))

    def test_agents_cannot_open_the_all_or_unassigned_views(self):
        from apps.core.errors import Forbidden

        for view in ("all", "unassigned"):
            with self.assertRaises(Forbidden):
                selectors.conversations(self.AGENT, view=view)

    def test_public_endpoints_need_no_session(self):
        for view in (views.MetaWebhookView, views.DataDeletionView, views.AutomationEventsView):
            self.assertEqual(view.authentication_classes, [])
        self.assertEqual(views.MetaWebhookView.throttle_scope, "meta_webhook")
        self.assertEqual(views.AutomationEventsView.throttle_scope, "automation_webhook")


class SerializerTests(SimpleTestCase):
    def test_send_input(self):
        ok = s.SendIn(data={"request_key": "k1", "mode": "reply", "body": "Hi"})
        self.assertTrue(ok.is_valid(), ok.errors)
        self.assertFalse(s.SendIn(data={"request_key": "k1", "mode": "shout"}).is_valid())
        self.assertFalse(s.SendIn(data={"mode": "reply"}).is_valid())

    def test_transfer_needs_a_reason(self):
        self.assertFalse(s.TransferIn(data={"user_id": str(uuid.uuid4()), "version": 1}).is_valid())

    def test_list_query_defaults(self):
        q = s.ListQuery(data={})
        self.assertTrue(q.is_valid())
        self.assertEqual(q.validated_data["view"], "mine")
        self.assertEqual(q.validated_data["page_size"], 25)
        self.assertFalse(s.ListQuery(data={"page_size": 1000}).is_valid())

    def test_range_query_maps_from_and_to(self):
        q = s.RangeQuery(data={"from": "2026-12-01T00:00:00Z", "to": "2026-12-29T00:00:00Z"})
        self.assertTrue(q.is_valid(), q.errors)
        self.assertEqual(q.validated_data["date_from"].day, 1)

    def test_account_credential_ref_is_a_slug(self):
        base = {"platform": "facebook", "external_id": "P1", "display_name": "Page"}
        self.assertTrue(s.AccountCreateIn(data={**base, "credential_ref": "PAGE_1"}).is_valid())
        self.assertFalse(s.AccountCreateIn(data={**base, "credential_ref": "bad ref!"}).is_valid())

    def test_lead_kinds(self):
        key = str(uuid.uuid4())
        self.assertTrue(s.LeadIn(data={"request_key": key, "kind": "enquiry"}).is_valid())
        self.assertFalse(s.LeadIn(data={"request_key": key, "kind": "quote_request"}).is_valid())


def signed_post(body: bytes, signature=None, **extra):
    factory = APIRequestFactory()
    headers = {"HTTP_X_HUB_SIGNATURE_256": signature or signatures.sign("app-secret", body)}
    headers.update(extra)
    return factory.post(URL, data=body, content_type="application/json", **headers)


class MetaIntakeEndpointTests(SimpleTestCase):
    view = staticmethod(views.MetaWebhookView.as_view())

    @override_settings(FTEC_MESSAGING_WEBHOOKS_ENABLED=False)
    def test_disabled_endpoint_is_not_found(self):
        self.assertEqual(self.view(signed_post(b"{}")).status_code, 404)
        get = APIRequestFactory().get(URL, {"hub.mode": "subscribe"})
        self.assertEqual(self.view(get).status_code, 404)

    @override_settings(
        FTEC_MESSAGING_WEBHOOKS_ENABLED=True,
        FTEC_META_APP_SECRET="",
        FTEC_META_WEBHOOK_VERIFY_TOKEN="x",
    )
    def test_missing_secret_keeps_the_endpoint_closed(self):
        self.assertEqual(self.view(signed_post(b"{}")).status_code, 404)

    @override_settings(**ENABLED)
    def test_handshake(self):
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-token",
            "hub.challenge": "777",
        }
        response = self.view(APIRequestFactory().get(URL, params))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"777")
        self.assertEqual(response["Content-Type"], "text/plain")
        bad = self.view(APIRequestFactory().get(URL, {**params, "hub.verify_token": "nope"}))
        self.assertEqual(bad.status_code, 403)

    @override_settings(**ENABLED)
    def test_bad_signature_is_401(self):
        body = b'{"object":"page","entry":[]}'
        self.assertEqual(self.view(signed_post(body, signature="sha256=00")).status_code, 401)

    @override_settings(**ENABLED)
    def test_too_large_is_413(self):
        body = b"{" + b" " * (intake.MAX_BODY_BYTES + 1) + b"}"
        self.assertEqual(self.view(signed_post(body)).status_code, 413)

    @override_settings(**ENABLED)
    def test_malformed_json_is_400(self):
        body = b"not json"
        self.assertEqual(self.view(signed_post(body)).status_code, 400)
        self.assertEqual(self.view(signed_post(b"[1,2]")).status_code, 400)

    @override_settings(**ENABLED)
    def test_valid_event_is_stored_and_acknowledged(self):
        body = b'{"object":"page","entry":[]}'
        with mock.patch.object(intake, "receive", return_value=(object(), True)) as receive:
            response = self.view(signed_post(body))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"received": True})
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(receive.call_args[0][1], body)

    @override_settings(**ENABLED)
    def test_store_deduplicates_on_the_body_digest(self):
        body = b'{"object":"page","entry":[]}'
        with (
            mock.patch.object(services, "require_ready"),
            mock.patch.object(
                intake, "store", return_value=(SimpleNamespace(pk="e1"), False)
            ) as store,
            mock.patch.object(intake.transaction, "atomic", mock.MagicMock()),
            mock.patch.object(intake, "schedule") as schedule,
        ):
            event, created = intake.receive(
                {"X-Hub-Signature-256": signatures.sign("app-secret", body)}, body
            )
        self.assertFalse(created)
        self.assertEqual(store.call_args[0][2], signatures.body_digest(body))
        schedule.assert_not_called()

    @override_settings(**ENABLED)
    def test_data_deletion_rejects_an_unsigned_request(self):
        factory = APIRequestFactory()
        request = factory.post(
            f"{URL}data-deletion/",
            "signed_request=abc.def",
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(views.DataDeletionView.as_view()(request).status_code, 401)

    @override_settings(FTEC_MESSAGING_WEBHOOKS_ENABLED=False)
    def test_data_deletion_closed_when_disabled(self):
        request = APIRequestFactory().post(f"{URL}data-deletion/", {"signed_request": "x"})
        self.assertEqual(views.DataDeletionView.as_view()(request).status_code, 404)


class AutomationEndpointTests(SimpleTestCase):
    view = staticmethod(views.AutomationEventsView.as_view())
    path = "/api/v1/messaging/automation/events/"

    def post(self, body: bytes, ts=None, sig=None):
        import time

        ts = int(time.time()) if ts is None else ts
        sig = sig or signatures.sign_automation("auto-secret", ts, body)
        return APIRequestFactory().post(
            self.path,
            data=body,
            content_type="application/json",
            HTTP_X_FTEC_TIMESTAMP=str(ts),
            HTTP_X_FTEC_SIGNATURE=sig,
        )

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET="")
    def test_closed_without_secret(self):
        self.assertEqual(self.view(self.post(b"{}")).status_code, 404)

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET="auto-secret")
    def test_signature_and_replay_window(self):
        body = json.dumps({"type": "handoff_requested", "event_id": "e1"}).encode()
        self.assertEqual(self.view(self.post(body, sig="sha256=00")).status_code, 401)
        self.assertEqual(self.view(self.post(body, ts=1_000_000)).status_code, 401)

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET="auto-secret")
    def test_unknown_type_or_missing_event_id_is_400(self):
        self.assertEqual(self.view(self.post(b'{"type":"other","event_id":"e"}')).status_code, 400)
        self.assertEqual(self.view(self.post(b'{"type":"handoff_requested"}')).status_code, 400)

    @override_settings(FTEC_MESSAGING_AUTOMATION_SECRET="auto-secret")
    def test_valid_event_is_accepted(self):
        body = json.dumps({"type": "bot_message_recorded", "event_id": "e2"}).encode()
        with mock.patch.object(
            automation, "receive", return_value=(SimpleNamespace(status="processed"), True)
        ):
            response = self.view(self.post(body))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "processed")

    @override_settings(FTEC_MESSAGING_AUTOMATION_URL="")
    def test_outbox_is_written_only_with_a_url(self):
        with mock.patch("apps.messaging.models.AutomationDelivery.objects") as objects:
            automation.enqueue("conversation_message", None)
        objects.create.assert_not_called()


class CreateCustomerConflictTests(SimpleTestCase):
    def test_phone_owner_conflict_offers_linking(self):
        from rest_framework.test import force_authenticate

        request = APIRequestFactory().post(
            "/x/",
            {"request_key": str(uuid.uuid4()), "full_name": "A", "phone": "+15550001111"},
            format="json",
        )
        force_authenticate(request, user=FakeUser(p.HANDLE))
        existing = uuid.uuid4()
        with mock.patch.object(
            services, "create_customer", side_effect=services.PhoneHasOwner(existing)
        ):
            response = views.CreateCustomerView.as_view()(request, pk=uuid.uuid4())
        self.assertEqual(response.status_code, 409)
        error = response.data["error"]
        self.assertEqual(error["code"], "phone_has_owner")
        self.assertEqual(error["fields"], {"phone": ["has_owner"]})
        self.assertEqual(error["existing_customer_id"], str(existing))

    def test_policy_refusal_is_409_with_the_reason_code(self):
        from rest_framework.test import force_authenticate

        from apps.core.errors import Conflict

        request = APIRequestFactory().post(
            "/x/", {"request_key": "k1", "mode": "reply", "body": "Hi"}, format="json"
        )
        force_authenticate(request, user=FakeUser(p.HANDLE))
        with mock.patch.object(
            services, "send_message", side_effect=Conflict(code=v.R_WINDOW_EXPIRED)
        ):
            response = views.MessagesView.as_view()(request, pk=uuid.uuid4())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["error"]["code"], "window_expired")

    def test_staff_list_is_people_with_id_and_name(self):
        from rest_framework.test import force_authenticate

        request = APIRequestFactory().get("/x/")
        force_authenticate(request, user=FakeUser(p.HANDLE))
        people = [SimpleNamespace(pk="u9", full_name="Sample Agent")]
        with mock.patch(
            "apps.accounts.selectors.active_users_with_permission", return_value=people
        ) as query:
            response = views.StaffView.as_view()(request)
        self.assertEqual(response.data, [{"id": "u9", "name": "Sample Agent"}])
        query.assert_called_once_with("messaging", "handle_conversations")


class ReadinessTests(SimpleTestCase):
    def test_not_available_without_a_database(self):
        self.assertFalse(selectors.available())

    def test_actions_refuse_before_the_migration(self):
        with self.assertRaises(services.MessagingNotReady):
            services.require_ready()

    def test_my_work_has_no_conversation_section_before_the_migration(self):
        from apps.orders import work

        user = FakeUser(p.HANDLE)
        with mock.patch.object(work, "_messaging_available", return_value=False):
            result = work.my_work(user)
        self.assertIsNone(result["conversations"])

    def test_my_work_counts_conversations_when_available(self):
        from apps.orders import work

        user = FakeUser(p.HANDLE)
        with (
            mock.patch.object(work, "_messaging_available", return_value=True),
            mock.patch.object(
                selectors,
                "my_work_counts",
                return_value={"open": 3, "awaiting_reply": 1, "over_target": 0},
            ),
        ):
            result = work.my_work(user)
        self.assertEqual(result["conversations"]["open"], 3)

    def test_my_work_skips_the_check_without_permission(self):
        from apps.orders import work

        with mock.patch.object(work, "_messaging_available") as check:
            work.my_work(FakeUser())
        check.assert_not_called()

    def test_handover_offers_conversations(self):
        from apps.orders import handover

        self.assertIn("conversations", handover.KINDS)

    def test_vocabulary_payload(self):
        request = SimpleNamespace(user=FakeUser(p.HANDLE))
        with override_settings(
            FTEC_MESSAGING_PROVIDER="disabled", FTEC_MESSAGING_AI_ENGINE="disabled"
        ):
            response = views.VocabularyView().get(request)
        data = response.data
        self.assertFalse(data["sending_available"])
        self.assertFalse(data["ai_available"])
        self.assertFalse(data["can_view_all"])
        self.assertEqual(data["limits"]["instagram_dm"], {"max": 1000, "unit": "bytes"})
        self.assertEqual({c["code"] for c in data["channels"]}, set(v.CHANNELS))
        self.assertEqual(response["Cache-Control"], "no-store")


class ConversationRowTests(SimpleTestCase):
    def test_row_masks_the_phone_and_flags_over_target(self):
        now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
        account = SimpleNamespace(pk="a1", display_name="Main page", platform="whatsapp")
        contact = SimpleNamespace(
            display_name="Sample Buyer",
            username="",
            phone_e164="+15550001111",
            customer_id=None,
            customer=None,
            identity_state=v.UNLINKED,
        )
        conversation = SimpleNamespace(
            pk="c1",
            channel=v.WHATSAPP_CHANNEL,
            channel_account=account,
            contact=contact,
            status=v.OPEN,
            thread_owner=v.OWNER_CRM,
            assigned_to=None,
            last_message_at=now,
            last_message_preview="Hi",
            awaiting_reply=True,
            last_inbound_at=now - timedelta(minutes=20),
            window_basis=v.WINDOW_STANDARD,
            version=3,
        )
        row = selectors.conversation_row(conversation, now)
        self.assertEqual(row["contact"]["phone_masked"], "+15•••••1111")
        self.assertNotIn("+15550001111", json.dumps(row, default=str))
        self.assertTrue(row["over_target"])
        self.assertEqual(row["waiting_since"], now - timedelta(minutes=20))
        self.assertEqual(row["window_ends_at"], now + timedelta(hours=23, minutes=40))
        self.assertIsNone(row["customer"])
        self.assertEqual(row["version"], 3)

    def test_message_item_shape(self):
        message = SimpleNamespace(
            pk="m1",
            occurred_at=None,
            direction=v.OUTBOUND,
            kind=v.K_TEXT,
            body="Hello",
            sender_user=FakeUser(),
            sent_by_automation=False,
            mode=v.M_REPLY,
            delivery_status=v.SENT,
            error_code="",
            media_state=v.MEDIA_NONE,
            media_mime="",
            media_caption="",
            reply_to_id=None,
            private_reply_for_id=None,
            observed_in_standby=False,
            redacted_at=None,
        )
        item = selectors.message_item(message)
        self.assertEqual(item["type"], "message")
        self.assertEqual(item["sender"], {"id": "u1", "name": "Sample Employee"})
        self.assertFalse(item["private_reply"])
        for key in (
            "direction",
            "kind",
            "body",
            "automation",
            "mode",
            "delivery_status",
            "error_code",
            "media_state",
            "media_mime",
            "media_caption",
            "reply_to_id",
            "observed_in_standby",
        ):
            self.assertIn(key, item)


class ManagementCommandTests(SimpleTestCase):
    def test_simulation_refuses_without_an_isolated_database(self):
        from apps.messaging.management.commands import messaging_simulate as cmd

        with override_settings(FTEC_ENVIRONMENT="development", FTEC_TEST_DATABASE_CONFIGURED=True):
            self.assertIn("only with", cmd.refusal())
        with override_settings(FTEC_ENVIRONMENT="test", FTEC_TEST_DATABASE_CONFIGURED=False):
            self.assertIn("BLOCKED", cmd.refusal())
        from django.core.management import CommandError, call_command

        with (
            override_settings(FTEC_TEST_DATABASE_CONFIGURED=False),
            self.assertRaises(CommandError),
        ):
            call_command("messaging_simulate")


class SettingsDefaultsTests(SimpleTestCase):
    def test_settings_are_registered(self):
        from django.conf import settings

        self.assertIn("apps.messaging", settings.INSTALLED_APPS)
        self.assertIn("meta_webhook", settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"])
        self.assertIn("automation_webhook", settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"])
        for entry in ("messaging-retry", "messaging-health", "messaging-purge-payloads"):
            self.assertIn(entry, settings.CELERY_BEAT_SCHEDULE)
        self.assertEqual(settings.FTEC_MESSAGING_MEDIA_STORAGE, "disabled")
        self.assertTrue(settings.FTEC_META_GRAPH_VERSION.startswith("v"))

    def test_handover_open_work_includes_conversations(self):
        from apps.orders import handover

        with (
            mock.patch.object(handover, "_messaging_available", return_value=True),
            mock.patch.object(selectors, "open_count_of", return_value=4),
            mock.patch.object(handover, "Opportunity"),
            mock.patch.object(handover, "Quotation"),
            mock.patch.object(handover, "Reservation"),
            mock.patch.object(handover, "Order"),
            mock.patch.object(handover, "ServiceCase"),
        ):
            data = handover.open_work("u1")
        self.assertEqual(data["conversations"], 4)
