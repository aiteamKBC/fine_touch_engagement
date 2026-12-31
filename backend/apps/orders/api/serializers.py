"""Input validation of the native sales API (shape only; business rules live in the services)."""

from rest_framework import serializers

from apps.leads import vocabulary as lv
from apps.orders import handover
from apps.orders import vocabulary as v
from apps.orders.selectors import DELIVERY_FILTERS, PAYMENT_STATES, VALIDITY_FILTERS

MONEY = {"max_digits": 12, "decimal_places": 2, "required": False, "allow_null": True}


class LineIn(serializers.Serializer):
    product_key = serializers.CharField(required=False, allow_blank=True, max_length=220)
    variant_key = serializers.CharField(required=False, allow_blank=True, max_length=220)
    title = serializers.CharField(required=False, allow_blank=True, max_length=v.TITLE_MAX)
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX
    )
    quantity = serializers.IntegerField(min_value=1, max_value=v.MAX_QUANTITY)
    unit_price = serializers.DecimalField(min_value=0, **MONEY)
    discount_amount = serializers.DecimalField(min_value=0, **MONEY)


class PricedIn(serializers.Serializer):
    lines = LineIn(many=True, required=False)
    discount_amount = serializers.DecimalField(min_value=0, **MONEY)
    delivery_charge = serializers.DecimalField(min_value=0, **MONEY)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=v.TEXT_MAX)
    sales_channel = serializers.ChoiceField(choices=v.SALES_CHANNELS, required=False)


class DocumentCreate(PricedIn):
    request_key = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    opportunity_id = serializers.UUIDField(required=False, allow_null=True)
    responsible_id = serializers.UUIDField(required=False, allow_null=True)
    sales_channel = serializers.ChoiceField(choices=v.SALES_CHANNELS)
    lines = LineIn(many=True)


class QuotationCreate(DocumentCreate):
    valid_until = serializers.DateField(required=False, allow_null=True)


class QuotationUpdate(PricedIn):
    """Lines are optional (CORE-06): an edit without lines keeps the saved lines and amounts."""

    expected_version = serializers.IntegerField(min_value=1)
    valid_until = serializers.DateField(required=False, allow_null=True)


class Transition(serializers.Serializer):
    status = serializers.CharField(max_length=30)
    expected_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX)


class ReservationTransition(Transition):
    reserved_until = serializers.DateTimeField(required=False, allow_null=True)


class Revise(PricedIn):
    request_key = serializers.UUIDField()
    expected_version = serializers.IntegerField(min_value=1)


class Convert(serializers.Serializer):
    request_key = serializers.UUIDField()
    expected_version = serializers.IntegerField(min_value=1)
    delivery_address = serializers.CharField(
        required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX
    )
    scheduled_delivery_date = serializers.DateField(required=False, allow_null=True)


class Reassign(serializers.Serializer):
    responsible_id = serializers.UUIDField()
    expected_version = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX)


class OrderCreate(DocumentCreate):
    delivery_address = serializers.CharField(
        required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX
    )
    scheduled_delivery_date = serializers.DateField(required=False, allow_null=True)


class OrderUpdate(PricedIn):
    expected_version = serializers.IntegerField(min_value=1)
    delivery_address = serializers.CharField(
        required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX
    )
    scheduled_delivery_date = serializers.DateField(required=False, allow_null=True)


class ReservationCreate(DocumentCreate):
    status = serializers.ChoiceField(
        choices=(v.R_INQUIRY, v.R_REQUESTED, v.R_CONFIRMED), required=False
    )
    reserved_until = serializers.DateTimeField(required=False, allow_null=True)
    quotation_id = serializers.UUIDField(required=False, allow_null=True)


class PaymentIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    method = serializers.ChoiceField(choices=v.PAYMENT_METHODS)
    received_at = serializers.DateTimeField(required=False, allow_null=True)
    reference = serializers.CharField(required=False, allow_blank=True, max_length=v.REFERENCE_MAX)
    note = serializers.CharField(required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX)


class VerifyIn(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX)


class VoidIn(serializers.Serializer):
    reason = serializers.CharField(max_length=v.SHORT_TEXT_MAX)
    replacement = PaymentIn(required=False, allow_null=True)


class RefundIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    method = serializers.ChoiceField(choices=v.PAYMENT_METHODS)
    reason = serializers.CharField(max_length=v.SHORT_TEXT_MAX)


class RefundTransition(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=(v.REFUND_INITIATED, v.REFUND_COMPLETED, v.REFUND_CANCELLED)
    )
    reference = serializers.CharField(required=False, allow_blank=True, max_length=v.REFERENCE_MAX)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX)


class CaseCreate(serializers.Serializer):
    request_key = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    order_id = serializers.UUIDField(required=False, allow_null=True)
    sale_key = serializers.CharField(required=False, allow_blank=True, max_length=220)
    category = serializers.ChoiceField(choices=v.CASE_CATEGORIES)
    priority = serializers.ChoiceField(choices=v.CASE_PRIORITIES, required=False)
    subject = serializers.CharField(max_length=v.TITLE_MAX)
    description = serializers.CharField(required=False, allow_blank=True, max_length=v.TEXT_MAX)
    owner_id = serializers.UUIDField(required=False, allow_null=True)
    due_at = serializers.DateTimeField(required=False, allow_null=True)


class CaseUpdate(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)
    priority = serializers.ChoiceField(choices=v.CASE_PRIORITIES, required=False)
    owner_id = serializers.UUIDField(required=False, allow_null=True)
    due_at = serializers.DateTimeField(required=False, allow_null=True)
    subject = serializers.CharField(required=False, max_length=v.TITLE_MAX)
    description = serializers.CharField(required=False, allow_blank=True, max_length=v.TEXT_MAX)


class CaseStatus(serializers.Serializer):
    status = serializers.ChoiceField(choices=v.CASE_STATUSES)
    expected_version = serializers.IntegerField(min_value=1)
    resolution = serializers.CharField(required=False, allow_blank=True, max_length=v.TEXT_MAX)
    note = serializers.CharField(required=False, allow_blank=True, max_length=v.TEXT_MAX)


class CaseNote(serializers.Serializer):
    body = serializers.CharField(max_length=v.TEXT_MAX)


class Pipeline(serializers.Serializer):
    expected_stage = serializers.ChoiceField(choices=lv.STAGES)
    stage = serializers.ChoiceField(choices=lv.STAGES, required=False)
    estimated_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True
    )
    clear_estimated_value = serializers.BooleanField(required=False, default=False)


class Lose(serializers.Serializer):
    reason = serializers.ChoiceField(choices=lv.LOST_REASONS)
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=lv.CLOSE_NOTE_MAX_LENGTH
    )


class Transfer(serializers.Serializer):
    from_user_id = serializers.UUIDField()
    to_user_id = serializers.UUIDField()
    kinds = serializers.ListField(
        child=serializers.ChoiceField(choices=handover.KINDS), required=False, allow_empty=True
    )
    reason = serializers.CharField(max_length=v.SHORT_TEXT_MAX)


class Profile(serializers.Serializer):
    acquisition_channel = serializers.ChoiceField(choices=("", *v.ACQUISITION_CHANNELS))
    acquisition_note = serializers.CharField(required=False, allow_blank=True, max_length=500)


class ListQuery(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)
    status = serializers.CharField(required=False, allow_blank=True, max_length=200)
    customer_id = serializers.UUIDField(required=False, allow_null=True)
    responsible_id = serializers.UUIDField(required=False, allow_null=True)
    mine = serializers.BooleanField(required=False, default=False)
    q = serializers.CharField(required=False, allow_blank=True, max_length=100)


class ValidityListQuery(ListQuery):
    # B044: display filter over the validity date (expiry rules unchanged).
    validity = serializers.ChoiceField(choices=VALIDITY_FILTERS, required=False, allow_null=True)


class OrderListQuery(ListQuery):
    awaiting_fulfilment = serializers.BooleanField(required=False, default=False)
    # B044: payment state kept apart from the order status, delivery filters and sorting.
    payment_state = serializers.ChoiceField(choices=PAYMENT_STATES, required=False, allow_null=True)
    delivery = serializers.ChoiceField(choices=DELIVERY_FILTERS, required=False, allow_null=True)
    sort = serializers.ChoiceField(choices=("delivery",), required=False, allow_null=True)


class PaymentQueueQuery(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)
    q = serializers.CharField(required=False, allow_blank=True, max_length=100)
    method = serializers.ChoiceField(choices=v.PAYMENT_METHODS, required=False, allow_null=True)
    recorded_by = serializers.UUIDField(required=False, allow_null=True)
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)


class RefundQueueQuery(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)
    q = serializers.CharField(required=False, allow_blank=True, max_length=100)
    status = serializers.ChoiceField(
        choices=(v.REFUND_REQUESTED, v.REFUND_INITIATED), required=False, allow_null=True
    )


class CaseListQuery(ListQuery):
    # One priority, or several separated by commas (B044: "high,urgent" matches the urgent-case
    # counts on My work and the dashboard).
    priority = serializers.CharField(required=False, allow_blank=True, max_length=60)
    overdue = serializers.BooleanField(required=False, default=False)

    def validate_priority(self, value):
        values = [part for part in (value or "").split(",") if part]
        unknown = [part for part in values if part not in v.CASE_PRIORITIES]
        if unknown:
            raise serializers.ValidationError("Unknown priority.")
        return ",".join(values) or None


class PeriodQuery(serializers.Serializer):
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)


# --- unified sales workspace (B043 / T031) --------------------------------------------------------
class WorkspaceConvertIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("quotation", "reservation"))
    id = serializers.UUIDField()
    expected_version = serializers.IntegerField(min_value=1)
    # Record the customer's acceptance of a sent quotation before converting it.
    record_acceptance = serializers.BooleanField(required=False, default=False)


class WorkspaceOutcomeIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    outcome = serializers.ChoiceField(choices=v.WORKSPACE_OUTCOMES)
    sales_channel = serializers.ChoiceField(choices=v.SALES_CHANNELS)
    direction = serializers.ChoiceField(choices=v.WORKSPACE_DIRECTIONS, required=False)
    notes = serializers.CharField(
        required=False, allow_blank=True, max_length=v.WORKSPACE_NOTES_MAX
    )
    acquisition_channel = serializers.ChoiceField(
        choices=("", *v.ACQUISITION_CHANNELS), required=False
    )
    opportunity_id = serializers.UUIDField(required=False, allow_null=True)
    responsible_id = serializers.UUIDField(required=False, allow_null=True)
    lines = LineIn(many=True, required=False)
    discount_amount = serializers.DecimalField(min_value=0, **MONEY)
    delivery_charge = serializers.DecimalField(min_value=0, **MONEY)
    follow_up_due_at = serializers.DateTimeField(required=False, allow_null=True)
    lost_reason = serializers.ChoiceField(choices=lv.LOST_REASONS, required=False)
    # Omnichannel (B045): link the created records to this conversation.
    conversation_id = serializers.UUIDField(required=False, allow_null=True)
    lost_note = serializers.CharField(
        required=False, allow_blank=True, max_length=lv.CLOSE_NOTE_MAX_LENGTH
    )
    valid_until = serializers.DateField(required=False, allow_null=True)
    reservation_status = serializers.ChoiceField(
        choices=(v.R_INQUIRY, v.R_REQUESTED, v.R_CONFIRMED), required=False
    )
    reserved_until = serializers.DateTimeField(required=False, allow_null=True)
    delivery_address = serializers.CharField(
        required=False, allow_blank=True, max_length=v.SHORT_TEXT_MAX
    )
    scheduled_delivery_date = serializers.DateField(required=False, allow_null=True)
    convert = WorkspaceConvertIn(required=False, allow_null=True)


class WorkspaceIdentifyQuery(serializers.Serializer):
    phone = serializers.CharField(max_length=40)
