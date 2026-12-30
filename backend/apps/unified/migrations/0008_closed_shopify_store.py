# ruff: noqa: E501  -- SQL is built only from module constants, never input.
"""Closed (former) Shopify stores in the catalogue views (owner prompt of 2026-12-30: one-time
historical import of the former Kent Shopify store). PREPARED, NOT APPLIED. Apply after
unified.0007 and shopify.0004.

A closed store's products stay visible as history but never as current offer: in
`unified.channel_product` and `unified.channel_variant` they are hidden, not purchasable, carry no
price and no stock level (their last price and stock stay in `src_shopify` and on the imported
order lines). The original Shopify status stays in `source_status`. Products of every other store
are unchanged. `unified.payment` shows no reference for a transaction from a CSV export (its key
is synthetic; Shopify transaction IDs are unchanged). Same columns, names, order and types
(CREATE OR REPLACE VIEW). Reverse restores the unified.0007 definitions.
"""

import importlib

from django.db import migrations

M7 = importlib.import_module("apps.unified.migrations.0007_shopify")

OPEN = "s.status <> 'closed'"


def _swap(sql: str, old: str, new: str) -> str:
    if sql.count(old) != 1:
        raise ValueError(old)
    return sql.replace(old, new, 1)


def _product(sql: str) -> str:
    branch = M7.CHANNEL_PRODUCT_BRANCH
    new = branch
    new = _swap(
        new,
        "WHEN p.status = 'active' THEN 'active' ELSE 'hidden' END,",
        f"WHEN p.status = 'active' AND {OPEN} THEN 'active' ELSE 'hidden' END,",
    )
    new = _swap(
        new,
        "       v.price_min, v.price_max,\n",
        f"       CASE WHEN {OPEN} THEN v.price_min END, CASE WHEN {OPEN} THEN v.price_max END,\n",
    )
    new = _swap(
        new,
        "(p.status = 'active' AND coalesce(v.priced > 0, false)),",
        f"(p.status = 'active' AND {OPEN} AND coalesce(v.priced > 0, false)),",
    )
    new = _swap(
        new,
        "CASE WHEN coalesce(v.tracked, 0) = 0 THEN 'not_tracked'",
        "CASE WHEN coalesce(v.tracked, 0) = 0 OR s.status = 'closed' THEN 'not_tracked'",
    )
    new = _swap(
        new, "       v.available_qty,\n", f"       CASE WHEN {OPEN} THEN v.available_qty END,\n"
    )
    return _swap(sql, branch, new)


def _variant(sql: str) -> str:
    branch = M7.CHANNEL_VARIANT_BRANCH
    new = branch
    new = _swap(
        new,
        "  FROM src_shopify.variant v\n",
        "  FROM src_shopify.variant v\n  JOIN public.shopify_store s ON s.id = v.store_id\n",
    )
    new = _swap(
        new,
        "       CASE WHEN v.price > 0 THEN v.price END,",
        f"       CASE WHEN v.price > 0 AND {OPEN} THEN v.price END,",
    )
    new = _swap(
        new,
        "CASE WHEN NOT v.inventory_tracked THEN 'not_tracked'",
        "CASE WHEN NOT v.inventory_tracked OR s.status = 'closed' THEN 'not_tracked'",
    )
    new = _swap(
        new,
        "CASE WHEN v.inventory_tracked THEN v.inventory_quantity END,",
        f"CASE WHEN v.inventory_tracked AND {OPEN} THEN v.inventory_quantity END,",
    )
    return _swap(sql, branch, new)


CHANNEL_PRODUCT = _product(M7.CHANNEL_PRODUCT)
CHANNEL_VARIANT = _variant(M7.CHANNEL_VARIANT)

# Transactions from a CSV export have no Shopify ID (a negative synthetic key): no reference.
PAYMENT = M7.M6.wrap(
    _swap(
        M7.PAYMENT_INNER,
        "         t.shopify_id::text,\n",
        "         (CASE WHEN t.shopify_id > 0 THEN t.shopify_id::text END),\n",
    ),
    "payment",
    M7.M6.PAYMENT_COLUMNS,
    {"is_test": M7.M6.cleaned("sale", "sale_key")},
)


class Migration(migrations.Migration):
    dependencies = [
        ("unified", "0007_shopify"),
        ("shopify", "0004_history_import"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[CHANNEL_PRODUCT, CHANNEL_VARIANT, PAYMENT],
            reverse_sql=[M7.PAYMENT, M7.CHANNEL_VARIANT, M7.CHANNEL_PRODUCT],
        )
    ]
