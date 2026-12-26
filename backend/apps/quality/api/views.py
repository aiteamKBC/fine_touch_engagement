"""Quality evaluation API (T026). Views handle HTTP only; rules live in apps.quality.services.

- quality/scorecard/                    the current scorecard (criteria keys, maxima, weights).
- operations/calls/<id>/evaluations/    GET: `calls.view_operations`; PUT (own draft, or submit):
                                        `quality.evaluate_calls`.
- agent/evaluations/                    the agent's own submitted evaluations.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require
from apps.calls.permissions import CanHandleCalls, CanViewOperations
from apps.core import paging
from apps.core.paging import PageQuery
from apps.core.request_context import RequestContext
from apps.quality import scorecard, services
from apps.quality.models import STATUSES

CanEvaluateCalls = require("quality.evaluate_calls")


class EvaluationSerializer(serializers.Serializer):
    scores = serializers.DictField(child=serializers.IntegerField(), allow_empty=True)
    comment = serializers.CharField(
        max_length=scorecard.COMMENT_MAX_LENGTH, required=False, default="", allow_blank=True
    )
    submit = serializers.BooleanField(required=False, default=False)


def _person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "full_name": user.full_name}


def evaluation_payload(evaluation, *, include_evaluator: bool = True) -> dict:
    return {
        "id": str(evaluation.pk),
        "call_id": str(evaluation.call_id),
        "agent_id": str(evaluation.agent_id),
        "evaluator": _person(evaluation.evaluator) if include_evaluator else None,
        "scorecard_version": evaluation.scorecard_version,
        "scores": evaluation.scores,
        "score_percent": None
        if evaluation.score_percent is None
        else float(evaluation.score_percent),
        "comment": evaluation.comment,
        "status": evaluation.status,
        "simulated": evaluation.is_test,
        "created_at": evaluation.created_at,
        "submitted_at": evaluation.submitted_at,
    }


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


class ScorecardView(APIView):
    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        return _no_store(
            Response(
                {
                    "version": scorecard.CURRENT_VERSION,
                    "approved": scorecard.is_approved(),
                    "criteria": scorecard.describe(),
                    "comment_max_length": scorecard.COMMENT_MAX_LENGTH,
                }
            )
        )


class CallEvaluationsView(APIView):
    def get_permissions(self):
        if self.request.method == "PUT":
            return [CanViewOperations(), CanEvaluateCalls()]
        return [CanViewOperations()]

    def get(self, request: Request, call_id) -> Response:
        rows = services.evaluations_of_call(call_id, request.user)
        return _no_store(Response({"evaluations": [evaluation_payload(e) for e in rows]}))

    def put(self, request: Request, call_id) -> Response:
        serializer = EvaluationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        evaluation = services.save_evaluation(
            request.user,
            call_id,
            context=RequestContext.from_request(request),
            **serializer.validated_data,
        )
        return _no_store(Response(evaluation_payload(evaluation)))


def _call_summary(call) -> dict:
    return {
        "id": str(call.pk),
        "direction": call.direction,
        "started_at": call.started_at,
        "answered_at": call.answered_at,
        "ended_at": call.ended_at,
        "simulated": call.is_test,
        "agent": _person(call.agent),
    }


class QueueFilter(PageQuery):
    include_test = serializers.BooleanField(required=False, default=False)


class EvaluationListFilter(PageQuery):
    agent = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=STATUSES, required=False, default="")
    include_test = serializers.BooleanField(required=False, default=False)


class EvaluationQueueView(APIView):
    """GET operations/quality/queue/ — answered calls of the last 30 days awaiting evaluation."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        serializer = QueueFilter(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        offset, limit = paging.window(data["page"], data["page_size"])
        rows = services.evaluation_queue(
            request.user, include_test=data["include_test"], limit=limit, offset=offset
        )
        count = services.queue_count(request.user, include_test=data["include_test"])
        return _no_store(
            Response(
                {
                    "calls": [
                        {**_call_summary(call), "my_draft": draft is not None}
                        for call, draft in rows
                    ],
                    **paging.info(count, data["page"], data["page_size"]),
                }
            )
        )


class EvaluationListView(APIView):
    """GET operations/quality/evaluations/ — evaluations with their call, newest first."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        serializer = EvaluationListFilter(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        filters = {
            "agent_id": data.get("agent"),
            "status": data["status"],
            "include_test": data["include_test"],
        }
        offset, limit = paging.window(data["page"], data["page_size"])
        rows = services.evaluations_list(request.user, **filters, limit=limit, offset=offset)
        count = services.evaluations_count(request.user, **filters)
        return _no_store(
            Response(
                {
                    "evaluations": [
                        {**evaluation_payload(e), "call": _call_summary(e.call)} for e in rows
                    ],
                    **paging.info(count, data["page"], data["page_size"]),
                }
            )
        )


class OwnEvaluationsView(APIView):
    permission_classes = [CanHandleCalls]

    def get(self, request: Request) -> Response:
        rows = services.own_submitted(request.user.pk)
        return _no_store(Response({"evaluations": [evaluation_payload(e) for e in rows]}))
