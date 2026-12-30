"""Database-backed scenarios of the B049 finalisation (2026-12-30): later Shopify identity changes
(SH-9) and manual runs in the background worker. Tagged `cloud`: isolated database only (AGENTS.md
§5). Synthetic stores and people; the simulated provider stands in for Shopify.
"""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.test import override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.crm.models import ContactPoint, Customer, ExternalReference
from apps.shopify import ingest, sync
from apps.shopify import vocabulary as v
from apps.shopify.adapters.simulated import SimulatedProvider
from apps.shopify.models import IdentityBaseline, IdentityChange, Store, SyncRun
from apps.shopify.tests.test_shopify_db import GATE, ShopifyCase, order_payload


def person(cid, phone, *, first="Sample", email="", updated="2026-12-01T10:00:00Z"):
    return {
        "id": cid,
        "first_name": first,
        "last_name": "Buyer",
        "phone": phone,
        "email": email,
        "updated_at": updated,
    }


@tag("cloud")
@override_settings(**GATE)
class IdentityChangeTests(ShopifyCase):
    def link(self, ext, ref_type="customer_account"):
        return ExternalReference.objects.get(
            system="shopify", reference_type=ref_type, external_id=ext, status="active"
        )

    def changes(self, **filters):
        return list(IdentityChange.objects.filter(**filters).order_by("detected_at"))

    def test_first_observation_records_a_baseline_and_no_change(self):
        self.deliver(self.alpha, "customers/create", person(601, "01000000601"))
        link = self.link("alpha:601")
        baseline = IdentityBaseline.objects.get(external_id="alpha:601")
        self.assertEqual(baseline.customer_id, link.customer_id)
        self.assertEqual(len(baseline.phone_hash), 64)
        self.assertNotIn("01000000601", baseline.phone_hash)
        self.assertFalse(IdentityChange.objects.exists())

    def test_phone_change_is_recorded_once_and_never_applied(self):
        self.deliver(self.alpha, "customers/create", person(602, "01000000602"))
        customer_id = self.link("alpha:602").customer_id
        customers_before = Customer.objects.count()
        contacts_before = sorted(
            ContactPoint.objects.filter(customer_id=customer_id).values_list("value", flat=True)
        )
        changed = person(602, "01000000692", updated="2026-12-02T10:00:00Z")
        self.deliver(self.alpha, "customers/update", changed)
        self.deliver(
            self.alpha, "customers/update", {**changed, "updated_at": "2026-12-03T10:00:00Z"}
        )
        found = self.changes(external_id="alpha:602")
        self.assertEqual(
            [(c.field_name, c.rule) for c in found], [("phone", "channel_phone_changed")]
        )
        self.assertEqual(found[0].customer_id, customer_id)
        self.assertEqual(found[0].store_id, self.alpha.pk)
        # Nothing applied: same customer, same contacts, same link, no new customer.
        self.assertEqual(Customer.objects.count(), customers_before)
        self.assertEqual(
            sorted(
                ContactPoint.objects.filter(customer_id=customer_id).values_list("value", flat=True)
            ),
            contacts_before,
        )
        self.assertEqual(self.link("alpha:602").customer_id, customer_id)

    def test_phone_of_another_customer_is_a_genuine_conflict(self):
        self.deliver(self.alpha, "customers/create", person(603, "01000000603"))
        self.deliver(self.beta, "customers/create", person(903, "01000000903", first="Other"))
        first = self.link("alpha:603").customer_id
        other = self.link("beta:903").customer_id
        self.assertNotEqual(first, other)
        self.deliver(
            self.alpha,
            "customers/update",
            person(603, "01000000903", updated="2026-12-02T10:00:00Z"),
        )
        change = IdentityChange.objects.get(external_id="alpha:603")
        self.assertEqual(change.rule, "channel_phone_on_other_customer")
        self.assertEqual(self.link("alpha:603").customer_id, first)  # never re-linked or merged
        self.assertFalse(IdentityChange.objects.filter(external_id="beta:903").exists())

    def test_name_and_email_changes_use_the_channel_rules(self):
        self.deliver(
            self.alpha, "customers/create", person(604, "01000000604", email="a@example.com")
        )
        self.deliver(
            self.alpha,
            "customers/update",
            person(
                604,
                "01000000604",
                first="Renamed",
                email="b@example.com",
                updated="2026-12-02T10:00:00Z",
            ),
        )
        rules = sorted(c.rule for c in self.changes(external_id="alpha:604"))
        self.assertEqual(rules, ["channel_email_changed", "channel_name_changed"])

    def test_deleted_customer_is_recorded_once_and_the_link_kept(self):
        self.deliver(self.alpha, "customers/create", person(605, "01000000605"))
        customer_id = self.link("alpha:605").customer_id
        self.deliver(self.alpha, "customers/delete", {"id": 605})
        self.deliver(self.alpha, "orders/create", order_payload(6050, phone="01000000999"))
        found = self.changes(external_id="alpha:605")
        self.assertEqual([c.rule for c in found], [v.CHANGE_RULE_DELETED])
        self.assertEqual(self.link("alpha:605").customer_id, customer_id)

    def test_redaction_is_never_a_change_and_blanks_the_baseline(self):
        self.deliver(self.alpha, "customers/create", person(606, "01000000606"))
        ingest.redact_customer(self.alpha, 606)
        from apps.shopify import identity

        outcome = identity.detect_changes()
        self.assertEqual(outcome["redacted_link_kept"], 1)
        self.assertFalse(IdentityChange.objects.exists())
        baseline = IdentityBaseline.objects.get(external_id="alpha:606")
        self.assertEqual(
            (baseline.name_hash, baseline.phone_hash, baseline.email_hash), ("", "", "")
        )

    def test_historical_sales_are_not_rewritten(self):
        self.deliver(self.alpha, "customers/create", person(607, "01000000607"))
        customer = {"id": 607, "phone": "01000000607", "first_name": "Sample"}
        self.deliver(self.alpha, "orders/create", order_payload(6070, customer=customer))
        before = self.sale(self.alpha, 6070)[0]
        self.deliver(
            self.alpha,
            "customers/update",
            person(607, "01000000677", updated="2026-12-02T10:00:00Z"),
        )
        after = self.sale(self.alpha, 6070)[0]
        self.assertEqual(after["customer_id"], before["customer_id"])
        self.assertTrue(IdentityChange.objects.filter(external_id="alpha:607").exists())

    def test_review_api_permissions_audit_and_store_count(self):
        self.deliver(self.alpha, "customers/create", person(608, "01000000608"))
        self.deliver(
            self.alpha,
            "customers/update",
            person(608, "01000000688", updated="2026-12-02T10:00:00Z"),
        )
        change = IdentityChange.objects.get()
        admin = make_user("shop-admin-sh9@example.com", SUPER_ADMIN)
        agent = make_user("shop-agent-sh9@example.com", AGENT)
        client = APIClient()
        client.force_authenticate(agent)
        self.assertEqual(client.get("/api/v1/shopify/identity-changes/").status_code, 403)
        client.force_authenticate(admin)
        listed = client.get(f"/api/v1/shopify/identity-changes/?store={self.alpha.pk}&status=open")
        self.assertEqual(listed.status_code, 200)
        row = listed.json()["results"][0]
        self.assertEqual(
            (row["rule"], row["record"], row["field"]),
            ("channel_phone_changed", "customer", "phone"),
        )
        self.assertNotIn("01000000688", listed.content.decode())  # values are never exposed
        empty = client.get(f"/api/v1/shopify/identity-changes/?store={self.beta.pk}")
        self.assertEqual(empty.json()["count"], 0)
        detail = client.get(f"/api/v1/shopify/stores/{self.alpha.pk}/").json()
        self.assertEqual(detail["open_identity_changes"], 1)
        url = f"/api/v1/shopify/identity-changes/{change.pk}/review/"
        self.assertEqual(client.post(url, {"outcome": "bogus"}, format="json").status_code, 400)
        done = client.post(url, {"outcome": "no_change"}, format="json")
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual(
            client.post(url, {"outcome": "crm_updated"}, format="json").status_code, 409
        )
        change.refresh_from_db()
        self.assertEqual(
            (change.status, change.outcome, change.reviewed_by_id),
            ("reviewed", "no_change", admin.pk),
        )
        self.assertTrue(
            AuditEvent.objects.filter(
                action=v.AUDIT_IDENTITY_CHANGE_REVIEWED, target_id=str(change.pk)
            ).exists()
        )
        # The same value seen again after the review does not reopen it; a new value does.
        from apps.shopify import identity

        identity.detect_changes()
        self.assertEqual(IdentityChange.objects.filter(status="open").count(), 0)


@tag("cloud")
@override_settings(**GATE)
class BackgroundRunTests(ShopifyCase):
    def setUp(self):
        super().setUp()
        self.admin = make_user("shop-admin-bg@example.com", SUPER_ADMIN)
        self.api = APIClient()
        self.api.force_authenticate(self.admin)
        SimulatedProvider.pages[("alpha", "customers")] = [
            [
                {
                    "id": "gid://shopify/Customer/7001",
                    "legacyResourceId": "7001",
                    "firstName": "Sample",
                    "defaultPhoneNumber": {"phoneNumber": "01000007001"},
                    "createdAt": "2026-12-01T00:00:00Z",
                    "updatedAt": "2026-12-01T00:00:00Z",
                }
            ]
        ]

    def url(self, store):
        return f"/api/v1/shopify/stores/{store.pk}/sync/"

    def test_manual_import_is_queued_then_run_by_the_worker(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self.api.post(
                self.url(self.alpha), {"kind": "initial_import"}, format="json"
            )
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json()["status"], v.RUN_QUEUED)
        self.assertEqual(len(callbacks), 1)
        busy = self.api.post(self.url(self.alpha), {"kind": "initial_import"}, format="json")
        self.assertEqual(busy.status_code, 409)
        self.assertEqual(busy.json()["error"]["code"], "shopify_sync_busy")
        callbacks[0]()  # the commit hands the run to the worker (eager in tests)
        run = SyncRun.objects.get(pk=response.json()["id"])
        self.assertEqual(run.status, v.RUN_COMPLETED)
        self.assertEqual(run.counts.get("customers:applied"), 1)
        self.assertIsNotNone(run.progressed_at)
        self.assertEqual(run.current_resource, "")
        detail = self.api.get(f"/api/v1/shopify/stores/{self.alpha.pk}/").json()
        self.assertEqual(detail["runs"][0]["records"], 1)
        self.assertIsNotNone(Store.objects.get(pk=self.alpha.pk).last_import_at)

    def test_duplicate_worker_delivery_runs_once(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.api.post(
                self.url(self.alpha), {"kind": "initial_import"}, format="json"
            )
        run_id = response.json()["id"]
        self.assertEqual(SyncRun.objects.get(pk=run_id).status, v.RUN_COMPLETED)
        SimulatedProvider.calls.clear()
        self.assertEqual(sync.execute(run_id).status, v.RUN_COMPLETED)
        self.assertEqual(SimulatedProvider.calls, [])

    def test_queue_unavailable_is_reported(self):
        with (
            mock.patch("apps.shopify.tasks.run_sync.delay", side_effect=ConnectionError),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api.post(
                self.url(self.alpha), {"kind": "initial_import"}, format="json"
            )
        run = SyncRun.objects.get(pk=response.json()["id"])
        self.assertEqual((run.status, run.error_code), (v.RUN_FAILED, v.RUN_ERROR_QUEUE))

    def test_switched_off_while_queued(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self.api.post(
                self.url(self.alpha), {"kind": "initial_import"}, format="json"
            )
        Store.objects.filter(pk=self.alpha.pk).update(sync_enabled=False)
        callbacks[0]()
        run = SyncRun.objects.get(pk=response.json()["id"])
        self.assertEqual((run.status, run.error_code), (v.RUN_FAILED, "store_sync_off"))

    def test_stale_runs_are_closed_and_never_block_the_store(self):
        old = timezone.now() - timedelta(hours=3)
        queued = SyncRun.objects.create(
            store=self.alpha, kind=v.RUN_IMPORT, status=v.RUN_QUEUED, started_at=old
        )
        running = SyncRun.objects.create(
            store=self.beta,
            kind=v.RUN_IMPORT,
            status=v.RUN_RUNNING,
            started_at=old,
            progressed_at=old,
        )
        fresh = SyncRun.objects.create(store=self.beta, kind=v.RUN_RECONCILE, status=v.RUN_RUNNING)
        self.assertEqual(sync.expire_stale(), 2)
        queued.refresh_from_db()
        running.refresh_from_db()
        fresh.refresh_from_db()
        self.assertEqual(
            (queued.status, queued.error_code), (v.RUN_FAILED, v.RUN_ERROR_NOT_STARTED)
        )
        self.assertEqual(
            (running.status, running.error_code), (v.RUN_FAILED, v.RUN_ERROR_INTERRUPTED)
        )
        self.assertEqual(fresh.status, v.RUN_RUNNING)
        # A late finish of the interrupted run never overwrites its outcome or moves the cursor.
        sync._finish(running, self.beta, sync.Counter(), cursor=timezone.now())
        running.refresh_from_db()
        self.assertEqual(running.status, v.RUN_FAILED)
        self.assertIsNone(Store.objects.get(pk=self.beta.pk).reconcile_cursor)
        # The alpha store can run again at once.
        SyncRun.objects.filter(pk=fresh.pk).update(status=v.RUN_COMPLETED)
        with self.captureOnCommitCallbacks(execute=True):
            again = self.api.post(self.url(self.alpha), {"kind": "initial_import"}, format="json")
        self.assertEqual(again.status_code, 202)


@tag("cloud")
class NamingTests(ShopifyCase):
    def test_registry_names_shopify_in_both_languages(self):
        from apps.crm.models import SourceSystem

        row = SourceSystem.objects.get(code=v.SOURCE)
        self.assertEqual((row.name_ar, row.name_en), ("Shopify", "Shopify"))
