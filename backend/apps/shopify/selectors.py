# ruff: noqa: E501, S608  -- SQL is built from module constants; values are parameters.
"""Read models of the Shopify administration, store report and abandoned checkouts (B049 §4.1,
§4.6, §4.7). The store report reads the shared financial facts (apps.business.finance), so its
figures are exactly the dashboard's figures restricted to one store."""

from __future__ import annotations

from datetime import date

from apps.business import finance
from apps.business.selectors import one, paged, rows
from apps.shopify import activation, health, registry
from apps.shopify import vocabulary as v
from apps.shopify.adapters.graphql import credentials_configured
from apps.shopify.models import IdentityChange, PrivacyRequest, Store, SyncRun, WebhookEvent


def _store_row(store: Store) -> dict:
    state, reasons = health.evaluate(store)
    return {
        "id": str(store.pk),
        "ref": store.ref,
        "shop_domain": store.shop_domain,
        "name_ar": store.name_ar,
        "name_en": store.name_en,
        "currency": store.currency,
        "status": store.status,
        "credential_ref": store.credential_ref,
        "credentials_configured": credentials_configured(store.credential_ref),
        "webhooks_enabled": store.webhooks_enabled,
        "sync_enabled": store.sync_enabled,
        "health": state,
        "health_reasons": reasons,
        "last_event_at": store.last_event_at,
        "last_import_at": store.last_import_at,
        "last_reconcile_at": store.last_reconcile_at,
        "last_error": store.last_error,
        "last_error_at": store.last_error_at,
        "uninstalled_at": store.uninstalled_at,
        "failed_events": WebhookEvent.objects.filter(store=store, status=v.E_FAILED).count(),
        "open_privacy_requests": PrivacyRequest.objects.filter(
            store=store, status=v.PRIVACY_OPEN
        ).count(),
        "open_identity_changes": IdentityChange.objects.filter(
            store=store, status=v.CHANGE_OPEN
        ).count(),
        "created_at": store.created_at,
    }


def overview() -> dict:
    """Integration state (no secrets) and every store."""
    return {
        "integration": {
            "approved": activation.approved(),
            "provider": registry.provider_code(),
            "provider_live": registry.live(),
            "webhooks_switch": activation.webhooks_switch(),
            "sync_switch": activation.sync_switch(),
            "api_version": activation.api_version(),
        },
        "stores": [_store_row(s) for s in Store.objects.all()],
    }


def store_detail(store_id) -> dict | None:
    store = Store.objects.filter(pk=store_id).first()
    return _store_row(store) if store else None


def store_options() -> list[dict]:
    return [
        {"ref": s.ref, "name_ar": s.name_ar, "name_en": s.name_en, "currency": s.currency}
        for s in Store.objects.exclude(status=v.STORE_DISABLED, last_import_at__isnull=True)
    ]


def events(*, store_id=None, status=None, page=1, page_size=25) -> dict:
    qs = WebhookEvent.objects.select_related("store")
    if store_id:
        qs = qs.filter(store_id=store_id)
    if status in v.EVENT_STATES:
        qs = qs.filter(status=status)
    total = qs.count()
    size = max(1, min(int(page_size or 25), 100))
    page = max(1, int(page or 1))
    items = qs.order_by("-received_at", "-id")[(page - 1) * size : page * size]
    return {
        "results": [
            {
                "id": str(e.pk),
                "store_ref": e.store.ref,
                "topic": e.topic,
                "status": e.status,
                "attempts": e.attempts,
                "last_error": e.last_error,
                "received_at": e.received_at,
                "processed_at": e.processed_at,
                "next_attempt_at": e.next_attempt_at,
                "can_reprocess": e.status == v.E_FAILED,
            }
            for e in items
        ],
        "count": total,
        "page": page,
        "page_size": size,
    }


def runs(store_id, limit: int = 20) -> list[dict]:
    return [
        {
            "id": str(r.pk),
            "kind": r.kind,
            "status": r.status,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "counts": r.counts,
            "error_code": r.error_code,
            "current_resource": r.current_resource,
            "progressed_at": r.progressed_at,
            "records": sum(
                n
                for k, n in (r.counts or {}).items()
                if not k.startswith("identity:") and not k.endswith(":withheld_fields")
            ),
            "withheld_fields": sum(
                n for k, n in (r.counts or {}).items() if k.endswith(":withheld_fields")
            ),
        }
        for r in SyncRun.objects.filter(store_id=store_id)[:limit]
    ]


def identity_changes(*, store_id=None, status=None, page=1, page_size=25) -> dict:
    """Shopify identity changes for staff review (SH-9): the CRM customer, the store, what changed
    (rule) and when. Values are never shown (hashes only are kept)."""
    qs = IdentityChange.objects.select_related("store", "customer")
    if store_id:
        qs = qs.filter(store_id=store_id)
    if status in v.CHANGE_STATES:
        qs = qs.filter(status=status)
    total = qs.count()
    size = max(1, min(int(page_size or 25), 100))
    page = max(1, int(page or 1))
    items = qs.order_by("-detected_at", "-id")[(page - 1) * size : page * size]
    return {
        "results": [
            {
                "id": str(c.pk),
                "store_ref": c.store.ref,
                "store_name_ar": c.store.name_ar,
                "store_name_en": c.store.name_en,
                "customer_id": str(c.customer_id),
                "customer_name": c.customer.full_name or c.customer.organization_name or "",
                "record": "order" if c.reference_type == "order_contact" else "customer",
                "field": c.field_name,
                "rule": c.rule,
                "status": c.status,
                "outcome": c.outcome,
                "detected_at": c.detected_at,
                "reviewed_at": c.reviewed_at,
            }
            for c in items
        ],
        "count": total,
        "page": page,
        "page_size": size,
    }


def privacy_requests(*, status=None, page=1, page_size=25) -> dict:
    qs = PrivacyRequest.objects.select_related("store")
    if status in v.PRIVACY_STATES:
        qs = qs.filter(status=status)
    total = qs.count()
    size = max(1, min(int(page_size or 25), 100))
    page = max(1, int(page or 1))
    return {
        "results": [
            {
                "id": str(r.pk),
                "store_ref": r.store.ref,
                "kind": r.kind,
                "status": r.status,
                "received_at": r.received_at,
                "completed_at": r.completed_at,
                "redacted_records": r.redacted_records,
                "orders_requested": len(r.orders_requested or []),
            }
            for r in qs[(page - 1) * size : page * size]
        ],
        "count": total,
        "page": page,
        "page_size": size,
    }


# --- abandoned checkouts ------------------------------------------------------------------------
_CHECKOUT_SELECT = """
SELECT c.key, s.ref AS store_ref, s.name_ar AS store_name_ar, s.name_en AS store_name_en,
       coalesce(nullif(c.contact_name, ''),
                nullif(trim(concat_ws(' ', sc.first_name, sc.last_name)), ''), '') AS contact_name,
       c.currency, c.total_price, c.lines, c.source_created_at AS created_at,
       c.source_updated_at AS updated_at, c.completed_at,
       CASE WHEN c.completed_at IS NOT NULL THEN 'recovered' ELSE 'abandoned' END AS state,
       c.opportunity_id, c.followed_up_at, r.customer_id,
       cu.full_name AS customer_name, c.shopify_id::text AS reference,
       o.owner_id AS follow_up_owner_id, ou.full_name AS follow_up_owner_name,
       o.status AS follow_up_status, o.follow_up_due_at"""
_CHECKOUT_FROM = """
  FROM src_shopify.abandoned_checkout c
  JOIN public.shopify_store s ON s.id = c.store_id
  LEFT JOIN crm.external_reference r
    ON r.system = 'shopify' AND r.reference_type = 'customer_account'
   AND r.external_id = c.customer_key AND c.customer_key <> '' AND r.status = 'active'
  LEFT JOIN crm.customer cu ON cu.id = r.customer_id
  LEFT JOIN src_shopify.customer sc ON sc.key = c.customer_key AND c.customer_key <> ''
  LEFT JOIN public.leads_opportunity o ON o.id = c.opportunity_id
  LEFT JOIN public.accounts_user ou ON ou.id = o.owner_id"""

# Sources of the unified abandoned-checkout workspace (owner prompt "Unified Abandoned
# Checkouts", 2027-01-01): only Shopify provides abandoned checkouts. Kent WNL and Kent Fine
# Touch mirror no cart or checkout table (apps.channel_mirror.spec), so any other source, direct
# sales and the historical register match nothing; "all" and "websites" include Shopify.
CHECKOUT_SOURCES = (v.SOURCE,)


def checkout_sources() -> list[str]:
    """The sources that currently hold abandoned checkouts (a source without any is not offered)."""
    found = one(
        "SELECT EXISTS (SELECT 1 FROM src_shopify.abandoned_checkout WHERE removed_at IS NULL)"
        " AS found"
    )
    return list(CHECKOUT_SOURCES) if found and found["found"] else []


def checkouts(
    *, source=None, store_ref=None, state=None, date_from=None, date_to=None, page=1, page_size=25
) -> dict:
    """`source`: None (every source), `websites` (every online store) or one source code; a
    source without abandoned checkouts returns an empty page."""
    clauses, params = ["c.removed_at IS NULL"], {}
    if source not in (None, "websites", *CHECKOUT_SOURCES):
        clauses.append("FALSE")
    if store_ref:
        clauses.append("s.ref = %(ref)s")
        params["ref"] = store_ref
    if state == v.CHECKOUT_ABANDONED:
        clauses.append("c.completed_at IS NULL")
    elif state == v.CHECKOUT_RECOVERED:
        clauses.append("c.completed_at IS NOT NULL")
    if date_from:
        clauses.append("(c.source_created_at AT TIME ZONE 'Africa/Cairo')::date >= %(from)s")
        params["from"] = date_from
    if date_to:
        clauses.append("(c.source_created_at AT TIME ZONE 'Africa/Cairo')::date <= %(to)s")
        params["to"] = date_to
    return paged(
        f"{_CHECKOUT_SELECT}, count(*) OVER () AS _total {_CHECKOUT_FROM}"
        f" WHERE {' AND '.join(clauses)} ORDER BY c.source_created_at DESC NULLS LAST, c.key",
        params,
        page,
        page_size,
    )


def checkout_detail(checkout_key: str) -> dict | None:
    """One abandoned checkout with its contact details, lines and follow-up (read only; the
    recovery link is never returned: nobody is contacted from here). Contact details missing on
    the checkout come from the store's own customer record (never from a guess)."""
    return one(
        f"""{_CHECKOUT_SELECT},
                  coalesce(nullif(c.contact_email, ''), sc.email, '') AS contact_email,
                  coalesce(nullif(c.contact_phone, ''), sc.phone, '') AS contact_phone,
                  c.redacted_at,
                  c.followed_up_by_id, fu.full_name AS followed_up_by_name,
                  o.follow_up_done_at, s.status AS store_status
             {_CHECKOUT_FROM}
             LEFT JOIN public.accounts_user fu ON fu.id = c.followed_up_by_id
            WHERE c.key = %(key)s AND c.removed_at IS NULL""",
        {"key": checkout_key},
    )


def customer_checkouts(customer_id) -> list[dict]:
    """Abandoned checkouts of a CRM customer's linked Shopify accounts (Customer 360)."""
    return rows(
        f"""{_CHECKOUT_SELECT} {_CHECKOUT_FROM}
          WHERE c.removed_at IS NULL AND r.customer_id = %(customer)s
          ORDER BY c.source_created_at DESC NULLS LAST LIMIT 50""",
        {"customer": str(customer_id)},
    )


# --- store report -------------------------------------------------------------------------------
def store_report(*, store_ref: str | None, date_from: date | None, date_to: date | None) -> dict:
    params: dict = {}
    sale = ["s.source_system = 'shopify'", "NOT s.is_test"]
    pay = ["p.source_system = 'shopify'", "NOT p.is_test"]
    chk = ["c.removed_at IS NULL"]
    if store_ref:
        params["prefix"] = f"{store_ref}:%"
        params["ref"] = store_ref
        sale.append("s.source_pk LIKE %(prefix)s")
        pay.append("p.sale_key LIKE 'shopify:' || %(prefix)s")
        chk.append("st.ref = %(ref)s")
    if date_from:
        params["from"] = date_from
        sale.append("s.sale_date >= %(from)s")
        pay.append("p.occurred_date >= %(from)s")
        chk.append("(c.source_created_at AT TIME ZONE 'Africa/Cairo')::date >= %(from)s")
    if date_to:
        params["to"] = date_to
        sale.append("s.sale_date <= %(to)s")
        pay.append("p.occurred_date <= %(to)s")
        chk.append("(c.source_created_at AT TIME ZONE 'Africa/Cairo')::date <= %(to)s")
    store_expr = "split_part(s.source_pk, ':', 1)"
    by_store = rows(
        f"""SELECT {store_expr} AS store_ref, min(s.currency) AS currency,
                   (count(*) FILTER (WHERE s.is_order))::int AS orders,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.is_order), 0) AS order_value,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
                   (count(*) FILTER (WHERE s.financial_class = 'open'))::int AS open_orders,
                   (count(*) FILTER (WHERE s.financial_class = 'cancelled'))::int AS cancelled_orders,
                   (count(*) FILTER (WHERE s.financial_class = 'returned'))::int AS returned_orders,
                   coalesce(sum(s.collected_amount) FILTER (WHERE s.collected_amount > 0), 0) AS collected_value,
                   coalesce(sum(s.gateway_verified_amount), 0) AS gateway_verified_value,
                   coalesce(sum(s.staff_verified_amount), 0) AS staff_verified_value,
                   (count(*) FILTER (WHERE s.has_refund_record))::int AS orders_with_refunds,
                   (count(DISTINCT s.customer_id) FILTER (WHERE s.is_order))::int AS customers
              FROM {finance.facts_sql()} s
             WHERE {" AND ".join(sale)}
             GROUP BY 1 ORDER BY 1""",
        params,
    )
    refunds = {
        r["store_ref"]: r
        for r in rows(
            f"""SELECT split_part(substr(p.sale_key, 9), ':', 1) AS store_ref,
                       (count(*) FILTER (WHERE p.refund_confirmed))::int AS refunds,
                       coalesce(sum(abs(p.amount)) FILTER (WHERE p.refund_confirmed), 0) AS refund_value,
                       (count(*) FILTER (WHERE p.needs_verification))::int AS payments_to_verify
                  FROM {finance.payment_facts_sql()} p
                 WHERE {" AND ".join(pay)}
                 GROUP BY 1""",
            params,
        )
    }
    checkouts_by_store = {
        r["store_ref"]: r
        for r in rows(
            f"""SELECT st.ref AS store_ref,
                       count(*)::int AS abandoned_checkouts,
                       coalesce(sum(c.total_price), 0) AS abandoned_value,
                       (count(*) FILTER (WHERE c.completed_at IS NOT NULL))::int AS recovered_checkouts,
                       (count(*) FILTER (WHERE c.opportunity_id IS NOT NULL))::int AS followed_up_checkouts
                  FROM src_shopify.abandoned_checkout c
                  JOIN public.shopify_store st ON st.id = c.store_id
                 WHERE {" AND ".join(chk)}
                 GROUP BY 1""",
            params,
        )
    }
    campaigns = rows(
        f"""SELECT split_part(s.source_pk, ':', 1) AS store_ref,
                   nullif(o.utm_source, '') AS utm_source, nullif(o.utm_medium, '') AS utm_medium,
                   nullif(o.utm_campaign, '') AS utm_campaign,
                   (count(*) FILTER (WHERE s.is_order))::int AS orders,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value
              FROM {finance.facts_sql()} s
              JOIN src_shopify."order" o ON o.key = s.source_pk
             WHERE {" AND ".join(sale)} AND (o.utm_source <> '' OR o.utm_campaign <> '')
             GROUP BY 1, 2, 3, 4 ORDER BY confirmed_sales_value DESC, orders DESC LIMIT 100""",
        params,
    )
    names = {s.ref: s for s in Store.objects.all()}
    refs = sorted(
        {*(r["store_ref"] for r in by_store), *refunds, *checkouts_by_store}
        | ({store_ref} if store_ref else set())
    )
    stores = []
    for ref in refs:
        base = next((r for r in by_store if r["store_ref"] == ref), {"store_ref": ref})
        store = names.get(ref)
        stores.append(
            {
                **{
                    k: 0
                    for k in (
                        "orders",
                        "order_value",
                        "confirmed_sales",
                        "confirmed_sales_value",
                        "open_orders",
                        "cancelled_orders",
                        "returned_orders",
                        "collected_value",
                        "gateway_verified_value",
                        "staff_verified_value",
                        "orders_with_refunds",
                        "customers",
                    )
                },
                **base,
                "currency": base.get("currency") or (store.currency if store else None),
                "name_ar": store.name_ar if store else ref,
                "name_en": store.name_en if store else ref,
                **{k: 0 for k in ("refunds", "refund_value", "payments_to_verify")},
                **{k: val for k, val in refunds.get(ref, {}).items() if k != "store_ref"},
                **{
                    k: 0
                    for k in (
                        "abandoned_checkouts",
                        "abandoned_value",
                        "recovered_checkouts",
                        "followed_up_checkouts",
                    )
                },
                **{
                    k: val for k, val in checkouts_by_store.get(ref, {}).items() if k != "store_ref"
                },
            }
        )
    return {"stores": stores, "campaigns": campaigns}


def sale_store(sale_key: str) -> dict | None:
    """The store of a Shopify sale (sale drawer)."""
    if not (sale_key or "").startswith(f"{v.SOURCE}:"):
        return None
    ref = sale_key.split(":")[1]
    return one(
        "SELECT ref, name_ar, name_en, currency FROM public.shopify_store WHERE ref = %(ref)s",
        {"ref": ref},
    )
