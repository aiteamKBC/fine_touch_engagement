"""Input validation for the business CRM API (the backend is authoritative, T003)."""

from rest_framework import serializers

from apps.business import channel_accounts, exports, finance, financial_actions, selectors
from apps.crm import vocabulary as cv


class ListQuery(serializers.Serializer):
    channel = serializers.CharField(required=False, allow_blank=True, default="")
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)
    q = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")
    sort = serializers.CharField(required=False, allow_blank=True, max_length=30, default="")
    # Customer 360: one customer's records (payments, quotation requests, opportunities).
    customer = serializers.UUIDField(required=False, allow_null=True, default=None)
    # Source scope (all, historical, channels = every website). The channel selector may also
    # send the scopes as channel values `websites` and `historical` (owner decision 2026-12-18).
    source = serializers.ChoiceField(
        choices=(selectors.SOURCE_ALL, selectors.SOURCE_HISTORICAL, selectors.SOURCE_CHANNELS),
        required=False,
        default=selectors.SOURCE_ALL,
    )

    def validate_channel(self, value):
        return selectors.validate_channel(value)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        channel = attrs.get("channel")
        if channel == selectors.WEBSITES_SCOPE:
            attrs["channel"] = None
            attrs["source"] = selectors.SOURCE_CHANNELS
        elif channel == selectors.HISTORICAL_SCOPE:
            attrs["source"] = selectors.SOURCE_HISTORICAL
        elif channel:
            attrs["source"] = selectors.SOURCE_ALL  # a channel already excludes the history
        return attrs


class TimelineQuery(ListQuery):
    entry_type = serializers.ChoiceField(
        choices=selectors.TIMELINE_ENTRY_TYPES, required=False, allow_blank=True
    )


class SalesQuery(ListQuery):
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)
    order_status = serializers.ChoiceField(
        choices=cv.UNIFIED_ORDER_STATUSES, required=False, allow_blank=True
    )
    payment_status = serializers.ChoiceField(
        choices=cv.UNIFIED_PAYMENT_STATUSES, required=False, allow_blank=True
    )
    financial_class = serializers.ChoiceField(
        choices=finance.FINANCIAL_CLASSES, required=False, allow_blank=True
    )
    include_test = serializers.BooleanField(required=False, default=False)
    group = serializers.ChoiceField(
        choices=("day", "week", "month", "year"), required=False, default="month"
    )
    kind = serializers.ChoiceField(choices=("payment", "refund"), required=False, allow_blank=True)
    # Dashboard drill-down filters (API_CONTRACTS §6.2): each lists exactly a figure's records.
    financial_classes = serializers.CharField(
        required=False, allow_blank=True, max_length=200, default=""
    )
    orders_only = serializers.BooleanField(required=False, default=False)
    undated = serializers.BooleanField(required=False, default=False)
    receivable = serializers.ChoiceField(
        choices=("due", "due_or_unverified"), required=False, allow_blank=True
    )
    suspected_test = serializers.BooleanField(required=False, allow_null=True, default=None)
    qualifying_only = serializers.BooleanField(required=False, default=False)
    product_ref = serializers.CharField(
        required=False, allow_blank=True, max_length=200, default=""
    )
    basis = serializers.ChoiceField(
        choices=selectors.PAYMENT_BASES, required=False, allow_blank=True
    )
    collection = serializers.ChoiceField(
        choices=(
            "completed_collected",
            "refund_review",
            "staff_verified",
            "partially_verified",
            "staff_verified_orders",
            "verified_not_recorded",
        ),
        required=False,
        allow_blank=True,
    )
    open_only = serializers.BooleanField(required=False, default=False)
    # Product 360: one channel product (orders with a line of it, its buyers, its quotations).
    product = serializers.RegexField(
        r"^[a-z_]+:[A-Za-z0-9_:.\-]{1,200}$", required=False, allow_blank=True, default=""
    )
    # True: orders linked to a CRM customer; False: purchaser not identified.
    identified = serializers.BooleanField(required=False, allow_null=True, default=None)
    # Website orders flagged for review (removed source records; selectors.source_review_sql).
    source_review = serializers.BooleanField(required=False, default=False)
    # Report drill-down by payment method (the report's key; `unknown` when none is recorded).
    payment_method = serializers.RegexField(
        r"^[a-z0-9_ -]{1,40}$", required=False, allow_blank=True, default=""
    )

    def validate_financial_classes(self, value):
        classes = [c.strip() for c in (value or "").split(",") if c.strip()]
        if any(c not in finance.FINANCIAL_CLASSES for c in classes):
            raise serializers.ValidationError("invalid_choice")
        return classes

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if (
            attrs.get("date_from")
            and attrs.get("date_to")
            and attrs["date_from"] > attrs["date_to"]
        ):
            raise serializers.ValidationError({"date_to": ["date_range_invalid"]})
        return attrs


class ExportOptions(serializers.Serializer):
    """File format and language of an export (2026-12-18). `format` is avoided: DRF reserves it
    for content negotiation."""

    export_format = serializers.ChoiceField(choices=exports.FORMATS, required=False, default="xlsx")
    lang = serializers.ChoiceField(
        choices=exports.LANGUAGES, required=False, allow_blank=True, default=""
    )


class SalesExportQuery(SalesQuery, ExportOptions):
    pass


class BuyersQuery(SalesQuery):
    min_purchases = serializers.IntegerField(required=False, min_value=1, max_value=2, default=1)


class CustomerQuery(ListQuery):
    stage = serializers.ChoiceField(choices=cv.LIFECYCLE_STAGES, required=False, allow_blank=True)
    account_status = serializers.ChoiceField(
        choices=channel_accounts.ACCOUNT_STATUSES, required=False, allow_blank=True
    )
    status = serializers.ChoiceField(
        choices=(cv.ACTIVE, cv.ARCHIVED), required=False, default=cv.ACTIVE
    )


class CustomerExportQuery(CustomerQuery, ExportOptions):
    pass


class ProductQuery(ListQuery):
    status = serializers.ChoiceField(
        choices=("active", "hidden", "deleted", "all"), required=False, default="active"
    )
    product_type = serializers.CharField(
        required=False, allow_blank=True, max_length=100, default=""
    )
    is_set = serializers.BooleanField(required=False, allow_null=True, default=None)
    availability = serializers.ChoiceField(
        choices=("in_stock", "out_of_stock", "not_tracked"), required=False, allow_blank=True
    )
    linked = serializers.BooleanField(required=False, allow_null=True, default=None)
    # Exact master-product filter (B044): listings linked to this master product.
    master = serializers.UUIDField(required=False, allow_null=True, default=None)


class CustomerCreate(serializers.Serializer):
    idempotency_key = serializers.RegexField(r"^[A-Za-z0-9._:-]{8,100}$")
    customer_type = serializers.ChoiceField(choices=cv.CUSTOMER_TYPES, default=cv.INDIVIDUAL)
    full_name = serializers.CharField(max_length=200, allow_blank=True, default="")
    organization_name = serializers.CharField(max_length=200, allow_blank=True, default="")
    preferred_language = serializers.ChoiceField(choices=("", "ar", "en"), default="")
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False, default="")
    email = serializers.CharField(max_length=254, allow_blank=True, required=False, default="")


class CustomerUpdate(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    customer_type = serializers.ChoiceField(choices=cv.CUSTOMER_TYPES, required=False)
    full_name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    organization_name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    preferred_language = serializers.ChoiceField(choices=("", "ar", "en"), required=False)


class ContactCreate(serializers.Serializer):
    kind = serializers.ChoiceField(choices=(cv.PHONE, cv.EMAIL))
    value = serializers.CharField(max_length=254)
    make_primary = serializers.BooleanField(default=False)


class LifecycleChange(serializers.Serializer):
    """Archive or restore (2026-12-18): the version the screen showed and a required reason
    (an empty reason is refused by the service with `reason_required`)."""

    expected_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(
        max_length=500, required=False, default="", allow_blank=True, trim_whitespace=True
    )


class NoteCreate(serializers.Serializer):
    body = serializers.CharField(
        max_length=2000, required=False, default="", allow_blank=True, trim_whitespace=True
    )
    request_key = serializers.UUIDField(required=False, allow_null=True, default=None)


class NoteWithdraw(serializers.Serializer):
    reason = serializers.CharField(
        max_length=500, required=False, default="", allow_blank=True, trim_whitespace=True
    )


class WebsiteAccountRequest(serializers.Serializer):
    """CRM → website customer request (D2): an account invitation or the approved contact
    fields for a linked account."""

    channel = serializers.CharField(max_length=30)
    action = serializers.ChoiceField(choices=("invite", "update"))


class ReviewLink(serializers.Serializer):
    customer_id = serializers.UUIDField()


class ReviewDismiss(serializers.Serializer):
    mark_test = serializers.BooleanField(default=False)
    # Why the identity is not linked (required, 2026-12-18); kept in the audit trail.
    reason = serializers.CharField(
        max_length=500, required=False, default="", allow_blank=True, trim_whitespace=True
    )


class Decision(serializers.Serializer):
    confirm = serializers.BooleanField()


class MergePreviewQuery(serializers.Serializer):
    """Customer merge preview (B042 §5): the customer kept is the one in the address."""

    merge = serializers.UUIDField()


class MergeRequest(serializers.Serializer):
    merge = serializers.UUIDField()
    merge_version = serializers.IntegerField(min_value=1)
    keep_version = serializers.IntegerField(min_value=1)
    # Mandatory, 10-500 characters (validated by the service and the database operation).
    reason = serializers.CharField(max_length=500, allow_blank=True, trim_whitespace=True)


class MergeReversalRequest(serializers.Serializer):
    """Reversal of an incorrect merge (final B042 owner decision): the versions shown in the
    reversal preview and a reason (10-500 characters, validated by the service)."""

    source_version = serializers.IntegerField(min_value=1)
    target_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500, allow_blank=True, trim_whitespace=True)


class UatRecord(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("sale", "quote_request", "customer"))
    key = serializers.CharField(max_length=200)


class UatCleanupPreview(serializers.Serializer):
    records = UatRecord(many=True, allow_empty=False, max_length=500)


class UatCleanupRequest(UatCleanupPreview):
    reason = serializers.CharField(max_length=500, allow_blank=True, trim_whitespace=True)
    confirmation_token = serializers.CharField(max_length=128)


class UatRestoreRequest(serializers.Serializer):
    reason = serializers.CharField(max_length=500, allow_blank=True, trim_whitespace=True)


class TestMark(serializers.Serializer):
    channel = serializers.ChoiceField(choices=cv.SALES_CHANNELS)
    entity = serializers.ChoiceField(choices=cv.TEST_RECORD_ENTITIES)
    source_pk = serializers.CharField(max_length=200)
    reason = serializers.CharField(max_length=300, allow_blank=True, default="")


class NewMaster(serializers.Serializer):
    kind = serializers.ChoiceField(choices=cv.MASTER_KINDS, default="item")
    name_ar = serializers.CharField(max_length=300, allow_blank=True, default="")
    name_en = serializers.CharField(max_length=300, allow_blank=True, default="")
    product_code = serializers.RegexField(cv.PRODUCT_CODE_PATTERN, required=False, allow_blank=True)


class LinkToMaster(serializers.Serializer):
    master_product_id = serializers.UUIDField()


class FinancialAction(serializers.Serializer):
    """A staff collection or manual refund confirmation (API_CONTRACTS §6.3). The employee is the
    authenticated user, never a field."""

    idempotency_key = serializers.RegexField(r"^[A-Za-z0-9._:-]{8,100}$")
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    occurred_on = serializers.DateField()
    method = serializers.ChoiceField(
        choices=sorted(
            set(financial_actions.COLLECTION_METHODS) | set(financial_actions.REFUND_METHODS)
        )
    )
    reference = serializers.CharField(max_length=200, allow_blank=True, required=False, default="")
    note = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")


class HistoricalCorrection(serializers.Serializer):
    """Completion or correction of a historical sale (owner decision 2026-12-18, section 7).
    `changes` and `expected` map field names to values (null = unknown); the employee is the
    authenticated user, never a field. Values are validated by the service."""

    changes = serializers.DictField(child=serializers.JSONField(allow_null=True), allow_empty=False)
    expected = serializers.DictField(child=serializers.JSONField(allow_null=True))
    reason = serializers.CharField(max_length=500)
    evidence_reference = serializers.CharField(
        max_length=200, allow_blank=True, required=False, default=""
    )

    def validate_changes(self, value):
        from apps.sales_history import vocabulary as hv

        unknown = [k for k in value if k not in hv.CORRECTABLE_FIELDS]
        if unknown:
            raise serializers.ValidationError("field_not_correctable")
        if any(isinstance(v, (dict, list)) for v in value.values()):
            raise serializers.ValidationError("invalid_value")
        return value


class CollectionVerificationInput(serializers.Serializer):
    """A staff cash collection confirmation (D-A; API_CONTRACTS §6.3a). The recording employee is
    the authenticated user, never a field; values are validated by the service."""

    request_key = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    collected_at = serializers.DateTimeField()
    collected_by_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    collector_name = serializers.CharField(
        max_length=200, allow_blank=True, required=False, default=""
    )
    reference = serializers.CharField(max_length=200, allow_blank=True)
    note = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")


class CollectionVerificationCreate(CollectionVerificationInput):
    # The staff-verified amount the screen showed: refused when another confirmation changed it.
    expected_verified_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True, default=None
    )


class CollectionVerificationCorrection(serializers.Serializer):
    reason = serializers.CharField(max_length=500, allow_blank=True)
    replacement = CollectionVerificationInput(required=False, allow_null=True, default=None)


class QuoteAssignment(serializers.Serializer):
    """Assign or reassign a quotation request (D-C). `expected_owner_id` is the owner the screen
    showed (null when it showed the request as awaiting assignment)."""

    owner_id = serializers.UUIDField()
    due_at = serializers.DateTimeField()
    expected_owner_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")
