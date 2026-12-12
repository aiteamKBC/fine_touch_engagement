"""Read-side queries for audit events (data-access layer, T003)."""

from datetime import datetime

from django.db.models import QuerySet

from apps.audit.models import AuditEvent


def audit_events(
    *,
    actor_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    action_prefix: str | None = None,
    outcome: str | None = None,
    since: datetime | None = None,
) -> QuerySet[AuditEvent]:
    qs = AuditEvent.objects.select_related("actor")
    if actor_id:
        qs = qs.filter(actor_id=actor_id)
    if target_type:
        qs = qs.filter(target_type=target_type)
    if target_id:
        qs = qs.filter(target_id=target_id)
    if action_prefix:
        qs = qs.filter(action__startswith=action_prefix)
    if outcome:
        qs = qs.filter(outcome=outcome)
    if since:
        qs = qs.filter(occurred_at__gte=since)
    return qs


def events_about_user(user_id: str) -> QuerySet[AuditEvent]:
    """Events where the user is the actor or the target."""
    from django.db.models import Q

    return AuditEvent.objects.select_related("actor").filter(
        Q(actor_id=user_id) | Q(target_type="accounts.user", target_id=str(user_id))
    )
