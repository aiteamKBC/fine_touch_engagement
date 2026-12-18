# ruff: noqa: E501
"""Offline tests for the final remediation (owner prompt "Final Remediation and Deployment
Readiness", 2026-12-18): C-02 historical return entries are not purchase orders, F-01 outstanding
records, F-06 undated records, F-07 catalogue currency, and the CRM → website customer requests
(B040 D2). SQL is checked as text and every database call is mocked; the live figures were
reconciled read-only (final report, section D)."""

from __future__ import annotations

import importlib
import uuid
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.business import channel_accounts as ca
from apps.business import finance, selectors
from apps.business.tests.test_api_offline import AGENT, CHANNELS, NOBODY, call, person
from apps.core.errors import Conflict, DomainError

CUSTOMER = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
REQUEST = uuid.UUID("0190c0de-0000-7000-8000-0000000000a1")
VIEWER = person({"business.view_customers"})


def squash(sql: str) -> str:
    return " ".join(sql.split())


class PurchaseOrderTests(SimpleTestCase):
    """C-02: a historical return entry is visible but never a purchase order."""

    def setUp(self):
        self.facts = squash(finance.facts_sql())
        self.figures = squash(finance.figures_sql("s"))

    def test_is_order_excludes_register_rows_and_historical_return_entries(self):
        self.assertIn(
            "(b.financial_class = 'returned' AND b.source_system = 'historical_import') AS is_historical_return_entry",
            self.facts,
        )
        self.assertIn(
            "(NOT b.is_register_record AND NOT (b.financial_class = 'returned' AND b.source_system = 'historical_import')) AS is_order",
            self.facts,
        )

    def test_order_figures_count_purchase_orders_only(self):
        for figure in ("orders", "order_value", "orders_without_amount", "historical_sales"):
            with self.subTest(figure=figure):
                clause = self.figures.split(f"AS {figure},")[0].rsplit("FILTER (WHERE ", 1)[1]
                self.assertTrue(clause.startswith("s.is_order"), clause)

    def test_return_entries_keep_their_own_signed_figure(self):
        self.assertIn(
            "sum(s.net_amount) FILTER (WHERE s.financial_class = 'returned' AND s.source_system = 'historical_import'), 0) AS historical_return_entries_value",
            self.figures,
        )

    def test_orders_drill_down_uses_the_same_definition(self):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}) as paged,
            mock.patch.object(selectors, "one", return_value={}),
        ):
            selectors.sales(
                channel=None, source="all", date_from=None, date_to=None, orders_only=True
            )
        self.assertIn("AND s.is_order", paged.call_args.args[0])

    def test_status_breakdown_and_customer_figures_use_purchase_orders(self):
        source = squash(Path(selectors.__file__).read_text(encoding="utf-8"))
        self.assertIn("FROM {FACTS} s WHERE {where} AND s.is_order GROUP BY 1, 2, 3", source)
        self.assertIn("(count(*) FILTER (WHERE f.is_order))::int AS sales", source)
        self.assertIn("max(f.sale_date) FILTER (WHERE f.is_order) AS last_sale_date", source)
        self.assertNotIn("NOT s.is_register_record GROUP BY", source)


class OutstandingTests(SimpleTestCase):
    """F-01: the outstanding drill-down lists exactly `receivable_records`."""

    def test_receivable_records_is_verified_due_plus_unverifiable(self):
        figures = squash(finance.figures_sql("s"))
        self.assertIn(
            "(count(*) FILTER (WHERE s.financial_class = 'confirmed' AND (s.receivable_amount > 0 OR s.receivable_amount IS NULL)))::int AS receivable_records",
            figures,
        )
        # Unknown stays unknown: counted apart, never summed as zero into the verified count.
        self.assertIn(
            "(count(*) FILTER (WHERE s.financial_class = 'confirmed' AND s.receivable_amount > 0))::int AS receivables,",
            figures,
        )

    def test_drill_down_filter_matches(self):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}) as paged,
            mock.patch.object(selectors, "one", return_value={}),
        ):
            selectors.sales(
                channel=None,
                source="all",
                date_from=None,
                date_to=None,
                receivable="due_or_unverified",
            )
        self.assertIn(
            "s.financial_class = 'confirmed' AND (s.receivable_amount > 0 OR s.receivable_amount IS NULL)",
            paged.call_args.args[0],
        )


class UndatedTests(SimpleTestCase):
    """F-06: undated records are counted, flagged under a date range and listable."""

    def test_undated_filter_lists_records_without_a_date(self):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}) as paged,
            mock.patch.object(selectors, "one", return_value={}),
        ):
            selectors.sales(channel=None, source="all", date_from=None, date_to=None, undated=True)
        self.assertIn("AND s.sale_date IS NULL", paged.call_args.args[0])

    def test_undated_count_ignores_the_date_range_and_says_so(self):
        counts = {"records": 18, "orders": 0, "register_records": 18}
        with mock.patch.object(selectors, "one", return_value=dict(counts)) as one:
            result = selectors.undated_records(
                channel=None, source="all", date_from=date(2026, 1, 1), date_to=None
            )
        sql, params = one.call_args.args
        self.assertNotIn("f_from", params)  # never filtered by the range it is reported against
        self.assertIn("s.sale_date IS NULL", sql)
        self.assertTrue(result["excluded_by_date_range"])
        with mock.patch.object(selectors, "one", return_value=dict(counts)):
            result = selectors.undated_records(
                channel=None, source="all", date_from=None, date_to=None
            )
        self.assertFalse(result["excluded_by_date_range"])

    def test_undated_figure_is_part_of_every_summary(self):
        self.assertIn(
            "(count(*) FILTER (WHERE s.sale_date IS NULL))::int AS undated_records",
            squash(finance.figures_sql("s")),
        )


class CatalogueCurrencyTests(SimpleTestCase):
    """F-07: a currency the source does not record is never asserted."""

    def setUp(self):
        self.migration = importlib.import_module(
            "apps.unified.migrations.0003_catalogue_currency_unknown"
        )

    def test_kent_fine_touch_price_currency_becomes_unknown(self):
        forward = self.migration.FORWARD
        self.assertIn("NULL::text AS price_currency,", forward)
        self.assertEqual(forward.count("'EGP'"), 1)  # Kent WNL: column price_egp
        self.assertIn("CREATE OR REPLACE VIEW unified.channel_product AS", forward)

    def test_reverse_restores_the_previous_definition(self):
        previous = importlib.import_module("apps.unified.migrations.0001_views")
        original = dict(previous.VIEWS)["channel_product"].strip()
        self.assertEqual(
            self.migration.REVERSE.strip(),
            original.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1),
        )


class WebsiteAccountRuleTests(SimpleTestCase):
    """CRM → website customer requests (D2): Kent Fine Touch only, queued, never pretended."""

    def test_kent_wnl_has_no_accounts(self):
        for action in (ca.request_invitation, ca.request_contact_update):
            with self.subTest(action=action.__name__), self.assertRaises(ca.ChannelHasNoAccounts):
                action(CUSTOMER, channel="kent_wnl", actor=AGENT, context=None)

    def test_unknown_channel_is_refused(self):
        with self.assertRaises(DomainError):
            ca.request_invitation(CUSTOMER, channel="elsewhere", actor=AGENT, context=None)

    def test_delivery_is_unavailable_without_a_website_api(self):
        with mock.patch.dict(ca.outbound.ADAPTERS, {}, clear=True):
            self.assertFalse(ca.delivery_available(ca.KENT_FINE_TOUCH))


def _patched(**overrides):
    """Patch the database-touching helpers of channel_accounts."""
    customer = SimpleNamespace(
        pk=CUSTOMER,
        full_name="Mona",
        organization_name="",
        preferred_language="ar",
        customer_type="individual",
    )
    values = {
        "_channel": mock.DEFAULT,
        "_locked_customer": mock.MagicMock(return_value=customer),
        "_account": mock.MagicMock(return_value=None),
        "_open_request": mock.MagicMock(return_value=None),
        "_crm_contact": mock.MagicMock(
            return_value={"full_name": "Mona", "phone": "+201000000001", "email": None}
        ),
        "_mirror_account": mock.MagicMock(return_value=None),
        "_row": mock.MagicMock(side_effect=lambda c: {"id": str(c.pk)}),
    }
    values.update(overrides)
    return mock.patch.multiple(ca, **values)


class WebsiteAccountRequestTests(SimpleTestCase):
    def setUp(self):
        patches = [
            mock.patch.object(ca.transaction, "atomic", return_value=nullcontext()),
            mock.patch.object(ca.audit, "record"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.queue = mock.patch.object(
            ca.outbound,
            "queue_customer_command",
            side_effect=lambda **kw: SimpleNamespace(pk=REQUEST, **kw),
        ).start()
        self.addCleanup(mock.patch.stopall)

    def test_invitation_is_queued_with_the_approved_fields_only(self):
        with _patched():
            result = ca.request_invitation(
                CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None
            )
        self.assertTrue(result["created"])
        kwargs = self.queue.call_args.kwargs
        self.assertEqual(kwargs["operation"], ca.INVITE)
        self.assertEqual(kwargs["target"], "kent_fine_touch")
        self.assertEqual(
            set(kwargs["payload"]),
            {"full_name", "phone", "email", "preferred_language", "customer_type"},
        )

    def test_open_invitation_is_returned_not_duplicated(self):
        existing = SimpleNamespace(pk=REQUEST)
        with _patched(_open_request=mock.MagicMock(return_value=existing)):
            result = ca.request_invitation(
                CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None
            )
        self.assertFalse(result["created"])
        self.queue.assert_not_called()

    def test_linked_customer_cannot_be_invited_again(self):
        with (
            _patched(_account=mock.MagicMock(return_value=SimpleNamespace(external_id="9"))),
            self.assertRaises(ca.AlreadyLinked),
        ):
            ca.request_invitation(CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None)
        self.queue.assert_not_called()

    def test_invitation_needs_a_phone_or_email(self):
        empty = mock.MagicMock(return_value={"full_name": "Mona", "phone": None, "email": None})
        with _patched(_crm_contact=empty), self.assertRaises(DomainError):
            ca.request_invitation(CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None)

    def test_update_sends_only_changed_fields_with_the_base_row_hash(self):
        account = SimpleNamespace(external_id="42")
        site = {
            "full_name": "Mona",
            "phone": "01000000001",  # the same number in local format: not a change
            "email": "old@example.com",
            "row_hash": "a" * 64,
        }
        contact = {"full_name": "Mona", "phone": "+201000000001", "email": "new@example.com"}
        with (
            _patched(
                _account=mock.MagicMock(return_value=account),
                _mirror_account=mock.MagicMock(return_value=site),
                _crm_contact=mock.MagicMock(return_value=contact),
            ),
            mock.patch("apps.channel_sync.identity.egyptian_phone", return_value="+201000000001"),
        ):
            ca.request_contact_update(
                CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None
            )
        kwargs = self.queue.call_args.kwargs
        self.assertEqual(kwargs["operation"], ca.UPDATE)
        self.assertEqual(
            kwargs["payload"], {"account_id": "42", "changes": {"email": "new@example.com"}}
        )
        self.assertEqual(kwargs["base_row_hash"], "a" * 64)

    def test_update_with_nothing_different_is_refused(self):
        account = SimpleNamespace(external_id="42")
        same = {"full_name": "Mona", "phone": None, "email": "a@b.c", "row_hash": "b" * 64}
        with (
            _patched(
                _account=mock.MagicMock(return_value=account),
                _mirror_account=mock.MagicMock(return_value=same),
                _crm_contact=mock.MagicMock(
                    return_value={"full_name": "Mona", "phone": None, "email": "a@b.c"}
                ),
            ),
            self.assertRaises(ca.NothingToSend),
        ):
            ca.request_contact_update(
                CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None
            )
        self.queue.assert_not_called()

    def test_update_needs_a_linked_account(self):
        with _patched(), self.assertRaises(ca.NotLinked):
            ca.request_contact_update(
                CUSTOMER, channel="kent_fine_touch", actor=AGENT, context=None
            )

    def test_a_delivered_request_cannot_be_cancelled(self):
        sent = SimpleNamespace(pk=REQUEST, status="sent")
        manager = mock.MagicMock()
        manager.select_for_update.return_value.filter.return_value.first.return_value = sent
        with (
            mock.patch.object(ca.OutboundCommand, "objects", manager),
            self.assertRaises(Conflict),
        ):
            ca.cancel_request(CUSTOMER, REQUEST, actor=AGENT, context=None)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class WebsiteAccountApiTests(SimpleTestCase):
    PATH = f"/api/v1/crm/customers/{CUSTOMER}/website-accounts/"

    def test_requests_need_the_manage_permission(self, _channels):
        with mock.patch.object(ca, "request_invitation") as invite:
            for user in (VIEWER, NOBODY):
                with self.subTest(user=user):
                    response = call(
                        user, "post", self.PATH, {"channel": "kent_fine_touch", "action": "invite"}
                    )
                    self.assertEqual(response.status_code, 403)
            invite.assert_not_called()

    def test_invitation_is_delegated(self, _channels):
        with mock.patch.object(
            ca, "request_invitation", return_value={"request": {}, "created": True}
        ) as invite:
            response = call(
                AGENT, "post", self.PATH, {"channel": "kent_fine_touch", "action": "invite"}
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(invite.call_args.kwargs["channel"], "kent_fine_touch")

    def test_status_is_readable_with_the_view_permission(self, _channels):
        with mock.patch.object(ca, "account_status", return_value={"channels": []}):
            self.assertEqual(call(VIEWER, "get", self.PATH).status_code, 200)
