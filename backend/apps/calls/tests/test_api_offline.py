"""Operations API: authorisation, ownership, delegation and dashboard calculations.

Offline: services and selectors are mocked where a database would be needed, so no query
reaches any database. The real-database flows are in test_operations_db.py (tag `cloud`).
"""

import importlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from apps.calls import lifecycle as lc
from apps.calls import selectors, services
from apps.calls.api import views
from apps.calls.api.serializers import call_payload, presence_payload
from apps.calls.permissions import HANDLE_CALLS, RUN_SIMULATION, VIEW_OPERATIONS
from apps.core.request_context import RequestContext
from apps.presence import lifecycle as presence_lc

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
CALL_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000aa")
AGENT_ID = uuid.UUID("0190c0de-0000-7000-8000-000000000001")
OTHER_ID = uuid.UUID("0190c0de-0000-7000-8000-000000000002")

AGENT_PERMS = {"accounts.access_agent_workspace", HANDLE_CALLS}
ADMIN_PERMS = {"accounts.manage_users", "audit.view_auditevent", VIEW_OPERATIONS, RUN_SIMULATION}


def person(perms, pk=AGENT_ID, **extra):
    values = {
        "pk": pk,
        "id": pk,
        "full_name": "Sample Person",
        "is_authenticated": True,
        "is_superuser": False,
        "is_staff": False,
        "has_perm": lambda p: p in perms,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def call_obj(**extra):
    values = {
        "pk": CALL_ID,
        "direction": lc.OUTBOUND,
        "status": lc.IN_PROGRESS,
        "remote_number": "+201000000000",
        "agent": person(AGENT_PERMS),
        "agent_id": AGENT_ID,
        "started_at": NOW - timedelta(seconds=70),
        "answered_at": NOW - timedelta(seconds=60),
        "ended_at": None,
        "end_reason": "",
        "on_hold": False,
        "muted": True,
        "provider": "simulated",
        "is_test": True,
        "leg": lc.LEG_CUSTOMER,
        "parent_call_id": None,
        "transfer_mode": "",
        "queued_at": None,
        "offered_at": None,
        "callback_id": None,
        "follow_up_id": None,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def presence_obj(**extra):
    values = {
        "state": "available",
        "state_since": NOW,
        "last_heartbeat_at": NOW,
        "user_id": AGENT_ID,
        "wrap_up_until": None,
        "wrap_up_call_id": None,
        "device_status": presence_lc.DEVICE_UNKNOWN,
        "device_checked_at": None,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def call_view(view_class, user, method="get", data=None, **kwargs):
    factory = APIRequestFactory()
    request = getattr(factory, method)("/", data or {}, format="json")
    force_authenticate(request, user=user)
    return view_class.as_view()(request, **kwargs)


AGENT_ENDPOINTS = [
    ("get", "calls:workspace", {}),
    ("put", "calls:presence", {}),
    ("get", "calls:agent-calls", {}),
    ("post", "calls:agent-calls", {}),
    ("get", "calls:agent-call", {"call_id": CALL_ID}),
    ("post", "calls:agent-call-action", {"call_id": CALL_ID, "action": "hangup"}),
    ("post", "calls:agent-call-simulate", {"call_id": CALL_ID, "event": "answered"}),
]
ADMIN_ENDPOINTS = [
    ("get", "calls:overview", {}),
    ("get", "calls:operations-calls", {}),
    ("get", "calls:operations-call", {"call_id": CALL_ID}),
    ("post", "calls:simulate-incoming", {}),
    ("post", "calls:simulate-remote", {"call_id": CALL_ID, "event": "abandoned"}),
]


class RoutingAndAuthenticationTests(SimpleTestCase):
    def test_routes(self):
        self.assertEqual(reverse("calls:workspace"), "/api/v1/agent/workspace/")
        self.assertEqual(reverse("calls:overview"), "/api/v1/operations/overview/")
        self.assertEqual(
            reverse("calls:agent-call-action", kwargs={"call_id": CALL_ID, "action": "hold"}),
            f"/api/v1/agent/calls/{CALL_ID}/hold/",
        )

    def test_every_endpoint_refuses_anonymous_requests(self):
        client = APIClient(enforce_csrf_checks=False)
        for method, name, kwargs in AGENT_ENDPOINTS + ADMIN_ENDPOINTS:
            response = getattr(client, method)(reverse(name, kwargs=kwargs), {}, format="json")
            self.assertEqual(response.status_code, 403, name)
            self.assertEqual(response.json()["error"]["code"], "not_authenticated", name)


class OperationalAuthorizationTests(SimpleTestCase):
    """Permission classes are the server-side gate; route guards are UX only."""

    def assert_denied(self, view_cls, method, perms):
        for user in (person(perms), person(perms | {HANDLE_CALLS}, is_superuser=True)):
            request = getattr(APIRequestFactory(), method)("/")
            request.user = user
            denied = any(not p().has_permission(request, None) for p in view_cls.permission_classes)
            self.assertTrue(denied, (view_cls.__name__, user))

    def test_agents_cannot_reach_operations_endpoints(self):
        for view_cls in (
            views.OverviewView,
            views.OperationsCallListView,
            views.OperationsCallDetailView,
            views.SimulateIncomingView,
            views.SimulateRemoteEventView,
        ):
            self.assert_denied(view_cls, "get", AGENT_PERMS)

    def test_super_admin_cannot_act_as_an_agent(self):
        for view_cls in (
            views.WorkspaceView,
            views.AvailabilityView,
            views.AgentCallListView,
            views.AgentCallDetailView,
            views.AgentCallActionView,
            views.AgentCallSimulateView,
        ):
            self.assert_denied(view_cls, "get", ADMIN_PERMS)

    def test_simulation_needs_its_own_permission(self):
        self.assert_denied(views.SimulateIncomingView, "post", {VIEW_OPERATIONS})

    def test_agent_denied_with_permission_denied_code(self):
        response = call_view(views.OverviewView, person(AGENT_PERMS))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["error"]["code"], "permission_denied")


class OwnershipTests(SimpleTestCase):
    def test_availability_is_always_the_requesting_agents_own(self):
        agent = person(AGENT_PERMS)
        presence = presence_obj()
        with mock.patch.object(services, "set_availability", return_value=presence) as setter:
            response = call_view(
                views.AvailabilityView,
                agent,
                "put",
                {"state": "available", "user_id": str(OTHER_ID), "agent_id": str(OTHER_ID)},
            )
        self.assertEqual(response.status_code, 200)
        setter.assert_called_once_with(agent, "available")

    def test_on_call_cannot_be_chosen_through_the_api(self):
        response = call_view(
            views.AvailabilityView, person(AGENT_PERMS), "put", {"state": "on_call"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "validation_error")

    def test_actions_on_another_agents_call_are_not_found(self):
        manager = mock.MagicMock()
        manager.filter.return_value.values_list.return_value.first.return_value = OTHER_ID
        with mock.patch.object(services.Call, "objects", manager):
            response = call_view(
                views.AgentCallActionView,
                person(AGENT_PERMS),
                "post",
                call_id=CALL_ID,
                action="hangup",
            )
        self.assertEqual(response.status_code, 404)

    def test_unknown_action_is_not_found(self):
        response = call_view(
            views.AgentCallActionView, person(AGENT_PERMS), "post", call_id=CALL_ID, action="barge"
        )
        self.assertEqual(response.status_code, 404)

    def test_agent_history_is_scoped_to_the_agent_even_with_an_agent_filter(self):
        agent = person(AGENT_PERMS)
        request = APIRequestFactory().get("/", {"agent": str(OTHER_ID)})
        force_authenticate(request, user=agent)
        with (
            mock.patch.object(selectors, "call_history") as history,
            mock.patch.object(views.CallPagination, "paginate_queryset", return_value=[]),
            mock.patch.object(
                views.CallPagination,
                "get_paginated_response",
                side_effect=lambda body: views.Response({"results": body}),
            ),
        ):
            response = views.AgentCallListView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(history.call_args.kwargs["agent_id"], AGENT_ID)

    def test_agent_detail_is_scoped_to_the_agent(self):
        with mock.patch.object(selectors, "call_with_events", return_value=None) as detail:
            response = call_view(views.AgentCallDetailView, person(AGENT_PERMS), call_id=CALL_ID)
        self.assertEqual(response.status_code, 404)
        detail.assert_called_once_with(CALL_ID, agent_id=AGENT_ID)

    def test_simulated_remote_events_on_another_agents_call_are_refused(self):
        manager = mock.MagicMock()
        manager.filter.return_value.first.return_value = call_obj(agent_id=OTHER_ID)
        with mock.patch.object(services.Call, "objects", manager):
            response = call_view(
                views.AgentCallSimulateView,
                person(AGENT_PERMS),
                "post",
                call_id=CALL_ID,
                event="answered",
            )
        self.assertEqual(response.status_code, 404)


class InputValidationTests(SimpleTestCase):
    def test_history_filters_are_validated(self):
        for params in ({"status": "deleted"}, {"direction": "sideways"}, {"date_from": "12/12"}):
            factory = APIRequestFactory()
            request = factory.get("/", params)
            force_authenticate(request, user=person(ADMIN_PERMS))
            response = views.OperationsCallListView.as_view()(request)
            self.assertEqual(response.status_code, 400, params)

    def test_place_call_requires_a_number(self):
        response = call_view(views.AgentCallListView, person(AGENT_PERMS), "post", {})
        self.assertEqual(response.status_code, 400)

    def test_simulated_incoming_call_requires_number_and_key(self):
        # No agent is chosen: a test inbound call enters the queue and is routed like any call.
        response = call_view(views.SimulateIncomingView, person(ADMIN_PERMS), "post", {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.data["error"]["fields"]), {"number", "request_key"})

    def test_place_call_takes_exactly_one_number_source(self):
        for body in (
            {"number": "+201000000000", "callback_id": str(CALL_ID)},
            {"callback_id": str(CALL_ID), "follow_up_id": str(CALL_ID)},
        ):
            with mock.patch.object(services, "place_call") as place:
                response = call_view(views.AgentCallListView, person(AGENT_PERMS), "post", body)
            self.assertEqual(response.status_code, 400, body)
            place.assert_not_called()

    def test_callback_dial_never_takes_the_number_from_the_client(self):
        with mock.patch.object(services, "place_call", return_value=call_obj()) as place:
            response = call_view(
                views.AgentCallListView,
                person(AGENT_PERMS),
                "post",
                {"callback_id": str(CALL_ID)},
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(place.call_args.args[1], "")
        self.assertEqual(place.call_args.kwargs["callback_id"], CALL_ID)

    def test_dtmf_digits_are_validated(self):
        with mock.patch.object(services, "send_dtmf") as send:
            response = call_view(
                views.AgentCallDtmfView,
                person(AGENT_PERMS),
                "post",
                {"digits": "1" * (lc.DTMF_MAX_DIGITS + 1)},
                call_id=CALL_ID,
            )
        self.assertEqual(response.status_code, 400)
        send.assert_not_called()

    def test_transfer_mode_is_validated(self):
        response = call_view(
            views.AgentTransferView,
            person(AGENT_PERMS),
            "post",
            {"target_agent_id": str(OTHER_ID), "mode": "conference"},
            call_id=CALL_ID,
        )
        self.assertEqual(response.status_code, 400)

    def test_device_status_is_validated(self):
        response = call_view(
            views.DeviceStatusView, person(AGENT_PERMS), "put", {"status": "unknown"}
        )
        self.assertEqual(response.status_code, 400)

    def test_invalid_number_is_reported_on_the_field(self):
        response = call_view(
            views.AgentCallListView, person(AGENT_PERMS), "post", {"number": "0100000000"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "invalid_phone_number")
        self.assertIn("number", response.data["error"]["fields"])


class SimulationGateTests(SimpleTestCase):
    def test_simulation_endpoints_do_not_exist_without_the_simulated_provider(self):
        with mock.patch.object(services, "simulation_enabled", return_value=False):
            response = call_view(
                views.SimulateIncomingView,
                person(ADMIN_PERMS),
                "post",
                {"agent_id": str(AGENT_ID), "number": "+201000000000", "request_key": str(CALL_ID)},
            )
            self.assertEqual(response.status_code, 404)
            response = call_view(
                views.SimulateRemoteEventView,
                person(ADMIN_PERMS),
                "post",
                call_id=CALL_ID,
                event="abandoned",
            )
            self.assertEqual(response.status_code, 404)

    def test_only_remote_party_events_can_be_simulated(self):
        with self.assertRaises(services.NotFound):
            services.simulate_remote_event(
                person(ADMIN_PERMS), CALL_ID, "ringing", own_calls_only=False
            )

    def test_test_incoming_call_is_refused_without_the_test_adapter(self):
        with (
            mock.patch.object(services, "simulation_enabled", return_value=False),
            mock.patch.object(services.dispatch, "enqueue_inbound") as enqueue,
            self.assertRaises(services.NotFound),
        ):
            services.simulate_incoming_call(
                person(ADMIN_PERMS),
                number="+201000000000",
                request_key=CALL_ID,
                context=RequestContext(),
            )
        enqueue.assert_not_called()

    def test_invalid_simulated_event_is_refused_not_recorded(self):
        manager = mock.MagicMock()
        manager.filter.return_value.first.return_value = call_obj(status=lc.IN_PROGRESS)
        with (
            mock.patch.object(services.Call, "objects", manager),
            mock.patch.object(services, "apply_provider_event") as apply,
            self.assertRaises(lc.InvalidCallTransition),
        ):
            services.simulate_remote_event(
                person(ADMIN_PERMS), CALL_ID, "no_answer", own_calls_only=False
            )
        apply.assert_not_called()


class PayloadTests(SimpleTestCase):
    def test_call_payload_reports_simulation_and_durations(self):
        body = call_payload(call_obj(), NOW)
        self.assertTrue(body["simulated"])
        self.assertEqual((body["total_seconds"], body["talk_seconds"]), (70, 60))
        self.assertEqual(body["agent"]["full_name"], "Sample Person")
        self.assertIsNone(call_payload(call_obj(), NOW, include_agent=False)["agent"])

    def test_presence_payload_shows_offline_after_lost_connection(self):
        stale = presence_obj(last_heartbeat_at=NOW - timedelta(minutes=10))
        for body in (presence_payload(stale, NOW), presence_payload(None, NOW)):
            self.assertEqual((body["state"], body["since"]), ("offline", None))
            self.assertIsNone(body["wrap_up_until"])

    def test_presence_payload_shows_after_call_work(self):
        until = NOW + timedelta(seconds=45)
        body = presence_payload(
            presence_obj(state="wrap_up", wrap_up_until=until, wrap_up_call_id=CALL_ID), NOW
        )
        self.assertEqual((body["state"], body["wrap_up_until"]), ("wrap_up", until))
        self.assertEqual(body["wrap_up_call_id"], str(CALL_ID))

    def test_event_details_never_include_numbers_or_digits(self):
        from apps.calls.api.serializers import _event_details

        details = _event_details({"digit_count": 3, "digits": "123", "from_e164": "+20100"})
        self.assertEqual(details, {"digit_count": 3})


class DashboardCalculationTests(SimpleTestCase):
    def row(self, state, heartbeat_age=10, **extra):
        values = {
            "id": str(uuid.uuid4()),
            "full_name": "Agent",
            "stored_state": state,
            "state_since": NOW - timedelta(minutes=5),
            "last_heartbeat_at": None
            if heartbeat_age is None
            else NOW - timedelta(seconds=heartbeat_age),
            "current_call": None,
            "calls_today": 0,
            "last_call_at": None,
        }
        values.update(extra)
        return selectors.AgentRow(**values)

    def test_counts_by_effective_availability(self):
        rows = [
            self.row("available"),
            self.row("available", heartbeat_age=600),  # lost connection → offline
            self.row("busy"),
            self.row("on_call", current_call=call_obj()),
            self.row("break"),
            self.row("offline", heartbeat_age=None),
        ]
        summary, agents = selectors.summarize_agents(rows, NOW)
        self.assertEqual(
            summary,
            {
                "total": 6,
                "available": 1,
                "busy": 1,
                "on_call": 1,
                "on_break": 1,
                "wrap_up": 0,
                "offline": 2,
            },
        )
        lost = agents[1]
        self.assertEqual((lost["state"], lost["connection_lost"]), ("offline", True))
        self.assertIsNone(lost["state_since"])
        self.assertIsNotNone(agents[3]["current_call"])

    def test_no_agents_gives_zero_counts(self):
        summary, agents = selectors.summarize_agents([], NOW)
        self.assertEqual(summary["total"], 0)
        self.assertEqual(agents, [])

    def test_business_day_starts_at_cairo_midnight(self):
        # 23:30 UTC on 12 December is already 13 December in Cairo (UTC+2).
        start = selectors.business_day_start(datetime(2026, 12, 12, 23, 30, tzinfo=UTC))
        self.assertEqual(start.astimezone(UTC), datetime(2026, 12, 12, 22, 0, tzinfo=UTC))
        # Summer time (UTC+3).
        summer = selectors.business_day_start(datetime(2026, 7, 1, 12, 0, tzinfo=UTC))
        self.assertEqual(summer.astimezone(UTC), datetime(2026, 6, 30, 21, 0, tzinfo=UTC))


class SignOutIntegrationTests(SimpleTestCase):
    def test_native_superuser_sign_out_touches_nothing(self):
        with mock.patch.object(services, "end_agent_activity") as end:
            services.on_sessions_ended(person(set(), is_superuser=True), "logout")
        end.assert_not_called()

    def test_failure_never_blocks_sign_out(self):
        with (
            mock.patch.object(services.transaction, "atomic"),
            mock.patch.object(services, "end_agent_activity", side_effect=RuntimeError("x")),
            self.assertLogs("apps.calls.services", level="ERROR"),
        ):
            services.on_sessions_ended(person(AGENT_PERMS), "logout")

    def test_receiver_is_connected_to_accounts_signal(self):
        from apps.accounts.signals import sessions_ended

        with mock.patch.object(services, "on_sessions_ended") as receiver:
            sessions_ended.send(sender=None, user="u", reason="logout")
        receiver.assert_called_once_with("u", "logout")


class PermissionSeedingTests(SimpleTestCase):
    def test_roles_receive_only_the_operational_permissions(self):
        migration = importlib.import_module(
            "apps.calls.migrations.0002_seed_operational_permissions"
        )
        self.assertEqual(
            migration.ROLE_PERMISSIONS,
            {"agent": ["handle_calls"], "super_admin": ["view_operations", "run_simulation"]},
        )

    def test_presence_states_match_the_api_contract(self):
        self.assertEqual(presence_lc.MANUAL_STATES, ("offline", "available", "busy", "break"))
