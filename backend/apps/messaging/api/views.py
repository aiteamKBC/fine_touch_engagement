"""Omnichannel API (/api/v1/messaging/...; T008 envelope; responses not cached). Views handle
HTTP only: permissions, input shape and delegation to services and selectors (T003).

Permissions (codenames, messaging.0002):
- inbox (list, detail, timeline, messages, notes, status, link/create customer, lead, consent,
  thread control, assistant, customer conversations, my stats): handle_conversations or
  view_all_conversations; agents act only on conversations assigned to them (others: 404);
- views `unassigned` / `all`: view_all_conversations; assign: assign_conversations; transfer:
  the assignee or assign_conversations; case: additionally orders.manage_cases;
- channel accounts, health, webhook events, templates: manage_channels;
- lead ads list/retry and marketing analytics: view_marketing; lead assignment: view_marketing
  and orders.supervise_work (it assigns work to another employee);
- conversation and employee analytics: view_all_conversations.
- data-deletion requests (list, status) and erasure of a person's conversation content:
  manage_channels and view_all_conversations (erasure also needs the owner's erasure switch).
Public machine endpoints (no session, CSRF exempt, throttled): Meta webhooks, data-deletion
callback and its status lookup by confirmation code, automation events.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.errors import NotFound
from apps.core.request_context import RequestContext
from apps.messaging import (
    analytics,
    assist,
    automation,
    health,
    intake,
    leadads,
    privacy,
    registry,
    selectors,
    services,
)
from apps.messaging import permissions as p
from apps.messaging import vocabulary as v
from apps.messaging.api import serializers as s

SUPERVISE_WORK = "orders.supervise_work"


def _data(serializer_class, source) -> dict:
    serializer = serializer_class(data=source)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _ok(data, code=status.HTTP_200_OK) -> Response:
    response = Response(data, status=code)
    response["Cache-Control"] = "no-store"
    return response


def _ctx(request) -> RequestContext:
    return RequestContext.from_request(request)


class CanAssignLeads(BasePermission):
    """Assigning a lead assigns work to another employee: view_marketing and supervise_work."""

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not user.is_superuser
            and not user.is_staff
            and user.has_perm(p.VIEW_MARKETING)
            and user.has_perm(SUPERVISE_WORK)
        )


def _detail(request, conversation_id) -> dict:
    conversation = selectors.visible(request.user, conversation_id)
    return selectors.conversation_detail(request.user, conversation)


# --- vocabulary ----------------------------------------------------------------------------------
class VocabularyView(APIView):
    permission_classes = [p.CanUseInbox | p.CanManageChannels | p.CanViewMarketing]

    def get(self, request):
        u = request.user
        return _ok(
            {
                "channels": [{"code": c, "platform": v.platform_of(c)} for c in v.CHANNELS],
                "statuses": list(v.CONVERSATION_STATUSES),
                "modes": list(v.OUTBOUND_MODES),
                "consent_purposes": list(v.CONSENT_PURPOSES),
                "link_kinds": list(v.LINK_KINDS),
                "lead_states": list(v.LEAD_STATES),
                "limits": {c: {"max": m, "unit": unit} for c, (m, unit) in v.TEXT_LIMITS.items()},
                "first_response_target_minutes": selectors.first_response_target_seconds() // 60,
                "sending_available": registry.sending_available(),
                "ai_available": assist.engine_available(),
                "can_view_all": u.has_perm(p.VIEW_ALL),
                "can_assign": u.has_perm(p.ASSIGN),
                "can_manage_channels": u.has_perm(p.MANAGE_CHANNELS),
                "can_view_marketing": u.has_perm(p.VIEW_MARKETING),
                "ready": selectors.available(),
            }
        )


class StaffView(APIView):
    """Employees a conversation may be assigned or transferred to."""

    permission_classes = [p.CanUseInbox]

    def get(self, request):
        from apps.accounts.selectors import active_users_with_permission

        people = active_users_with_permission("messaging", "handle_conversations")
        return _ok([{"id": str(u.pk), "name": u.full_name} for u in people])


# --- inbox ---------------------------------------------------------------------------------------
class ConversationsView(APIView):
    permission_classes = [p.CanUseInbox]

    def get(self, request):
        services.require_ready()
        q = _data(s.ListQuery, request.query_params)
        return _ok(selectors.conversations(request.user, **q))


class ConversationDetailView(APIView):
    permission_classes = [p.CanUseInbox]

    def get(self, request, pk):
        services.require_ready()
        return _ok(_detail(request, pk))


class TimelineView(APIView):
    permission_classes = [p.CanUseInbox]

    def get(self, request, pk):
        services.require_ready()
        q = _data(s.TimelineQuery, request.query_params)
        conversation = selectors.visible(request.user, pk)
        return _ok(selectors.timeline(conversation, before=q["before"], limit=q["limit"]))


class MessagesView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.SendIn, request.data)
        message, created = services.send_message(request.user, pk, data, context=_ctx(request))
        message = type(message).objects.select_related("sender_user").get(pk=message.pk)
        return _ok(
            selectors.message_item(message),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class MessageRetryView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        message = services.retry_message(request.user, pk, context=_ctx(request))
        message = type(message).objects.select_related("sender_user").get(pk=message.pk)
        return _ok(selectors.message_item(message))


class NotesView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.NoteIn, request.data)
        note = services.add_note(request.user, pk, body=data["body"], context=_ctx(request))
        return _ok(
            {
                "type": "note",
                "id": str(note.pk),
                "at": note.created_at,
                "author": {"id": str(request.user.pk), "name": request.user.full_name},
                "body": note.body,
            },
            status.HTTP_201_CREATED,
        )


class AssignView(APIView):
    permission_classes = [p.CanAssign]

    def post(self, request, pk):
        data = _data(s.AssignIn, request.data)
        services.assign(
            request.user,
            pk,
            user_id=data["user_id"],
            reason=data.get("reason", ""),
            version=data["version"],
            context=_ctx(request),
        )
        return _ok(_detail(request, pk))


class TransferView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.TransferIn, request.data)
        services.transfer(
            request.user,
            pk,
            user_id=data["user_id"],
            reason=data["reason"],
            version=data["version"],
            context=_ctx(request),
        )
        # After a transfer an agent may no longer see the conversation.
        try:
            return _ok(_detail(request, pk))
        except NotFound:
            return _ok({"transferred": True})


class StatusView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.StatusIn, request.data)
        services.change_status(
            request.user, pk, status=data["status"], version=data["version"], context=_ctx(request)
        )
        return _ok(_detail(request, pk))


class LinkCustomerView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.LinkCustomerIn, request.data)
        services.link_customer(
            request.user,
            pk,
            customer_id=data["customer_id"],
            reason=data.get("reason", ""),
            version=data["version"],
            context=_ctx(request),
        )
        return _ok(_detail(request, pk))


class CreateCustomerView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.CreateCustomerIn, request.data)
        try:
            customer_id = services.create_customer(request.user, pk, data, context=_ctx(request))
        except services.PhoneHasOwner as exc:
            response = Response(
                {
                    "error": {
                        "code": exc.code,
                        "message": str(exc.message),
                        "fields": exc.fields,
                        "existing_customer_id": exc.existing_customer_id,
                    }
                },
                status=status.HTTP_409_CONFLICT,
            )
            response["Cache-Control"] = "no-store"
            return response
        return _ok({"customer_id": str(customer_id)}, status.HTTP_201_CREATED)


class LeadView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.LeadIn, request.data)
        opportunity, created = services.open_lead(request.user, pk, data, context=_ctx(request))
        return _ok(
            {"opportunity_id": str(opportunity.pk)},
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CaseView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.CaseIn, request.data)
        case, created = services.open_case(request.user, pk, data, context=_ctx(request))
        return _ok(
            {"case_id": str(case.pk), "number": case.number},
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ConsentView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.ConsentIn, request.data)
        record = services.record_consent(request.user, pk, context=_ctx(request), **data)
        return _ok(
            {"purpose": record.purpose, "state": record.state, "recorded_at": record.recorded_at},
            status.HTTP_201_CREATED,
        )


class TakeOverView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        services.take_over(request.user, pk, context=_ctx(request))
        return _ok(_detail(request, pk))


class ReleaseView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        services.release(request.user, pk, context=_ctx(request))
        return _ok(_detail(request, pk))


class AssistView(APIView):
    permission_classes = [p.CanUseInbox]

    def post(self, request, pk):
        data = _data(s.AssistIn, request.data)
        services.require_ready()
        conversation = selectors.visible(request.user, pk)
        suggestion = assist.request_suggestion(
            request.user, conversation, data["kind"], context=_ctx(request)
        )
        return _ok(
            {
                "id": str(suggestion.pk),
                "kind": suggestion.kind,
                "content": suggestion.content,
                "created_at": suggestion.created_at,
            },
            status.HTTP_201_CREATED,
        )


class CustomerConversationsView(APIView):
    permission_classes = [p.CanUseInbox]

    def get(self, request, customer_id):
        if not selectors.available():
            return _ok({"results": [], "count_hidden": 0})
        return _ok(selectors.customer_conversations(request.user, customer_id))


class MyStatsView(APIView):
    permission_classes = [p.CanUseInbox]

    def get(self, request):
        services.require_ready()
        q = _data(s.RangeQuery, request.query_params)
        return _ok(analytics.mine(request.user, date_from=q["date_from"], date_to=q["date_to"]))


# --- channel administration ----------------------------------------------------------------------
class ChannelAccountsView(APIView):
    permission_classes = [p.CanManageChannels]

    def get(self, request):
        services.require_ready()
        return _ok({"results": health.snapshot()["accounts"]})

    def post(self, request):
        data = _data(s.AccountCreateIn, request.data)
        account = services.create_account(request.user, data, context=_ctx(request))
        return _ok(
            health.account_payload(account, now=timezone.now(), counts={}),
            status.HTTP_201_CREATED,
        )


class ChannelAccountDetailView(APIView):
    permission_classes = [p.CanManageChannels]

    def patch(self, request, pk):
        data = _data(s.AccountUpdateIn, request.data)
        account = services.update_account(request.user, pk, data, context=_ctx(request))
        return _ok(health.account_payload(account, now=timezone.now(), counts={}))


class HealthView(APIView):
    permission_classes = [p.CanManageChannels]

    def get(self, request):
        if not selectors.available():
            return _ok(
                {
                    "generated_at": timezone.now(),
                    "global": health.global_flags(),
                    "events": {},
                    "accounts": [],
                    "ready": False,
                }
            )
        return _ok({**health.snapshot(), "ready": True})


def _event_row(event) -> dict:
    return {
        "id": str(event.pk),
        "source": event.source,
        "object_type": event.object_type,
        "received_at": event.received_at,
        "status": event.status,
        "attempts": event.attempts,
        "next_attempt_at": event.next_attempt_at,
        "last_error": event.last_error,
        "processed_at": event.processed_at,
        "item_count": event.item_count,
    }


class WebhookEventsView(APIView):
    permission_classes = [p.CanManageChannels]

    def get(self, request):
        from apps.messaging.models import WebhookEvent

        services.require_ready()
        q = _data(s.EventListQuery, request.query_params)
        qs = WebhookEvent.objects.order_by("-received_at", "-id")
        if q["status"]:
            qs = qs.filter(status=q["status"])
        page, size = q["page"], q["page_size"]
        return _ok(
            {
                "results": [_event_row(e) for e in qs[(page - 1) * size : page * size]],
                "count": qs.count(),
                "page": page,
                "page_size": size,
            }
        )


class WebhookEventReprocessView(APIView):
    permission_classes = [p.CanManageChannels]

    def post(self, request, pk):
        from apps.messaging.models import WebhookEvent

        services.require_ready()
        intake.reprocess(request.user, pk, context=_ctx(request))
        return _ok(_event_row(WebhookEvent.objects.get(pk=pk)))


def _template_row(t) -> dict:
    return {
        "id": str(t.pk),
        "channel_account_id": str(t.channel_account_id),
        # The account's name for the templates table (validation 2026-12-29: shown as "—").
        "channel_account": {
            "id": str(t.channel_account_id),
            "display_name": t.channel_account.display_name,
        },
        "name": t.name,
        "language": t.language,
        "category": t.category,
        "status": t.status,
        "body_preview": t.body_preview,
        "parameter_count": t.parameter_count,
        "version": t.version,
        "updated_at": t.updated_at,
    }


class TemplatesView(APIView):
    permission_classes = [p.CanManageChannels]

    def get(self, request):
        from apps.messaging.models import MessageTemplate

        services.require_ready()
        return _ok(
            {
                "results": [
                    _template_row(t)
                    for t in MessageTemplate.objects.select_related("channel_account")
                ]
            }
        )

    def post(self, request):
        data = _data(s.TemplateCreateIn, request.data)
        template = services.save_template(request.user, data, context=_ctx(request))
        return _ok(_template_row(template), status.HTTP_201_CREATED)


class TemplateDetailView(APIView):
    permission_classes = [p.CanManageChannels]

    def patch(self, request, pk):
        data = _data(s.TemplateUpdateIn, request.data)
        template = services.save_template(request.user, data, template_id=pk, context=_ctx(request))
        return _ok(_template_row(template))


# --- lead ads and analytics ----------------------------------------------------------------------
class LeadAdsView(APIView):
    permission_classes = [p.CanViewMarketing]

    def get(self, request):
        services.require_ready()
        q = _data(s.LeadListQuery, request.query_params)
        return _ok(leadads.queue(**q))


class LeadAdAssignView(APIView):
    permission_classes = [CanAssignLeads]

    def post(self, request, pk):
        services.require_ready()
        data = _data(s.LeadAssignIn, request.data)
        submission = leadads.assign(
            request.user, pk, user_id=data["user_id"], context=_ctx(request)
        )
        return _ok({"opportunity_id": str(submission.opportunity_id)})


class LeadAdRetryView(APIView):
    permission_classes = [p.CanViewMarketing]

    def post(self, request, pk):
        services.require_ready()
        submission = leadads.retry(request.user, pk, context=_ctx(request))
        return _ok(
            {
                "id": str(submission.pk),
                "status": submission.status,
                "error_code": submission.error_code,
                "opportunity_id": str(submission.opportunity_id)
                if submission.opportunity_id
                else None,
            }
        )


class OverviewView(APIView):
    permission_classes = [p.CanViewAll]

    def get(self, request):
        services.require_ready()
        q = _data(s.RangeQuery, request.query_params)
        return _ok(analytics.overview(**q))


class EmployeesView(APIView):
    permission_classes = [p.CanViewAll]

    def get(self, request):
        services.require_ready()
        q = _data(s.RangeQuery, request.query_params)
        return _ok(analytics.employees(date_from=q["date_from"], date_to=q["date_to"]))


class MarketingView(APIView):
    permission_classes = [p.CanViewMarketing]

    def get(self, request):
        services.require_ready()
        q = _data(s.RangeQuery, request.query_params)
        return _ok(analytics.marketing(date_from=q["date_from"], date_to=q["date_to"]))


# --- public machine endpoints --------------------------------------------------------------------
class MetaWebhookView(APIView):
    """GET: subscription handshake. POST: signed events (see intake)."""

    authentication_classes: list = []  # the signature authenticates; no session, no CSRF
    permission_classes = [AllowAny]
    throttle_scope = "meta_webhook"

    def get(self, request):
        challenge = intake.verify_subscription(request.query_params)
        response = HttpResponse(challenge, content_type="text/plain")
        response["Cache-Control"] = "no-store"
        return response

    def post(self, request):
        try:
            declared = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            declared = 0
        # Checked before the body is read.
        if not intake.endpoint_enabled():
            raise NotFound()
        if declared > intake.MAX_BODY_BYTES:
            raise intake.WebhookTooLarge()
        intake.receive(request.headers, request.body, declared_length=declared)
        return _ok({"received": True})


class DataDeletionView(APIView):
    """Meta posts `signed_request` form-encoded."""

    authentication_classes: list = []
    parser_classes = [FormParser, JSONParser]
    permission_classes = [AllowAny]
    throttle_scope = "meta_webhook"

    def post(self, request):
        if not intake.endpoint_enabled():
            raise NotFound()
        signed = request.data.get("signed_request") if hasattr(request.data, "get") else ""
        # The status page lives in the web application; without a configured base URL use this
        # request's own origin (validated by ALLOWED_HOSTS) so Meta always receives a link.
        base = getattr(settings, "FTEC_APP_BASE_URL", "") or request.build_absolute_uri("/")
        deletion, url = intake.receive_deletion(signed or "", status_url_base=base)
        return _ok({"url": url, "confirmation_code": deletion.confirmation_code})


class AutomationEventsView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "automation_webhook"

    def post(self, request):
        if not automation.endpoint_enabled():
            raise NotFound()
        event, created = automation.receive(request.headers, request.body)
        return _ok({"received": True, "duplicate": not created, "status": event.status})


# --- privacy: data-deletion requests and erasure (B046/B025 open; messaging.0003) ----------------
class CanHandlePrivacy(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not user.is_superuser
            and not user.is_staff
            and user.has_perm(p.MANAGE_CHANNELS)
            and user.has_perm(p.VIEW_ALL)
        )


class DeletionRequestsView(APIView):
    permission_classes = [CanHandlePrivacy]

    def get(self, request):
        services.require_ready()
        q = _data(s.DeletionListQuery, request.query_params)
        data = privacy.deletion_requests(
            status=q["status"], page=q["page"], page_size=q["page_size"]
        )
        return _ok({**data, "erasure_enabled": privacy.activation.erasure_enabled()})


class DeletionRequestStatusView(APIView):
    permission_classes = [CanHandlePrivacy]

    def post(self, request, pk):
        services.require_ready()
        data = _data(s.DeletionStatusIn, request.data)
        row = privacy.set_request_status(
            request.user,
            pk,
            status=data["status"],
            note=data.get("note", ""),
            context=_ctx(request),
        )
        return _ok(privacy.request_row(row))


class EraseContactView(APIView):
    permission_classes = [CanHandlePrivacy]

    def post(self, request, pk):
        services.require_ready()
        data = _data(s.EraseContactIn, request.data)
        counts = privacy.erase_contact(
            request.user,
            pk,
            reason=data["reason"],
            deletion_request_id=data["deletion_request_id"],
            context=_ctx(request),
        )
        return _ok({"erased": True, "counts": counts})


class DataDeletionStatusView(APIView):
    """Public status of a Meta data-deletion request (the URL returned to Meta)."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_scope = "meta_webhook"

    def get(self, request, code):
        if not selectors.available():
            raise NotFound()
        data = privacy.deletion_status(code)
        if data is None:
            raise NotFound()
        return _ok(data)


class ChannelStatusView(APIView):
    """Business view of each platform (Digital Channels, 2027-01-01): whether an account is
    connected and receiving, whether replies can be sent, and the conversations the user may see
    (assigned ones for employees, all for supervisors). Read-only; no identifiers, credentials or
    technical diagnostics (those stay on the channels administration)."""

    permission_classes = [p.CanUseInbox | p.CanManageChannels | p.CanViewMarketing]

    def get(self, request):
        from django.db.models import Count, Max, Q

        from apps.messaging.models import ChannelAccount, Conversation

        user = request.user
        sending = registry.sending_available()
        provider_on = registry.provider_code() != "disabled"
        visible = None
        if p.sees_all(user):
            visible = Conversation.objects.all()
        elif p.can_use_inbox(user):
            visible = Conversation.objects.filter(assigned_to_id=user.pk)
        platforms = []
        for platform in v.PLATFORMS:
            accounts = ChannelAccount.objects.filter(platform=platform)
            active = accounts.filter(status=v.ACCOUNT_ACTIVE, receive_enabled=True)
            if provider_on and active.exists():
                state = "connected"
            elif accounts.exists():
                state = "not_active"
            else:
                state = "not_connected"
            channels = [c for c in v.CHANNELS if v.platform_of(c) == platform]
            row = {
                "platform": platform,
                "channels": channels,
                "state": state,
                "accounts": accounts.count(),
                "sending_available": bool(sending and active.filter(sending_enabled=True).exists()),
                "conversations": None,
            }
            if visible is not None:
                row["conversations"] = visible.filter(channel__in=channels).aggregate(
                    total=Count("pk"),
                    open=Count("pk", filter=Q(status__in=v.ACTIVE_STATUSES)),
                    awaiting_reply=Count(
                        "pk", filter=Q(status__in=v.ACTIVE_STATUSES, awaiting_reply=True)
                    ),
                    last_message_at=Max("last_message_at"),
                )
            platforms.append(row)
        return _ok({"platforms": platforms, "provider_connected": provider_on})
