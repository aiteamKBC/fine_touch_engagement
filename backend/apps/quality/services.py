"""Quality evaluation use cases (T026)."""

from __future__ import annotations

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.services import record
from apps.calls.models import Call
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.quality import scorecard
from apps.quality.models import DRAFT, SUBMITTED, QualityEvaluation


class EvaluationSubmitted(Conflict):
    code = "evaluation_submitted"
    default_message = "This evaluation has been submitted and can no longer be changed."


class CallNotEvaluable(Conflict):
    code = "call_not_evaluable"
    default_message = "Only answered calls handled by an agent can be evaluated."


def _call(call_id) -> Call:
    call = Call.objects.filter(pk=call_id).first()
    if call is None:
        raise NotFound()
    if call.agent_id is None or call.answered_at is None or call.ended_at is None:
        raise CallNotEvaluable()
    return call


def save_evaluation(
    evaluator,
    call_id,
    *,
    scores: dict,
    comment: str = "",
    submit: bool = False,
    context: RequestContext | None = None,
) -> QualityEvaluation:
    """Create or update the evaluator's draft for a call; `submit` finalises it."""
    call = _call(call_id)
    if call.agent_id == evaluator.pk:
        raise DomainError(
            code="self_evaluation", fields={"call": ["You cannot evaluate yourself."]}
        )
    comment = (comment or "").strip()
    if len(comment) > scorecard.COMMENT_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"comment": [str(scorecard.COMMENT_MAX_LENGTH)]})
    version = scorecard.CURRENT_VERSION
    if submit and not scorecard.is_approved(version):
        raise scorecard.ScorecardNotApproved()
    clean = scorecard.validate_scores(version, scores, complete=submit)
    now = timezone.now()
    with transaction.atomic():
        evaluation = (
            QualityEvaluation.objects.select_for_update()
            .filter(call=call, evaluator=evaluator)
            .first()
        )
        if evaluation is None:
            evaluation = QualityEvaluation(
                call=call,
                agent_id=call.agent_id,
                evaluator=evaluator,
                scorecard_version=version,
                is_test=call.is_test,
                created_at=now,
            )
        elif evaluation.status == SUBMITTED:
            raise EvaluationSubmitted()
        evaluation.scores = clean
        evaluation.comment = comment
        complete = set(clean) == {c["key"] for c in scorecard.describe(version)}
        evaluation.score_percent = scorecard.weighted_percent(version, clean) if complete else None
        if submit:
            evaluation.status = SUBMITTED
            evaluation.submitted_at = now
        try:
            with transaction.atomic():
                evaluation.save()
        except IntegrityError as exc:  # concurrent first save by the same evaluator
            raise Conflict() from exc
        if submit:
            record(
                "quality.evaluation_submitted",
                actor=evaluator,
                target=evaluation,
                context=context,
                metadata={"call_id": str(call.pk), "agent_id": str(call.agent_id)},
            )
    return evaluation


def visible_to(viewer):
    """Evaluations a viewer may see (O-06, 2026-12-18; T026): submitted evaluations, and drafts
    only of their own. A draft is the evaluator's unfinished work: no other user, whatever their
    role, sees it until it is submitted."""
    return Q(status=SUBMITTED) | Q(status=DRAFT, evaluator_id=viewer.pk)


def evaluations_of_call(call_id, viewer) -> list[QualityEvaluation]:
    return list(
        QualityEvaluation.objects.filter(visible_to(viewer), call_id=call_id).select_related(
            "evaluator", "agent"
        )
    )


def evaluation_queue(
    evaluator, *, include_test: bool = False, days: int = 30, limit: int = 50, offset: int = 0
):
    """Answered, ended calls of other agents that have no submitted evaluation yet, newest
    first, with the evaluator's own draft (if any). Returns [(call, draft_or_None)]."""
    calls = _queue(evaluator, include_test=include_test, days=days)
    offset = max(0, offset)
    rows = list(calls[offset : offset + max(1, min(limit, 100))])
    drafts = {
        e.call_id: e
        for e in QualityEvaluation.objects.filter(
            evaluator=evaluator, call_id__in=[c.pk for c in rows], status=DRAFT
        )
    }
    return [(call, drafts.get(call.pk)) for call in rows]


def queue_count(evaluator, *, include_test: bool = False, days: int = 30) -> int:
    return _queue(evaluator, include_test=include_test, days=days).count()


def _queue(evaluator, *, include_test: bool, days: int):
    since = timezone.now() - timedelta(days=days)
    calls = (
        Call.objects.filter(
            agent__isnull=False,
            answered_at__isnull=False,
            ended_at__isnull=False,
            started_at__gte=since,
        )
        .exclude(agent=evaluator)
        .exclude(pk__in=QualityEvaluation.objects.filter(status=SUBMITTED).values("call_id"))
        .select_related("agent")
        .order_by("-started_at", "-id")
    )
    if not include_test:
        calls = calls.exclude(provider="simulated")
    return calls


def evaluations_list(
    viewer,
    *,
    agent_id=None,
    status: str = "",
    include_test: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[QualityEvaluation]:
    qs = _evaluations(
        viewer, agent_id=agent_id, status=status, include_test=include_test
    ).select_related("evaluator", "agent", "call", "call__agent")
    offset = max(0, offset)
    return list(qs.order_by("-created_at", "-id")[offset : offset + max(1, min(limit, 200))])


def evaluations_count(viewer, **filters) -> int:
    return _evaluations(viewer, **filters).count()


def _evaluations(viewer, *, agent_id=None, status: str = "", include_test: bool = False):
    qs = QualityEvaluation.objects.filter(visible_to(viewer))
    if agent_id is not None:
        qs = qs.filter(agent_id=agent_id)
    if status:
        qs = qs.filter(status=status)
    if not include_test:
        qs = qs.filter(is_test=False)
    return qs


def own_submitted(agent_id, *, limit: int = 50) -> list[QualityEvaluation]:
    return list(
        QualityEvaluation.objects.filter(agent_id=agent_id, status=SUBMITTED)
        .select_related("evaluator")
        .order_by("-submitted_at")[: max(1, min(limit, 100))]
    )
