"""Database-backed privacy, retention and activation-gate scenarios (tag `cloud`; validation
2026-12-29; migration messaging.0003). Synthetic data only; isolated, disposable database only.

Covered: erasure refused while the owner switch is off; erasure redacts content in place on every
conversation of the person (messages, notes, suggestions, previews, raw payloads), replaces the
platform identity and thread key, keeps every row, and audits counts only; a later message from
the same person starts a new contact and conversation; triggers refuse redaction outside the
flag and deletion always; data-deletion callback -> request -> public status -> review ->
completion; message retention; permissions; owner activation gate.
"""

import base64
import hashlib
import hmac
import json
from datetime import timedelta
from urllib.parse import urlencode

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.core.errors import Conflict
from apps.messaging import intake, privacy, tasks
from apps.messaging import vocabulary as v
from apps.messaging.models import (
    AiSuggestion,
    Contact,
    Conversation,
    ConversationNote,
    DataDeletionRequest,
    Message,
    WebhookEvent,
)
from apps.messaging.tests.test_scenarios_db import SIMULATED, account, feed

SECRET = "synthetic-app-secret-for-tests"
GATE = {
    **SIMULATED,
    "FTEC_MESSAGING_WEBHOOKS_ENABLED": True,
    "FTEC_META_APP_SECRET": SECRET,
    "FTEC_META_WEBHOOK_VERIFY_TOKEN": "synthetic-verify-token",
}
API = "/api/v1/messaging"


def signed_request(payload: dict, secret: str = SECRET) -> str:
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    body = b64(json.dumps({"algorithm": "HMAC-SHA256", **payload}).encode())
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{b64(signature)}.{body}"


def _conversation_with_content(admin):
    feed("messenger_text")
    conversation = Conversation.objects.get(channel=v.MESSENGER)
    ConversationNote.objects.create(conversation=conversation, author=admin, body="Prefers calls")
    AiSuggestion.objects.create(
        conversation=conversation,
        kind="summary",
        engine="simulated",
        content={"text": "Customer asked about a wardrobe"},
        requested_by=admin,
    )
    return conversation


@tag("cloud")
@override_settings(**GATE)
class ErasureTests(TestCase):
    def setUp(self):
        self.admin = make_user("priv-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("priv-agent@example.com", AGENT)
        self.page = account(v.FACEBOOK, "PAGE_1001")

    def test_erasure_is_refused_until_the_owner_switch_is_on(self):
        conversation = _conversation_with_content(self.admin)
        with self.assertRaises(Conflict) as raised:
            privacy.erase_contact(self.admin, conversation.pk, reason="Customer request")
        self.assertEqual(raised.exception.code, "erasure_not_approved")
        self.assertTrue(Message.objects.filter(conversation=conversation).exclude(body="").exists())

    @override_settings(FTEC_MESSAGING_ERASURE_ENABLED=True)
    def test_erasure_redacts_content_keeps_rows_and_audits_counts_only(self):
        conversation = _conversation_with_content(self.admin)
        contact = conversation.contact
        psid = contact.scoped_id
        rows_before = (
            Message.objects.count(),
            ConversationNote.objects.count(),
            WebhookEvent.objects.count(),
        )
        counts = privacy.erase_contact(self.admin, conversation.pk, reason="Customer request")
        self.assertEqual(counts["conversations"], 1)
        self.assertGreaterEqual(counts["messages"], 1)
        self.assertEqual(counts["notes"], 1)
        self.assertEqual(counts["suggestions"], 1)
        self.assertEqual(counts["webhook_payloads"], 1)
        self.assertEqual(
            rows_before,
            (
                Message.objects.count(),
                ConversationNote.objects.count(),
                WebhookEvent.objects.count(),
            ),
            "nothing is deleted",
        )
        for message in Message.objects.filter(conversation=conversation):
            self.assertEqual(message.body, "")
            self.assertIsNotNone(message.redacted_at)
            self.assertTrue(message.occurred_at)  # facts kept
        note = ConversationNote.objects.get(conversation=conversation)
        self.assertEqual(note.body, privacy.REDACTED_NOTE)
        self.assertEqual(AiSuggestion.objects.get(conversation=conversation).content, {})
        self.assertEqual(WebhookEvent.objects.get().payload, {})
        contact.refresh_from_db()
        conversation.refresh_from_db()
        self.assertTrue(contact.scoped_id.startswith(privacy.ERASED_PREFIX))
        self.assertNotIn(psid, contact.scoped_id)
        self.assertEqual((contact.display_name, contact.username, contact.phone_e164), ("", "", ""))
        self.assertEqual(contact.identity_state, v.UNLINKED)
        self.assertIsNotNone(contact.erased_at)
        self.assertNotEqual(conversation.thread_key, psid)
        self.assertEqual(conversation.last_message_preview, "")
        event = AuditEvent.objects.get(action="messaging.contact_erased")
        serialised = json.dumps(event.metadata)
        self.assertNotIn(psid, serialised)
        self.assertNotIn("wardrobe", serialised.lower())
        with self.assertRaises(Conflict) as again:
            privacy.erase_contact(self.admin, conversation.pk, reason="Again")
        self.assertEqual(again.exception.code, "already_erased")

    @override_settings(FTEC_MESSAGING_ERASURE_ENABLED=True)
    def test_a_later_message_from_the_person_starts_a_new_contact_and_conversation(self):
        conversation = _conversation_with_content(self.admin)
        privacy.erase_contact(self.admin, conversation.pk, reason="Customer request")
        # Same PSID writes again (a new message id so it is not a duplicate webhook).
        body = feed_variant("messenger_text", mid="m_after_erasure_0001")
        self.assertEqual(body, v.E_PROCESSED)
        self.assertEqual(Contact.objects.count(), 2)
        self.assertEqual(Conversation.objects.filter(channel=v.MESSENGER).count(), 2)
        fresh = Conversation.objects.exclude(pk=conversation.pk).get(channel=v.MESSENGER)
        self.assertIsNone(fresh.contact.erased_at)

    def test_agents_cannot_see_requests_or_erase(self):
        conversation = _conversation_with_content(self.admin)
        client = APIClient()
        client.force_authenticate(self.agent)
        self.assertEqual(client.get(f"{API}/privacy/deletion-requests/").status_code, 403)
        response = client.post(
            f"{API}/conversations/{conversation.pk}/erase-contact/",
            {"reason": "x"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_super_admin_api_erasure_reports_the_refusal_in_business_terms(self):
        conversation = _conversation_with_content(self.admin)
        client = APIClient()
        client.force_authenticate(self.admin)
        listing = client.get(f"{API}/privacy/deletion-requests/")
        self.assertEqual(listing.status_code, 200)
        self.assertFalse(listing.json()["erasure_enabled"])
        response = client.post(
            f"{API}/conversations/{conversation.pk}/erase-contact/",
            {"reason": "Customer request"},
            format="json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "erasure_not_approved")


def feed_variant(name, *, mid):
    from apps.messaging import signatures
    from apps.messaging.tests.test_scenarios_db import payload

    data = payload(name)
    data["entry"][0]["messaging"][0]["message"]["mid"] = mid
    body = json.dumps(data).encode()
    event, _ = intake.store("meta", data, signatures.body_digest(body))
    return intake.process_event(event.pk)


@tag("cloud")
@override_settings(**GATE)
class RedactionTriggerTests(TestCase):
    def setUp(self):
        self.admin = make_user("trig-admin@example.com", SUPER_ADMIN)
        account(v.FACEBOOK, "PAGE_1001")
        self.conversation = _conversation_with_content(self.admin)
        self.message = Message.objects.filter(conversation=self.conversation).first()

    def _refused(self, sql, params=(), *, flag=False):
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            if flag:
                cur.execute("SELECT set_config('messaging.redaction', 'on', true)")
            cur.execute(sql, params)

    def test_content_cannot_change_without_the_redaction_flag(self):
        self._refused("UPDATE messaging_message SET body = '' WHERE id = %s", [self.message.pk])
        self._refused(
            "UPDATE messaging_message SET redacted_at = now() WHERE id = %s", [self.message.pk]
        )
        self._refused(
            "UPDATE messaging_conversation_note SET body = '-', redacted_at = now() "
            "WHERE conversation_id = %s",
            [self.conversation.pk],
        )

    def test_the_flag_allows_only_content_columns_and_requires_the_time(self):
        self._refused(
            "UPDATE messaging_message SET body = '' WHERE id = %s", [self.message.pk], flag=True
        )
        self._refused(
            "UPDATE messaging_message SET direction = 'outbound', redacted_at = now() "
            "WHERE id = %s",
            [self.message.pk],
            flag=True,
        )
        self._refused(
            "UPDATE messaging_conversation_event SET reason = 'x' WHERE conversation_id = %s",
            [self.conversation.pk],
            flag=True,
        )

    def test_rows_are_never_deleted_even_with_the_flag(self):
        self._refused("DELETE FROM messaging_message WHERE id = %s", [self.message.pk], flag=True)


@tag("cloud")
@override_settings(**GATE)
class DeletionRequestTests(TestCase):
    def setUp(self):
        self.admin = make_user("del-admin@example.com", SUPER_ADMIN)
        account(v.FACEBOOK, "PAGE_1001")

    def _callback(self, user_id="ASID_000123"):
        client = APIClient()
        return client.post(
            f"{API}/webhooks/meta/data-deletion/",
            urlencode({"signed_request": signed_request({"user_id": user_id})}),
            content_type="application/x-www-form-urlencoded",
        )

    def test_callback_records_a_hashed_request_and_the_status_is_public(self):
        response = self._callback()
        self.assertEqual(response.status_code, 200)
        code = response.json()["confirmation_code"]
        request = DataDeletionRequest.objects.get(confirmation_code=code)
        self.assertNotIn("ASID_000123", request.platform_user_ref)
        self.assertTrue(response.json()["url"].endswith(f"/data-deletion/{code}"))
        status = APIClient().get(f"{API}/data-deletion/{code}/")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "received")
        self.assertEqual(APIClient().get(f"{API}/data-deletion/unknown0000/").status_code, 404)

    def test_forged_signature_is_refused(self):
        client = APIClient()
        response = client.post(
            f"{API}/webhooks/meta/data-deletion/",
            urlencode({"signed_request": signed_request({"user_id": "X"}, secret="wrong")}),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(DataDeletionRequest.objects.exists())

    def test_review_then_complete_with_a_note(self):
        code = self._callback().json()["confirmation_code"]
        request = DataDeletionRequest.objects.get(confirmation_code=code)
        privacy.set_request_status(self.admin, request.pk, status="in_review")
        from apps.core.errors import DomainError

        with self.assertRaises(DomainError):
            privacy.set_request_status(self.admin, request.pk, status="completed")
        privacy.set_request_status(
            self.admin, request.pk, status="completed", note="No conversation data is held"
        )
        request.refresh_from_db()
        self.assertEqual(request.status, "completed")
        self.assertIsNotNone(request.completed_at)
        with self.assertRaises(Conflict):
            privacy.set_request_status(self.admin, request.pk, status="in_review")
        self.assertEqual(
            APIClient().get(f"{API}/data-deletion/{code}/").json()["status"], "completed"
        )

    @override_settings(FTEC_MESSAGING_ERASURE_ENABLED=True)
    def test_erasure_linked_to_a_request_completes_it(self):
        code = self._callback().json()["confirmation_code"]
        request = DataDeletionRequest.objects.get(confirmation_code=code)
        conversation = _conversation_with_content(self.admin)
        privacy.erase_contact(
            self.admin,
            conversation.pk,
            reason="Meta deletion request",
            deletion_request_id=request.pk,
        )
        request.refresh_from_db()
        self.assertEqual((request.status, request.contacts_erased), ("completed", 1))


@tag("cloud")
@override_settings(**GATE)
class RetentionTests(TestCase):
    def setUp(self):
        self.admin = make_user("ret-admin@example.com", SUPER_ADMIN)
        account(v.FACEBOOK, "PAGE_1001")
        self.conversation = _conversation_with_content(self.admin)

    def _close(self, days_ago):
        Conversation.objects.filter(pk=self.conversation.pk).update(
            status=v.CLOSED, closed_at=timezone.now() - timedelta(days=days_ago)
        )

    def test_zero_keeps_everything(self):
        self._close(400)
        self.assertEqual(privacy.redact_expired(), 0)
        self.assertTrue(Message.objects.filter(redacted_at__isnull=True).exists())

    @override_settings(FTEC_MESSAGING_MESSAGE_RETENTION_DAYS=30)
    def test_closed_beyond_the_period_is_redacted_and_recent_is_kept(self):
        self._close(10)
        self.assertEqual(privacy.redact_expired(), 0)
        self._close(40)
        self.assertGreaterEqual(tasks.purge_payloads(), 1)
        self.assertFalse(Message.objects.filter(redacted_at__isnull=True).exists())
        self.assertTrue(AuditEvent.objects.filter(action="messaging.retention_applied").exists())


@tag("cloud")
class ActivationGateDbTests(TestCase):
    @override_settings(**{**GATE, "FTEC_ENVIRONMENT": "production"})
    def test_webhook_and_deletion_endpoints_stay_closed_without_owner_approval(self):
        client = APIClient()
        self.assertEqual(
            client.get(
                f"{API}/webhooks/meta/",
                {
                    "hub.mode": "subscribe",
                    "hub.verify_token": "synthetic-verify-token",
                    "hub.challenge": "1",
                },
            ).status_code,
            404,
        )
        response = client.post(
            f"{API}/webhooks/meta/data-deletion/",
            urlencode({"signed_request": signed_request({"user_id": "X"})}),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DataDeletionRequest.objects.exists())

    @override_settings(
        **{**GATE, "FTEC_ENVIRONMENT": "production", "FTEC_MESSAGING_ACTIVATION_APPROVAL": "ref"}
    )
    def test_with_owner_approval_the_handshake_answers(self):
        response = APIClient().get(
            f"{API}/webhooks/meta/",
            {
                "hub.mode": "subscribe",
                "hub.verify_token": "synthetic-verify-token",
                "hub.challenge": "42",
            },
        )
        self.assertEqual(response.status_code, 200)
