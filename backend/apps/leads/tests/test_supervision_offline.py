"""One open follow-up per employee and customer on every path, and supervision of follow-ups by
Super Admins (G-2, 2026-12-18): reassign, reschedule, cancel, and the team list's states.

Offline: transactions, the advisory lock, queries, saves and audit writes are mocked; the tests
check the decisions and their order. The real-database behaviour is not exercised here.
"""

import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.calls.permissions import HANDLE_CALLS
from apps.calls.tests.test_api_offline import AGENT_ID, OTHER_ID, person
from apps.core.errors import Conflict, DomainError, NotFound
from apps.leads import selectors, services
from apps.leads import vocabulary as v

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
FOLLOW_UP_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000f1")
ADMIN_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000ad")
AGENT = person({HANDLE_CALLS})
ADMIN = person({"calls.view_operations"}, pk=ADMIN_ID)


class _Patched(SimpleTestCase):
    def patch_all(self, **extra):
        self.cursor = mock.MagicMock()
        patches = {
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "connection": mock.patch.object(services, "connection"),
            "audit": mock.patch.object(services, "audit"),
            "now": mock.patch.object(services.timezone, "now", return_value=NOW),
            **extra,
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)
        self.m.connection.cursor.return_value = contextlib.nullcontext(self.cursor)

    def locked_keys(self):
        return [c.args[1][0] for c in self.cursor.execute.call_args_list]


def follow_up(**extra):
    values = {
        "pk": FOLLOW_UP_ID,
        "status": v.OPEN,
        "owner_id": AGENT_ID,
        "customer_id": CUSTOMER_ID,
        "follow_up_due_at": NOW + timedelta(days=1),
        "follow_up_done_at": None,
        "save": mock.Mock(),
    }
    values.update(extra)
    return SimpleNamespace(**values)


class CallOutcomeFollowUpRuleTests(_Patched):
    """open_opportunity (call outcomes): a new follow-up supersedes the owner's earlier one."""

    def setUp(self):
        self.patch_all(
            insert=mock.patch.object(services, "_insert_opportunity"),
            earlier=mock.patch.object(selectors, "open_follow_ups_of_customer", return_value=[]),
            existing=mock.patch.object(services.Opportunity, "objects"),
        )
        self.m.existing.filter.return_value.first.return_value = None
        self.call = SimpleNamespace(pk=uuid.uuid4())

    def open(self, **extra):
        values = {
            "kind": v.KIND_PRODUCT_INTEREST,
            "source_channel": v.CHANNEL_INBOUND_CALL,
            "owner": AGENT,
            "created_by": AGENT,
            "customer_id": CUSTOMER_ID,
            "customer_reference": f"crm:{CUSTOMER_ID}",
            "origin_call": self.call,
            "follow_up_due_at": NOW + timedelta(days=2),
        }
        values.update(extra)
        return services.open_opportunity(**values)

    def test_the_earlier_open_follow_up_is_marked_done_and_kept(self):
        earlier = follow_up()
        self.m.earlier.return_value = [earlier]
        self.open()
        self.assertEqual(earlier.follow_up_done_at, NOW)
        self.assertEqual(earlier.follow_up_due_at, NOW + timedelta(days=1))  # kept
        earlier.save.assert_called_once()
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "calls.follow_up_completed")
        self.assertIs(kwargs["target"], earlier)
        self.assertEqual(kwargs["metadata"]["origin"], "superseded_by_call")
        self.assertEqual(kwargs["metadata"]["call_id"], str(self.call.pk))
        # The new opportunity keeps the new time.
        self.assertEqual(
            self.m.insert.call_args.kwargs["follow_up_due_at"], NOW + timedelta(days=2)
        )

    def test_the_same_lock_as_profile_scheduling_is_taken_before_the_retry_check(self):
        order = mock.Mock()
        self.cursor.execute.side_effect = lambda *a: order.lock()
        self.m.existing.filter.side_effect = lambda **k: (order.retry_check(), mock.DEFAULT)[1]
        self.m.existing.filter.return_value.first.return_value = None
        self.open()
        self.assertEqual([c[0] for c in order.mock_calls][:2], ["lock", "retry_check"])
        self.assertEqual(self.locked_keys(), [f"leads.follow_up:{AGENT_ID}:{CUSTOMER_ID}"])
        self.m.earlier.assert_called_once_with(AGENT_ID, CUSTOMER_ID, lock=True)

    def test_a_retried_outcome_supersedes_nothing(self):
        self.m.existing.filter.return_value.first.return_value = SimpleNamespace(pk="same")
        self.assertEqual(self.open().pk, "same")
        self.m.earlier.assert_not_called()
        self.m.insert.assert_not_called()

    def test_without_a_follow_up_time_or_a_customer_nothing_is_superseded(self):
        for extra in ({"follow_up_due_at": None}, {"customer_id": None}):
            with self.subTest(extra=list(extra)):
                self.open(**extra)
        self.m.earlier.assert_not_called()
        self.cursor.execute.assert_not_called()
        self.m.audit.record.assert_not_called()


class ReassignTests(_Patched):
    def setUp(self):
        self.patch_all(
            lock_row=mock.patch.object(services, "_open_follow_up"),
            existing=mock.patch.object(selectors, "open_follow_up_of_customer", return_value=None),
            eligible=mock.patch("apps.accounts.selectors.active_users_with_permission"),
        )
        self.row = follow_up(save=mock.Mock())
        self.m.lock_row.return_value = self.row
        self.m.eligible.return_value.filter.return_value.exists.return_value = True

    def reassign(self, **extra):
        values = {"owner_id": OTHER_ID, "expected_owner_id": AGENT_ID, "reason": " Leave "}
        values.update(extra)
        return services.reassign_follow_up(ADMIN, FOLLOW_UP_ID, **values)

    def test_moves_the_follow_up_and_audits_it(self):
        self.reassign()
        self.assertEqual(self.row.owner_id, OTHER_ID)
        self.row.save.assert_called_once_with(update_fields=["owner", "updated_at"])
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "calls.follow_up_reassigned")
        self.assertIs(kwargs["actor"], ADMIN)
        self.assertEqual(
            kwargs["metadata"],
            {"previous_owner_id": str(AGENT_ID), "owner_id": str(OTHER_ID), "reason": "Leave"},
        )
        self.assertEqual(self.locked_keys(), [f"leads.follow_up:{OTHER_ID}:{CUSTOMER_ID}"])
        self.m.eligible.assert_called_once_with("calls", "handle_calls")

    def test_only_active_call_handling_employees_can_receive_it(self):
        self.m.eligible.return_value.filter.return_value.exists.return_value = False
        with self.assertRaises(DomainError) as raised:
            self.reassign()
        self.assertEqual(raised.exception.code, "owner_not_eligible")
        self.m.lock_row.assert_not_called()

    def test_a_follow_up_moved_meanwhile_is_refused(self):
        self.row.owner_id = ADMIN_ID
        with self.assertRaises(Conflict) as raised:
            self.reassign()
        self.assertEqual(raised.exception.code, "follow_up_changed")
        self.row.save.assert_not_called()

    def test_the_new_owner_keeps_one_open_follow_up_per_customer(self):
        self.m.existing.return_value = SimpleNamespace(pk="theirs")
        with self.assertRaises(Conflict) as raised:
            self.reassign()
        self.assertEqual(raised.exception.code, "follow_up_exists")
        self.assertEqual(raised.exception.fields, {"follow_up_id": ["theirs"]})
        self.row.save.assert_not_called()
        self.m.audit.record.assert_not_called()

    def test_reassigning_to_the_current_owner_changes_and_records_nothing(self):
        self.reassign(owner_id=AGENT_ID)
        self.row.save.assert_not_called()
        self.m.audit.record.assert_not_called()

    def test_reason_length_is_limited(self):
        with self.assertRaises(DomainError) as raised:
            self.reassign(reason="x" * (v.SUPERVISION_REASON_MAX_LENGTH + 1))
        self.assertEqual(raised.exception.code, "too_long")


class RescheduleAndCancelTests(_Patched):
    def setUp(self):
        self.patch_all(lock_row=mock.patch.object(services, "_open_follow_up"))
        self.row = follow_up()
        self.m.lock_row.return_value = self.row

    def test_supervisor_reschedule_validates_and_audits(self):
        with self.assertRaises(DomainError) as raised:
            services.supervisor_reschedule_follow_up(ADMIN, FOLLOW_UP_ID, NOW - timedelta(hours=1))
        self.assertEqual(raised.exception.code, "follow_up_in_past")
        self.m.lock_row.assert_not_called()
        due = NOW + timedelta(days=3)
        services.supervisor_reschedule_follow_up(ADMIN, FOLLOW_UP_ID, due)
        self.assertEqual(self.row.follow_up_due_at, due)
        self.assertEqual(self.row.owner_id, AGENT_ID)  # the owner does not change
        metadata = self.m.audit.record.call_args.kwargs["metadata"]
        self.assertEqual(metadata["origin"], "supervision")
        self.assertEqual(metadata["owner_id"], str(AGENT_ID))

    def test_cancel_needs_a_reason(self):
        for reason in ("", "   "):
            with self.assertRaises(DomainError) as raised:
                services.cancel_follow_up(ADMIN, FOLLOW_UP_ID, reason=reason)
            self.assertEqual(raised.exception.code, "reason_required")
        self.m.lock_row.assert_not_called()

    def test_cancel_removes_it_from_the_lists_and_keeps_the_time_in_the_audit(self):
        previous = self.row.follow_up_due_at
        services.cancel_follow_up(ADMIN, FOLLOW_UP_ID, reason="Customer asked not to be called")
        self.assertIsNone(self.row.follow_up_due_at)
        self.assertIsNone(self.row.follow_up_done_at)
        self.assertEqual(self.row.status, v.OPEN)  # the opportunity itself stays open
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "calls.follow_up_cancelled")
        self.assertEqual(
            kwargs["metadata"],
            {
                "previous_due_at": previous.isoformat(),
                "owner_id": str(AGENT_ID),
                "reason": "Customer asked not to be called",
            },
        )


class OpenFollowUpLockTests(SimpleTestCase):
    def test_only_open_pending_follow_ups_can_be_supervised(self):
        cases = [
            (None, NotFound),
            (follow_up(status=v.WON), Conflict),
            (follow_up(follow_up_due_at=None), Conflict),
            (follow_up(follow_up_done_at=NOW), Conflict),
        ]
        for row, error in cases:
            with (
                self.subTest(row=row),
                mock.patch.object(services.Opportunity, "objects") as objects,
            ):
                objects.select_for_update.return_value.filter.return_value.first.return_value = row
                with self.assertRaises(error):
                    services._open_follow_up(FOLLOW_UP_ID)


class TeamListStateTests(SimpleTestCase):
    """The day boundary of "today" is the next midnight in Cairo, not in UTC."""

    def windows(self, now):
        base = mock.MagicMock()
        base.filter.return_value.count.return_value = 0
        with mock.patch.object(selectors, "_team_follow_ups", return_value=base):
            selectors.team_follow_ups(now=now, state="today")
        return [c.kwargs for c in base.filter.call_args_list]

    def test_today_ends_at_midnight_cairo_time(self):
        # 23:30 UTC on 18 December is 01:30 on 19 December in Cairo (UTC+2).
        now = datetime(2026, 12, 18, 23, 30, tzinfo=UTC)
        today = next(w for w in self.windows(now) if "follow_up_due_at__lt" in w and len(w) == 2)
        self.assertEqual(today["follow_up_due_at__gte"], now)
        self.assertEqual(
            today["follow_up_due_at__lt"].astimezone(UTC), datetime(2026, 12, 19, 22, 0, tzinfo=UTC)
        )

    def test_summer_time_midnight(self):
        now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)  # 15:00 in Cairo (UTC+3)
        upcoming = next(w for w in self.windows(now) if list(w) == ["follow_up_due_at__gte"])
        self.assertEqual(
            upcoming["follow_up_due_at__gte"].astimezone(UTC),
            datetime(2026, 7, 1, 21, 0, tzinfo=UTC),
        )

    def test_unknown_state_lists_everything(self):
        base = mock.MagicMock()
        base.filter.return_value.count.return_value = 3
        with mock.patch.object(selectors, "_team_follow_ups", return_value=base):
            data = selectors.team_follow_ups(now=NOW, state="nonsense", page=0, page_size=1000)
        self.assertEqual(data["page"], 1)
        self.assertEqual(data["page_size"], 100)
        self.assertEqual(set(data["counts"]), {"overdue", "today", "upcoming", "all"})
