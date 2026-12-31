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
# Concurrent sessions per account, e.g. the web application and the mobile application
# (B013 revision, owner prompt "Allow Concurrent Web and Mobile Sessions", 2026-12-31). A further
# sign-in is refused while this many live sessions exist; it never ends an existing one. The
# database check constraint `accounts_usersession_slot_valid` must allow exactly 1..this value.
MAX_ACTIVE_SESSIONS = 2

LOCKOUT_THRESHOLD = 5  # consecutive failures
LOCKOUT_DURATION = timedelta(minutes=15)
# Shared office network (owner decision 2026-12-18, "Authentication and Shared Office Network"):
# the B013 lockout of LOCKOUT_THRESHOLD failures applies per account AND source address, so a
# person guessing from one address is stopped after 5 attempts exactly as before, but cannot lock
# the employee out from everywhere. An account-wide lock (all addresses together) still applies at
# ACCOUNT_LOCKOUT_THRESHOLD consecutive failures, against guessing spread over many addresses.
ACCOUNT_LOCKOUT_THRESHOLD = 20
# A request made while the employee has not interacted with the page for this long (background
# refresh of an unattended screen) does not count as activity for the idle timeout (S-02).
CLIENT_IDLE_HEADER = "X-FTEC-Activity"
CLIENT_IDLE_VALUE = "idle"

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
