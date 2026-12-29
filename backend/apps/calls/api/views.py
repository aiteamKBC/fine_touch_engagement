"""Operations API (T021, extended by T025). Views handle HTTP only and delegate to services (T003).

Contracts: Engineering/API_CONTRACTS.md §4. Every endpoint is authorised on the server:
- agent/...       `calls.handle_calls`, and always scoped to request.user (own presence, own calls,
                  own callbacks and follow-ups);
- operations/...  `calls.view_operations` (Super Admin; MFA is enforced for the role by the
                  session middleware);
- operations/diagnostics/  MFA-verified Super Admin only (technical diagnostics);
- .../simulation/ `calls.run_simulation`, and only while the test telephony adapter is active;
- telephony/providers/<code>/events/  the provider's signed event intake: closed (404) unless an
                  adapter with webhooks and a webhook secret is configured.
"""

from __future__ import annotations

from django.utils import timezone
from rest_framework import status
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsMfaVerifiedSuperAdmin
from apps.calls import (
    analytics,
    callbacks,
    diagnostics,
    preview,
    selectors,
    services,
    transfers,
    webhook_intake,
)
from apps.calls.api.serializers import (
    AnalyticsFilterSerializer,
    AvailabilitySerializer,
    CallbackCloseSerializer,
    CallOutcomeSerializer,
    DeviceStatusSerializer,
    DtmfSerializer,
    FollowUpCreateSerializer,
    FollowUpListQuerySerializer,
    FollowUpReassignSerializer,
    FollowUpScheduleSerializer,
    HistoryFilterSerializer,
    PlaceCallSerializer,
    PreviewNextSerializer,
    ReasonSerializer,
    SimulateIncomingSerializer,
    TeamCallbackQuerySerializer,
    TeamFollowUpQuerySerializer,
    TransferSerializer,
    call_detail_payload,
    call_payload,
    callback_payload,
    caller_payload,
    follow_up_payload,
    history_payload,
    outcome_payload,
    presence_payload,
    team_callback_payload,
    team_follow_up_payload,
)
from apps.calls.config import get_config
from apps.calls.permissions import (
    CanHandleCalls,
    CanRunSimulation,
    CanViewCustomers,
    CanViewOperations,
)
from apps.core import paging
from apps.core.errors import NotFound
from apps.core.paging import PageQuery
from apps.core.request_context import RequestContext
from apps.customer_directory import services as directory
from apps.leads import selectors as leads_selectors
from apps.leads import services as leads_services
from apps.presence import selectors as presence_selectors
from apps.telephony import status as telephony_status
from apps.telephony.registry import simulation_enabled


def _valid(serializer_class, data) -> dict:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


def _telephony_state() -> dict:
    """What the workspace may show about the telephone service: configured, test mode, the last
    known state and whether calls can be made now (cached health; see apps.telephony.status)."""
    return telephony_status.summary()


class CallPagination(CursorPagination):
    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"
    ordering = ("-started_at", "-id")  # UUIDv7 breaks ties: pages never skip or repeat rows


def _history_response(request: Request, view, *, agent_id=None, include_agent: bool):
    filters = _valid(HistoryFilterSerializer, request.query_params)
    agent_filter = filters.pop("agent")
    qs = selectors.call_history(agent_id=agent_id or agent_filter, **filters)
    paginator = CallPagination()
    page = paginator.paginate_queryset(qs, request, view=view)
    now = timezone.now()
    body = [call_payload(call, now, include_agent=include_agent) for call in page]
    return _no_store(paginator.get_paginated_response(body))


def _active_call_payload(call, now) -> dict:
    body = call_payload(call, now, include_agent=False)
    transfer = selectors.open_transfer_of(call.pk)
    body["transfer"] = (
        None
        if transfer is None
        else {
            "call_id": str(transfer.pk),
            "leg": transfer.leg,
            "mode": transfer.transfer_mode,
            "status": transfer.status,
            "target": None
            if transfer.agent is None
            else {"id": str(transfer.agent_id), "full_name": transfer.agent.full_name},
        }
    )
    parent = call.parent_call
    body["transferred_from"] = (
        None
        if parent is None or parent.agent is None
        else {"id": str(parent.agent_id), "full_name": parent.agent.full_name}
    )
    return body


# ------------------------------------------------------------------------------------------
# Agent workspace (own data only)
# ------------------------------------------------------------------------------------------
class WorkspaceView(APIView):
    """GET agent/workspace/ — presence, current call and recent calls; also the heartbeat."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        now = services.workspace_refresh(request.user)
        presence = presence_selectors.presence_of(request.user.pk)
        active = selectors.open_call_of(request.user.pk)
        recent = selectors.recent_calls_of(request.user.pk)
        config = get_config()
        return _no_store(
            Response(
                {
                    "server_time": now,
                    "simulation": simulation_enabled(),
                    "telephony": _telephony_state(),
                    "settings": {
                        "wrap_up_seconds": config.wrap_up_seconds,
                        "offer_timeout_seconds": config.offer_timeout_seconds,
                        "dialing_mode": config.dialing_mode,
                    },
                    "presence": presence_payload(presence, now),
                    "active_call": None if active is None else _active_call_payload(active, now),
                    "recent_calls": [call_payload(c, now, include_agent=False) for c in recent],
                }
            )
        )


class AvailabilityView(APIView):
    """PUT agent/presence/ — the agent changes their own availability."""

    permission_classes = [CanHandleCalls]

    def put(self, request: Request) -> Response:
        data = _valid(AvailabilitySerializer, request.data)
        presence = services.set_availability(request.user, data["state"])
        return _no_store(Response(presence_payload(presence, timezone.now())))


class WrapUpDoneView(APIView):
    """POST agent/presence/ready/ — end after-call work now."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request) -> Response:
        presence = services.finish_wrap_up(request.user)
        return _no_store(Response(presence_payload(presence, timezone.now())))


class DeviceStatusView(APIView):
    """PUT agent/devices/ — the browser reports the result of its audio-device check."""

    permission_classes = [CanHandleCalls]

    def put(self, request: Request) -> Response:
        data = _valid(DeviceStatusSerializer, request.data)
        presence = services.report_device_status(request.user, data["status"])
        return _no_store(Response(presence_payload(presence, timezone.now())))


class AgentCallListView(APIView):
    """GET agent/calls/ — own history. POST agent/calls/ — place an outbound call (preview)."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        return _history_response(request, self, agent_id=request.user.pk, include_agent=False)

    def post(self, request: Request) -> Response:
        data = _valid(PlaceCallSerializer, request.data)
        call = services.place_call(
            request.user,
            data.get("number", ""),
            request_key=data.get("request_key"),
            callback_id=data.get("callback_id"),
            follow_up_id=data.get("follow_up_id"),
        )
        return _no_store(
            Response(
                call_payload(call, timezone.now(), include_agent=False),
                status=status.HTTP_201_CREATED,
            )
        )


class AgentCallDetailView(APIView):
    permission_classes = [CanHandleCalls]

    def get(self, request: Request, call_id) -> Response:
        call = selectors.call_with_events(call_id, agent_id=request.user.pk)
        if call is None:
            raise NotFound()
        return _no_store(Response(call_detail_payload(call, timezone.now())))


class AgentCallActionView(APIView):
    """POST agent/calls/<id>/<action>/ — answer, decline, hold, resume, mute, unmute, hangup."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id, action: str) -> Response:
        call = services.agent_action(request.user, call_id, action)
        return _no_store(Response(call_payload(call, timezone.now(), include_agent=False)))


class AgentCallDtmfView(APIView):
    """POST agent/calls/<id>/dtmf/ — keypad tones on a connected call (digits are not stored)."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id) -> Response:
        data = _valid(DtmfSerializer, request.data)
        call = services.send_dtmf(request.user, call_id, data["digits"])
        return _no_store(Response(call_payload(call, timezone.now(), include_agent=False)))


class TransferTargetsView(APIView):
    """GET agent/transfer-targets/ — colleagues and whether each can take a call now."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        return _no_store(Response({"targets": transfers.transfer_targets(request.user)}))


class AgentTransferView(APIView):
    """POST agent/calls/<id>/transfer/ — start a blind or attended transfer."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id) -> Response:
        data = _valid(TransferSerializer, request.data)
        transfers.start_transfer(
            request.user, call_id, target_agent_id=data["target_agent_id"], mode=data["mode"]
        )
        return _transfer_state(request, call_id)


class AgentTransferStepView(APIView):
    """POST agent/calls/<id>/transfer/complete|cancel/ — finish or cancel an attended transfer."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id, step: str) -> Response:
        if step == "complete":
            transfers.complete_transfer(request.user, call_id)
        elif step == "cancel":
            transfers.cancel_transfer(request.user, call_id)
        else:
            raise NotFound()
        return _transfer_state(request, call_id)


def _transfer_state(request: Request, call_id) -> Response:
    call = selectors.call_with_events(call_id, agent_id=request.user.pk)
    if call is None:  # a completed blind transfer hands the call over: report it ended
        return _no_store(Response({"call": None}))
    now = timezone.now()
    return _no_store(Response({"call": _active_call_payload(call, now)}))


class AgentCallCustomerView(APIView):
    """GET agent/calls/<id>/customer/ — identify the caller of one of the agent's own calls in
    the customer directory. Read-only: an unknown caller is reported as unidentified, never
    created; test calls never consult the directory."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request, call_id) -> Response:
        call = selectors.own_call(call_id, request.user.pk)
        if call is None:
            raise NotFound()
        identification = directory.identify_caller(call.remote_number, test_call=call.is_test)
        return _no_store(Response(caller_payload(identification)))


class AgentCallOutcomeView(APIView):
    """GET / POST agent/calls/<id>/outcome/ — the business outcome of one of the agent's own
    calls (save as lead, follow-up required, wants to order, general enquiry, not interested,
    close without saving)."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request, call_id) -> Response:
        if selectors.own_call(call_id, request.user.pk) is None:
            raise NotFound()
        outcome = selectors.outcome_of(call_id)
        opportunity = None if outcome is None else leads_selectors.opportunity_for_call(call_id)
        return _no_store(Response({"outcome": outcome_payload(outcome, opportunity)}))

    def post(self, request: Request, call_id) -> Response:
        data = _valid(CallOutcomeSerializer, request.data)
        outcome, created = services.record_call_outcome(
            request.user, call_id, context=RequestContext.from_request(request), **data
        )
        opportunity = leads_selectors.opportunity_for_call(call_id)
        return _no_store(
            Response(
                {"outcome": outcome_payload(outcome, opportunity)},
                status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
            )
        )


class AgentCallSimulateView(APIView):
    """POST agent/calls/<id>/simulate/<event>/ — test caller behaviour on own test call."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id, event: str) -> Response:
        call = services.simulate_remote_event(request.user, call_id, event, own_calls_only=True)
        return _no_store(Response(call_payload(call, timezone.now(), include_agent=False)))


class PreviewNextView(APIView):
    """POST agent/preview/next/ — the next record to call (preview dialling; never dials)."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request) -> Response:
        data = _valid(PreviewNextSerializer, request.data)
        now = timezone.now()
        result = preview.next_preview(
            request.user,
            skip_callbacks=frozenset(str(i) for i in data["skip_callbacks"]),
            skip_follow_ups=frozenset(str(i) for i in data["skip_follow_ups"]),
            now=now,
        )
        return _no_store(
            Response(
                {
                    "kind": result.kind,
                    "callback": None
                    if result.callback is None
                    else callback_payload(result.callback, now, agent_id=request.user.pk),
                    "follow_up": None
                    if result.follow_up is None
                    else follow_up_payload(result.follow_up, now),
                    "history": [history_payload(c, now) for c in result.history],
                }
            )
        )


class CallbackListView(APIView):
    """GET agent/callbacks/ — open missed-call callbacks, and the ones this agent reserved."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        query = _valid(PageQuery, request.query_params)
        offset, limit = paging.window(query["page"], query["page_size"])
        now = timezone.now()
        rows = callbacks.list_for_agent(request.user, limit=limit, offset=offset)
        return _no_store(
            Response(
                {
                    "callbacks": [
                        callback_payload(cb, now, agent_id=request.user.pk) for cb in rows
                    ],
                    **paging.info(
                        callbacks.count_for_agent(request.user), query["page"], query["page_size"]
                    ),
                }
            )
        )


class CallbackActionView(APIView):
    """POST agent/callbacks/<id>/reserve|release|close/."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, callback_id, action: str) -> Response:
        if action == "reserve":
            cb = callbacks.reserve(request.user, callback_id)
        elif action == "release":
            cb = callbacks.release(request.user, callback_id)
        elif action == "close":
            data = _valid(CallbackCloseSerializer, request.data)
            cb = callbacks.close(request.user, callback_id, resolved=data["resolved"])
        else:
            raise NotFound()
        return _no_store(Response(callback_payload(cb, timezone.now(), agent_id=request.user.pk)))


class FollowUpListView(APIView):
    """GET agent/follow-ups/[?customer=] — the agent's own open follow-ups (of one customer).
    POST agent/follow-ups/ — schedule a follow-up from the customer profile, without a call."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [CanHandleCalls(), CanViewCustomers()]
        return [CanHandleCalls()]

    def get(self, request: Request) -> Response:
        query = _valid(FollowUpListQuerySerializer, request.query_params)
        offset, limit = paging.window(query["page"], query["page_size"])
        now = timezone.now()
        rows = leads_selectors.follow_ups_of(
            request.user.pk, customer_id=query["customer"], limit=limit, offset=offset
        )
        count = leads_selectors.follow_ups_count(request.user.pk, customer_id=query["customer"])
        return _no_store(
            Response(
                {
                    "follow_ups": [follow_up_payload(o, now) for o in rows],
                    **paging.info(count, query["page"], query["page_size"]),
                }
            )
        )

    def post(self, request: Request) -> Response:
        data = _valid(FollowUpCreateSerializer, request.data)
        opportunity = leads_services.schedule_customer_follow_up(
            request.user, context=RequestContext.from_request(request), **data
        )
        return _no_store(
            Response(follow_up_payload(opportunity, timezone.now()), status=status.HTTP_201_CREATED)
        )


class FollowUpActionView(APIView):
    """POST agent/follow-ups/<id>/schedule|done/."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, opportunity_id, action: str) -> Response:
        if action == "schedule":
            data = _valid(FollowUpScheduleSerializer, request.data)
            opportunity = leads_services.schedule_follow_up(
                request.user,
                opportunity_id,
                data["due_at"],
                context=RequestContext.from_request(request),
            )
        elif action == "done":
            opportunity = leads_services.complete_follow_up(
                request.user, opportunity_id, context=RequestContext.from_request(request)
            )
        else:
            raise NotFound()
        return _no_store(Response(follow_up_payload(opportunity, timezone.now())))


# ------------------------------------------------------------------------------------------
# Operations (Super Admin)
# ------------------------------------------------------------------------------------------
class OverviewView(APIView):
    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        now = timezone.now()
        services.expire_disconnected_agents(now)
        data = selectors.overview(now)
        agents = [
            {
                **row,
                "current_call": None
                if row["current_call"] is None
                else call_payload(row["current_call"], now, include_agent=False),
            }
            for row in data["agent_rows"]
        ]
        config = get_config()
        return _no_store(
            Response(
                {
                    "server_time": now,
                    "day_start": data["day_start"],
                    "simulation": simulation_enabled(),
                    "telephony": _telephony_state(),
                    "settings": {
                        "max_concurrent_calls": config.max_concurrent_calls,
                        "queue_max_length": config.queue_max_length,
                        "wrap_up_seconds": config.wrap_up_seconds,
                    },
                    "agents": data["agents"],
                    "calls": data["calls"],
                    "agent_rows": agents,
                    "live_calls": [call_payload(c, now) for c in data["live_calls"]],
                    "queued_calls": [call_payload(c, now) for c in data["queued_calls"]],
                    "recent_calls": [call_payload(c, now) for c in data["recent_calls"]],
                }
            )
        )


class OperationsCallListView(APIView):
    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        return _history_response(request, self, include_agent=True)


class OperationsCallDetailView(APIView):
    permission_classes = [CanViewOperations]

    def get(self, request: Request, call_id) -> Response:
        call = selectors.call_with_events(call_id)
        if call is None:
            raise NotFound()
        body = call_detail_payload(call, timezone.now())
        outcome = selectors.outcome_of(call_id)
        opportunity = None if outcome is None else leads_selectors.opportunity_for_call(call_id)
        body["outcome"] = outcome_payload(outcome, opportunity)
        return _no_store(Response(body))


class OperationsAgentsView(APIView):
    """GET operations/agents/ — active employees who handle calls (follow-up owners)."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        from apps.accounts.selectors import active_users_with_permission

        agents = (
            active_users_with_permission("calls", "handle_calls")
            .only("id", "full_name")
            .order_by("full_name", "id")
        )
        return _no_store(
            Response({"agents": [{"id": str(a.pk), "full_name": a.full_name} for a in agents]})
        )


class OperationsFollowUpListView(APIView):
    """GET operations/follow-ups/?owner=&state=&page=&page_size= — every employee's open
    follow-ups (G-2), most urgent first, with counts per state."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        from apps.calls import scope

        query = _valid(TeamFollowUpQuerySerializer, request.query_params)
        now = timezone.now()
        data = leads_selectors.team_follow_ups(
            now=now,
            owner_id=query["owner"],
            state=query["state"],
            include_test=scope.test_mode(),
            page=query["page"],
            page_size=query["page_size"],
        )
        data["results"] = [team_follow_up_payload(o, now) for o in data["results"]]
        return _no_store(Response(data))


class OperationsFollowUpActionView(APIView):
    """POST operations/follow-ups/<id>/reassign|schedule|cancel/."""

    permission_classes = [CanViewOperations]

    def post(self, request: Request, opportunity_id, action: str) -> Response:
        context = RequestContext.from_request(request)
        if action == "reassign":
            data = _valid(FollowUpReassignSerializer, request.data)
            opportunity = leads_services.reassign_follow_up(
                request.user, opportunity_id, context=context, **data
            )
        elif action == "schedule":
            data = _valid(FollowUpScheduleSerializer, request.data)
            opportunity = leads_services.supervisor_reschedule_follow_up(
                request.user, opportunity_id, data["due_at"], context=context
            )
        elif action == "cancel":
            data = _valid(ReasonSerializer, request.data)
            opportunity = leads_services.cancel_follow_up(
                request.user, opportunity_id, reason=data["reason"], context=context
            )
        else:
            raise NotFound()
        opportunity = leads_selectors.opportunity_with_owner(opportunity.pk)
        return _no_store(Response(team_follow_up_payload(opportunity, timezone.now())))


class OperationsCallbackListView(APIView):
    """GET operations/callbacks/?state=&page=&page_size= — open and reserved callbacks (G-2)."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        query = _valid(TeamCallbackQuerySerializer, request.query_params)
        now = timezone.now()
        data = callbacks.team_list(
            state=query["state"], page=query["page"], page_size=query["page_size"]
        )
        data["results"] = [team_callback_payload(c, now) for c in data["results"]]
        return _no_store(Response(data))


class OperationsCallbackActionView(APIView):
    """POST operations/callbacks/<id>/release|cancel/."""

    permission_classes = [CanViewOperations]

    def post(self, request: Request, callback_id, action: str) -> Response:
        context = RequestContext.from_request(request)
        if action == "release":
            cb = callbacks.supervisor_release(request.user, callback_id, context=context)
        elif action == "cancel":
            data = _valid(ReasonSerializer, request.data)
            cb = callbacks.supervisor_cancel(
                request.user, callback_id, reason=data["reason"], context=context
            )
        else:
            raise NotFound()
        cb = callbacks.with_holder(cb.pk)
        return _no_store(Response(team_callback_payload(cb, timezone.now())))


class AnalyticsView(APIView):
    """GET operations/analytics/?date_from=&date_to=&include_test= — agent and queue figures
    computed from recorded calls only (test calls excluded unless asked for)."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        data = _valid(AnalyticsFilterSerializer, request.query_params)
        return _no_store(
            Response(
                analytics.agent_performance(
                    data["date_from"], data["date_to"], include_test=data["include_test"]
                )
            )
        )


class TelephonyDiagnosticsView(APIView):
    """GET operations/diagnostics/ — telephony, routing and infrastructure diagnostics.
    MFA-verified Super Admin only; no credentials, numbers or customer records are included."""

    permission_classes = [IsMfaVerifiedSuperAdmin]

    def get(self, request: Request) -> Response:
        return _no_store(Response(diagnostics.telephony_diagnostics()))


class SimulateIncomingView(APIView):
    """POST operations/simulation/incoming-calls/ — a test inbound call enters the queue."""

    permission_classes = [CanViewOperations, CanRunSimulation]

    def post(self, request: Request) -> Response:
        data = _valid(SimulateIncomingSerializer, request.data)
        call = services.simulate_incoming_call(
            request.user,
            number=data["number"],
            request_key=data["request_key"],
            context=RequestContext.from_request(request),
        )
        call = selectors.call_with_events(call.pk)
        return _no_store(
            Response(call_payload(call, timezone.now()), status=status.HTTP_201_CREATED)
        )


class SimulateRemoteEventView(APIView):
    """POST operations/simulation/calls/<id>/<event>/ — test caller behaviour."""

    permission_classes = [CanViewOperations, CanRunSimulation]

    def post(self, request: Request, call_id, event: str) -> Response:
        services.simulate_remote_event(request.user, call_id, event, own_calls_only=False)
        call = selectors.call_with_events(call_id)
        return _no_store(Response(call_payload(call, timezone.now())))


# ------------------------------------------------------------------------------------------
# Provider event intake (machine-to-machine)
# ------------------------------------------------------------------------------------------
class ProviderEventsView(APIView):
    """POST telephony/providers/<code>/events/ — signed provider events (see webhook_intake)."""

    authentication_classes: list = []  # no session or CSRF: the request signature authenticates
    permission_classes = [AllowAny]
    throttle_scope = "telephony_webhook"

    def post(self, request: Request, provider_code: str) -> Response:
        try:
            declared = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            declared = 0
        if not webhook_intake.endpoint_enabled(provider_code):
            raise NotFound()
        if declared > webhook_intake.webhooks.MAX_BODY_BYTES:
            raise webhook_intake.WebhookTooLarge()
        result = webhook_intake.receive(
            provider_code, request.headers, request.body, declared_length=declared
        )
        return _no_store(
            Response(
                {
                    "received": result.received,
                    "applied": result.applied,
                    "duplicates": result.duplicates,
                    "unknown_calls": result.unknown_calls,
                }
            )
        )


class TelephonyStateView(APIView):
    """GET agent/telephony/ - whether calls can be placed (B044 D6: the interface hides calling
    controls while no provider is configured). Same safe summary as the workspace payload."""

    permission_classes = [CanHandleCalls | CanViewOperations]

    def get(self, request: Request) -> Response:
        return _no_store(Response(_telephony_state()))
