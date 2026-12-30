"""Omnichannel conversations (B045-B048 / T033-T036; tables `messaging_*` in schema public).

Integrity (messaging.0002):
- No row of this module is ever deleted (trigger); foreign keys are PROTECT.
- Notes, conversation events, links, consent records and AI suggestions are append-only.
- Messages are append-only except their delivery, media, error and attempt columns; the provider
  message ID is written once.
- Webhook events keep their identity; only the processing columns change and the payload may be
  blanked by the retention purge.

Access tokens are never stored: an account's `credential_ref` names the environment variable
`FTEC_META_TOKEN_<CREDENTIAL_REF>` the adapter reads at call time. Message bodies, phone numbers
and tokens never reach the audit log.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.messaging import vocabulary as v


def _in(field: str, values) -> Q:
    return Q(**{f"{field}__in": tuple(values)})


USER = settings.AUTH_USER_MODEL


class MessagingAccess(models.Model):
    """Unmanaged model without a table: gives the module's permissions a content type."""

    class Meta:
        managed = False
        db_table = "messaging_access_unused"  # never created or queried
        default_permissions = ()
        permissions = (
            ("view_all_conversations", "See and act on every conversation"),
            ("handle_conversations", "Handle the conversations assigned to them"),
            ("assign_conversations", "Assign and reassign conversations"),
            ("manage_channels", "Manage channel accounts, templates and integration health"),
            ("view_marketing", "See lead ads, campaign performance and their amounts"),
        )

    def __str__(self) -> str:
        return "messaging access"


class ChannelAccount(models.Model):
    """A Facebook Page, Instagram account or WhatsApp phone number the business owns."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    platform = models.CharField(max_length=20)
    external_id = models.CharField(max_length=64)
    business_account_id = models.CharField(max_length=64, blank=True, default="")
    display_name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, default=v.ACCOUNT_DISABLED)
    receive_enabled = models.BooleanField(default=False)
    sending_enabled = models.BooleanField(default=False)
    credential_ref = models.CharField(max_length=40, blank=True, default="")
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=60, blank=True, default="")
    health_state = models.CharField(max_length=10, default="unknown")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_channel_account"
        default_permissions = ()
        ordering = ("platform", "display_name")
        constraints = [
            models.CheckConstraint(
                condition=_in("platform", v.PLATFORMS), name="messaging_account_platform_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.ACCOUNT_STATES), name="messaging_account_status_valid"
            ),
            models.CheckConstraint(
                condition=_in("health_state", v.HEALTH_STATES),
                name="messaging_account_health_valid",
            ),
            models.CheckConstraint(
                condition=Q(credential_ref__regex=r"^[A-Za-z0-9_]*$"),
                name="messaging_account_credential_ref_slug",
            ),
            models.CheckConstraint(
                condition=Q(external_id__regex=r"\S"), name="messaging_account_external_present"
            ),
            models.UniqueConstraint(
                fields=["platform", "external_id"], name="messaging_account_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.platform}:{self.display_name}"


class WebhookEvent(models.Model):
    """Raw event store: every verified delivery is kept before processing. Never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    source = models.CharField(max_length=20)
    object_type = models.CharField(max_length=40, blank=True, default="")
    dedupe_key = models.CharField(max_length=64, unique=True)
    received_at = models.DateTimeField(default=timezone.now)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default=v.E_RECEIVED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=60, blank=True, default="")  # code only, no PII
    processed_at = models.DateTimeField(null=True, blank=True)
    item_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "messaging_webhook_event"
        default_permissions = ()
        ordering = ("-received_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("source", v.EVENT_SOURCES), name="messaging_event_source_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.EVENT_STATES), name="messaging_event_status_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="messaging_event_retry_idx"),
            models.Index(fields=["-received_at"], name="messaging_event_received_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.source} {self.status} {self.pk}"


class Contact(models.Model):
    """A person's platform identity on one channel account (PSID, IGSID, WhatsApp ID)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    channel_account = models.ForeignKey(
        ChannelAccount, on_delete=models.PROTECT, related_name="contacts"
    )
    platform = models.CharField(max_length=20)
    scoped_id = models.CharField(max_length=128)
    phone_e164 = models.CharField(max_length=16, blank=True, default="")
    username = models.CharField(max_length=100, blank=True, default="")
    display_name = models.CharField(max_length=200, blank=True, default="")
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    identity_state = models.CharField(max_length=20, default=v.UNLINKED)
    link_method = models.CharField(max_length=30, blank=True, default="")
    linked_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    linked_at = models.DateTimeField(null=True, blank=True)
    # Set when the person's conversation data was erased (privacy.erase_contact); the platform
    # identity is then replaced by a keyed hash and the profile fields are blanked.
    erased_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_contact"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=_in("platform", v.PLATFORMS), name="messaging_contact_platform_valid"
            ),
            models.CheckConstraint(
                condition=_in("identity_state", v.IDENTITY_STATES),
                name="messaging_contact_identity_valid",
            ),
            models.CheckConstraint(
                condition=Q(link_method="") | _in("link_method", v.LINK_METHODS),
                name="messaging_contact_link_method_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(identity_state=v.LINKED) & Q(customer__isnull=False) & ~Q(link_method="")
                )
                | (~Q(identity_state=v.LINKED) & Q(customer__isnull=True)),
                name="messaging_contact_link_consistent",
            ),
            models.CheckConstraint(
                condition=Q(phone_e164="") | Q(phone_e164__regex=r"^\+[1-9][0-9]{6,14}$"),
                name="messaging_contact_phone_e164",
            ),
            models.UniqueConstraint(
                fields=["channel_account", "scoped_id"], name="messaging_contact_unique"
            ),
        ]
        indexes = [
            models.Index(fields=["customer"], name="messaging_contact_customer_idx"),
            models.Index(fields=["phone_e164"], name="messaging_contact_phone_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.platform} contact {self.pk}"


class Attribution(models.Model):
    """Where a lead, conversation or customer came from (lead ad, click-to-message ad, comment)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    source = models.CharField(max_length=30)
    campaign_id = models.CharField(max_length=64, blank=True, default="")
    adset_id = models.CharField(max_length=64, blank=True, default="")
    ad_id = models.CharField(max_length=64, blank=True, default="")
    form_id = models.CharField(max_length=64, blank=True, default="")
    post_id = models.CharField(max_length=128, blank=True, default="")
    ctwa_clid = models.CharField(max_length=200, blank=True, default="")
    source_url = models.URLField(max_length=500, blank=True, default="")
    headline = models.CharField(max_length=v.HEADLINE_MAX, blank=True, default="")
    captured_at = models.DateTimeField(default=timezone.now)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    conversation = models.ForeignKey(
        "messaging.Conversation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="attributions",
    )
    opportunity = models.ForeignKey(
        "leads.Opportunity", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "messaging_attribution"
        default_permissions = ()
        ordering = ("-captured_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("source", v.ATTRIBUTION_SOURCES),
                name="messaging_attribution_source_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["campaign_id"], name="messaging_attr_campaign_idx"),
            models.Index(fields=["ad_id"], name="messaging_attr_ad_idx"),
            models.Index(fields=["customer", "-captured_at"], name="messaging_attr_customer_idx"),
            models.Index(fields=["post_id"], name="messaging_attr_post_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.source} {self.pk}"


class Conversation(models.Model):
    """One thread: a DM thread with a contact, or one root comment and its replies."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    channel = models.CharField(max_length=20)
    channel_account = models.ForeignKey(
        ChannelAccount, on_delete=models.PROTECT, related_name="conversations"
    )
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name="conversations")
    thread_key = models.CharField(max_length=128)
    post_id = models.CharField(max_length=128, blank=True, default="")
    post_permalink = models.URLField(max_length=500, blank=True, default="")
    status = models.CharField(max_length=10, default=v.OPEN)
    thread_owner = models.CharField(max_length=10, default=v.OWNER_CRM)
    assigned_to = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    cycle = models.PositiveIntegerField(default=1)
    cycle_opened_at = models.DateTimeField(default=timezone.now)
    first_response_at = models.DateTimeField(null=True, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    last_outbound_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    last_message_preview = models.CharField(max_length=v.PREVIEW_MAX, blank=True, default="")
    awaiting_reply = models.BooleanField(default=False)
    referral_attribution = models.ForeignKey(
        Attribution, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    window_basis = models.CharField(max_length=20, default=v.WINDOW_STANDARD)
    closed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_conversation"
        default_permissions = ()
        ordering = ("-last_message_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("channel", v.CHANNELS), name="messaging_conv_channel_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.CONVERSATION_STATUSES),
                name="messaging_conv_status_valid",
            ),
            models.CheckConstraint(
                condition=_in("thread_owner", v.THREAD_OWNERS), name="messaging_conv_owner_valid"
            ),
            models.CheckConstraint(
                condition=_in("window_basis", v.WINDOW_BASES), name="messaging_conv_window_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=v.CLOSED) | Q(closed_at__isnull=False),
                name="messaging_conv_closed_has_time",
            ),
            models.CheckConstraint(
                condition=Q(cycle__gte=1) & Q(version__gte=1), name="messaging_conv_counters"
            ),
            models.UniqueConstraint(
                fields=["channel_account", "channel", "thread_key"],
                name="messaging_conv_thread_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["assigned_to", "status"], name="messaging_conv_assignee_idx"),
            models.Index(fields=["status", "last_message_at"], name="messaging_conv_status_idx"),
            models.Index(fields=["contact", "-last_message_at"], name="messaging_conv_contact_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel} {self.pk}"


class MessageTemplate(models.Model):
    """An approved WhatsApp message template (registered by a Super Admin; no live sync)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    channel_account = models.ForeignKey(
        ChannelAccount, on_delete=models.PROTECT, related_name="templates"
    )
    name = models.CharField(max_length=512)
    language = models.CharField(max_length=15)
    category = models.CharField(max_length=20)
    status = models.CharField(max_length=20, default="approved")
    body_preview = models.CharField(max_length=v.TEMPLATE_PREVIEW_MAX, blank=True, default="")
    parameter_count = models.PositiveSmallIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_message_template"
        default_permissions = ()
        ordering = ("name", "language")
        constraints = [
            models.CheckConstraint(
                condition=_in("category", v.TEMPLATE_CATEGORIES),
                name="messaging_template_category_valid",
            ),
            models.CheckConstraint(
                condition=_in("status", v.TEMPLATE_STATES), name="messaging_template_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(parameter_count__lte=v.MAX_TEMPLATE_PARAMS),
                name="messaging_template_params_range",
            ),
            models.UniqueConstraint(
                fields=["channel_account", "name", "language"], name="messaging_template_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.language})"


class Message(models.Model):
    """One message, comment or reaction of a conversation, inbound or outbound."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.PROTECT, related_name="messages"
    )
    # Denormalised from the conversation: provider message IDs are unique per account.
    channel_account = models.ForeignKey(ChannelAccount, on_delete=models.PROTECT, related_name="+")
    direction = models.CharField(max_length=10)
    kind = models.CharField(max_length=20, default=v.K_TEXT)
    body = models.TextField(max_length=v.BODY_MAX, blank=True, default="")
    provider_message_id = models.CharField(max_length=255, blank=True, default="")
    occurred_at = models.DateTimeField(default=timezone.now)
    sender_user = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    sent_by_automation = models.BooleanField(default=False)
    mode = models.CharField(max_length=20, blank=True, default="")
    template = models.ForeignKey(
        MessageTemplate, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    template_params = models.JSONField(default=list, blank=True)
    reply_to = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    private_reply_for = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    delivery_status = models.CharField(max_length=10, blank=True, default="")
    delivery_updated_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=60, blank=True, default="")
    error_title = models.CharField(max_length=200, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    request_key = models.CharField(max_length=64, blank=True, default="")
    media_state = models.CharField(max_length=20, default=v.MEDIA_NONE)
    media_mime = models.CharField(max_length=100, blank=True, default="")
    media_provider_id = models.CharField(max_length=255, blank=True, default="")
    media_size = models.PositiveBigIntegerField(null=True, blank=True)
    media_caption = models.CharField(max_length=1024, blank=True, default="")
    observed_in_standby = models.BooleanField(default=False)
    # Content removed by erasure or retention (only under the transaction-local redaction flag,
    # enforced by trigger; messaging.0003). Times, direction and delivery facts are kept.
    redacted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_message"
        default_permissions = ()
        ordering = ("occurred_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("direction", v.MESSAGE_DIRECTIONS),
                name="messaging_message_direction_valid",
            ),
            models.CheckConstraint(
                condition=_in("kind", v.MESSAGE_KINDS), name="messaging_message_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(mode="") | _in("mode", v.OUTBOUND_MODES),
                name="messaging_message_mode_valid",
            ),
            models.CheckConstraint(
                condition=Q(delivery_status="") | _in("delivery_status", v.DELIVERY_STATUSES),
                name="messaging_message_delivery_valid",
            ),
            models.CheckConstraint(
                condition=_in("media_state", v.MEDIA_STATES), name="messaging_message_media_valid"
            ),
            models.CheckConstraint(
                condition=Q(direction=v.INBOUND) | Q(sender_user__isnull=True) | ~Q(mode=""),
                name="messaging_message_staff_has_mode",
            ),
            models.UniqueConstraint(
                fields=["channel_account", "provider_message_id"],
                condition=~Q(provider_message_id=""),
                name="messaging_message_provider_unique",
            ),
            models.UniqueConstraint(
                fields=["private_reply_for"],
                condition=Q(private_reply_for__isnull=False),
                name="messaging_message_one_private_reply",
            ),
            models.UniqueConstraint(
                fields=["sender_user", "request_key"],
                condition=~Q(request_key=""),
                name="messaging_message_one_per_request",
            ),
        ]
        indexes = [
            models.Index(fields=["conversation", "occurred_at"], name="messaging_msg_conv_idx"),
            models.Index(
                fields=["delivery_status", "delivery_updated_at"],
                condition=Q(direction=v.OUTBOUND),
                name="messaging_msg_delivery_idx",
            ),
            models.Index(fields=["sender_user", "occurred_at"], name="messaging_msg_sender_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.direction} {self.kind} {self.pk}"


class ConversationNote(models.Model):
    """Internal note on a conversation (never sent). Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.PROTECT, related_name="notes")
    author = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    body = models.CharField(max_length=v.NOTE_MAX)
    redacted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_conversation_note"
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(body__regex=r"\S"), name="messaging_note_body_present"
            ),
        ]

    def __str__(self) -> str:
        return f"note {self.pk}"


class ConversationEvent(models.Model):
    """Append-only history of a conversation: assignment, status, identity, thread control."""

    id = models.BigAutoField(primary_key=True)
    conversation = models.ForeignKey(Conversation, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=20)
    actor = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    from_value = models.CharField(max_length=60, blank=True, default="")
    to_value = models.CharField(max_length=60, blank=True, default="")
    reason = models.CharField(max_length=v.REASON_MAX, blank=True, default="")
    seconds = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_conversation_event"
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.EVENT_KINDS), name="messaging_conv_event_kind_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["kind", "created_at"], name="messaging_conv_event_kind_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"


class ConversationLink(models.Model):
    """A sales or service record that came from a conversation. Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.PROTECT, related_name="links")
    kind = models.CharField(max_length=20)
    object_id = models.UUIDField()
    created_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Idempotency of the conversation's lead action (one opportunity per employee and key).
    request_key = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_conversation_link"
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.LINK_KINDS), name="messaging_link_kind_valid"
            ),
            models.UniqueConstraint(
                fields=["conversation", "kind", "object_id"], name="messaging_link_unique"
            ),
            models.UniqueConstraint(
                fields=["created_by", "request_key"],
                condition=Q(request_key__isnull=False),
                name="messaging_link_one_per_request",
            ),
        ]
        indexes = [
            models.Index(fields=["kind", "object_id"], name="messaging_link_object_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.object_id}"


class ConsentRecord(models.Model):
    """A consent decision for a purpose on a platform. Append-only; the latest per (contact or
    customer, platform, purpose) wins."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    contact = models.ForeignKey(
        Contact, on_delete=models.PROTECT, null=True, blank=True, related_name="consents"
    )
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    platform = models.CharField(max_length=20)
    purpose = models.CharField(max_length=20)
    state = models.CharField(max_length=10)
    source = models.CharField(max_length=20)
    evidence = models.CharField(max_length=v.EVIDENCE_MAX, blank=True, default="")
    recorded_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_consent_record"
        default_permissions = ()
        ordering = ("-recorded_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(contact__isnull=False) | Q(customer__isnull=False),
                name="messaging_consent_subject_present",
            ),
            models.CheckConstraint(
                condition=_in("platform", v.PLATFORMS), name="messaging_consent_platform_valid"
            ),
            models.CheckConstraint(
                condition=_in("purpose", v.CONSENT_PURPOSES),
                name="messaging_consent_purpose_valid",
            ),
            models.CheckConstraint(
                condition=_in("state", v.CONSENT_STATES), name="messaging_consent_state_valid"
            ),
            models.CheckConstraint(
                condition=_in("source", v.CONSENT_SOURCES), name="messaging_consent_source_valid"
            ),
        ]
        indexes = [
            models.Index(
                fields=["contact", "platform", "purpose"], name="messaging_consent_ct_idx"
            ),
            models.Index(
                fields=["customer", "platform", "purpose"], name="messaging_consent_cu_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.purpose} {self.state}"


class LeadAdSubmission(models.Model):
    """A Meta Lead Ads form submission (minimised field data)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    channel_account = models.ForeignKey(
        ChannelAccount, on_delete=models.PROTECT, related_name="lead_submissions"
    )
    leadgen_id = models.CharField(max_length=64, unique=True)
    form_id = models.CharField(max_length=64, blank=True, default="")
    ad_id = models.CharField(max_length=64, blank=True, default="")
    adset_id = models.CharField(max_length=64, blank=True, default="")
    campaign_id = models.CharField(max_length=64, blank=True, default="")
    created_time = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=30, default=v.L_RECEIVED)
    field_data = models.JSONField(default=dict, blank=True)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    opportunity = models.ForeignKey(
        "leads.Opportunity", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    attribution = models.ForeignKey(
        Attribution, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    error_code = models.CharField(max_length=60, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "messaging_lead_ad_submission"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("status", v.LEAD_STATES), name="messaging_lead_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=v.L_PROCESSED) | Q(opportunity__isnull=False),
                name="messaging_lead_processed_has_opportunity",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="messaging_lead_status_idx"),
            models.Index(fields=["campaign_id"], name="messaging_lead_campaign_idx"),
        ]

    def __str__(self) -> str:
        return f"lead {self.leadgen_id}"


class AdInsightDaily(models.Model):
    """Daily ad spend and delivery figures (imported; no live Marketing API connection)."""

    id = models.BigAutoField(primary_key=True)
    day = models.DateField()
    ad_account_id = models.CharField(max_length=64, blank=True, default="")
    campaign_id = models.CharField(max_length=64, blank=True, default="")
    campaign_name = models.CharField(max_length=200, blank=True, default="")
    adset_id = models.CharField(max_length=64, blank=True, default="")
    ad_id = models.CharField(max_length=64)
    ad_name = models.CharField(max_length=200, blank=True, default="")
    spend = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="EGP")
    impressions = models.PositiveBigIntegerField(default=0)
    clicks = models.PositiveBigIntegerField(default=0)
    leads = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_ad_insight_daily"
        default_permissions = ()
        ordering = ("-day", "ad_id")
        constraints = [
            models.CheckConstraint(condition=Q(spend__gte=0), name="messaging_insight_spend_pos"),
            models.UniqueConstraint(fields=["day", "ad_id"], name="messaging_insight_unique"),
        ]
        indexes = [
            models.Index(fields=["campaign_id", "day"], name="messaging_insight_campaign_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.day} {self.ad_id}"


class AiSuggestion(models.Model):
    """An assistant result shown to an employee (never sent automatically). Append-only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.PROTECT, related_name="suggestions"
    )
    kind = models.CharField(max_length=20)
    engine = models.CharField(max_length=20)
    content = models.JSONField(default=dict)
    requested_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="+")
    redacted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "messaging_ai_suggestion"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.AI_KINDS), name="messaging_ai_kind_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.pk}"


class AutomationDelivery(models.Model):
    """Outbox of events to the automation platform (n8n). Rows only exist when an automation
    URL is configured; payloads carry IDs only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    event_type = models.CharField(max_length=40)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=10, default="pending")
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=60, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "messaging_automation_delivery"
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=_in("status", v.AUTOMATION_STATES),
                name="messaging_automation_status_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="messaging_automation_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} {self.status}"


class DataDeletionRequest(models.Model):
    """A Meta data-deletion callback. Reviewed by a Super Admin; the erasure itself stays off
    until the owner decides B046/B025 (FTEC_MESSAGING_ERASURE_ENABLED)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    platform_user_ref = models.CharField(max_length=64)  # sha256, never the raw ID
    confirmation_code = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=20, default="received")
    received_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=v.REASON_MAX, blank=True, default="")
    handled_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    contacts_erased = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "messaging_data_deletion_request"
        default_permissions = ()
        ordering = ("-received_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("status", v.DELETION_STATES), name="messaging_deletion_status_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"deletion {self.confirmation_code}"
