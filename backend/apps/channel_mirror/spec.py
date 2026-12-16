"""Mirror specification: which channel tables and columns the CRM keeps a local copy of
(B040 / T028; design: Engineering/schema/central-crm-master-model.md §3.3).

This module is the single source of truth for the mirror schemas. The models are generated from
it, and the future synchronisation worker must read the same list as its **column allow-list**:
a column that is not listed here is never copied into the CRM.

Every mirror table:
- keeps the source primary key as its own primary key (`id`), so a source row maps to exactly
  one mirror row and re-applying a change is idempotent;
- keeps relationship columns as plain values (no foreign keys between mirror tables: the source
  is the authority for its own integrity, and rows can arrive in any order);
- makes every business column nullable (the source decides what is required; a mirror never
  rejects a source row);
- carries the synchronisation metadata in `SYNC_COLUMNS` and is never physically deleted: a row
  removed at the source is tombstoned with `sync_deleted_at`.

Columns are renamed only where the source name is reserved in SQL (`order` → `sort_order`).
`EXCLUDED` documents deliberately omitted source columns (data minimisation, D9; secrets; staff
notes of the source system) so that omissions are reviewable rather than accidental.
"""

from dataclasses import dataclass, field

# Column kinds → model field factories live in models.py.
BIGINT, INT, SMALLINT = "bigint", "int", "smallint"
TEXT, BOOL, TS, JSON, UUID, STRKEY = "text", "bool", "ts", "json", "uuid", "strkey"
MONEY, DIM = "money", "dim"  # numeric(14,2) amounts; numeric(8,1) centimetres


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    source: str = ""  # source column name when it differs
    ref: bool = False  # relationship column: indexed

    @property
    def source_name(self) -> str:
        return self.source or self.name


@dataclass(frozen=True)
class Table:
    name: str  # mirror table name
    source: str  # source table name (schema public)
    pk: str  # kind of the primary key column `id`
    columns: tuple[Column, ...]
    excluded: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class Channel:
    code: str  # crm.source_system code
    schema: str  # mirror schema
    model_prefix: str
    tables: tuple[Table, ...]


def c(name: str, kind: str = TEXT, source: str = "", ref: bool = False) -> Column:
    return Column(name, kind, source, ref)


def _trilingual(base: str) -> tuple[Column, ...]:
    return (c(base), c(f"{base}_ar"), c(f"{base}_en"))


_STAMPS = (c("created_at", TS), c("updated_at", TS))
_SORT = c("sort_order", INT, source="order")
_SEO = (
    "seo_title",
    "seo_title_ar",
    "seo_title_en",
    "seo_description",
    "seo_description_ar",
    "seo_description_en",
)

KENT_WNL = Channel(
    code="kent_wnl",
    schema="src_kent_wnl",
    model_prefix="KentWnl",
    tables=(
        # --- catalogue -------------------------------------------------------------------------
        Table(
            "product",
            "catalog_product",
            BIGINT,
            (
                *_STAMPS,
                c("slug"),
                c("code"),
                *_trilingual("name"),
                *_trilingual("subtitle"),
                *_trilingual("short_description"),
                *_trilingual("description"),
                *_trilingual("materials"),
                *_trilingual("dimensions"),
                *_trilingual("care"),
                c("collection_id", BIGINT, ref=True),
                c("product_type_id", BIGINT, ref=True),
                c("default_finish_id", BIGINT),
                c("price_egp", MONEY),
                c("show_price", BOOL),
                c("is_purchasable", BOOL),
                c("is_personalizable", BOOL),
                c("is_full_set", BOOL),
                c("piece_count", SMALLINT),
                c("length_cm", DIM),
                c("width_cm", DIM),
                c("height_cm", DIM),
                c("diameter_cm", DIM),
                c("shape"),
                c("stock_quantity", INT),
                c("track_stock", BOOL),
                c("card_image"),
                c("card_title"),
                c("model_3d"),
                c("model_material"),
                c("pdf"),
                _SORT,
                c("is_active", BOOL),
                c("is_featured", BOOL),
            ),
            excluded=("internal_notes", *_SEO),
        ),
        Table(
            "product_type",
            "catalog_producttype",
            BIGINT,
            (*_STAMPS, c("slug"), *_trilingual("name"), _SORT),
        ),
        Table(
            "collection",
            "catalog_collection",
            BIGINT,
            (
                *_STAMPS,
                c("slug"),
                *_trilingual("name"),
                *_trilingual("descriptor"),
                *_trilingual("story"),
                c("hero_image"),
                c("cover_image"),
                _SORT,
                c("is_featured", BOOL),
                c("is_active", BOOL),
            ),
            excluded=_SEO,
        ),
        Table(
            "finish",
            "catalog_finish",
            BIGINT,
            (
                *_STAMPS,
                c("slug"),
                *_trilingual("name"),
                c("swatch_hex"),
                c("swatch_image"),
                _SORT,
            ),
        ),
        Table(
            "product_finish",
            "catalog_product_finishes",
            BIGINT,
            (c("product_id", BIGINT, ref=True), c("finish_id", BIGINT, ref=True)),
        ),
        Table(
            "set_component",
            "catalog_setcomponent",
            BIGINT,
            (
                c("set_id", BIGINT, ref=True),
                c("piece_id", BIGINT, ref=True),
                c("finish_id", BIGINT),
                c("quantity", SMALLINT),
                _SORT,
            ),
        ),
        Table(
            "product_image",
            "catalog_productimage",
            BIGINT,
            (
                *_STAMPS,
                c("product_id", BIGINT, ref=True),
                c("finish_id", BIGINT),
                c("image"),
                c("image_url"),
                *_trilingual("alt"),
                _SORT,
                c("is_primary", BOOL),
            ),
        ),
        Table(
            "product_hotspot",
            "catalog_producthotspot",
            BIGINT,
            (
                *_STAMPS,
                c("product_id", BIGINT, ref=True),
                c("kind"),
                *_trilingual("title"),
                *_trilingual("text"),
                c("position"),
                c("normal"),
                _SORT,
            ),
        ),
        Table(
            "tag",
            "catalog_tag",
            BIGINT,
            (*_STAMPS, c("slug"), c("name"), c("color"), _SORT),
        ),
        Table(
            "product_tag",
            "catalog_product_tags",
            BIGINT,
            (c("product_id", BIGINT, ref=True), c("tag_id", BIGINT, ref=True)),
        ),
        # --- commerce --------------------------------------------------------------------------
        Table(
            "order",
            "orders_order",
            BIGINT,
            (
                *_STAMPS,
                c("reference"),
                c("name"),
                c("phone"),
                c("email"),
                c("city"),
                c("governorate_id", BIGINT, ref=True),
                c("address_line1"),
                c("address_line2"),
                c("notes"),
                c("language"),
                c("currency"),
                c("subtotal", MONEY),
                c("shipping_fee", MONEY),
                c("total", MONEY),
                c("cancel_fee", MONEY),
                c("payment_method"),
                c("payment_status"),
                c("fulfillment_status"),
                c("paid_at", TS),
                c("cancelled_at", TS),
                c("refunded_at", TS),
                c("paymob_order_id"),
                c("paymob_transaction_id"),
                c("paymob_attempts", SMALLINT),
                c("stock_reserved", BOOL),
                c("utm", JSON),
            ),
            excluded=("internal_notes", "assigned_to_id", "paymob_intention_id"),
        ),
        Table(
            "order_item",
            "orders_orderitem",
            BIGINT,
            (
                *_STAMPS,
                c("order_id", BIGINT, ref=True),
                c("product_id", BIGINT, ref=True),
                c("finish_id", BIGINT),
                c("qty", SMALLINT),
                c("unit_price", MONEY),
                c("personalization", JSON),
            ),
        ),
        Table(
            "payment_attempt",
            "orders_paymentattempt",
            BIGINT,
            (
                *_STAMPS,
                c("order_id", BIGINT, ref=True),
                c("number", INT),
                c("reference"),
                c("amount_cents", BIGINT),
                c("currency"),
                c("provider_order_id"),
                c("transaction_id"),
                c("state"),
                c("expires_at", TS),
            ),
            excluded=("intention_id", "checkout_url"),
        ),
        Table(
            "shipping_zone",
            "orders_shippingzone",
            BIGINT,
            (
                *_STAMPS,
                *_trilingual("governorate"),
                c("fee_egp", MONEY),
                c("is_active", BOOL),
                _SORT,
            ),
        ),
        Table(
            "quote_request",
            "leads_quoterequest",
            BIGINT,
            (
                *_STAMPS,
                c("reference"),
                c("status"),
                c("request_kind"),
                c("name"),
                c("phone"),
                c("email"),
                c("organization"),
                c("country"),
                c("quantity", INT),
                c("message"),
                c("request_details", JSON),
                c("personalization", JSON),
                c("personalization_preview"),
                c("page_url"),
                c("product_id", BIGINT, ref=True),
                c("collection_id", BIGINT),
                c("finish_id", BIGINT),
                c("confidential", BOOL),
                c("language"),
                c("utm", JSON),
            ),
            excluded=("internal_notes", "assigned_to_id"),
        ),
        Table(
            "review",
            "reviews_review",
            BIGINT,
            (
                *_STAMPS,
                c("kind"),
                c("author_name"),
                c("author_email"),
                c("author_phone"),
                c("rating", SMALLINT),
                c("comment"),
                c("image"),
                c("language"),
                c("consent_display", BOOL),
                c("is_published", BOOL),
                c("reply"),
                c("replied_at", TS),
                c("order_id", BIGINT, ref=True),
                c("product_id", BIGINT, ref=True),
                c("utm", JSON),
            ),
            excluded=("internal_notes", "replied_by_id"),
        ),
        Table(
            "contact_message",
            "leads_contactmessage",
            BIGINT,
            (
                *_STAMPS,
                c("name"),
                c("phone"),
                c("email"),
                c("subject"),
                c("message"),
                c("language"),
                c("status"),
                c("utm", JSON),
            ),
            excluded=("internal_notes",),
        ),
    ),
)

KENT_FINE_TOUCH = Channel(
    code="kent_fine_touch",
    schema="src_kent_fine_touch",
    model_prefix="KentFineTouch",
    tables=(
        # --- catalogue -------------------------------------------------------------------------
        Table(
            "product",
            "catalog_product",
            STRKEY,
            (
                c("handle"),
                c("title_ar"),
                c("title_en"),
                c("description_ar"),
                c("description_en"),
                c("status"),
                c("category"),
                c("type"),
                c("attributes", JSON),
                c("tags", JSON),
                c("translation"),
                c("customization", JSON),
                c("extra", JSON),
                c("edited", BOOL),
                c("deleted_at", TS),
                *_STAMPS,
            ),
            excluded=("source",),  # raw Shopify import payload (bulky, duplicated above)
        ),
        Table(
            "variant",
            "catalog_variant",
            STRKEY,
            (
                c("product_id", STRKEY, ref=True),
                c("position", INT),
                c("options", JSON),
                c("sku"),
                c("price", MONEY),
                c("inventory", INT),
                c("tracker"),
                c("policy"),
                c("image"),
                c("incomplete", BOOL),
            ),
        ),
        Table(
            "product_image",
            "catalog_productimage",
            BIGINT,
            (
                c("product_id", STRKEY, ref=True),
                c("url"),
                c("alt"),
                c("position", INT),
                c("kind"),
            ),
        ),
        # --- commerce --------------------------------------------------------------------------
        Table(
            "customer",
            "commerce_customer",
            UUID,
            (
                c("email"),
                c("first_name"),
                c("last_name"),
                c("phone"),
                c("source"),
                c("source_id"),
                c("accepts_marketing", BOOL),
                c("email_verified", BOOL),
                c("is_active", BOOL),
                *_STAMPS,
            ),
            excluded=("password", "google_sub", "failed_logins", "locked_until", "last_login_at"),
        ),
        Table(
            "address",
            "commerce_address",
            BIGINT,
            (
                c("customer_id", UUID, ref=True),
                c("name"),
                c("phone"),
                c("line1"),
                c("line2"),
                c("city"),
                c("governorate"),
                c("country"),
                c("is_default", BOOL),
            ),
        ),
        Table(
            "order",
            "commerce_order",
            UUID,
            (
                c("number", INT),
                c("customer_id", UUID, ref=True),
                c("status"),
                c("payment_status"),
                c("payment_method"),
                c("currency"),
                c("subtotal", MONEY),
                c("shipping", MONEY),
                c("customization_total", MONEY),
                c("total", MONEY),
                c("contact", JSON),
                c("shipping_address", JSON),
                c("notes"),
                c("source"),
                c("source_id"),
                c("placed_at", TS),
                *_STAMPS,
            ),
            excluded=("idempotency_key", "access_key"),
        ),
        Table(
            "order_item",
            "commerce_orderitem",
            BIGINT,
            (
                c("order_id", UUID, ref=True),
                c("product_id", STRKEY, ref=True),
                c("variant_id", STRKEY),
                c("title_ar"),
                c("title_en"),
                c("options", JSON),
                c("sku"),
                c("quantity", INT),
                c("unit_price", MONEY),
                c("customization", JSON),
                c("customization_charge", MONEY),
                c("line_total", MONEY),
            ),
        ),
        Table(
            "payment",
            "commerce_payment",
            BIGINT,
            (
                c("order_id", UUID, ref=True),
                c("kind"),
                c("status"),
                c("method"),
                c("amount", MONEY),
                c("reference"),
                c("created_at", TS),
            ),
        ),
        Table(
            "order_event",
            "commerce_orderevent",
            BIGINT,
            (
                c("order_id", UUID, ref=True),
                c("kind"),
                c("before"),
                c("after"),
                c("role"),
                c("created_at", TS),
            ),
            excluded=("note", "actor"),  # staff free text and staff identity of the channel
        ),
        Table(
            "contact_message",
            "commerce_contactmessage",
            BIGINT,
            (
                c("name"),
                c("email"),
                c("phone"),
                c("country"),
                c("message"),
                c("read", BOOL),
                c("created_at", TS),
            ),
        ),
    ),
)

CHANNELS = (KENT_WNL, KENT_FINE_TOUCH)

# Never copied from any channel, whatever the table (checked by the offline tests).
FORBIDDEN_COLUMNS = frozenset(
    {
        "password",
        "google_sub",
        "access_key",
        "idempotency_key",
        "checkout_url",
        "intention_id",
        "paymob_intention_id",
        "internal_notes",
        "failed_logins",
        "locked_until",
    }
)

# Synchronisation metadata on every mirror table.
SYNC_COLUMNS = (
    "sync_row_hash",  # SHA-256 (hex) of the canonical allow-listed source row
    "sync_source_xid",  # source transaction id (xid8) of the last applied change
    "sync_first_seen_at",
    "sync_updated_at",  # last time the mirror row changed
    "sync_deleted_at",  # tombstone: the row no longer exists at the source
)


def table(channel_code: str, name: str) -> Table:
    channel = next(ch for ch in CHANNELS if ch.code == channel_code)
    return next(t for t in channel.tables if t.name == name)
