"""Audit write service. Call it inside the same transaction as the change it records (T020 R4)."""

from apps.audit.models import ActorType, AuditEvent, Outcome
from apps.core.request_context import RequestContext

# Keys that must never be stored in audit metadata, whatever a caller passes.
_FORBIDDEN_KEYS = {"password", "token", "raw_token", "secret", "code", "recovery_code"}


def record(
    action: str,
    *,
    actor=None,
    outcome: str = Outcome.SUCCESS,
    target=None,
    target_type: str = "",
    target_id: str = "",
    context: RequestContext | None = None,
    system: bool = False,
    metadata: dict | None = None,
) -> AuditEvent:
    """Insert one audit event. `target` may be a model instance (type and id are derived)."""
    if target is not None:
        target_type = f"{target._meta.app_label}.{target._meta.model_name}"
        target_id = str(target.pk)
    if actor is not None and getattr(actor, "is_authenticated", False):
        actor_type = ActorType.USER
    else:
        actor = None
        actor_type = ActorType.SYSTEM if system else ActorType.ANONYMOUS
    context = context or RequestContext()
    clean_metadata = {k: v for k, v in (metadata or {}).items() if k not in _FORBIDDEN_KEYS}
    return AuditEvent.objects.create(
        actor=actor,
        actor_type=actor_type,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        ip_address=context.ip_address,
        request_id=context.request_id,
        metadata=clean_metadata,
    )
