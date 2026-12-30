"""Input shapes of the omnichannel API (validation only; services enforce the business rules)."""

import re
from datetime import timedelta

from rest_framework import serializers

from apps.leads import vocabulary as lv
from apps.messaging import vocabulary as v
from apps.orders import vocabulary as ov

_BARE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class ListQuery(serializers.Serializer):
    view = serializers.ChoiceField(choices=v.VIEWS, required=False, default="mine")
    status = serializers.ChoiceField(
        choices=("", *v.CONVERSATION_STATUSES), required=False, default=""
    )
    channel = serializers.ChoiceField(choices=("", *v.CHANNELS), required=False, default="")
    account = serializers.UUIDField(required=False, allow_null=True, default=None)
    q = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")
    awaiting = serializers.BooleanField(required=False, default=False)
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=v.PAGE_SIZE_MAX, default=25
    )


class TimelineQuery(serializers.Serializer):
    before = serializers.DateTimeField(required=False, allow_null=True, default=None)
    limit = serializers.IntegerField(
        required=False, min_value=1, max_value=v.TIMELINE_LIMIT_MAX, default=50
    )


class RangeQuery(serializers.Serializer):
    # Named date_from/date_to internally; the query parameters are `from` and `to`.
    date_from = serializers.DateTimeField(required=False, allow_null=True, default=None)
    date_to = serializers.DateTimeField(required=False, allow_null=True, default=None)
    channel = serializers.ChoiceField(choices=("", *v.CHANNELS), required=False, default="")

    def to_internal_value(self, data):
        mapped = {
            "date_from": data.get("from") or None,
            "date_to": data.get("to") or None,
            "channel": data.get("channel") or "",
        }
        value = super().to_internal_value(mapped)
        # A bare calendar date as the end means "up to and including that day" (validation
        # 2026-12-29: `to=<today>` became today's midnight and hid the whole day).
        raw_to = mapped["date_to"]
        if value.get("date_to") and isinstance(raw_to, str) and _BARE_DATE.fullmatch(raw_to):
            value["date_to"] = value["date_to"] + timedelta(days=1)
        return value


class SendIn(serializers.Serializer):
    request_key = serializers.CharField(max_length=64)
    mode = serializers.ChoiceField(choices=v.OUTBOUND_MODES)
    body = serializers.CharField(
        required=False, allow_blank=True, max_length=v.BODY_MAX, trim_whitespace=False
    )
    template_id = serializers.UUIDField(required=False, allow_null=True)
    template_params = serializers.ListField(
        child=serializers.CharField(max_length=1024, allow_blank=True),
        required=False,
        max_length=v.MAX_TEMPLATE_PARAMS,
    )
    reply_to_id = serializers.UUIDField(required=False, allow_null=True)


class NoteIn(serializers.Serializer):
    body = serializers.CharField(max_length=v.NOTE_MAX)


class AssignIn(serializers.Serializer):
    user_id = serializers.UUIDField(allow_null=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=v.REASON_MAX)
    version = serializers.IntegerField(min_value=1)


class TransferIn(serializers.Serializer):
    user_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=v.REASON_MAX)
    version = serializers.IntegerField(min_value=1)


class StatusIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=v.CONVERSATION_STATUSES)
    version = serializers.IntegerField(min_value=1)


class LinkCustomerIn(serializers.Serializer):
    customer_id = serializers.UUIDField()
    reason = serializers.CharField(required=False, allow_blank=True, max_length=v.REASON_MAX)
    version = serializers.IntegerField(min_value=1)


class CreateCustomerIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    full_name = serializers.CharField(max_length=200)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=40)
    email = serializers.CharField(required=False, allow_blank=True, max_length=254)


class LeadIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=lv.PROFILE_FOLLOW_UP_KINDS)
    interest_summary = serializers.CharField(
        required=False, allow_blank=True, max_length=lv.INTEREST_MAX_LENGTH
    )
    follow_up_due_at = serializers.DateTimeField(required=False, allow_null=True)


class CaseIn(serializers.Serializer):
    request_key = serializers.UUIDField()
    category = serializers.ChoiceField(choices=ov.CASE_CATEGORIES)
    priority = serializers.ChoiceField(choices=ov.CASE_PRIORITIES, required=False)
    subject = serializers.CharField(max_length=ov.TITLE_MAX)
    description = serializers.CharField(required=False, allow_blank=True, max_length=ov.TEXT_MAX)
    order_id = serializers.UUIDField(required=False, allow_null=True)


class ConsentIn(serializers.Serializer):
    purpose = serializers.ChoiceField(choices=v.CONSENT_PURPOSES)
    state = serializers.ChoiceField(choices=v.CONSENT_STATES)
    evidence = serializers.CharField(max_length=v.EVIDENCE_MAX)


class AssistIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=v.AI_KINDS)


class AccountCreateIn(serializers.Serializer):
    platform = serializers.ChoiceField(choices=v.PLATFORMS)
    external_id = serializers.CharField(max_length=64)
    business_account_id = serializers.CharField(required=False, allow_blank=True, max_length=64)
    display_name = serializers.CharField(max_length=200)
    status = serializers.ChoiceField(choices=v.ACCOUNT_STATES, required=False)
    receive_enabled = serializers.BooleanField(required=False)
    sending_enabled = serializers.BooleanField(required=False)
    credential_ref = serializers.RegexField(
        r"^[A-Za-z0-9_]{0,40}$", required=False, allow_blank=True, max_length=40
    )


class AccountUpdateIn(serializers.Serializer):
    display_name = serializers.CharField(required=False, max_length=200)
    status = serializers.ChoiceField(choices=v.ACCOUNT_STATES, required=False)
    receive_enabled = serializers.BooleanField(required=False)
    sending_enabled = serializers.BooleanField(required=False)
    credential_ref = serializers.RegexField(
        r"^[A-Za-z0-9_]{0,40}$", required=False, allow_blank=True, max_length=40
    )
    version = serializers.IntegerField(min_value=1)


class TemplateCreateIn(serializers.Serializer):
    channel_account_id = serializers.UUIDField()
    name = serializers.CharField(max_length=512)
    language = serializers.CharField(max_length=15)
    category = serializers.ChoiceField(choices=v.TEMPLATE_CATEGORIES)
    status = serializers.ChoiceField(choices=v.TEMPLATE_STATES, required=False)
    body_preview = serializers.CharField(
        required=False, allow_blank=True, max_length=v.TEMPLATE_PREVIEW_MAX
    )


class TemplateUpdateIn(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=512)
    language = serializers.CharField(required=False, max_length=15)
    category = serializers.ChoiceField(choices=v.TEMPLATE_CATEGORIES, required=False)
    status = serializers.ChoiceField(choices=v.TEMPLATE_STATES, required=False)
    body_preview = serializers.CharField(
        required=False, allow_blank=True, max_length=v.TEMPLATE_PREVIEW_MAX
    )
    version = serializers.IntegerField(min_value=1)


class EventListQuery(serializers.Serializer):
    status = serializers.ChoiceField(choices=("", *v.EVENT_STATES), required=False, default="")
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=v.PAGE_SIZE_MAX, default=25
    )


class LeadListQuery(serializers.Serializer):
    status = serializers.ChoiceField(choices=("", *v.LEAD_STATES), required=False, default="")
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=v.PAGE_SIZE_MAX, default=25
    )


class LeadAssignIn(serializers.Serializer):
    user_id = serializers.UUIDField()


class DeletionListQuery(serializers.Serializer):
    status = serializers.ChoiceField(choices=("", *v.DELETION_STATES), required=False, default="")
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=v.PAGE_SIZE_MAX, default=25
    )


class DeletionStatusIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=("in_review", "completed"))
    note = serializers.CharField(required=False, allow_blank=True, max_length=v.REASON_MAX)


class EraseContactIn(serializers.Serializer):
    reason = serializers.CharField(max_length=v.REASON_MAX)
    deletion_request_id = serializers.UUIDField(required=False, allow_null=True, default=None)
