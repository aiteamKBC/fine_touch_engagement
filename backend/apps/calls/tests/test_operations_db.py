"""Database-backed Phase 3A tests (tag `cloud`): flows, constraints, idempotency, concurrency.

They create and roll back records, so they must run only against an isolated test database
(`FTEC_TEST_DATABASE_URL`). Under the owner decision of 2026-12-12 no separate test database
exists, so these tests are reported as BLOCKED and never run against the primary database (the
test runner refuses). They are ready for the day an isolated database is approved.
"""

import threading
import uuid
from datetime import timedelta

from django.db import IntegrityError, close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, tag
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import STRONG, make_user
from apps.audit.models import AuditEvent
from apps.calls import dispatch, services
from apps.calls import lifecycle as lc
from apps.calls.models import Call, Callback, CallEvent
from apps.core.request_context import RequestContext
from apps.presence import lifecycle as presence_lc
from apps.presence.models import AgentPresence, PresenceEvent
from apps.telephony.registry import get_provider

NUMBER = "+201000000000"


def signed_in_client(email):
    client = APIClient()
    client.get(reverse("accounts:session"))
    client.post(reverse("accounts:login"), {"email": email, "password": STRONG}, format="json")
    return client


@tag("cloud")
class PresenceFlowTests(TestCase):
    def setUp(self):
        self.agent = make_user("agent@example.com", AGENT)
        self.client = signed_in_client("agent@example.com")

    def put_state(self, state):
        return self.client.put(reverse("calls:presence"), {"state": state}, format="json")

    def test_manual_changes_are_recorded_in_history(self):
        self.assertEqual(self.client.get(reverse("calls:workspace")).status_code, 200)
        for state in ("available", "busy", "break", "offline"):
            self.assertEqual(self.put_state(state).json()["state"], state)
        history = list(
            PresenceEvent.objects.filter(user=self.agent)
            .order_by("occurred_at")
            .values_list("from_state", "to_state", "reason")
        )
        self.assertEqual(
            history,
            [
                ("offline", "available", "agent"),
                ("available", "busy", "agent"),
                ("busy", "break", "agent"),
                ("break", "offline", "agent"),
            ],
        )

    def test_same_state_twice_records_nothing(self):
        self.put_state("available")
        self.put_state("available")
        self.assertEqual(PresenceEvent.objects.filter(user=self.agent).count(), 1)

    def test_sign_out_sets_offline(self):
        self.put_state("available")
        self.client.post(reverse("accounts:logout"))
        presence = AgentPresence.objects.get(user=self.agent)
        self.assertEqual(presence.state, "offline")
        self.assertEqual(
            PresenceEvent.objects.filter(user=self.agent).latest("occurred_at").reason, "sign_out"
        )

    def test_lost_connection_sets_offline(self):
        self.put_state("available")
        AgentPresence.objects.filter(user=self.agent).update(
            last_heartbeat_at=timezone.now() - presence_lc.HEARTBEAT_TIMEOUT - timedelta(seconds=5)
        )
        self.assertEqual(services.expire_disconnected_agents(force=True), 1)
        self.assertEqual(AgentPresence.objects.get(user=self.agent).state, "offline")

    def test_super_admin_has_no_agent_workspace(self):
        make_user("admin@example.com", SUPER_ADMIN)
        # Super Admin sign-in needs MFA; without it there is no session at all.
        admin_client = signed_in_client("admin@example.com")
        self.assertEqual(admin_client.get(reverse("calls:workspace")).status_code, 403)


@tag("cloud")
class OutboundCallFlowTests(TestCase):
    def setUp(self):
        self.agent = make_user("agent@example.com", AGENT)
        self.client = signed_in_client("agent@example.com")
        self.client.put(reverse("calls:presence"), {"state": "available"}, format="json")

    def place(self, key=None):
        body = {"number": "+20 10 0000 0000"}
        if key:
            body["request_key"] = str(key)
        return self.client.post(reverse("calls:agent-calls"), body, format="json")

    def action(self, call_id, action):
        return self.client.post(
            reverse("calls:agent-call-action", kwargs={"call_id": call_id, "action": action})
        )

    def simulate(self, call_id, event):
        return self.client.post(
            reverse("calls:agent-call-simulate", kwargs={"call_id": call_id, "event": event})
        )

    def test_full_outbound_lifecycle(self):
        created = self.place()
        self.assertEqual(created.status_code, 201)
        call_id = created.json()["id"]
        self.assertEqual(created.json()["status"], "ringing")
        self.assertTrue(created.json()["simulated"])
        self.assertEqual(AgentPresence.objects.get(user=self.agent).state, "on_call")
        self.assertEqual(self.action(call_id, "hold").status_code, 409, "not connected yet")
        self.assertEqual(self.simulate(call_id, "answered").json()["status"], "in_progress")
        self.assertTrue(self.action(call_id, "hold").json()["on_hold"])
        self.assertFalse(self.action(call_id, "resume").json()["on_hold"])
        self.assertTrue(self.action(call_id, "mute").json()["muted"])
        ended = self.action(call_id, "hangup").json()
        self.assertEqual((ended["status"], ended["end_reason"]), ("completed", "agent_hangup"))
        self.assertFalse(ended["muted"])
        self.assertIsNotNone(ended["talk_seconds"])
        presence = AgentPresence.objects.get(user=self.agent)
        self.assertEqual((presence.state, presence.current_call_id), ("available", None))
        events = list(
            CallEvent.objects.filter(call_id=call_id)
            .order_by("occurred_at", "id")
            .values_list("event_type", flat=True)
        )
        self.assertEqual(events, ["initiated", "answered", "held", "resumed", "muted", "hangup"])

    def test_busy_agent_returns_to_busy(self):
        self.client.put(reverse("calls:presence"), {"state": "busy"}, format="json")
        call_id = self.place().json()["id"]
        self.simulate(call_id, "no_answer")
        self.assertEqual(AgentPresence.objects.get(user=self.agent).state, "busy")
        self.assertEqual(Call.objects.get(pk=call_id).status, "no_answer")

    def test_retried_request_returns_the_same_call(self):
        key = uuid.uuid4()
        first = self.place(key).json()["id"]
        second = self.place(key)
        self.assertEqual(second.json()["id"], first)
        self.assertEqual(Call.objects.filter(agent=self.agent).count(), 1)

    def test_one_call_at_a_time(self):
        self.place()
        response = self.place()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "call_in_progress")

    def test_double_hangup_is_harmless(self):
        call_id = self.place().json()["id"]
        self.assertEqual(self.action(call_id, "hangup").json()["status"], "cancelled")
        self.assertEqual(self.action(call_id, "hangup").status_code, 200)
        self.assertEqual(CallEvent.objects.filter(call_id=call_id, event_type="hangup").count(), 1)

    def test_no_calls_on_break_or_offline(self):
        for state in ("break", "offline"):
            self.client.put(reverse("calls:presence"), {"state": state}, format="json")
            response = self.place()
            self.assertEqual(response.status_code, 409, state)
            self.assertEqual(response.json()["error"]["code"], "presence_not_ready")

    def test_availability_cannot_change_during_a_call(self):
        self.place()
        response = self.client.put(reverse("calls:presence"), {"state": "break"}, format="json")
        self.assertEqual(response.json()["error"]["code"], "presence_on_call")

    def test_sign_out_during_a_call_ends_it(self):
        call_id = self.place().json()["id"]
        self.simulate(call_id, "answered")
        self.client.post(reverse("accounts:logout"))
        call = Call.objects.get(pk=call_id)
        self.assertEqual((call.status, call.end_reason), ("failed", "agent_signed_out"))
        self.assertEqual(AgentPresence.objects.get(user=self.agent).state, "offline")

    def test_lost_connection_during_a_call_ends_it(self):
        call_id = self.place().json()["id"]
        AgentPresence.objects.filter(user=self.agent).update(
            last_heartbeat_at=timezone.now() - timedelta(hours=1)
        )
        services.expire_disconnected_agents(force=True)
        call = Call.objects.get(pk=call_id)
        self.assertEqual((call.status, call.end_reason), ("cancelled", "agent_disconnected"))


@tag("cloud")
class InboundAndOwnershipTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.agent = make_user("agent@example.com", AGENT)
        self.other = make_user("other@example.com", AGENT)
        self.client = signed_in_client("agent@example.com")
        self.client.put(reverse("calls:presence"), {"state": "available"}, format="json")

    def incoming(self, key=None):
        """A test inbound call enters the queue; routing runs after commit in production, so the
        test (inside one transaction) routes explicitly."""
        call = services.simulate_incoming_call(
            self.admin, number=NUMBER, request_key=key or uuid.uuid4(), context=RequestContext()
        )
        dispatch.dispatch()
        return Call.objects.get(pk=call.pk)

    def test_answer_an_incoming_call(self):
        call = self.incoming()
        self.assertEqual((call.direction, call.status), ("inbound", "ringing"))
        self.assertEqual(call.agent_id, self.agent.pk)  # the only available agent
        response = self.client.post(
            reverse("calls:agent-call-action", kwargs={"call_id": call.pk, "action": "answer"})
        )
        self.assertEqual(response.json()["status"], "in_progress")
        audit = AuditEvent.objects.get(action="calls.simulated_incoming_call")
        self.assertEqual(audit.actor, self.admin)
        self.assertNotIn(NUMBER, str(audit.metadata), "phone numbers stay out of the audit log")

    def test_declined_call_returns_to_the_queue_and_abandon_is_missed(self):
        call = self.incoming()
        self.client.post(
            reverse("calls:agent-call-action", kwargs={"call_id": call.pk, "action": "decline"})
        )
        dispatch.dispatch()
        call.refresh_from_db()
        # Not offered again to the agent who declined it; the caller keeps waiting.
        self.assertEqual((call.status, call.agent_id), ("queued", None))
        services.simulate_remote_event(self.admin, call.pk, "abandoned", own_calls_only=False)
        call.refresh_from_db()
        self.assertEqual((call.status, call.end_reason), ("missed", "caller_abandoned"))
        self.assertEqual(AgentPresence.objects.get(user=self.agent).state, "available")
        callback = Callback.objects.get(number_e164=NUMBER, status="open")
        self.assertTrue(callback.is_test)  # test calls never enter real callback figures

    def test_only_available_connected_agents_receive_calls(self):
        self.client.put(reverse("calls:presence"), {"state": "busy"}, format="json")
        call = self.incoming()  # `other` never opened the workspace: offline
        self.assertEqual((call.status, call.agent_id), ("queued", None))

    def test_same_simulation_request_creates_one_call(self):
        key = uuid.uuid4()
        self.assertEqual(self.incoming(key=key).pk, self.incoming(key=key).pk)

    def test_duplicate_provider_event_is_ignored(self):
        call = self.incoming()
        self.client.post(
            reverse("calls:agent-call-action", kwargs={"call_id": call.pk, "action": "answer"})
        )
        event = get_provider().remote_event(call.provider_call_id, "hangup", key="dup-1")
        self.assertTrue(services.apply_provider_event(event)[1])
        self.assertFalse(services.apply_provider_event(event)[1])
        self.assertEqual(
            CallEvent.objects.filter(provider_event_id=event.provider_event_id).count(), 1
        )

    def test_late_event_is_recorded_but_not_applied(self):
        call = self.incoming()
        services.simulate_remote_event(self.admin, call.pk, "abandoned", own_calls_only=False)
        late = get_provider().remote_event(call.provider_call_id, "hangup")
        _call, applied = services.apply_provider_event(late)
        self.assertFalse(applied)
        self.assertFalse(CallEvent.objects.get(provider_event_id=late.provider_event_id).applied)

    def test_agents_never_see_or_control_other_agents_calls(self):
        call = self.incoming()
        other_client = signed_in_client("other@example.com")
        detail = reverse("calls:agent-call", kwargs={"call_id": call.pk})
        answer = reverse("calls:agent-call-action", kwargs={"call_id": call.pk, "action": "answer"})
        self.assertEqual(other_client.get(detail).status_code, 404)
        self.assertEqual(other_client.post(answer).status_code, 404)
        self.assertEqual(other_client.get(reverse("calls:agent-calls")).json()["results"], [])
        self.assertEqual(other_client.get(reverse("calls:overview")).status_code, 403)
        self.assertEqual(other_client.get(reverse("calls:operations-calls")).status_code, 403)


@tag("cloud")
class DatabaseConstraintTests(TestCase):
    def setUp(self):
        self.agent = make_user("agent@example.com", AGENT)

    def new_call(self, **extra):
        values = {
            "direction": "outbound",
            "status": "ringing",
            "to_e164": NUMBER,
            "agent": self.agent,
            "provider": "simulated",
        }
        values.update(extra)
        return Call.objects.create(**values)

    def test_one_open_call_per_agent(self):
        self.new_call()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.new_call()

    def test_final_status_needs_end_time_and_reason(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.new_call(status="completed")

    def test_controls_only_on_connected_calls(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.new_call(on_hold=True)

    def test_numbers_are_e164(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.new_call(to_e164="0100000000")

    def test_presence_on_call_needs_a_call(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AgentPresence.objects.create(user=self.agent, state="on_call")


@tag("cloud")
class ConcurrencyTests(TransactionTestCase):
    """Real PostgreSQL row locks and unique constraints under two parallel requests."""

    def test_two_parallel_calls_for_one_agent_create_exactly_one(self):
        agent = make_user("agent@example.com", AGENT)
        services.set_availability(agent, "available")
        results = []
        barrier = threading.Barrier(2)

        def place():
            try:
                barrier.wait()
                results.append(services.place_call(agent, NUMBER).pk)
            except services.CallInProgress:
                results.append("refused")
            finally:
                close_old_connections()

        threads = [threading.Thread(target=place) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count("refused"), 1)
        self.assertEqual(Call.objects.filter(agent=agent, status=lc.RINGING).count(), 1)
