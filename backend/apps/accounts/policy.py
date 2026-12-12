"""Security policy values (B013 option A, B011, B012, B014 — approved 2026-12-12).

Kept in one module so the documented policy and the enforced policy cannot drift apart.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from apps.accounts.roles import AGENT, SUPER_ADMIN


@dataclass(frozen=True)
class SessionPolicy:
    idle_timeout: timedelta
    absolute_timeout: timedelta


SESSION_POLICIES = {
    SUPER_ADMIN: SessionPolicy(timedelta(minutes=30), timedelta(hours=12)),
    # 8 h shift. "Never cut during a call" applies once telephony exists (Phase 3).
    AGENT: SessionPolicy(timedelta(hours=8), timedelta(hours=12)),
}
# Users without a recognised role get the strictest policy.
DEFAULT_SESSION_POLICY = SESSION_POLICIES[SUPER_ADMIN]
LAST_SEEN_UPDATE_INTERVAL = timedelta(seconds=60)

LOCKOUT_THRESHOLD = 5  # consecutive failures
LOCKOUT_DURATION = timedelta(minutes=15)

INVITATION_TTL = timedelta(hours=48)
PASSWORD_RESET_TTL = timedelta(hours=24)

MFA_PENDING_TTL = timedelta(minutes=5)  # time between password step and MFA step
MFA_MAX_ATTEMPTS = 5  # per pending login; exhausting them counts as a failed login
RECOVERY_CODE_COUNT = 10


def session_policy_for(role: str | None) -> SessionPolicy:
    return SESSION_POLICIES.get(role, DEFAULT_SESSION_POLICY)


def session_expiry_reason(
    policy: SessionPolicy, *, last_seen_at: datetime, expires_at: datetime, now: datetime
) -> str | None:
    """'expired' when the absolute or idle limit has passed, else None."""
    if now >= expires_at:
        return "expired"
    if now - last_seen_at >= policy.idle_timeout:
        return "expired"
    return None


def is_locked(locked_until: datetime | None, now: datetime) -> bool:
    return locked_until is not None and locked_until > now
