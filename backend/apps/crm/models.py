"""Shared customer master in the PostgreSQL schema `crm` (B035 / T022; design:
Engineering/schema/customers.md).

The tables live in the dedicated schema `crm`, not in `public`: the schema is shared with the
Fine Touch e-commerce backend, which receives access only to approved SQL operations
(migration crm.0002), never to these tables directly and never to any Engagement Center table.

Write path: every change goes through the SQL operations in schema `crm` (called by
`apps.crm.services` here and by the e-commerce backend there), so both applications apply the same
validation, duplicate prevention and audit. Database CHECK/UNIQUE constraints are the final
authority. These models exist for migrations, constraints and read-only selectors; do not
`save()` them from application code.

Identifiers are UUIDv7: generated in Python for ORM instances and by PostgreSQL's native
`uuidv7()` for rows created by the SQL operations (T022 §7).
"""

import uuid

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now

from apps.crm import vocabulary as v
from apps.crm.normalization import E164_PATTERN, EMAIL_MAX_LENGTH, EMAIL_PATTERN

SCHEMA = "crm"


def crm_table(name: str) -> str:
    """Schema-qualified table name (Django quotes it as "crm"."<name>")."""
    return f'{SCHEMA}"."{name}'


UUIDV7 = models.Func(function="uuidv7", output_field=models.UUIDField())
_TRIMMED = r"^(\S(.*\S)?)?$"  # no leading/trailing whitespace (empty allowed)


class Customer(models.Model):
    """One person or business: the single authoritative customer identity."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    customer_type = models.CharField(max_length=20, db_default=v.INDIVIDUAL)
    # Person's name (required for individuals; the contact person for a business).
    full_name = models.CharField(max_length=200, db_default="", blank=True)
    # Registered business name (required for business customers).
    organization_name = models.CharField(max_length=200, db_default="", blank=True)
    preferred_language = models.CharField(max_length=2, db_default="", blank=True)
    status = models.CharField(max_length=20, db_default=v.ACTIVE)
    # Set only by a future, reviewed merge workflow (never automatically).
    merged_into = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="merged_from"
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    # Provenance: which system created the customer, plus its opaque reference (for example an
    # import batch row). Never personal data.
    source_system = models.CharField(max_length=30)
    source_reference = models.CharField(max_length=200, db_default="", blank=True)
    # Optimistic concurrency: incremented by trigger on every update.
    version = models.PositiveIntegerField(db_default=1)
    # Commercial lifecycle (B036): lead → prospect → customer → repeat_customer. Forward only
    # (trigger); purchase stages need order-system confirmation. History: LifecycleTransition.
    lifecycle_stage = models.CharField(max_length=20, db_default=v.STAGE_LEAD)
    lifecycle_changed_at = models.DateTimeField(db_default=Now())
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("customer")
        default_permissions = ()
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(
                condition=Q(customer_type__in=v.CUSTOMER_TYPES), name="crm_customer_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.CUSTOMER_STATUSES), name="crm_customer_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(preferred_language__in=v.LANGUAGES),
                name="crm_customer_language_valid",
            ),
            # `source_system` → crm.source_system(code): FK added by crm.0006 (was a CHECK list).
            models.CheckConstraint(
                condition=Q(full_name__regex=_TRIMMED)
                & Q(organization_name__regex=_TRIMMED)
                & Q(source_reference__regex=_TRIMMED),
                name="crm_customer_text_trimmed",
            ),
            models.CheckConstraint(
                condition=(Q(customer_type=v.INDIVIDUAL) & ~Q(full_name=""))
                | (Q(customer_type=v.BUSINESS) & ~Q(organization_name="")),
                name="crm_customer_name_required",
            ),
            models.CheckConstraint(
                condition=(Q(status=v.MERGED) & Q(merged_into__isnull=False))
                | (~Q(status=v.MERGED) & Q(merged_into__isnull=True)),
                name="crm_customer_merge_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(merged_into=F("id")), name="crm_customer_not_merged_into_self"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.ARCHIVED) & Q(archived_at__isnull=False))
                | (~Q(status=v.ARCHIVED) & Q(archived_at__isnull=True)),
                name="crm_customer_archive_consistent",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="crm_customer_version_pos"),
            models.CheckConstraint(
                condition=Q(lifecycle_stage__in=v.LIFECYCLE_STAGES),
                name="crm_customer_lifecycle_valid",
            ),
        ]
        indexes = [
            # Staff directory search by name (prefix search; C collation).
            models.Index(fields=["full_name"], name="crm_cust_name_idx"),
            models.Index(fields=["organization_name"], name="crm_cust_org_idx"),
        ]

    def __str__(self) -> str:
        return f"customer {self.pk}"

    @property
    def display_name(self) -> str:
        return self.organization_name if self.customer_type == v.BUSINESS else self.full_name


class ContactPoint(models.Model):
    """A phone number or e-mail address of a customer.

    Phone numbers (B036, revised identity rule): an active normalised number belongs to exactly
    one customer (`crm_contact_phone_unique`); a customer may have several numbers. A removed
    number keeps its history and may later be registered to another customer.
    E-mail addresses may still be shared (uniqueness per customer only).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="contacts")
    kind = models.CharField(max_length=10)
    # Normalised value: E.164 for phones, lower-case for e-mail (crm.normalize_*).
    value = models.CharField(max_length=EMAIL_MAX_LENGTH)
    label = models.CharField(max_length=20, db_default="", blank=True)
    is_primary = models.BooleanField(db_default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_method = models.CharField(max_length=30, db_default="", blank=True)
    status = models.CharField(max_length=20, db_default=v.ACTIVE)
    removed_at = models.DateTimeField(null=True, blank=True)
    source_system = models.CharField(max_length=30)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("contact_point")
        default_permissions = ()
        ordering = ("customer", "kind", "-is_primary", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=v.CONTACT_KINDS), name="crm_contact_kind_valid"
            ),
            models.CheckConstraint(
                condition=(Q(kind=v.PHONE) & Q(value__regex=E164_PATTERN))
                | (Q(kind=v.EMAIL) & Q(value__regex=EMAIL_PATTERN) & ~Q(value__regex=r"[A-Z]")),
                name="crm_contact_value_format",
            ),
            models.CheckConstraint(
                condition=Q(label__in=v.CONTACT_LABELS), name="crm_contact_label_valid"
            ),
            models.CheckConstraint(
                condition=Q(verification_method__in=v.VERIFICATION_METHODS),
                name="crm_contact_verif_method_valid",
            ),
            models.CheckConstraint(
                condition=(Q(verified_at__isnull=True) & Q(verification_method=""))
                | (Q(verified_at__isnull=False) & ~Q(verification_method="")),
                name="crm_contact_verification_pair",
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.RECORD_STATUSES), name="crm_contact_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.REMOVED) & Q(removed_at__isnull=False) & Q(is_primary=False))
                | (Q(status=v.ACTIVE) & Q(removed_at__isnull=True)),
                name="crm_contact_removed_consistent",
            ),
            # `source_system` → crm.source_system(code): FK added by crm.0006 (was a CHECK list).
            # A customer lists a number or address once (duplicate submissions are no-ops).
            models.UniqueConstraint(
                fields=["customer", "kind", "value"],
                condition=Q(status=v.ACTIVE),
                name="crm_contact_unique_active",
            ),
            # At most one primary phone and one primary e-mail per customer.
            models.UniqueConstraint(
                fields=["customer", "kind"],
                condition=Q(status=v.ACTIVE, is_primary=True),
                name="crm_contact_one_primary",
            ),
            # B036: one customer per active normalised phone number, across all customers. The
            # operations also serialise per number (advisory lock); this index is the final arbiter.
            models.UniqueConstraint(
                fields=["value"],
                condition=Q(kind=v.PHONE, status=v.ACTIVE),
                name="crm_contact_phone_unique",
            ),
        ]
        indexes = [
            # Caller identification and contact matching (hot path).
            models.Index(
                fields=["kind", "value"],
                condition=Q(status=v.ACTIVE),
                name="crm_contact_lookup_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} contact {self.pk}"


class Address(models.Model):
    """A customer's address book entry. Orders keep their own delivery snapshot (B035 §6)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="addresses")
    label = models.CharField(max_length=50, db_default="", blank=True)
    recipient_name = models.CharField(max_length=200, db_default="", blank=True)
    recipient_phone = models.CharField(max_length=16, db_default="", blank=True)
    country_code = models.CharField(max_length=2)
    region = models.CharField(max_length=100, db_default="", blank=True)  # governorate/state
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100, db_default="", blank=True)
    street_line1 = models.CharField(max_length=200)
    street_line2 = models.CharField(max_length=200, db_default="", blank=True)
    building = models.CharField(max_length=50, db_default="", blank=True)
    floor = models.CharField(max_length=20, db_default="", blank=True)
    apartment = models.CharField(max_length=20, db_default="", blank=True)
    postal_code = models.CharField(max_length=20, db_default="", blank=True)
    landmark = models.CharField(max_length=200, db_default="", blank=True)
    delivery_instructions = models.CharField(max_length=500, db_default="", blank=True)
    is_default = models.BooleanField(db_default=False)
    status = models.CharField(max_length=20, db_default=v.ACTIVE)
    removed_at = models.DateTimeField(null=True, blank=True)
    source_system = models.CharField(max_length=30)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("address")
        default_permissions = ()
        ordering = ("customer", "-is_default", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(country_code__regex=r"^[A-Z]{2}$"), name="crm_address_country_format"
            ),
            models.CheckConstraint(
                condition=~Q(city="") & ~Q(street_line1=""), name="crm_address_required_parts"
            ),
            models.CheckConstraint(
                condition=Q(recipient_phone="") | Q(recipient_phone__regex=E164_PATTERN),
                name="crm_address_recipient_phone",
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.RECORD_STATUSES), name="crm_address_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.REMOVED) & Q(removed_at__isnull=False) & Q(is_default=False))
                | (Q(status=v.ACTIVE) & Q(removed_at__isnull=True)),
                name="crm_address_removed_consistent",
            ),
            # `source_system` → crm.source_system(code): FK added by crm.0006 (was a CHECK list).
            models.UniqueConstraint(
                fields=["customer"],
                condition=Q(status=v.ACTIVE, is_default=True),
                name="crm_address_one_default",
            ),
        ]

    def __str__(self) -> str:
        return f"address {self.pk}"


class ExternalReference(models.Model):
    """Links a customer to an identity in another system (for example an e-commerce account).

    An active external identity points to exactly one customer (partial UNIQUE), which makes
    repeated or concurrent linking requests idempotent.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="external_references"
    )
    system = models.CharField(max_length=30)
    reference_type = models.CharField(max_length=30)
    external_id = models.CharField(max_length=200)
    status = models.CharField(max_length=20, db_default=v.ACTIVE)
    linked_at = models.DateTimeField(db_default=Now())
    unlinked_at = models.DateTimeField(null=True, blank=True)
    source_system = models.CharField(max_length=30)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("external_reference")
        default_permissions = ()
        ordering = ("customer", "system", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(system__regex=v.CODE_PATTERN) & Q(reference_type__regex=v.CODE_PATTERN),
                name="crm_extref_codes_format",
            ),
            models.CheckConstraint(
                condition=~Q(external_id="") & Q(external_id__regex=_TRIMMED),
                name="crm_extref_id_present",
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.LINK_STATUSES), name="crm_extref_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.UNLINKED) & Q(unlinked_at__isnull=False))
                | (Q(status=v.ACTIVE) & Q(unlinked_at__isnull=True)),
                name="crm_extref_unlink_consistent",
            ),
            # `source_system` → crm.source_system(code): FK added by crm.0006 (was a CHECK list).
            models.UniqueConstraint(
                fields=["system", "reference_type", "external_id"],
                condition=Q(status=v.ACTIVE),
                name="crm_extref_unique_active",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.system}/{self.reference_type} reference {self.pk}"


class IdempotencyRecord(models.Model):
    """Remembers the outcome of a keyed write request, so a retried request (network timeout,
    double submit) returns the original result instead of creating a duplicate."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    source_system = models.CharField(max_length=30)
    idempotency_key = models.CharField(max_length=100)
    operation = models.CharField(max_length=60)
    # SHA-256 (hex) of the canonical request: the same key with a different request is refused.
    request_hash = models.CharField(max_length=64)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    result_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("idempotency_record")
        default_permissions = ()
        constraints = [
            # `source_system` → crm.source_system(code): FK added by crm.0006 (was a CHECK list).
            models.CheckConstraint(
                condition=Q(idempotency_key__regex=v.IDEMPOTENCY_KEY_PATTERN),
                name="crm_idem_key_format",
            ),
            models.CheckConstraint(
                condition=Q(request_hash__regex=r"^[0-9a-f]{64}$"), name="crm_idem_hash_format"
            ),
            models.UniqueConstraint(
                fields=["source_system", "idempotency_key"], name="crm_idem_key_unique"
            ),
        ]
        indexes = [models.Index(fields=["created_at"], name="crm_idem_created_idx")]

    def __str__(self) -> str:
        return f"{self.operation} {self.pk}"


class CustomerEvent(models.Model):
    """Append-only audit history of every CRM change, written by database triggers.

    It stores which fields changed, never their values, so it holds no additional personal
    data. `db_role` is the PostgreSQL login that made the change (cannot be spoofed by callers);
    `actor_reference` is the caller's own, informational attribution.
    """

    id = models.BigAutoField(primary_key=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="events")
    entity = models.CharField(max_length=30)
    entity_id = models.UUIDField()
    action = models.CharField(max_length=20)
    operation = models.CharField(max_length=60, db_default="", blank=True)
    changed_fields = models.JSONField(db_default=models.Value([], models.JSONField()))
    source_system = models.CharField(max_length=30, db_default="", blank=True)
    db_role = models.CharField(max_length=63)
    actor_reference = models.CharField(max_length=200, db_default="", blank=True)
    request_id = models.CharField(max_length=100, db_default="", blank=True)
    occurred_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("customer_event")
        default_permissions = ()
        ordering = ("customer", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(entity__in=v.AUDITED_ENTITIES), name="crm_event_entity_valid"
            ),
            models.CheckConstraint(
                condition=Q(action__in=v.AUDIT_ACTIONS), name="crm_event_action_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "occurred_at"], name="crm_event_cust_occ_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.entity} {self.action} ({self.customer_id})"


class LifecycleTransition(models.Model):
    """Append-only history of commercial lifecycle changes (conversion history, B036).

    Written only by a database trigger when `crm.customer.lifecycle_stage` is set (on creation and
    on every forward move), so the history cannot diverge from the stage. Unlike the audit trail it
    records the values (stages are not personal data), the reason code and, for purchase stages in
    the future, an opaque reference to the confirming order-system evidence.
    """

    id = models.BigAutoField(primary_key=True)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="lifecycle_transitions"
    )
    from_stage = models.CharField(max_length=20, db_default="", blank=True)  # "" on creation
    to_stage = models.CharField(max_length=20)
    reason = models.CharField(max_length=30)
    evidence_reference = models.CharField(max_length=200, db_default="", blank=True)
    source_system = models.CharField(max_length=30, db_default="", blank=True)
    db_role = models.CharField(max_length=63)
    actor_reference = models.CharField(max_length=200, db_default="", blank=True)
    request_id = models.CharField(max_length=100, db_default="", blank=True)
    occurred_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("lifecycle_transition")
        default_permissions = ()
        ordering = ("customer", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(from_stage__in=("", *v.LIFECYCLE_STAGES)),
                name="crm_lifecycle_from_valid",
            ),
            models.CheckConstraint(
                condition=Q(to_stage__in=v.LIFECYCLE_STAGES), name="crm_lifecycle_to_valid"
            ),
            models.CheckConstraint(
                condition=~Q(from_stage=F("to_stage")), name="crm_lifecycle_changes_stage"
            ),
            models.CheckConstraint(
                condition=Q(reason__regex=v.CODE_PATTERN), name="crm_lifecycle_reason_format"
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "occurred_at"], name="crm_lifecycle_cust_occ_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.from_stage or '-'} → {self.to_stage} ({self.customer_id})"


# --- Contract 2.2.0 (crm.0006; B040 / T028, approved 2026-12-15) ------------------------------
# Multi-channel registry, identity review and the Master Product Catalogue. Staff decisions are
# attributed with opaque references (`*_reference`), never with foreign keys to Engagement Center
# tables: the shared schema stays self-contained (T022).


class SourceSystem(models.Model):
    """Registry of every source of CRM data. `kind='sales_channel'` rows are the sales channels
    (Kent WNL, Kent Fine Touch) listed by the Global Channel Selector. Every `source_system`
    column in `crm` references this table, so a new channel is a data row, not a schema change.
    """

    code = models.CharField(max_length=30, primary_key=True)
    kind = models.CharField(max_length=20)
    name_ar = models.CharField(max_length=100)
    name_en = models.CharField(max_length=100)
    is_active = models.BooleanField(db_default=True)
    sort_order = models.SmallIntegerField(db_default=100)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("source_system")
        default_permissions = ()
        ordering = ("sort_order", "code")
        constraints = [
            models.CheckConstraint(
                condition=Q(code__regex=v.CODE_PATTERN), name="crm_src_code_format"
            ),
            models.CheckConstraint(condition=Q(kind__in=v.SOURCE_KINDS), name="crm_src_kind_valid"),
            models.CheckConstraint(
                condition=~Q(name_ar="") & ~Q(name_en=""), name="crm_src_names_present"
            ),
        ]

    def __str__(self) -> str:
        return self.code


class IdentityReview(models.Model):
    """A channel identity the resolver could not link with certainty (D3). Staff resolve it by
    linking an existing customer, creating one, or dismissing it; never merged automatically.
    `candidates` holds CRM customer UUIDs only; `evidence` holds signal names, never values."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    source_system = models.ForeignKey(
        SourceSystem, on_delete=models.PROTECT, db_column="source_system", related_name="+"
    )
    reference_type = models.CharField(max_length=30)
    external_id = models.CharField(max_length=200)
    reason = models.CharField(max_length=40)
    candidates = models.JSONField(db_default=models.Value([], models.JSONField()))
    evidence = models.JSONField(db_default=models.Value({}, models.JSONField()))
    status = models.CharField(max_length=20, db_default=v.REVIEW_OPEN)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    resolved_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("identity_review")
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(reference_type__in=v.REVIEW_REFERENCE_TYPES),
                name="crm_review_reftype_valid",
            ),
            models.CheckConstraint(
                condition=Q(reason__in=v.REVIEW_REASONS), name="crm_review_reason_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.REVIEW_STATUSES), name="crm_review_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(external_id="") & Q(external_id__regex=_TRIMMED),
                name="crm_review_extid_present",
            ),
            models.CheckConstraint(
                condition=(Q(status=v.REVIEW_OPEN) & Q(resolved_at__isnull=True))
                | (~Q(status=v.REVIEW_OPEN) & Q(resolved_at__isnull=False)),
                name="crm_review_resolution_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=("linked", "created")) | Q(customer__isnull=False),
                name="crm_review_resolved_has_customer",
            ),
            # One open review per channel identity: re-running the resolver is a no-op.
            models.UniqueConstraint(
                fields=["source_system", "reference_type", "external_id"],
                condition=Q(status=v.REVIEW_OPEN),
                name="crm_review_one_open",
            ),
        ]

    def __str__(self) -> str:
        return f"identity review {self.pk}"


class MasterProduct(models.Model):
    """One product of the Master Product Catalogue. `proposed` until staff confirm a channel
    link; channel prices, availability and set configurations stay on the channel listings."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    kind = models.CharField(max_length=10, db_default="item")
    name_ar = models.CharField(max_length=300, db_default="", blank=True)
    name_en = models.CharField(max_length=300, db_default="", blank=True)
    # Shared Fine Touch product code (D15): optional; unique when present.
    product_code = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    status = models.CharField(max_length=20, db_default=v.MASTER_PROPOSED)
    notes = models.CharField(max_length=1000, db_default="", blank=True)
    created_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("master_product")
        default_permissions = ()
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=v.MASTER_KINDS), name="crm_mp_kind_valid"),
            models.CheckConstraint(
                condition=Q(status__in=v.MASTER_STATUSES), name="crm_mp_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(name_ar="") | ~Q(name_en=""), name="crm_mp_name_present"
            ),
            models.CheckConstraint(
                condition=Q(product_code__isnull=True)
                | Q(product_code__regex=v.PRODUCT_CODE_PATTERN),
                name="crm_mp_code_format",
            ),
            models.UniqueConstraint(
                fields=["product_code"],
                condition=Q(product_code__isnull=False),
                name="crm_mp_code_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"master product {self.pk}"


class ChannelProductLink(models.Model):
    """Verified equivalence between a channel listing (product, optionally a variant) and a
    master product. The matcher only writes `suggested`; staff confirm or reject. Matching never
    blocks import or synchronisation, and a listing without a confirmed link stays visible."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    master_product = models.ForeignKey(
        MasterProduct, on_delete=models.PROTECT, related_name="channel_links"
    )
    channel = models.ForeignKey(
        SourceSystem, on_delete=models.PROTECT, db_column="channel_code", related_name="+"
    )
    source_product_pk = models.CharField(max_length=200)
    source_variant_pk = models.CharField(max_length=200, db_default="", blank=True)
    link_status = models.CharField(max_length=20, db_default=v.LINK_SUGGESTED)
    # e.g. "Kent WNL set has 12 pieces, Kent Fine Touch variant 14": never harmonised.
    configuration_note = models.CharField(max_length=500, db_default="", blank=True)
    match_score = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    match_evidence = models.JSONField(db_default=models.Value({}, models.JSONField()))
    decided_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("channel_product_link")
        default_permissions = ()
        ordering = ("channel", "source_product_pk", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(link_status__in=v.PRODUCT_LINK_STATUSES),
                name="crm_cpl_status_valid",
            ),
            models.CheckConstraint(
                condition=~Q(source_product_pk="") & Q(source_product_pk__regex=_TRIMMED),
                name="crm_cpl_product_present",
            ),
            models.CheckConstraint(
                condition=(Q(link_status=v.LINK_SUGGESTED) & Q(decided_at__isnull=True))
                | (~Q(link_status=v.LINK_SUGGESTED) & Q(decided_at__isnull=False)),
                name="crm_cpl_decision_consistent",
            ),
            models.CheckConstraint(
                condition=Q(match_score__isnull=True)
                | (Q(match_score__gte=0) & Q(match_score__lte=1)),
                name="crm_cpl_score_range",
            ),
            # A listing has at most one confirmed master product.
            models.UniqueConstraint(
                fields=["channel", "source_product_pk", "source_variant_pk"],
                condition=Q(link_status=v.LINK_CONFIRMED),
                name="crm_cpl_one_confirmed",
            ),
            # The matcher cannot suggest the same pair twice while it is pending or confirmed.
            models.UniqueConstraint(
                fields=["master_product", "channel", "source_product_pk", "source_variant_pk"],
                condition=Q(link_status__in=(v.LINK_SUGGESTED, v.LINK_CONFIRMED)),
                name="crm_cpl_pair_unique_live",
            ),
        ]
        indexes = [
            models.Index(fields=["channel", "source_product_pk"], name="crm_cpl_listing_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel_id} product link {self.pk}"


class ChannelStatusMap(models.Model):
    """Unified order and payment statuses (D6), mapped by data per source system. The original
    status is always kept beside the unified value; an unmapped value reports as `unknown`.
    `counts_as_confirmed_sale` (order domain, D12): NULL = not decided, reported separately."""

    id = models.BigAutoField(primary_key=True)
    source_system = models.ForeignKey(
        SourceSystem, on_delete=models.PROTECT, db_column="source_system", related_name="+"
    )
    domain = models.CharField(max_length=10)
    source_value = models.CharField(max_length=60)
    unified_value = models.CharField(max_length=20)
    counts_as_confirmed_sale = models.BooleanField(null=True, blank=True)
    note = models.CharField(max_length=300, db_default="", blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("channel_status_map")
        default_permissions = ()
        ordering = ("source_system", "domain", "source_value")
        constraints = [
            models.CheckConstraint(
                condition=Q(domain__in=v.STATUS_DOMAINS), name="crm_csm_domain_valid"
            ),
            models.CheckConstraint(
                condition=(
                    Q(domain=v.STATUS_DOMAIN_ORDER) & Q(unified_value__in=v.UNIFIED_ORDER_STATUSES)
                )
                | (
                    Q(domain=v.STATUS_DOMAIN_PAYMENT)
                    & Q(unified_value__in=v.UNIFIED_PAYMENT_STATUSES)
                    & Q(counts_as_confirmed_sale__isnull=True)
                ),
                name="crm_csm_unified_valid",
            ),
            # Lower-case, trimmed source values: the views compare lower(source status).
            models.CheckConstraint(
                condition=Q(source_value__regex=r"^[a-z0-9][a-z0-9_ -]{0,59}$"),
                name="crm_csm_source_value_format",
            ),
            models.UniqueConstraint(
                fields=["source_system", "domain", "source_value"], name="crm_csm_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source_system_id}/{self.domain}: {self.source_value} → {self.unified_value}"


class ConfirmedTestRecord(models.Model):
    """A channel record staff confirmed as a test (D7): excluded from business reporting by the
    unified views (`is_test`), never deleted. Withdrawing a mark keeps its history."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    channel = models.ForeignKey(
        SourceSystem, on_delete=models.PROTECT, db_column="channel_code", related_name="+"
    )
    entity = models.CharField(max_length=30)
    source_pk = models.CharField(max_length=200)
    status = models.CharField(max_length=20, db_default=v.TEST_MARK_ACTIVE)
    reason = models.CharField(max_length=300, db_default="", blank=True)
    marked_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("confirmed_test_record")
        default_permissions = ()
        ordering = ("channel", "entity", "source_pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(entity__in=v.TEST_RECORD_ENTITIES), name="crm_test_entity_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.TEST_MARK_STATUSES), name="crm_test_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.TEST_MARK_ACTIVE) & Q(withdrawn_at__isnull=True))
                | (Q(status=v.TEST_MARK_WITHDRAWN) & Q(withdrawn_at__isnull=False)),
                name="crm_test_withdrawn_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(source_pk="") & Q(source_pk__regex=_TRIMMED),
                name="crm_test_pk_present",
            ),
            models.UniqueConstraint(
                fields=["channel", "entity", "source_pk"],
                condition=Q(status=v.TEST_MARK_ACTIVE),
                name="crm_test_one_active",
            ),
        ]

    def __str__(self) -> str:
        return f"test mark {self.pk}"


# --- Contract 2.6.0 (crm.0010; B042 / T030, owner prompt 2026-12-28) --------------------------


class CustomerMerge(models.Model):
    """Append-only record of one customer merge (B042 §5).

    Written only by `crm.merge_customers` in the same transaction as the merge itself. The merged
    customer (`source_customer`) is never deleted: it keeps its row (status `merged`,
    `merged_into` = the surviving customer) and every record that refers to it. Its contact
    points, addresses and external references are copied to the surviving customer and retired on
    the merged one, so both histories stay intact. Snapshots hold identifiers, stages, versions
    and counts only, never contact values; `moved` also lists the identifier pairs (original →
    copy) needed to reverse the merge exactly. A customer is merged at most once at a time (a
    reversed merge allows a later, separate merge); the row can never be changed or deleted
    (database trigger).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    source_customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="merge_records"
    )
    target_customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, related_name="merges_received"
    )
    reason = models.CharField(max_length=v.MERGE_REASON_MAX)
    source_snapshot = models.JSONField(db_default=models.Value({}, models.JSONField()))
    target_snapshot = models.JSONField(db_default=models.Value({}, models.JSONField()))
    moved = models.JSONField(db_default=models.Value({}, models.JSONField()))
    related = models.JSONField(db_default=models.Value({}, models.JSONField()))
    db_role = models.CharField(max_length=63)
    actor_reference = models.CharField(max_length=200, db_default="", blank=True)
    request_id = models.CharField(max_length=100, db_default="", blank=True)
    merged_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("customer_merge")
        default_permissions = ()
        ordering = ("-merged_at",)
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_customer=F("target_customer")),
                name="crm_merge_distinct_customers",
            ),
            models.CheckConstraint(
                condition=~Q(reason="") & Q(reason__regex=_TRIMMED),
                name="crm_merge_reason_present",
            ),
        ]
        indexes = [
            models.Index(fields=["target_customer", "merged_at"], name="crm_merge_target_idx"),
            models.Index(fields=["source_customer", "merged_at"], name="crm_merge_source_idx"),
        ]

    def __str__(self) -> str:
        return f"merge {self.source_customer_id} → {self.target_customer_id}"


class CustomerMergeReversal(models.Model):
    """Append-only record of the controlled reversal of one incorrect merge (final B042 owner
    decision, 2026-12-28). Written only by `crm.unmerge_customers`, in the same transaction as the
    reversal: the merged customer is active again, the copies the merge created are retired on
    the survivor and added back to it, and `restored` counts what was restored and what could not
    be (copies removed by staff after the merge). The merge row itself is never changed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, db_default=UUIDV7, editable=False)
    merge = models.OneToOneField(CustomerMerge, on_delete=models.PROTECT, related_name="reversal")
    reason = models.CharField(max_length=v.MERGE_REASON_MAX)
    restored = models.JSONField(db_default=models.Value({}, models.JSONField()))
    db_role = models.CharField(max_length=63)
    actor_reference = models.CharField(max_length=200, db_default="", blank=True)
    request_id = models.CharField(max_length=100, db_default="", blank=True)
    reversed_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = crm_table("customer_merge_reversal")
        default_permissions = ()
        ordering = ("-reversed_at",)
        constraints = [
            models.CheckConstraint(
                condition=~Q(reason="") & Q(reason__regex=_TRIMMED),
                name="crm_unmerge_reason_present",
            ),
        ]

    def __str__(self) -> str:
        return f"reversal of merge {self.merge_id}"
