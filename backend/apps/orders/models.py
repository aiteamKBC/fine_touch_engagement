"""Native Engagement Center sales and customer service (B041 / T029; schema:
Engineering/schema/native-sales.md).

Engagement Center records only: never written to a website or to the shared `crm` schema. They
reach every dashboard, report, export and Customer 360 through the unified views (unified.0005)
with source `engagement_center`.

Integrity (enforced by the database, migration orders.0001):
- No row of this module is ever deleted (trigger); foreign keys are PROTECT, never CASCADE.
- Order status changes follow the transition table (trigger) and are recorded in `OrderEvent`.
- Payments, verifications and refunds are append-only: a wrong payment is voided with a reason
  (and optionally replaced), a verification is written once, refunds only move forward.
- Every line keeps a product and price snapshot (title, SKU, catalogue price, agreed price), so a
  later catalogue change never alters an order, quotation or reservation.
- Every create carries a request key (one record per employee and key: a repeated submission
  returns the first record) and every update an expected version.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.orders import vocabulary as v


def _in(field: str, values) -> Q:
    return Q(**{f"{field}__in": tuple(values)})


class OrdersAccess(models.Model):
    """Unmanaged model without a table: gives the module's permissions a content type."""

    class Meta:
        managed = False
        db_table = "orders_access_unused"  # never created or queried
        default_permissions = ()
        permissions = (
            ("view_orders", "View every native quotation, reservation, order and payment"),
            ("manage_orders", "Create and update quotations, reservations and orders"),
            ("override_price", "Agree a price different from the catalogue price"),
            ("apply_discount", "Apply discounts to quotations and orders"),
            ("cancel_orders", "Cancel native orders"),
            ("record_payments", "Record payments received for native orders"),
            ("verify_payments", "Verify and correct native order payments"),
            ("manage_refunds", "Initiate, complete and cancel refunds of native orders"),
            ("manage_cases", "Create and work on customer service cases"),
            ("supervise_work", "Reassign and transfer employees' open work"),
        )

    def __str__(self) -> str:
        return "orders access"


class Document(models.Model):
    """Fields shared by quotations, reservations and orders."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    number = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, related_name="+", db_index=True
    )
    opportunity = models.ForeignKey(
        "leads.Opportunity", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    sales_channel = models.CharField(max_length=20)
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    currency = models.CharField(max_length=3, default=v.CURRENCY)
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    request_key = models.UUIDField()
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True


class PricedDocument(Document):
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    delivery_charge = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        abstract = True


def _priced_constraints(prefix: str) -> list:
    return [
        models.CheckConstraint(
            condition=Q(subtotal__gte=0)
            & Q(discount_total__gte=0)
            & Q(delivery_charge__gte=0)
            & Q(total__gte=0),
            name=f"{prefix}_amounts_not_negative",
        ),
        models.CheckConstraint(
            condition=Q(total=F("subtotal") - F("discount_total") + F("delivery_charge")),
            name=f"{prefix}_total_consistent",
        ),
        models.CheckConstraint(
            condition=Q(discount_total__lte=F("subtotal")), name=f"{prefix}_discount_le_subtotal"
        ),
    ]


def _document_constraints(prefix: str) -> list:
    return [
        models.CheckConstraint(
            condition=_in("sales_channel", v.SALES_CHANNELS), name=f"{prefix}_channel_valid"
        ),
        models.CheckConstraint(condition=Q(version__gte=1), name=f"{prefix}_version_positive"),
        models.UniqueConstraint(
            fields=["created_by", "request_key"], name=f"{prefix}_one_per_request"
        ),
    ]


class Line(models.Model):
    """A product or custom line with its snapshot (never refers to live catalogue values)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    position = models.PositiveSmallIntegerField()
    product_key = models.CharField(max_length=220, blank=True, default="")
    variant_key = models.CharField(max_length=220, blank=True, default="")
    master_product_id = models.UUIDField(null=True, blank=True)
    is_custom = models.BooleanField(default=False)
    title = models.CharField(max_length=v.TITLE_MAX)
    title_en = models.CharField(max_length=v.TITLE_MAX, blank=True, default="")
    sku = models.CharField(max_length=100, blank=True, default="")
    description = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    catalogue_unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveIntegerField()
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        abstract = True


def _line_constraints(prefix: str, parent: str) -> list:
    return [
        models.CheckConstraint(
            condition=Q(quantity__gte=1) & Q(quantity__lte=v.MAX_QUANTITY),
            name=f"{prefix}_quantity_range",
        ),
        models.CheckConstraint(
            condition=Q(unit_price__gte=0) & Q(discount_amount__gte=0),
            name=f"{prefix}_prices_not_negative",
        ),
        models.CheckConstraint(
            condition=Q(line_total=F("unit_price") * F("quantity") - F("discount_amount")),
            name=f"{prefix}_total_consistent",
        ),
        models.CheckConstraint(condition=Q(line_total__gte=0), name=f"{prefix}_total_not_negative"),
        models.CheckConstraint(
            condition=Q(is_custom=True, product_key="") | Q(is_custom=False) & ~Q(product_key=""),
            name=f"{prefix}_product_or_custom",
        ),
        models.CheckConstraint(condition=Q(title__regex=r"\S"), name=f"{prefix}_title_present"),
        models.UniqueConstraint(fields=[parent, "position"], name=f"{prefix}_position_unique"),
    ]


# --- quotations ---------------------------------------------------------------------------------
class Quotation(PricedDocument):
    """A staff quotation. Revisions are separate rows (`revises` → previous revision, which becomes
    `superseded`); an accepted quotation converts into exactly one order (Order.quotation)."""

    status = models.CharField(max_length=20, default=v.Q_DRAFT)
    revision = models.PositiveSmallIntegerField(default=1)
    revises = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="revised_by"
    )
    valid_until = models.DateField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")

    class Meta:
        db_table = "orders_quotation"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            *_document_constraints("orders_quote"),
            *_priced_constraints("orders_quote"),
            models.CheckConstraint(
                condition=_in("status", v.QUOTATION_STATUSES), name="orders_quote_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(revision=1, revises__isnull=True)
                | Q(revision__gt=1, revises__isnull=False),
                name="orders_quote_revision_consistent",
            ),
            models.CheckConstraint(
                condition=~_in("status", (v.Q_SENT, v.Q_ACCEPTED, v.Q_REJECTED, v.Q_CONVERTED))
                | Q(sent_at__isnull=False),
                name="orders_quote_sent_has_time",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"], name="orders_quote_customer_idx"),
            models.Index(fields=["responsible", "status"], name="orders_quote_resp_idx"),
        ]

    def __str__(self) -> str:
        return self.number


class QuotationLine(Line):
    quotation = models.ForeignKey(Quotation, on_delete=models.PROTECT, related_name="lines")

    class Meta:
        db_table = "orders_quotation_line"
        default_permissions = ()
        ordering = ("quotation", "position")
        constraints = _line_constraints("orders_qline", "quotation")

    def __str__(self) -> str:
        return self.title


# --- reservations -------------------------------------------------------------------------------
class Reservation(Document):
    """A customer's request to hold products until a date. Informational: no website stock is
    reserved or deducted (BD-4) and no deposit is taken (BD-3)."""

    status = models.CharField(max_length=20, default=v.R_REQUESTED)
    quotation = models.ForeignKey(
        Quotation, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reserved_until = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")

    class Meta:
        db_table = "orders_reservation"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            *_document_constraints("orders_resv"),
            models.CheckConstraint(
                condition=_in("status", v.RESERVATION_STATUSES), name="orders_resv_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=v.R_CONFIRMED) | Q(reserved_until__isnull=False),
                name="orders_resv_confirmed_has_end",
            ),
            models.CheckConstraint(
                condition=(_in("status", v.RESERVATION_OPEN) & Q(closed_at__isnull=True))
                | (~_in("status", v.RESERVATION_OPEN) & Q(closed_at__isnull=False)),
                name="orders_resv_closed_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"], name="orders_resv_customer_idx"),
            models.Index(fields=["status", "reserved_until"], name="orders_resv_status_idx"),
        ]

    def __str__(self) -> str:
        return self.number


class ReservationLine(Line):
    reservation = models.ForeignKey(Reservation, on_delete=models.PROTECT, related_name="lines")

    class Meta:
        db_table = "orders_reservation_line"
        default_permissions = ()
        ordering = ("reservation", "position")
        constraints = _line_constraints("orders_rline", "reservation")

    def __str__(self) -> str:
        return self.title


# --- orders -------------------------------------------------------------------------------------
class Order(PricedDocument):
    """A native sales order. Order creation is never a payment: money exists only as payment
    records. A quotation and a reservation convert into at most one order each."""

    status = models.CharField(max_length=20, default=v.O_CONFIRMED)
    quotation = models.OneToOneField(
        Quotation, on_delete=models.PROTECT, null=True, blank=True, related_name="order"
    )
    reservation = models.OneToOneField(
        Reservation, on_delete=models.PROTECT, null=True, blank=True, related_name="order"
    )
    delivery_address = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    scheduled_delivery_date = models.DateField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")

    class Meta:
        db_table = "orders_order"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            *_document_constraints("orders_order"),
            *_priced_constraints("orders_order"),
            models.CheckConstraint(
                condition=_in("status", v.ORDER_STATUSES), name="orders_order_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.O_CANCELLED) & Q(cancelled_at__isnull=False))
                | (~Q(status=v.O_CANCELLED) & Q(cancelled_at__isnull=True)),
                name="orders_order_cancel_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(status=v.O_CANCELLED) | Q(cancel_reason__regex=r"\S"),
                name="orders_order_cancel_reason",
            ),
            models.CheckConstraint(
                condition=~_in("status", (v.O_DELIVERED, v.O_COMPLETED))
                | Q(delivered_at__isnull=False),
                name="orders_order_delivered_has_time",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"], name="orders_order_customer_idx"),
            models.Index(fields=["responsible", "status"], name="orders_order_resp_idx"),
            models.Index(fields=["status", "-created_at"], name="orders_order_status_idx"),
        ]

    def __str__(self) -> str:
        return self.number

    @property
    def sale_key(self) -> str:
        return f"{v.SALE_KEY_PREFIX}{self.pk}"


class OrderLine(Line):
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")

    class Meta:
        db_table = "orders_order_line"
        default_permissions = ()
        ordering = ("order", "position")
        constraints = _line_constraints("orders_oline", "order")

    def __str__(self) -> str:
        return self.title


class OrderEvent(models.Model):
    """Append-only history of an order: creation, every status change, edits and reassignment."""

    id = models.BigAutoField(primary_key=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=20)
    from_status = models.CharField(max_length=20, blank=True, default="")
    to_status = models.CharField(max_length=20, blank=True, default="")
    reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "orders_order_event"
        default_permissions = ()
        ordering = ("occurred_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", ("created", "status", "edited", "reassigned")),
                name="orders_event_kind_valid",
            )
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.to_status}".strip()


class Payment(models.Model):
    """Money received for a native order (append-only). `verified_*` is written once by an
    authorised employee other than the one who recorded it; `voided_*` once, with a reason."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default=v.CURRENCY)
    method = models.CharField(max_length=20)
    received_at = models.DateTimeField()
    reference = models.CharField(max_length=v.REFERENCE_MAX, blank=True, default="")
    note = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField(default=timezone.now)
    request_key = models.UUIDField()
    replaces = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaced_by"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    verification_note = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    void_reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")

    class Meta:
        db_table = "orders_payment"
        default_permissions = ()
        ordering = ("received_at", "id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="orders_pay_amount_positive"),
            models.CheckConstraint(
                condition=_in("method", v.PAYMENT_METHODS), name="orders_pay_method_valid"
            ),
            models.CheckConstraint(
                condition=Q(verified_at__isnull=True, verified_by__isnull=True)
                | Q(verified_at__isnull=False, verified_by__isnull=False),
                name="orders_pay_verification_consistent",
            ),
            models.CheckConstraint(
                condition=Q(verified_by__isnull=True) | ~Q(verified_by=F("recorded_by")),
                name="orders_pay_verifier_differs",
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, voided_by__isnull=True, void_reason="")
                | (
                    Q(voided_at__isnull=False, voided_by__isnull=False)
                    & Q(void_reason__regex=r"\S")
                ),
                name="orders_pay_void_consistent",
            ),
            models.UniqueConstraint(
                fields=["recorded_by", "request_key"], name="orders_pay_one_per_request"
            ),
        ]
        indexes = [
            models.Index(
                fields=["order"], condition=Q(voided_at__isnull=True), name="orders_pay_active_idx"
            )
        ]

    def __str__(self) -> str:
        return f"payment {self.pk}"

    @property
    def state(self) -> str:
        if self.voided_at is not None:
            return v.PAY_VOIDED
        return v.PAY_VERIFIED if self.verified_at is not None else v.PAY_RECORDED


class Refund(models.Model):
    """Money returned to the customer of a native order. Only `completed` refunds count; a
    refund never exceeds the verified money of the order less earlier completed refunds (D-D)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default=v.CURRENCY)
    method = models.CharField(max_length=20)
    reason = models.CharField(max_length=v.SHORT_TEXT_MAX)
    status = models.CharField(max_length=20, default=v.REFUND_REQUESTED)
    reference = models.CharField(max_length=v.REFERENCE_MAX, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    requested_at = models.DateTimeField(default=timezone.now)
    request_key = models.UUIDField()
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    initiated_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")

    class Meta:
        db_table = "orders_refund"
        default_permissions = ()
        ordering = ("requested_at", "id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="orders_refund_amount_positive"),
            models.CheckConstraint(
                condition=_in("method", v.PAYMENT_METHODS), name="orders_refund_method_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.REFUND_STATUSES), name="orders_refund_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"), name="orders_refund_reason_present"
            ),
            models.CheckConstraint(
                condition=~Q(status=v.REFUND_COMPLETED)
                | Q(completed_at__isnull=False, completed_by__isnull=False),
                name="orders_refund_completed_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(status=v.REFUND_CANCELLED)
                | (
                    Q(cancelled_at__isnull=False, cancelled_by__isnull=False)
                    & Q(cancel_reason__regex=r"\S")
                ),
                name="orders_refund_cancelled_consistent",
            ),
            models.UniqueConstraint(
                fields=["requested_by", "request_key"], name="orders_refund_one_per_request"
            ),
        ]

    def __str__(self) -> str:
        return f"refund {self.pk}"


# --- customer service cases ---------------------------------------------------------------------
class ServiceCase(models.Model):
    """A complaint, damaged or wrong product, delivery issue or after-sales request. Linked to a
    customer and, when known, a native order or any sale record (`sale_key`, website included).
    A case never creates a return, exchange or refund (D-B: kept separate)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    number = models.CharField(max_length=20, unique=True)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, null=True, blank=True, related_name="cases"
    )
    sale_key = models.CharField(max_length=220, blank=True, default="")
    category = models.CharField(max_length=20)
    priority = models.CharField(max_length=10, default="normal")
    status = models.CharField(max_length=20, default=v.C_OPEN)
    subject = models.CharField(max_length=v.TITLE_MAX)
    description = models.TextField(blank=True, default="")
    resolution = models.TextField(blank=True, default="")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    due_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    request_key = models.UUIDField()
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "orders_service_case"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("category", v.CASE_CATEGORIES), name="orders_case_category_valid"
            ),
            models.CheckConstraint(
                condition=_in("priority", v.CASE_PRIORITIES), name="orders_case_priority_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.CASE_STATUSES), name="orders_case_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(subject__regex=r"\S"), name="orders_case_subject_present"
            ),
            models.CheckConstraint(
                condition=~_in("status", (v.C_RESOLVED, v.C_CLOSED))
                | (Q(resolved_at__isnull=False) & Q(resolution__regex=r"\S")),
                name="orders_case_resolution_present",
            ),
            models.CheckConstraint(
                condition=~Q(status=v.C_CLOSED) | Q(closed_at__isnull=False),
                name="orders_case_closed_has_time",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1), name="orders_case_version_positive"
            ),
            models.UniqueConstraint(
                fields=["created_by", "request_key"], name="orders_case_one_per_request"
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"], name="orders_case_customer_idx"),
            models.Index(fields=["owner", "status"], name="orders_case_owner_idx"),
            models.Index(fields=["status", "priority"], name="orders_case_status_idx"),
        ]

    def __str__(self) -> str:
        return self.number


class CaseActivity(models.Model):
    """Append-only activity of a case: creation, notes, status, assignment and priority changes."""

    id = models.BigAutoField(primary_key=True)
    case = models.ForeignKey(ServiceCase, on_delete=models.PROTECT, related_name="activities")
    kind = models.CharField(max_length=20)
    body = models.TextField(blank=True, default="")
    from_value = models.CharField(max_length=60, blank=True, default="")
    to_value = models.CharField(max_length=60, blank=True, default="")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "orders_case_activity"
        default_permissions = ()
        ordering = ("occurred_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.CASE_ACTIVITY_KINDS), name="orders_case_activity_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"


# --- unified sales workspace (B043 / T031) --------------------------------------------------------
class SalesInteraction(models.Model):
    """One saved outcome of the unified sales workspace: what was discussed with the customer and
    which existing record the outcome produced. It is a link record, never a second copy: the
    opportunity, quotation, reservation or order stays the only source of truth for itself, and
    the conversation is also written to the customer's interaction history
    (business_customer_interaction).

    Append-only (trigger, orders.0003): never edited or deleted. One row per employee and request
    key, so a repeated submission returns the first outcome instead of creating records twice.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    request_key = models.UUIDField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    outcome = models.CharField(max_length=20)
    sales_channel = models.CharField(max_length=20)
    direction = models.CharField(max_length=10)
    notes = models.CharField(max_length=v.WORKSPACE_NOTES_MAX, blank=True, default="")
    interaction = models.ForeignKey(
        "business.CustomerInteraction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    opportunity = models.ForeignKey(
        "leads.Opportunity", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    quotation = models.ForeignKey(
        Quotation, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reservation = models.ForeignKey(
        Reservation, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # The order came from an existing quotation or reservation (conversion), not new lines.
    converted = models.BooleanField(default=False)
    follow_up_due_at = models.DateTimeField(null=True, blank=True)
    lost_reason = models.CharField(max_length=30, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "orders_sales_interaction"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("outcome", v.WORKSPACE_OUTCOMES), name="orders_sint_outcome_valid"
            ),
            models.CheckConstraint(
                condition=_in("sales_channel", v.SALES_CHANNELS), name="orders_sint_channel_valid"
            ),
            models.CheckConstraint(
                condition=_in("direction", v.WORKSPACE_DIRECTIONS),
                name="orders_sint_direction_valid",
            ),
            models.CheckConstraint(
                condition=~_in("outcome", v.OPPORTUNITY_OUTCOMES) | Q(opportunity__isnull=False),
                name="orders_sint_opportunity_outcome",
            ),
            models.CheckConstraint(
                condition=~Q(outcome=v.OUTCOME_QUOTATION) | Q(quotation__isnull=False),
                name="orders_sint_quotation_outcome",
            ),
            models.CheckConstraint(
                condition=~Q(outcome=v.OUTCOME_RESERVATION) | Q(reservation__isnull=False),
                name="orders_sint_reservation_outcome",
            ),
            models.CheckConstraint(
                condition=~Q(outcome=v.OUTCOME_ORDER) | Q(order__isnull=False),
                name="orders_sint_order_outcome",
            ),
            models.CheckConstraint(
                condition=Q(converted=False) | Q(outcome=v.OUTCOME_ORDER),
                name="orders_sint_converted_is_order",
            ),
            models.CheckConstraint(
                condition=~Q(outcome=v.OUTCOME_FOLLOW_UP) | Q(follow_up_due_at__isnull=False),
                name="orders_sint_follow_up_has_due",
            ),
            models.CheckConstraint(
                condition=(Q(outcome=v.OUTCOME_NO_SALE) & ~Q(lost_reason=""))
                | (~Q(outcome=v.OUTCOME_NO_SALE) & Q(lost_reason="")),
                name="orders_sint_lost_reason_consistent",
            ),
            models.UniqueConstraint(
                fields=["created_by", "request_key"], name="orders_sint_one_per_request"
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"], name="orders_sint_customer_idx"),
            models.Index(fields=["opportunity", "-created_at"], name="orders_sint_opp_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.outcome} {self.pk}"


class SalesInteractionLine(models.Model):
    """A product the customer was interested in during one workspace interaction: catalogue
    snapshot and quantity only. Agreed prices and discounts exist only on a quotation,
    reservation or order (pricing rules unchanged). Append-only like its interaction."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    interaction = models.ForeignKey(
        SalesInteraction, on_delete=models.PROTECT, related_name="lines"
    )
    position = models.PositiveSmallIntegerField()
    product_key = models.CharField(max_length=220, blank=True, default="")
    variant_key = models.CharField(max_length=220, blank=True, default="")
    master_product_id = models.UUIDField(null=True, blank=True)
    is_custom = models.BooleanField(default=False)
    title = models.CharField(max_length=v.TITLE_MAX)
    title_en = models.CharField(max_length=v.TITLE_MAX, blank=True, default="")
    sku = models.CharField(max_length=100, blank=True, default="")
    description = models.CharField(max_length=v.SHORT_TEXT_MAX, blank=True, default="")
    catalogue_unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    quantity = models.PositiveIntegerField()

    class Meta:
        db_table = "orders_sales_interaction_line"
        default_permissions = ()
        ordering = ("interaction", "position")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(quantity__lte=v.MAX_QUANTITY),
                name="orders_sintline_quantity_range",
            ),
            models.CheckConstraint(
                condition=Q(is_custom=True, product_key="")
                | Q(is_custom=False) & ~Q(product_key=""),
                name="orders_sintline_product_or_custom",
            ),
            models.CheckConstraint(
                condition=Q(title__regex=r"\S"), name="orders_sintline_title_present"
            ),
            models.UniqueConstraint(
                fields=["interaction", "position"], name="orders_sintline_position_unique"
            ),
        ]

    def __str__(self) -> str:
        return self.title
