"""Supervision of follow-ups and callbacks by Super Admins (G-2, 2026-12-18): operations API
permissions and delegation, and the callback release / cancel rules.

Offline: services, selectors, transactions, saves and audit writes are mocked.
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.calls import callbacks
from apps.calls.api import views
from apps.calls.models import Callback
from apps.calls.permissions import HANDLE_CALLS, VIEW_OPERATIONS
from apps.calls.tests.test_api_offline import AGENT_ID, OTHER_ID, call_view, person
from apps.core.errors import Conflict, DomainError
from apps.leads import vocabulary as leads_v

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
FOLLOW_UP_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000f1")
CALLBACK_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000cb")
CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
ADMIN = person({VIEW_OPERATIONS}, pk=uuid.UUID("0190c0de-0000-7000-8000-0000000000ad"))
AGENT = person({HANDLE_CALLS})


def opportunity(**extra):
    values = {
        "pk": FOLLOW_UP_ID,
        "customer_id": CUSTOMER_ID,
        "kind": leads_v.KIND_ENQUIRY,
        "status": leads_v.OPEN,
        "contact_name": "Sample Customer",
        "contact_e164": "+201000000001",
        "interest_summary": "",
        "registration": leads_v.REGISTERED,
        "is_test": False,
        "origin_call_id": None,
        "follow_up_due_at": NOW - timedelta(hours=1),
        "follow_up_done_at": None,
        "created_at": NOW - timedelta(days=1),
        "owner": SimpleNamespace(pk=AGENT_ID, full_name="Agent One"),
        "owner_id": AGENT_ID,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def callback(**extra):
    values = {
        "pk": CALLBACK_ID,
        "number_e164": "+201000000009",
        "status": Callback.RESERVED,
        "source": "missed_call",
        "source_call_id": None,
        "is_test": False,
        "missed_count": 1,
        "attempt_count": 0,
        "reserved_by": SimpleNamespace(pk=AGENT_ID, full_name="Agent One"),
        "reserved_by_id": AGENT_ID,
        "reserved_until": NOW + timedelta(minutes=5),
        "created_at": NOW - timedelta(hours=2),
        "updated_at": NOW,
        "closed_by": None,
        "closed_at": None,
        "save": mock.Mock(),
    }
    values.update(extra)
    return SimpleNamespace(**values)


ENDPOINTS = [
    ("get", "calls:operations-agents", {}),
    ("get", "calls:operations-follow-ups", {}),
    (
        "post",
        "calls:operations-follow-up-action",
        {"opportunity_id": FOLLOW_UP_ID, "action": "cancel"},
    ),
    ("get", "calls:operations-callbacks", {}),
    (
        "post",
        "calls:operations-callback-action",
        {"callback_id": CALLBACK_ID, "action": "release"},
    ),
]


class OperationsApiPermissionTests(SimpleTestCase):
    def test_routes(self):
        self.assertEqual(reverse("calls:operations-follow-ups"), "/api/v1/operations/follow-ups/")
        self.assertEqual(reverse("calls:operations-callbacks"), "/api/v1/operations/callbacks/")

    def test_anonymous_and_agents_are_refused(self):
        client = APIClient()
        for method, name, kwargs in ENDPOINTS:
            response = getattr(client, method)(reverse(name, kwargs=kwargs), {}, format="json")
            self.assertEqual(response.status_code, 403, name)
        with (
            mock.patch.object(views.leads_services, "cancel_follow_up") as cancel,
            mock.patch.object(views.callbacks, "supervisor_release") as release,
            mock.patch.object(views.leads_selectors, "team_follow_ups") as team,
        ):
            for view_class, method, kwargs in (
                (views.OperationsAgentsView, "get", {}),
                (views.OperationsFollowUpListView, "get", {}),
                (
                    views.OperationsFollowUpActionView,
                    "post",
                    {"opportunity_id": FOLLOW_UP_ID, "action": "cancel"},
                ),
                (views.OperationsCallbackListView, "get", {}),
                (
                    views.OperationsCallbackActionView,
                    "post",
                    {"callback_id": CALLBACK_ID, "action": "release"},
                ),
            ):
                response = call_view(view_class, AGENT, method, {}, **kwargs)
                self.assertEqual(response.status_code, 403, view_class.__name__)
            cancel.assert_not_called()
            release.assert_not_called()
            team.assert_not_called()


class OperationsFollowUpApiTests(SimpleTestCase):
    def test_list_passes_filters_and_returns_the_owner(self):
        data = {"count": 1, "page": 2, "page_size": 10, "results": [opportunity()], "counts": {}}
        with (
            mock.patch.object(views.leads_selectors, "team_follow_ups", return_value=data) as team,
            mock.patch("apps.calls.scope.test_mode", return_value=False),
        ):
            response = call_view(
                views.OperationsFollowUpListView,
                ADMIN,
                "get",
                {"owner": str(AGENT_ID), "state": "overdue", "page": 2, "page_size": 10},
            )
        self.assertEqual(response.status_code, 200)
        kwargs = team.call_args.kwargs
        self.assertEqual(kwargs["owner_id"], AGENT_ID)
        self.assertEqual(kwargs["state"], "overdue")
        self.assertEqual((kwargs["page"], kwargs["page_size"]), (2, 10))
        self.assertFalse(kwargs["include_test"])
        row = response.data["results"][0]
        self.assertEqual(row["owner"], {"id": str(AGENT_ID), "full_name": "Agent One"})
        self.assertTrue(row["overdue"])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_invalid_filters_are_refused(self):
        with mock.patch.object(views.leads_selectors, "team_follow_ups") as team:
            for bad in ({"state": "late"}, {"owner": "x"}, {"page_size": 500}, {"page": 0}):
                response = call_view(views.OperationsFollowUpListView, ADMIN, "get", bad)
                self.assertEqual(response.status_code, 400, bad)
            team.assert_not_called()

    def post(self, action, body, service, result=None):
        with (
            mock.patch.object(views.leads_services, service, return_value=opportunity()) as fn,
            mock.patch.object(
                views.leads_selectors,
                "opportunity_with_owner",
                return_value=result or opportunity(),
            ),
        ):
            response = call_view(
                views.OperationsFollowUpActionView,
                ADMIN,
                "post",
                body,
                opportunity_id=FOLLOW_UP_ID,
                action=action,
            )
        return response, fn

    def test_reassign_delegates_with_the_expected_owner(self):
        response, fn = self.post(
            "reassign",
            {"owner_id": str(OTHER_ID), "expected_owner_id": str(AGENT_ID), "reason": " Leave "},
            "reassign_follow_up",
        )
        self.assertEqual(response.status_code, 200)
        args, kwargs = fn.call_args
        self.assertEqual(args, (ADMIN, FOLLOW_UP_ID))
        self.assertEqual(kwargs["owner_id"], OTHER_ID)
        self.assertEqual(kwargs["expected_owner_id"], AGENT_ID)
        self.assertEqual(kwargs["reason"], "Leave")
        self.assertIn("context", kwargs)

    def test_reassign_needs_the_expected_owner(self):
        response, fn = self.post("reassign", {"owner_id": str(OTHER_ID)}, "reassign_follow_up")
        self.assertEqual(response.status_code, 400)
        fn.assert_not_called()

    def test_schedule_and_cancel_delegate(self):
        response, fn = self.post(
            "schedule", {"due_at": "2026-12-20T10:00:00+02:00"}, "supervisor_reschedule_follow_up"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fn.call_args.args[2], datetime(2026, 12, 20, 8, 0, tzinfo=UTC))
        response, fn = self.post("cancel", {"reason": " Wrong number "}, "cancel_follow_up")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fn.call_args.kwargs["reason"], "Wrong number")

    def test_unknown_action_is_not_found(self):
        response, fn = self.post("delete", {}, "cancel_follow_up")
        self.assertEqual(response.status_code, 404)


class OperationsCallbackApiTests(SimpleTestCase):
    def test_list_shows_who_holds_the_reservation(self):
        data = {"count": 1, "page": 1, "page_size": 25, "results": [callback()], "counts": {}}
        with mock.patch.object(views.callbacks, "team_list", return_value=data) as team:
            response = call_view(
                views.OperationsCallbackListView, ADMIN, "get", {"state": "reserved"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(team.call_args.kwargs["state"], "reserved")
        self.assertEqual(response.data["results"][0]["reserved_by"]["full_name"], "Agent One")

    def test_release_and_cancel_delegate(self):
        with (
            mock.patch.object(
                views.callbacks, "supervisor_release", return_value=callback()
            ) as rel,
            mock.patch.object(views.callbacks, "supervisor_cancel", return_value=callback()) as can,
            mock.patch.object(views.callbacks, "with_holder", return_value=callback()),
        ):
            for action, body in (("release", {}), ("cancel", {"reason": "Reached by e-mail"})):
                response = call_view(
                    views.OperationsCallbackActionView,
                    ADMIN,
                    "post",
                    body,
                    callback_id=CALLBACK_ID,
                    action=action,
                )
                self.assertEqual(response.status_code, 200, action)
        self.assertEqual(rel.call_args.args, (ADMIN, CALLBACK_ID))
        self.assertEqual(can.call_args.kwargs["reason"], "Reached by e-mail")


class CallbackSupervisionServiceTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "atomic": mock.patch.object(callbacks.transaction, "atomic"),
            "lock": mock.patch.object(callbacks, "_lock"),
            "attempt": mock.patch.object(callbacks, "_attempt_in_progress", return_value=False),
            "realtime": mock.patch.object(callbacks, "realtime"),
            "audit": mock.patch("apps.audit.services.record"),
            "now": mock.patch.object(callbacks.timezone, "now", return_value=NOW),
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)
        self.row = callback()
        self.m.lock.return_value = self.row

    def test_release_returns_a_reservation_to_the_open_list(self):
        callbacks.supervisor_release(ADMIN, CALLBACK_ID)
        self.assertEqual(self.row.status, Callback.OPEN)
        self.assertIsNone(self.row.reserved_by)
        self.assertIsNone(self.row.reserved_until)
        self.assertEqual(self.m.audit.call_args.args[0], "calls.callback_released")
        self.assertEqual(
            self.m.audit.call_args.kwargs["metadata"], {"previous_holder_id": str(AGENT_ID)}
        )
        self.m.realtime.call_changed.assert_called_once_with(AGENT_ID)

    def test_release_refuses_unreserved_callbacks_and_attempts_in_progress(self):
        for status, attempt in ((Callback.OPEN, False), (Callback.RESERVED, True)):
            self.row.status = status
            self.m.attempt.return_value = attempt
            with self.assertRaises(Conflict) as raised:
                callbacks.supervisor_release(ADMIN, CALLBACK_ID)
            self.assertEqual(raised.exception.code, "callback_unavailable")
        self.m.audit.assert_not_called()

    def test_cancel_needs_a_reason_and_records_who_and_why(self):
        with self.assertRaises(DomainError) as raised:
            callbacks.supervisor_cancel(ADMIN, CALLBACK_ID, reason="  ")
        self.assertEqual(raised.exception.code, "reason_required")
        self.m.lock.assert_not_called()
        callbacks.supervisor_cancel(ADMIN, CALLBACK_ID, reason=" Reached by e-mail ")
        self.assertEqual(self.row.status, Callback.CANCELLED)
        self.assertIs(self.row.closed_by, ADMIN)
        self.assertEqual(self.row.closed_at, NOW)
        self.assertIsNone(self.row.reserved_by)
        self.assertEqual(
            self.m.audit.call_args.kwargs["metadata"],
            {
                "previous_status": Callback.RESERVED,
                "previous_holder_id": str(AGENT_ID),
                "reason": "Reached by e-mail",
            },
        )

    def test_closed_callbacks_and_attempts_in_progress_cannot_be_cancelled(self):
        for status, attempt in ((Callback.COMPLETED, False), (Callback.OPEN, True)):
            self.row.status = status
            self.m.attempt.return_value = attempt
            with self.assertRaises(Conflict):
                callbacks.supervisor_cancel(ADMIN, CALLBACK_ID, reason="x")
        self.m.audit.assert_not_called()
