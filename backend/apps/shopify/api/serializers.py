"""Input shapes of the Shopify API (T008 envelope). Business validation stays in the services."""

from rest_framework import serializers

from apps.shopify import vocabulary as v


class StoreCreate(serializers.Serializer):
    ref = serializers.CharField(max_length=20)
    shop_domain = serializers.CharField(max_length=120)
    name_ar = serializers.CharField(max_length=120)
    name_en = serializers.CharField(max_length=120)
    currency = serializers.CharField(max_length=3, default="EGP")
    credential_ref = serializers.CharField(max_length=40)


class StoreUpdate(serializers.Serializer):
    name_ar = serializers.CharField(max_length=120, required=False)
    name_en = serializers.CharField(max_length=120, required=False)
    currency = serializers.CharField(max_length=3, required=False)
    credential_ref = serializers.CharField(max_length=40, required=False)


class Switches(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=(v.STORE_DISABLED, v.STORE_ACTIVE, v.STORE_PAUSED), required=False
    )
    webhooks_enabled = serializers.BooleanField(required=False)
    sync_enabled = serializers.BooleanField(required=False)


class SyncRequest(serializers.Serializer):
    kind = serializers.ChoiceField(choices=v.RUN_KINDS)


class EventQuery(serializers.Serializer):
    store = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=v.EVENT_STATES, required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)


class PrivacyQuery(serializers.Serializer):
    status = serializers.ChoiceField(choices=v.PRIVACY_STATES, required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)


class CheckoutQuery(serializers.Serializer):
    # Data source of the unified workspace: the Global Channel Selector's values (validated
    # against the active channels by the view); only Shopify provides abandoned checkouts.
    source = serializers.CharField(max_length=60, required=False, allow_blank=True)
    store = serializers.RegexField(v.STORE_REF_PATTERN, required=False)
    state = serializers.ChoiceField(
        choices=(v.CHECKOUT_ABANDONED, v.CHECKOUT_RECOVERED), required=False
    )
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)


class FollowUp(serializers.Serializer):
    owner_id = serializers.UUIDField()
    # Optional (revision 2027-01-01): schedule the follow-up for an employee who handles calls.
    # Without it the original behaviour applies (an opportunity only).
    due_at = serializers.DateTimeField(required=False)
    # The responsible employee the screen showed, to reassign an existing follow-up.
    expected_owner_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(
        max_length=500, required=False, default="", allow_blank=True, trim_whitespace=True
    )


class ReportQuery(serializers.Serializer):
    store = serializers.RegexField(v.STORE_REF_PATTERN, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if (
            attrs.get("date_from")
            and attrs.get("date_to")
            and attrs["date_from"] > attrs["date_to"]
        ):
            raise serializers.ValidationError({"date_to": ["before_start"]})
        return attrs


class IdentityChangeQuery(serializers.Serializer):
    store = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=v.CHANGE_STATES, required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)


class IdentityChangeReview(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=v.CHANGE_OUTCOMES)


# --- historical data of closed stores (read-only) ---------------------------------------------
class HistoryQuery(ReportQuery):
    q = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)


class HistoryOrderQuery(HistoryQuery):
    financial_class = serializers.ChoiceField(
        choices=("confirmed", "open", "cancelled", "returned", "not_paid", "unclassified"),
        required=False,
    )
    payment_status = serializers.CharField(max_length=30, required=False)
    fulfilment_status = serializers.ChoiceField(
        choices=("fulfilled", "partial", "unfulfilled"), required=False
    )
    recognised = serializers.BooleanField(required=False, allow_null=True, default=None)


class HistoryCustomerQuery(HistoryQuery):
    linked = serializers.BooleanField(required=False, allow_null=True, default=None)


class HistoryProductQuery(HistoryQuery):
    status = serializers.ChoiceField(
        choices=("active", "draft", "archived", "unlisted"), required=False
    )


class HistoryTransactionQuery(HistoryQuery):
    kind = serializers.ChoiceField(choices=("sale", "capture", "refund", "void"), required=False)
    status = serializers.ChoiceField(
        choices=("success", "pending", "failure", "error"), required=False
    )
