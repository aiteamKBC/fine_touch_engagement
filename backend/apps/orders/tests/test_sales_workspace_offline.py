"""Offline checks of the unified sales workspace (B043 / T031). No database is used
(SimpleTestCase): the existing use cases the workspace delegates to are replaced by mocks, so the
tests prove which existing rule each outcome reuses, what is never created (orders for a lead,
payments for an order, a second record for a repeated request) and the permission split."""

import contextlib
import importlib
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import resolve

from apps.business import uat_cleanup
from apps.business.models import INTERACTION_CHANNELS
from apps.core.errors import Conflict, DomainError, Forbidden
from apps.leads import vocabulary as lv
from apps.orders import common, workspace
from apps.orders import vocabulary as v
from apps.orders.api import serializers as s
from apps.orders.api import views
from apps.orders.models import SalesInteraction, SalesInteractionLine

M3 = importlib.import_module("apps.orders.migrations.0003_sales_interaction")

AGENT_PERMS = ("business.view_customers", "calls.handle_calls", "orders.manage_orders")


class FakeUser(SimpleNamespace):
    def __init__(self, *perms, pk="u1"):
        super().__init__(
            pk=pk, perms=set(perms), is_superuser=False, is_staff=False, is_authenticated=True
        )

    def has_perm(self, perm):
        return perm in self.perms


def snapshot(product_key, variant_key=""):
    return {
        "kent_wnl:1": {
            "title": "Sofa",
            "title_en": "Sofa",
            "sku": "S1",
            "master_product_id": None,
            "catalogue_unit_price": Decimal("1000.00"),
        }
    }.get(product_key)


class VocabularyTests(SimpleTestCase):
    def test_every_sales_channel_maps_to_the_interaction_and_opportunity_vocabularies(self):
        for channel in v.SALES_CHANNELS:
            self.assertIn(v.INTERACTION_CHANNEL_OF[channel], INTERACTION_CHANNELS)
            for direction in v.WORKSPACE_DIRECTIONS:
                self.assertIn(workspace.opportunity_source(channel, direction), lv.CHANNELS)

    def test_phone_direction_decides_the_call_source(self):
        self.assertEqual(workspace.opportunity_source("phone", "inbound"), "inbound_call")
        self.assertEqual(workspace.opportunity_source("phone", "outbound"), "outbound_call")
        self.assertEqual(workspace.opportunity_source("showroom", "inbound"), "walk_in")

    def test_outcomes_split_into_opportunity_and_document_outcomes(self):
        self.assertEqual(
            set(v.OPPORTUNITY_OUTCOMES) | set(v.DOCUMENT_OUTCOMES), set(v.WORKSPACE_OUTCOMES)
        )
        self.assertFalse(set(v.OPPORTUNITY_OUTCOMES) & set(v.DOCUMENT_OUTCOMES))

    def test_notes_fit_the_interaction_history(self):
        self.assertEqual(v.WORKSPACE_NOTES_MAX, 1000)


class SchemaTests(SimpleTestCase):
    def test_tables_and_idempotency_constraint(self):
        self.assertEqual(SalesInteraction._meta.db_table, "orders_sales_interaction")
        self.assertEqual(SalesInteractionLine._meta.db_table, "orders_sales_interaction_line")
        names = {c.name for c in SalesInteraction._meta.constraints}
        for name in (
            "orders_sint_one_per_request",
            "orders_sint_opportunity_outcome",
            "orders_sint_order_outcome",
            "orders_sint_lost_reason_consistent",
            "orders_sint_follow_up_has_due",
        ):
            self.assertIn(name, names)

    def test_lines_carry_no_agreed_price_or_discount(self):
        fields = {f.name for f in SalesInteractionLine._meta.get_fields()}
        self.assertIn("catalogue_unit_price", fields)
        for name in ("unit_price", "discount_amount", "line_total"):
            self.assertNotIn(name, fields)

    def test_migration_is_append_only_and_follows_b042(self):
        sql = " ".join(M3.TRIGGERS)
        for table in ("orders_sales_interaction", "orders_sales_interaction_line"):
            self.assertIn(f"BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION", sql)
            self.assertIn(f"BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION", sql)
        deps = set(M3.Migration.dependencies)
        self.assertIn(("business", "0009_uat_cleanup_and_historical_settlement"), deps)
        self.assertIn(("crm", "0010_customer_merge_and_purchase_evidence"), deps)
        self.assertEqual(len(M3.DROP_TRIGGERS), len(M3.TRIGGERS))

    def test_uat_cleanup_preview_counts_workspace_history(self):
        tables = {table for _, table, _ in uat_cleanup._WORK}
        self.assertIn("public.orders_sales_interaction", tables)


class InterestLineTests(SimpleTestCase):
    def test_catalogue_product_is_snapshotted_without_price_authority(self):
        lines = workspace.interest_lines(
            [{"product_key": "kent_wnl:1", "quantity": 2, "unit_price": "1.00"}],
            snapshot=snapshot,
        )
        self.assertEqual(lines[0]["title"], "Sofa")
        self.assertEqual(lines[0]["catalogue_unit_price"], Decimal("1000.00"))
        self.assertNotIn("unit_price", lines[0])
        self.assertEqual(lines[0]["position"], 1)

    def test_unavailable_product_quantity_and_custom_title_are_refused(self):
        with self.assertRaises(DomainError) as raised:
            workspace.interest_lines(
                [
                    {"product_key": "gone", "quantity": 1},
                    {"product_key": "kent_wnl:1", "quantity": 0},
                    {"title": " ", "quantity": 1},
                ],
                snapshot=snapshot,
            )
        self.assertEqual(
            set(raised.exception.fields),
            {"lines.0.product_key", "lines.1.quantity", "lines.2.title"},
        )

    def test_custom_item_and_empty_interest_are_allowed(self):
        self.assertEqual(workspace.interest_lines([], snapshot=snapshot), [])
        line = workspace.interest_lines([{"title": "Made to measure", "quantity": 1}])[0]
        self.assertTrue(line["is_custom"])
        self.assertIsNone(line["catalogue_unit_price"])

    def test_interest_summary_lists_products_then_notes_and_fits(self):
        text = workspace.interest_summary(
            [{"quantity": 2, "title": "Sofa"}, {"quantity": 1, "title": "Table"}], "Wants grey"
        )
        self.assertEqual(text, "2 × Sofa; 1 × Table — Wants grey")
        self.assertLessEqual(len(workspace.interest_summary([], "x" * 900)), 500)


class PermissionTests(SimpleTestCase):
    def test_outcomes_follow_existing_codenames(self):
        agent = FakeUser("business.view_customers", "calls.handle_calls")
        desk = FakeUser("business.view_customers", "orders.manage_orders")
        self.assertEqual(workspace.allowed_outcomes(agent), ["lead", "follow_up", "no_sale"])
        self.assertEqual(workspace.allowed_outcomes(desk), ["quotation", "reservation", "order"])
        self.assertTrue(workspace.can_use(agent))
        self.assertFalse(workspace.can_use(FakeUser("calls.handle_calls")))
        self.assertFalse(workspace.can_use(FakeUser("business.view_customers")))

    def test_api_permission_refuses_platform_accounts(self):
        perm = views.CanUseWorkspace()
        request = SimpleNamespace(user=FakeUser(*AGENT_PERMS))
        self.assertTrue(perm.has_permission(request, None))
        request.user.is_superuser = True
        self.assertFalse(perm.has_permission(request, None))

    def test_routes(self):
        self.assertIs(
            resolve("/api/v1/crm/sales-workspace/outcomes/").func.view_class,
            views.WorkspaceOutcomesView,
        )
        self.assertIs(
            resolve("/api/v1/crm/sales-workspace/identify/").func.view_class,
            views.WorkspaceIdentifyView,
        )
        self.assertIs(
            resolve(f"/api/v1/crm/sales-workspace/customers/{uuid.uuid4()}/").func.view_class,
            views.WorkspaceCustomerView,
        )

    def test_serializer_shape(self):
        data = {
            "request_key": str(uuid.uuid4()),
            "customer_id": str(uuid.uuid4()),
            "outcome": "order",
            "sales_channel": "showroom",
            "convert": {"kind": "reservation", "id": str(uuid.uuid4()), "expected_version": 2},
        }
        serializer = s.WorkspaceOutcomeIn(data=data)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        bad = s.WorkspaceOutcomeIn(data={**data, "outcome": "payment"})
        self.assertFalse(bad.is_valid())


def base(outcome, **extra):
    return {
        "request_key": uuid.uuid4(),
        "customer_id": uuid.uuid4(),
        "outcome": outcome,
        "sales_channel": "phone",
        "direction": "inbound",
        "notes": "Asked about delivery",
        **extra,
    }


class SaveOutcomeTests(SimpleTestCase):
    """The orchestration, with every delegated use case mocked."""

    def setUp(self):
        self.user = FakeUser(*AGENT_PERMS)
        self.customer = SimpleNamespace(pk=uuid.uuid4())
        patches = {
            "existing": mock.patch.object(SalesInteraction.objects, "filter"),
            "atomic": mock.patch.object(
                workspace.transaction, "atomic", side_effect=lambda: contextlib.nullcontext()
            ),
            "available": mock.patch.object(workspace.interactions, "available", return_value=True),
            "record": mock.patch.object(
                workspace.interactions, "record", return_value=(SimpleNamespace(pk="i1"), True)
            ),
            "active": mock.patch.object(workspace.c, "active_customer", return_value=self.customer),
            "acquisition": mock.patch.object(workspace, "_record_acquisition"),
            "opportunity": mock.patch.object(workspace.leads, "workspace_opportunity"),
            "create": mock.patch.object(SalesInteraction.objects, "create"),
            "lines": mock.patch.object(SalesInteractionLine.objects, "bulk_create"),
            "audit": mock.patch.object(workspace.audit, "record"),
            "quotation": mock.patch.object(workspace.services, "create_quotation"),
            "reservation": mock.patch.object(workspace.services, "create_reservation"),
            "order": mock.patch.object(workspace.services, "create_order"),
            "convert_q": mock.patch.object(workspace.services, "convert_quotation"),
            "convert_r": mock.patch.object(workspace.services, "convert_reservation"),
            "transition": mock.patch.object(workspace.services, "transition_quotation"),
            "snapshot": mock.patch.object(workspace.pricing, "catalogue_snapshot", snapshot),
            "digest": mock.patch.object(workspace.idempotency, "stored_digest", return_value=None),
        }
        self.m = {}
        for name, patcher in patches.items():
            self.m[name] = patcher.start()
            self.addCleanup(patcher.stop)
        self.m["existing"].return_value.first.return_value = None
        self.m["opportunity"].return_value = SimpleNamespace(pk=uuid.uuid4(), follow_up_due_at=None)
        self.m["create"].side_effect = lambda **kw: SimpleNamespace(pk="row", **kw)

    def _documents_untouched(self):
        for name in ("quotation", "reservation", "order", "convert_q", "convert_r"):
            self.m[name].assert_not_called()

    def test_lead_records_an_opportunity_and_never_a_document(self):
        data = base("lead", lines=[{"product_key": "kent_wnl:1", "quantity": 2}])
        row, created = workspace.save_outcome(self.user, data)
        self.assertTrue(created)
        kwargs = self.m["opportunity"].call_args.kwargs
        self.assertEqual(kwargs["kind"], lv.KIND_PRODUCT_INTEREST)
        self.assertEqual(kwargs["source_channel"], "inbound_call")
        self.assertIsNone(kwargs["follow_up_due_at"])
        self.assertEqual(kwargs["lost_reason"], "")
        self.assertIn("2 × Sofa", kwargs["interest_summary"])
        self._documents_untouched()
        stored = self.m["lines"].call_args.args[0]
        self.assertEqual([x.title for x in stored], ["Sofa"])
        record = self.m["record"].call_args.kwargs
        self.assertEqual(record["channel"], "phone")
        self.assertEqual(record["source_reference"], f"sales_workspace:{data['request_key']}")

    def test_follow_up_needs_a_time_and_passes_it(self):
        with self.assertRaises(DomainError):
            workspace.save_outcome(self.user, base("follow_up"))
        due = mock.sentinel.due
        workspace.save_outcome(self.user, base("follow_up", follow_up_due_at=due))
        self.assertIs(self.m["opportunity"].call_args.kwargs["follow_up_due_at"], due)
        self._documents_untouched()

    def test_no_sale_needs_an_approved_reason_and_closes_lost(self):
        with self.assertRaises(DomainError):
            workspace.save_outcome(self.user, base("no_sale", lost_reason="bored"))
        workspace.save_outcome(self.user, base("no_sale", lost_reason="price", opportunity_id="o1"))
        kwargs = self.m["opportunity"].call_args.kwargs
        self.assertEqual(kwargs["lost_reason"], "price")
        self.assertEqual(kwargs["opportunity_id"], "o1")
        self._documents_untouched()

    def test_quotation_reuses_the_quotation_use_case_with_the_same_key(self):
        quotation = SimpleNamespace(pk="q1", number="QT-1")
        self.m["quotation"].return_value = (quotation, True)
        data = base(
            "quotation",
            lines=[{"product_key": "kent_wnl:1", "quantity": 1}],
            discount_amount=Decimal("10"),
            valid_until=mock.sentinel.valid,
        )
        workspace.save_outcome(self.user, data)
        payload = self.m["quotation"].call_args.args[1]
        self.assertEqual(payload["request_key"], data["request_key"])
        self.assertEqual(payload["customer_id"], self.customer.pk)
        self.assertEqual(payload["discount_amount"], Decimal("10"))
        self.assertIs(payload["valid_until"], mock.sentinel.valid)
        self.assertEqual(payload["notes"], "Asked about delivery")
        self.m["opportunity"].assert_not_called()
        self.assertIs(self.m["create"].call_args.kwargs["quotation"], quotation)

    def test_reservation_keeps_the_reservation_rules(self):
        self.m["reservation"].return_value = (SimpleNamespace(pk="r1", number="RS-1"), True)
        workspace.save_outcome(
            self.user,
            base(
                "reservation",
                lines=[{"product_key": "kent_wnl:1", "quantity": 1}],
                reservation_status="confirmed",
                reserved_until=mock.sentinel.until,
            ),
        )
        payload = self.m["reservation"].call_args.args[1]
        self.assertEqual(payload["status"], "confirmed")
        self.assertIs(payload["reserved_until"], mock.sentinel.until)
        self.assertNotIn("discount_amount", payload)  # reservations carry line prices only

    def test_direct_order_never_touches_payments(self):
        order = SimpleNamespace(pk="o1", number="SO-1")
        self.m["order"].return_value = (order, True)
        with mock.patch("apps.orders.payments.record_payment") as payment:
            workspace.save_outcome(
                self.user,
                base(
                    "order",
                    lines=[{"product_key": "kent_wnl:1", "quantity": 1}],
                    delivery_address="Cairo",
                ),
            )
        payment.assert_not_called()
        self.assertEqual(self.m["order"].call_args.args[1]["delivery_address"], "Cairo")
        self.assertFalse(self.m["create"].call_args.kwargs["converted"])

    def test_quotation_conversion_records_acceptance_then_converts_once(self):
        quotation = SimpleNamespace(pk="q1", customer_id=self.customer.pk, number="QT-1")
        self.m["transition"].return_value = SimpleNamespace(version=4)
        self.m["convert_q"].return_value = (SimpleNamespace(pk="o1", number="SO-1"), True)
        with (
            mock.patch.object(workspace.Quotation.objects, "filter") as find,
            mock.patch.object(workspace.c, "require_readable", side_effect=lambda o, u: o),
            mock.patch.object(
                workspace.crm_selectors, "customer_group", return_value=[self.customer.pk]
            ),
        ):
            find.return_value.first.return_value = quotation
            data = base(
                "order",
                convert={
                    "kind": "quotation",
                    "id": "q1",
                    "expected_version": 3,
                    "record_acceptance": True,
                },
            )
            workspace.save_outcome(self.user, data)
        self.assertEqual(self.m["transition"].call_args.kwargs["status"], v.Q_ACCEPTED)
        self.assertEqual(self.m["transition"].call_args.kwargs["expected_version"], 3)
        convert_data = self.m["convert_q"].call_args.args[2]
        self.assertEqual(convert_data["expected_version"], 4)
        self.assertEqual(convert_data["request_key"], data["request_key"])
        self.m["order"].assert_not_called()
        self.m["lines"].assert_called_once_with([])  # converted lines live on the order
        self.assertTrue(self.m["create"].call_args.kwargs["converted"])

    def test_reservation_conversion_refuses_another_customers_document(self):
        reservation = SimpleNamespace(pk="r1", customer_id=uuid.uuid4())
        with (
            mock.patch.object(workspace.Reservation.objects, "filter") as find,
            mock.patch.object(workspace.c, "require_readable", side_effect=lambda o, u: o),
            mock.patch.object(
                workspace.crm_selectors, "customer_group", return_value=[self.customer.pk]
            ),
        ):
            find.return_value.first.return_value = reservation
            with self.assertRaises(DomainError):
                workspace.save_outcome(
                    self.user,
                    base(
                        "order",
                        convert={"kind": "reservation", "id": "r1", "expected_version": 1},
                    ),
                )
        self.m["convert_r"].assert_not_called()

    def test_conversion_is_order_only(self):
        with self.assertRaises(DomainError):
            workspace.save_outcome(
                self.user,
                base("quotation", convert={"kind": "quotation", "id": "q", "expected_version": 1}),
            )

    def test_outcome_outside_the_role_is_refused_before_anything_is_written(self):
        agent = FakeUser("business.view_customers", "calls.handle_calls")
        with self.assertRaises(Forbidden):
            workspace.save_outcome(agent, base("order", lines=[]))
        self.m["record"].assert_not_called()
        self.m["create"].assert_not_called()

    def test_repeated_request_returns_the_first_outcome(self):
        data = base("lead")
        first = SimpleNamespace(pk="r1", customer_id=data["customer_id"], outcome="lead")
        self.m["existing"].return_value.first.return_value = first
        row, created = workspace.save_outcome(self.user, data)
        self.assertIs(row, first)
        self.assertFalse(created)
        self.m["opportunity"].assert_not_called()
        with self.assertRaises(common.IdempotencyConflict):
            workspace.save_outcome(self.user, {**data, "outcome": "no_sale"})
        # CORE-09: same outcome and customer, other content (the stored fingerprint differs).
        self.m["digest"].return_value = workspace._request_digest(data)
        workspace.save_outcome(self.user, data)
        with self.assertRaises(common.IdempotencyConflict):
            workspace.save_outcome(self.user, {**data, "notes": "changed"})

    def test_refused_until_the_interaction_history_exists(self):
        self.m["available"].return_value = False
        with self.assertRaises(Conflict):
            workspace.save_outcome(self.user, base("lead"))
        self.m["opportunity"].assert_not_called()

    def test_audit_names_every_record_produced(self):
        self.m["order"].return_value = (SimpleNamespace(pk="o1", number="SO-1"), True)
        workspace.save_outcome(
            self.user, base("order", lines=[{"product_key": "kent_wnl:1", "quantity": 1}])
        )
        action = self.m["audit"].call_args.args[0]
        meta = self.m["audit"].call_args.kwargs["metadata"]
        self.assertEqual(action, "orders.sales_interaction_recorded")
        self.assertEqual(meta["order"], "SO-1")
        self.assertEqual(meta["outcome"], "order")


class WorkspaceOpportunityTests(SimpleTestCase):
    """leads.services.workspace_opportunity: refusals that need no database."""

    def test_archived_customer_and_past_follow_up_are_refused(self):
        from django.utils import timezone

        from apps.leads import services as leads

        user = FakeUser("calls.handle_calls")
        with (
            mock.patch.object(
                leads.crm_selectors,
                "follow_up_target",
                return_value=SimpleNamespace(status="archived", customer_id="c1"),
            ),
            self.assertRaises(leads.CustomerNotActive),
        ):
            leads.workspace_opportunity(
                user, customer_id="c1", kind="enquiry", source_channel="other"
            )
        with self.assertRaises(DomainError) as raised:
            leads.workspace_opportunity(
                user,
                customer_id="c1",
                kind="enquiry",
                source_channel="other",
                follow_up_due_at=timezone.now() - timezone.timedelta(days=1),
            )
        self.assertEqual(raised.exception.code, "follow_up_in_past")

    def test_unknown_kind_is_refused(self):
        from apps.leads import services as leads

        with self.assertRaises(DomainError):
            leads.workspace_opportunity(
                FakeUser(), customer_id="c1", kind="purchase", source_channel="other"
            )


class ProductImageTests(SimpleTestCase):
    """Thumbnails reuse the catalogue's existing primary-image choice and its access rule."""

    def test_primary_image_urls_reuses_the_catalogue_choice(self):
        from apps.business import selectors as business_selectors

        found = [
            {"product_key": "kent_fine_touch:p-1", "image_url": "https://media.example.com/a.jpg"},
            {"product_key": "kent_fine_touch:p-2", "image_url": None},
        ]
        with mock.patch.object(business_selectors, "rows", return_value=found) as query:
            images = business_selectors.primary_image_urls(
                ["kent_fine_touch:p-2", "kent_fine_touch:p-1", "", None, "kent_fine_touch:p-1"]
            )
        self.assertEqual(images, {"kent_fine_touch:p-1": "https://media.example.com/a.jpg"})
        sql, params = query.call_args.args
        self.assertIn("unified.product_media", sql)
        self.assertIn("removed_at_source IS NULL", sql)
        self.assertEqual(params, {"k": ["kent_fine_touch:p-1", "kent_fine_touch:p-2"]})

    def test_no_products_no_query(self):
        from apps.business import selectors as business_selectors

        with mock.patch.object(business_selectors, "rows") as query:
            self.assertEqual(business_selectors.primary_image_urls(["", None]), {})
        query.assert_not_called()

    def _lines(self):
        return {
            "o1": [
                {"product_key": "kent_fine_touch:p-1", "title": "Walnut tray"},
                {"product_key": "", "title": "Custom shelf"},
            ]
        }

    def test_images_only_for_employees_who_may_browse_the_catalogue(self):
        lines = self._lines()
        with mock.patch.object(workspace.business_selectors, "primary_image_urls") as lookup:
            workspace._attach_images(FakeUser(*AGENT_PERMS), lines)
        lookup.assert_not_called()
        self.assertEqual([line["image_url"] for line in lines["o1"]], [None, None])

    def test_images_attached_to_catalogue_products(self):
        lines = self._lines()
        with mock.patch.object(
            workspace.business_selectors,
            "primary_image_urls",
            return_value={"kent_fine_touch:p-1": "https://media.example.com/a.jpg"},
        ):
            workspace._attach_images(FakeUser(*AGENT_PERMS, "business.view_catalogue"), lines)
        self.assertEqual(
            [line["image_url"] for line in lines["o1"]],
            ["https://media.example.com/a.jpg", None],
        )

    def test_saved_lines_never_store_an_image(self):
        fields = {f.name for f in SalesInteractionLine._meta.get_fields()}
        self.assertNotIn("image_url", fields)


class LifecycleCompatibilityTests(SimpleTestCase):
    """B042 lifecycle: workspace outcomes never set a customer's stage; purchase stages come only
    from the existing order-status hook (delivered, completed, cancelled), which is inactive until
    the lifecycle is activated and is forward-only."""

    def test_workspace_and_its_opportunity_use_case_never_write_the_stage(self):
        import inspect

        from apps.leads import services as leads

        for source in (
            inspect.getsource(workspace),
            inspect.getsource(leads.workspace_opportunity),
        ):
            self.assertNotIn("lifecycle_stage =", source)
            self.assertNotIn("qualify", source)
            self.assertNotIn("record_channel_purchase", source)

    def test_order_creation_does_not_qualify_but_completion_uses_the_existing_hook(self):
        import inspect

        from apps.orders import services

        self.assertNotIn("_after_commit_lifecycle", inspect.getsource(services.create_order))
        status_source = inspect.getsource(services.change_order_status)
        self.assertIn("_after_commit_lifecycle", status_source)
        self.assertIn("v.O_DELIVERED, v.O_COMPLETED, v.O_CANCELLED", status_source)

    def test_lifecycle_writes_nothing_until_activated(self):
        from apps.business import lifecycle

        pending = SimpleNamespace(
            action="advance",
            customer_id="c1",
            purchases=1,
            target="customer",
            evidence_reference="",
        )
        with (
            mock.patch.object(lifecycle, "is_active", return_value=False),
            mock.patch.object(lifecycle, "evaluate", return_value=[pending]),
            mock.patch.object(lifecycle.crm_services, "record_channel_purchase") as write,
        ):
            outcome = lifecycle.qualify_safely(customer_ids=["c1"])
        write.assert_not_called()
        self.assertEqual(outcome["inactive:advance"], 1)
