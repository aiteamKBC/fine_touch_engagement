"""Operations API (Phase 3A, T021). Views handle HTTP only and delegate to services (T003).

Contracts: Engineering/API_CONTRACTS.md §4. Every endpoint is authorised on the server:
- agent/...       `calls.handle_calls`, and always scoped to request.user (own presence, own calls);
- operations/...  `calls.view_operations` (Super Admin; MFA is enforced for the role by the
                  session middleware);
- .../simulation/ `calls.run_simulation`, and only while the simulated provider is active.
"""

from __future__ import annotations

from django.utils import timezone
from rest_framework import status
from rest_framework.pagination import CursorPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.calls import selectors, services
from apps.calls.api.serializers import (
    AvailabilitySerializer,
    HistoryFilterSerializer,
    PlaceCallSerializer,
    SimulateIncomingSerializer,
    call_detail_payload,
    call_payload,
    presence_payload,
)
from apps.calls.permissions import CanHandleCalls, CanRunSimulation, CanViewOperations
from apps.core.errors import NotFound
from apps.core.request_context import RequestContext
from apps.presence import selectors as presence_selectors
from apps.telephony.registry import simulation_enabled


def _valid(serializer_class, data) -> dict:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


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
        return _no_store(
            Response(
                {
                    "server_time": now,
                    "simulation": simulation_enabled(),
                    "presence": presence_payload(presence, now),
                    "active_call": None
                    if active is None
                    else call_payload(active, now, include_agent=False),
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


class AgentCallListView(APIView):
    """GET agent/calls/ — own history. POST agent/calls/ — place a (simulated) call."""

    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        return _history_response(request, self, agent_id=request.user.pk, include_agent=False)

    def post(self, request: Request) -> Response:
        data = _valid(PlaceCallSerializer, request.data)
        call = services.place_call(
            request.user, data["number"], request_key=data.get("request_key")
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


class AgentCallSimulateView(APIView):
    """POST agent/calls/<id>/simulate/<event>/ — simulated customer behaviour on own call."""

    permission_classes = [CanHandleCalls]

    def post(self, request: Request, call_id, event: str) -> Response:
        call = services.simulate_remote_event(request.user, call_id, event, own_calls_only=True)
        return _no_store(Response(call_payload(call, timezone.now(), include_agent=False)))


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
        return _no_store(
            Response(
                {
                    "server_time": now,
                    "day_start": data["day_start"],
                    "simulation": simulation_enabled(),
                    "agents": data["agents"],
                    "calls": data["calls"],
                    "agent_rows": agents,
                    "live_calls": [call_payload(c, now) for c in data["live_calls"]],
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
        return _no_store(Response(call_detail_payload(call, timezone.now())))


class SimulateIncomingView(APIView):
    """POST operations/simulation/incoming-calls/ — present a simulated call to an agent."""

    permission_classes = [CanViewOperations, CanRunSimulation]

    def post(self, request: Request) -> Response:
        data = _valid(SimulateIncomingSerializer, request.data)
        call = services.simulate_incoming_call(
            request.user,
            agent_id=data["agent_id"],
            number=data["number"],
            request_key=data["request_key"],
            context=RequestContext.from_request(request),
        )
        call = selectors.call_with_events(call.pk)
        return _no_store(
            Response(call_payload(call, timezone.now()), status=status.HTTP_201_CREATED)
        )


class SimulateRemoteEventView(APIView):
    """POST operations/simulation/calls/<id>/<event>/ — simulated caller behaviour."""

    permission_classes = [CanViewOperations, CanRunSimulation]

    def post(self, request: Request, call_id, event: str) -> Response:
        services.simulate_remote_event(request.user, call_id, event, own_calls_only=False)
        call = selectors.call_with_events(call_id)
        return _no_store(Response(call_payload(call, timezone.now())))
