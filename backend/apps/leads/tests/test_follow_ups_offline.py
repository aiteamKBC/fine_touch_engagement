"""Follow-up scheduling rules (2026-12-18): due-time validation, follow-ups scheduled from the
customer profile without a call, and their API.

Offline: the database is replaced by mocks (no query reaches any database). The transaction,
the per-(agent, customer) advisory lock, the CRM lookup, the insert and the audit write are
patched, so each test checks the decisions the service takes and the order it takes them in.
"""

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.calls.api import views
from apps.calls.permissions import HANDLE_CALLS, VIEW_CUSTOMERS
from apps.calls.tests.test_api_offline import AGENT_ID, call_view, person
from apps.core.errors import Conflict, DomainError, NotFound
from apps.crm.selectors import FollowUpTarget
from apps.leads import services
from apps.leads import vocabulary as v

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
FOLLOW_UP_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000f1")
AGENT = person({HANDLE_CALLS, VIEW_CUSTOMERS})
CAIRO = ZoneInfo("Africa/Cairo")


class DueTimeValidationTests(SimpleTestCase):
    def check(self, due, field="follow_up_due_at"):
        return services.validate_follow_up_due(due, now=NOW, field=field)

    def assert_refused(self, due, code, field="follow_up_due_at"):
        with self.assertRaises(DomainError) as raised:
            self.check(due, field)
        self.assertEqual(raised.exception.code, code)
        self.assertEqual(raised.exception.fields, {field: [code]})

    def test_missing_time_is_required(self):
        self.assert_refused(None, "required", field="due_at")

    def test_a_future_time_is_accepted_unchanged(self):
        due = NOW + timedelta(days=1)
        self.assertEqual(self.check(due), due)

    def test_a_past_time_is_refused(self):
        self.assert_refused(NOW - timedelta(hours=1), "follow_up_in_past")
        self.assert_refused(
            NOW - v.FOLLOW_UP_PAST_GRACE - timedelta(seconds=1), "follow_up_in_past"
        )

    def test_a_time_just_submitted_is_within_the_grace(self):
        due = NOW - v.FOLLOW_UP_PAST_GRACE
        self.assertEqual(self.check(due), due)

    def test_more_than_a_year_ahead_is_refused(self):
        self.assertEqual(self.check(NOW + v.FOLLOW_UP_MAX_AHEAD), NOW + v.FOLLOW_UP_MAX_AHEAD)
        self.assert_refused(NOW + v.FOLLOW_UP_MAX_AHEAD + timedelta(minutes=1), "follow_up_too_far")

    def test_a_time_without_offset_is_read_as_cairo_time(self):
        # 12:00 in Cairo (winter, UTC+2) is 10:00 UTC; summer time (UTC+3) is handled too.
        winter = self.check(datetime(2026, 12, 19, 12, 0))
        self.assertEqual(winter, datetime(2026, 12, 19, 10, 0, tzinfo=UTC))
        summer = services.validate_follow_up_due(
            datetime(2027, 7, 1, 12, 0), now=datetime(2027, 6, 1, tzinfo=UTC)
        )
        self.assertEqual(summer, datetime(2027, 7, 1, 9, 0, tzinfo=UTC))

    def test_offsets_are_compared_as_instants(self):
        # 11:30 Cairo time == 09:30 UTC, before NOW (10:00 UTC): refused although "11:30" > "10:00".
        self.assert_refused(datetime(2026, 12, 18, 11, 30, tzinfo=CAIRO), "follow_up_in_past")


class RescheduleTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "own_open": mock.patch.object(services, "_own_open"),
            "audit": mock.patch.object(services, "audit"),
            "now": mock.patch.object(services.timezone, "now", return_value=NOW),
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)
        self.opportunity = SimpleNamespace(
            pk=FOLLOW_UP_ID,
            follow_up_due_at=NOW - timedelta(days=1),
            follow_up_done_at=None,
            save=mock.Mock(),
        )
        self.m.own_open.return_value = self.opportunity

    def test_a_past_time_is_refused_before_the_record_is_locked(self):
        with self.assertRaises(DomainError) as raised:
            services.schedule_follow_up(AGENT, FOLLOW_UP_ID, NOW - timedelta(days=2))
        self.assertEqual(raised.exception.code, "follow_up_in_past")
        self.m.own_open.assert_not_called()
        self.m.audit.record.assert_not_called()

    def test_reschedule_is_saved_and_audited_with_the_previous_time(self):
        previous = self.opportunity.follow_up_due_at
        due = NOW + timedelta(days=2)
        services.schedule_follow_up(AGENT, FOLLOW_UP_ID, due)
        self.assertEqual(self.opportunity.follow_up_due_at, due)
        self.assertIsNone(self.opportunity.follow_up_done_at)
        self.opportunity.save.assert_called_once()
        self.m.audit.record.assert_called_once()
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "calls.follow_up_rescheduled")
        self.assertIs(kwargs["actor"], AGENT)
        self.assertEqual(
            kwargs["metadata"],
            {"previous_due_at": previous.isoformat(), "due_at": due.isoformat()},
        )

    def test_done_is_audited_once_and_a_repeat_changes_nothing(self):
        services.complete_follow_up(AGENT, FOLLOW_UP_ID)
        self.assertEqual(self.opportunity.follow_up_done_at, NOW)
        self.assertEqual(self.m.audit.record.call_args.args[0], "calls.follow_up_completed")
        self.m.audit.record.reset_mock()
        self.opportunity.save.reset_mock()
        services.complete_follow_up(AGENT, FOLLOW_UP_ID)
        self.opportunity.save.assert_not_called()
        self.m.audit.record.assert_not_called()


class ProfileFollowUpTests(SimpleTestCase):
    """schedule_customer_follow_up: a follow-up without a call."""

    def setUp(self):
        self.cursor = mock.MagicMock()
        patches = {
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "connection": mock.patch.object(services, "connection"),
            "target": mock.patch.object(services.crm_selectors, "follow_up_target"),
            "existing": mock.patch.object(services.selectors, "open_follow_up_of_customer"),
            "save": mock.patch.object(services.Opportunity, "save", autospec=True),
            "audit": mock.patch.object(services, "audit"),
            "now": mock.patch.object(services.timezone, "now", return_value=NOW),
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)
        self.m.connection.cursor.return_value = contextlib.nullcontext(self.cursor)
        self.m.target.return_value = FollowUpTarget(
            customer_id=CUSTOMER_ID,
            status="active",
            display_name="Sample Customer",
            phone_e164="+201001234567",
        )
        self.m.existing.return_value = None

    def schedule(self, **extra):
        values = {"customer_id": CUSTOMER_ID, "due_at": NOW + timedelta(days=1)}
        values.update(extra)
        return services.schedule_customer_follow_up(AGENT, **values)

    def assert_nothing_written(self):
        self.m.save.assert_not_called()
        self.m.audit.record.assert_not_called()

    def test_creates_an_open_follow_up_owned_by_the_agent(self):
        due = NOW + timedelta(days=1)
        opportunity = self.schedule(kind=v.KIND_ORDER_REQUEST, interest_summary="  Sofa set  ")
        self.m.save.assert_called_once()
        self.assertEqual(self.m.save.call_args.kwargs, {"force_insert": True})
        self.assertEqual(opportunity.customer_id, CUSTOMER_ID)
        self.assertEqual(opportunity.customer_reference, f"crm:{CUSTOMER_ID}")
        self.assertEqual(opportunity.registration, v.REGISTERED)
        self.assertEqual(opportunity.status, v.OPEN)
        self.assertEqual(opportunity.kind, v.KIND_ORDER_REQUEST)
        self.assertEqual(opportunity.source_channel, v.CHANNEL_OTHER)
        self.assertEqual(opportunity.interest_summary, "Sofa set")
        self.assertEqual(opportunity.follow_up_due_at, due)
        self.assertIsNone(opportunity.origin_call_id)
        self.assertFalse(opportunity.is_test)
        self.assertEqual(opportunity.owner_id, AGENT_ID)
        self.assertEqual(opportunity.created_by_id, AGENT_ID)

    def test_the_number_comes_from_the_customer_record(self):
        opportunity = self.schedule()
        self.assertEqual(opportunity.contact_e164, "+201001234567")
        self.assertEqual(opportunity.contact_name, "Sample Customer")

    def test_a_customer_without_a_phone_can_be_followed_up(self):
        self.m.target.return_value = FollowUpTarget(CUSTOMER_ID, "active", "No Phone", "")
        opportunity = self.schedule()
        self.assertEqual(opportunity.contact_e164, "")
        self.assertFalse(self.m.audit.record.call_args.kwargs["metadata"]["has_phone"])

    def test_the_lock_is_taken_per_agent_and_customer_before_the_duplicate_check(self):
        order = mock.Mock()
        self.cursor.execute.side_effect = lambda *a: order.lock()
        self.m.existing.side_effect = lambda *a: order.check() and None
        self.schedule()
        self.assertEqual([c[0] for c in order.mock_calls], ["lock", "check"])
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("pg_advisory_xact_lock", sql)
        self.assertEqual(params, [f"leads.follow_up:{AGENT_ID}:{CUSTOMER_ID}"])
        self.m.atomic.assert_called_once()

    def test_a_second_open_follow_up_for_the_same_customer_is_refused(self):
        self.m.existing.return_value = SimpleNamespace(pk=FOLLOW_UP_ID)
        with self.assertRaises(Conflict) as raised:
            self.schedule()
        self.assertEqual(raised.exception.code, "follow_up_exists")
        self.assertEqual(raised.exception.fields, {"follow_up_id": [str(FOLLOW_UP_ID)]})
        self.assert_nothing_written()

    def test_unknown_customer_is_not_found(self):
        self.m.target.return_value = None
        with self.assertRaises(NotFound):
            self.schedule()
        self.assert_nothing_written()

    def test_archived_or_merged_customers_are_refused(self):
        for status in ("archived", "merged"):
            self.m.target.return_value = FollowUpTarget(CUSTOMER_ID, status, "X", "")
            with self.assertRaises(Conflict) as raised:
                self.schedule()
            self.assertEqual(raised.exception.code, "customer_not_active")
        self.assert_nothing_written()

    def test_past_time_and_invalid_input_are_refused_before_the_database(self):
        cases = [
            ({"due_at": NOW - timedelta(hours=1)}, "follow_up_in_past"),
            ({"due_at": NOW + timedelta(days=400)}, "follow_up_too_far"),
            ({"kind": v.KIND_QUOTE_REQUEST}, "invalid_choice"),
            ({"kind": "anything"}, "invalid_choice"),
            ({"interest_summary": "x" * (v.INTEREST_MAX_LENGTH + 1)}, "too_long"),
        ]
        for extra, code in cases:
            with self.subTest(code=code, extra=list(extra)):
                with self.assertRaises(DomainError) as raised:
                    self.schedule(**extra)
                self.assertEqual(raised.exception.code, code)
        self.m.atomic.assert_not_called()
        self.m.target.assert_not_called()
        self.assert_nothing_written()

    def test_the_decision_is_audited(self):
        due = NOW + timedelta(days=1)
        opportunity = self.schedule()
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "calls.follow_up_scheduled")
        self.assertIs(kwargs["actor"], AGENT)
        self.assertIs(kwargs["target"], opportunity)
        self.assertEqual(
            kwargs["metadata"],
            {
                "customer_id": str(CUSTOMER_ID),
                "due_at": due.isoformat(),
                "kind": v.KIND_ENQUIRY,
                "origin": "customer_profile",
                "has_phone": True,
            },
        )


class ProfileFollowUpApiTests(SimpleTestCase):
    def payload(self, **extra):
        data = {"customer_id": str(CUSTOMER_ID), "due_at": "2026-12-19T09:00:00+02:00"}
        data.update(extra)
        return data

    def opportunity(self):
        return SimpleNamespace(
            pk=FOLLOW_UP_ID,
            customer_id=CUSTOMER_ID,
            kind=v.KIND_ENQUIRY,
            status=v.OPEN,
            contact_name="Sample Customer",
            contact_e164="+201001234567",
            interest_summary="",
            registration=v.REGISTERED,
            is_test=False,
            origin_call_id=None,
            follow_up_due_at=datetime(2026, 12, 19, 7, 0, tzinfo=UTC),
            follow_up_done_at=None,
            created_at=NOW,
        )

    def test_route(self):
        self.assertEqual(reverse("calls:follow-ups"), "/api/v1/agent/follow-ups/")

    def test_anonymous_is_refused(self):
        response = APIClient().post(reverse("calls:follow-ups"), self.payload(), format="json")
        self.assertEqual(response.status_code, 403)

    def test_both_call_handling_and_customer_access_are_required(self):
        with mock.patch.object(views.leads_services, "schedule_customer_follow_up") as create:
            for perms in ({HANDLE_CALLS}, {VIEW_CUSTOMERS}, {"calls.view_operations"}):
                response = call_view(views.FollowUpListView, person(perms), "post", self.payload())
                self.assertEqual(response.status_code, 403, perms)
            create.assert_not_called()

    def test_post_delegates_with_the_signed_in_agent(self):
        with mock.patch.object(
            views.leads_services, "schedule_customer_follow_up", return_value=self.opportunity()
        ) as create:
            response = call_view(
                views.FollowUpListView, AGENT, "post", self.payload(interest_summary=" Desk ")
            )
        self.assertEqual(response.status_code, 201)
        args, kwargs = create.call_args
        self.assertIs(args[0], AGENT)
        self.assertEqual(kwargs["customer_id"], CUSTOMER_ID)
        self.assertEqual(kwargs["due_at"], datetime(2026, 12, 19, 7, 0, tzinfo=UTC))
        self.assertEqual(kwargs["kind"], v.KIND_ENQUIRY)
        self.assertEqual(kwargs["interest_summary"], "Desk")
        self.assertIn("context", kwargs)
        self.assertNotIn("contact_e164", kwargs)  # the number is never taken from the request
        self.assertEqual(response.data["customer_id"], str(CUSTOMER_ID))
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_invalid_requests_are_refused_by_the_serializer(self):
        with mock.patch.object(views.leads_services, "schedule_customer_follow_up") as create:
            for bad in (
                {"customer_id": "not-a-uuid"},
                {"due_at": "tomorrow"},
                {"kind": v.KIND_QUOTE_REQUEST},
                {"interest_summary": "x" * (v.INTEREST_MAX_LENGTH + 1)},
            ):
                response = call_view(views.FollowUpListView, AGENT, "post", self.payload(**bad))
                self.assertEqual(response.status_code, 400, bad)
            create.assert_not_called()

    def test_list_can_be_limited_to_one_customer(self):
        with (
            mock.patch.object(views.leads_selectors, "follow_ups_of", return_value=[]) as rows,
            mock.patch.object(views.leads_selectors, "follow_ups_count", return_value=0),
        ):
            response = call_view(views.FollowUpListView, person({HANDLE_CALLS}), "get")
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(rows.call_args.kwargs["customer_id"])
            response = call_view(
                views.FollowUpListView,
                person({HANDLE_CALLS}),
                "get",
                {"customer": str(CUSTOMER_ID)},
            )
            self.assertEqual(rows.call_args.kwargs["customer_id"], CUSTOMER_ID)
            self.assertEqual(rows.call_args.args[0], AGENT_ID)
            response = call_view(
                views.FollowUpListView, person({HANDLE_CALLS}), "get", {"customer": "x"}
            )
            self.assertEqual(response.status_code, 400)

    def test_reschedule_and_done_pass_the_request_context(self):
        with (
            mock.patch.object(
                views.leads_services, "schedule_follow_up", return_value=self.opportunity()
            ) as schedule,
            mock.patch.object(
                views.leads_services, "complete_follow_up", return_value=self.opportunity()
            ) as done,
        ):
            call_view(
                views.FollowUpActionView,
                AGENT,
                "post",
                {"due_at": "2026-12-19T09:00:00Z"},
                opportunity_id=FOLLOW_UP_ID,
                action="schedule",
            )
            call_view(
                views.FollowUpActionView,
                AGENT,
                "post",
                {},
                opportunity_id=FOLLOW_UP_ID,
                action="done",
            )
        self.assertIn("context", schedule.call_args.kwargs)
        self.assertIn("context", done.call_args.kwargs)
