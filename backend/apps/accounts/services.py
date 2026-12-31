"""Identity and access use cases (Phase 2). Business logic only: no HTTP objects returned (T003).

Transaction rules (T020, approved 2026-12-12):
- one use case = one `transaction.atomic()` block;
- rows are locked (`select_for_update`) before state changes; unique constraints are the final
  arbiter of races;
- the audit event is written in the same transaction as the change;
- no external I/O inside transactions (links are returned to the caller, not sent).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime

from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts import crypto, policy, totp
from apps.accounts.models import (
    Invitation,
    Language,
    MfaDevice,
    MfaRecoveryCode,
    PasswordReset,
    RevokedReason,
    User,
    UserSession,
)
from apps.accounts.roles import ROLES, SUPER_ADMIN, requires_mfa, role_of
from apps.accounts.signals import sessions_ended
from apps.accounts.tokens import hash_token, new_token
from apps.audit.models import Outcome
from apps.audit.services import record
from apps.core.errors import AuthenticationFailed, Conflict, DomainError, Forbidden, NotFound
from apps.core.request_context import SYSTEM_CONTEXT, RequestContext

PENDING_LOGIN_KEY = "ftec_pending_login"
USER_TARGET = "accounts.user"


# ---------------------------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------------------------
class InvalidLink(DomainError):
    code = "invalid_link"
    default_message = _("This link is invalid, has expired or has already been used.")


class MfaRequired(DomainError):
    status_code = 401
    code = "mfa_failed"
    default_message = _("The verification code is not valid.")


class LoginStepExpired(DomainError):
    status_code = 401
    code = "login_step_expired"
    default_message = _("Your sign-in attempt expired. Please sign in again.")


class SessionLimitReached(Conflict):
    code = "session_limit_reached"
    default_message = _(
        "This account is already signed in on two devices. Sign out on one of them, or wait "
        "until that session ends, then try again."
    )


class LastSuperAdmin(Conflict):
    code = "last_super_admin"
    default_message = _("The last active Super Admin cannot be suspended or demoted.")


class SelfAction(Forbidden):
    code = "self_action_forbidden"
    default_message = _("You cannot perform this action on your own account.")


class PrivilegedRecoveryForbidden(Forbidden):
    code = "privileged_recovery_forbidden"
    default_message = _(
        "Password and two-factor recovery for Super Admin accounts is not available in the "
        "application. Use the audited break-glass procedure."
    )


def _password_errors(password: str, user) -> None:
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise DomainError(
            _("The password does not meet the requirements."),
            code="weak_password",
            fields={"password": list(exc.messages)},
        ) from exc


# ---------------------------------------------------------------------------------------------
# Sessions (B013: up to MAX_ACTIVE_SESSIONS concurrent sessions per user, each with its own
# idle and absolute limits; revision 2026-12-31)
# ---------------------------------------------------------------------------------------------
def _signal_if_no_session_left(user, reason: str) -> None:
    """`sessions_ended` means the user has no active session left (another device may still be
    signed in, in which case presence and agent activity continue)."""
    if not UserSession.objects.filter(user=user, revoked_at__isnull=True).exists():
        sessions_ended.send(sender=User, user=user, reason=reason)


def _free_session_slot(request, user, *, now) -> int | None:
    """Return a free session slot for a new sign-in, or None when the limit is reached.

    The caller holds the user row lock (`begin_login` and `_pending_user` take it), so two
    concurrent sign-ins of the same account are serialised; the (user, slot) unique constraint
    is the final arbiter. Sessions that can no longer be used are ended first, without the
    `sessions_ended` signal (the user is signing in):
    - the session of this very browser or app (signing in again there replaces it);
    - sessions whose Django session no longer exists or has expired;
    - sessions past their idle or absolute limit.
    A live session on another device is never ended here.
    """
    active = list(
        UserSession.objects.select_for_update().filter(user=user, revoked_at__isnull=True)
    )
    if not active:
        return 1
    current = request.session.session_key
    live = set(
        Session.objects.filter(
            session_key__in=[s.session_key for s in active], expire_date__gt=now
        ).values_list("session_key", flat=True)
    )
    session_policy = policy.session_policy_for(role_of(user))
    used: set[int] = set()
    for session in active:
        if current and session.session_key == current:
            reason = RevokedReason.SUPERSEDED
        elif session.session_key not in live or policy.session_expiry_reason(
            session_policy,
            last_seen_at=session.last_seen_at,
            expires_at=session.expires_at,
            now=now,
        ):
            reason = RevokedReason.EXPIRED
        else:
            used.add(session.slot)
            continue
        UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(
            revoked_at=now, revoked_reason=reason
        )
        if reason == RevokedReason.EXPIRED:
            Session.objects.filter(session_key=session.session_key).delete()
            record("auth.session_expired", actor=user, target=user, system=False)
    free = [slot for slot in range(1, policy.MAX_ACTIVE_SESSIONS + 1) if slot not in used]
    return free[0] if free else None


def _session_limit_reached(request, user, context: RequestContext) -> bool:
    """True (and the refusal audited) when the account already has the maximum number of live
    sessions. The caller commits, then raises `SessionLimitReached`."""
    if _free_session_slot(request, user, now=timezone.now()) is not None:
        return False
    request.session.pop(PENDING_LOGIN_KEY, None)
    record(
        "auth.login_failed",
        target=user,
        outcome=Outcome.DENIED,
        context=context,
        metadata={"reason": "session_limit", "limit": policy.MAX_ACTIVE_SESSIONS},
    )
    return True


def _revoke_sessions(user, reason: str, *, except_key: str | None = None) -> int:
    """Revoke the user's active sessions (all of them, on every device, except `except_key`)
    and delete their Django session rows."""
    now = timezone.now()
    active = UserSession.objects.select_for_update().filter(user=user, revoked_at__isnull=True)
    if except_key:
        active = active.exclude(session_key=except_key)
    keys = list(active.values_list("session_key", flat=True))
    if not keys:
        return 0
    Session.objects.filter(session_key__in=keys).delete()
    count = active.update(revoked_at=now, revoked_reason=reason)
    if except_key is None and reason != RevokedReason.SUPERSEDED:
        # No session remains (a superseding sign-in keeps the user signed in).
        sessions_ended.send(sender=User, user=user, reason=reason)
    return count


def validate_active_session(
    user, session_key: str | None, *, activity: bool = True
) -> UserSession | None:
    """Return the active UserSession if it is still valid; revoke it when it has expired.

    Called by `SessionEnforcementMiddleware` on every authenticated request.
    """
    if not session_key:
        return None
    now = timezone.now()
    session = UserSession.objects.filter(
        session_key=session_key, user=user, revoked_at__isnull=True
    ).first()
    if session is None:
        return None
    role = role_of(user)
    if role is None:
        # No application role (removed, ambiguous, or a native superuser/staff account): the
        # session is not valid for the application.
        with transaction.atomic():
            UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(
                revoked_at=now, revoked_reason=RevokedReason.ROLE_CHANGED
            )
            _signal_if_no_session_left(user, RevokedReason.ROLE_CHANGED)
        return None
    reason = policy.session_expiry_reason(
        policy.session_policy_for(role),
        last_seen_at=session.last_seen_at,
        expires_at=session.expires_at,
        now=now,
    )
    if reason:
        with transaction.atomic():
            UserSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(
                revoked_at=now, revoked_reason=RevokedReason.EXPIRED
            )
            record("auth.session_expired", actor=user, target=user, system=False)
            _signal_if_no_session_left(user, RevokedReason.EXPIRED)
        return None
    if requires_mfa(role) and not session.mfa_verified:
        # e.g. promoted to Super Admin while signed in without MFA: force a new sign-in.
        return None
    # Only requests made while the employee is using the page extend the idle timeout; the
    # background refresh of an unattended screen does not (S-02, 2026-12-18).
    if activity and now - session.last_seen_at >= policy.LAST_SEEN_UPDATE_INTERVAL:
        UserSession.objects.filter(pk=session.pk).update(last_seen_at=now)
    return session


def _start_session(request, user, *, mfa_verified: bool, context: RequestContext) -> None:
    """Log the user in (rotating the session key) and register the new session in a free slot.

    Other live sessions of the user (another device) are kept. Callers hold the user row lock and
    have checked `_session_limit_reached` first, so the limit error below is only a safeguard.
    """
    now = timezone.now()
    role = role_of(user)
    slot = _free_session_slot(request, user, now=now)
    if slot is None:
        raise SessionLimitReached()
    request.session.pop(PENDING_LOGIN_KEY, None)
    previous_key = request.session.session_key
    django_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if previous_key and request.session.session_key == previous_key:
        # Django keeps the key when the same user signs in again on an already signed-in
        # browser or app; always rotate, since the ended session's key stays on record.
        request.session.cycle_key()
    request.session.set_expiry(
        int(policy.session_policy_for(role).absolute_timeout.total_seconds())
    )
    request.session.save()
    UserSession.objects.create(
        user=user,
        session_key=request.session.session_key,
        slot=slot,
        created_at=now,
        last_seen_at=now,
        expires_at=now + policy.session_policy_for(role).absolute_timeout,
        mfa_verified=mfa_verified,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
    )
    User.objects.filter(pk=user.pk).update(failed_login_count=0, locked_until=None)
    _clear_source_failures(user, context)
    record(
        "auth.login",
        actor=user,
        target=user,
        context=context,
        metadata={"mfa": mfa_verified, "role": role},
    )


# ---------------------------------------------------------------------------------------------
# Authentication (T004; B013 lockout)
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class LoginResult:
    status: str  # "authenticated" | "mfa_required" | "mfa_enrollment_required"
    user: User | None = None


def _source_key(user: User, context: RequestContext, kind: str) -> str:
    """Cache key of the per-source lockout state (the address is hashed, never stored raw)."""
    ip = (context.ip_address or "unknown").encode()
    return f"auth:{kind}:{user.pk}:{hashlib.sha256(ip).hexdigest()[:32]}"


def source_locked(user: User, context: RequestContext) -> bool:
    """True while this account is locked for this source address (B013 per source)."""
    return bool(cache.get(_source_key(user, context, "lock")))


def _clear_source_failures(user: User, context: RequestContext) -> None:
    cache.delete_many([_source_key(user, context, "fail"), _source_key(user, context, "lock")])


def _register_failure(
    user: User,
    context: RequestContext,
    reason: str,
    *,
    action: str = "auth.login_failed",
    metadata: dict | None = None,
    account_threshold: int = policy.ACCOUNT_LOCKOUT_THRESHOLD,
) -> None:
    """Count a failed attempt; lock the account for this source at the B013 threshold, and for
    every source at `account_threshold` (MFA code failures use the B013 threshold account-wide:
    the password is already proven, so a lockout there cannot be caused by a stranger).

    Password failures and MFA code failures share these counters, so parallel sign-in attempts
    cannot multiply the number of guesses. Caller holds the row lock.
    """
    now = timezone.now()
    ttl = int(policy.LOCKOUT_DURATION.total_seconds())
    fail_key = _source_key(user, context, "fail")
    cache.add(fail_key, 0, ttl)
    try:
        source_failures = cache.incr(fail_key)
    except ValueError:  # expired between add and incr
        cache.set(fail_key, 1, ttl)
        source_failures = 1
    source_lock = source_failures >= policy.LOCKOUT_THRESHOLD
    if source_lock:
        cache.set(_source_key(user, context, "lock"), True, ttl)
        cache.delete(fail_key)
    user.failed_login_count += 1
    locked = user.failed_login_count >= account_threshold
    if locked:
        user.locked_until = now + policy.LOCKOUT_DURATION
        user.failed_login_count = 0
    user.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
    record(
        action,
        actor=None,
        target=user,
        outcome=Outcome.FAILURE,
        context=context,
        metadata={"reason": reason, **(metadata or {})},
    )
    if locked or source_lock:
        record(
            "auth.account_locked",
            target=user,
            outcome=Outcome.DENIED,
            context=context,
            metadata={"scope": "account" if locked else "source"},
        )


def _check_password(user: User, password: str) -> bool:
    """Verify a password with the same hashing cost whatever the account's state.

    Django returns immediately for an unusable password (accounts not yet activated); hashing a
    throwaway value keeps the response time the same, so timing does not reveal account state.
    """
    if not user.has_usable_password():
        User().set_password(password)
        return False
    return user.check_password(password)


def begin_login(request, email: str, password: str) -> LoginResult:
    """Password step. Super Admins continue with MFA; others are signed in directly.

    Failure bookkeeping (attempt counter, lockout, audit) commits before the error is raised,
    so a failed attempt is never rolled back. The password is hashed on every path (unknown
    email, locked, inactive) so response timing does not reveal whether an account exists or
    is locked.
    """
    context = RequestContext.from_request(request)
    normalized = User.objects.normalize_email(email)
    now = timezone.now()
    limit_reached = False
    with transaction.atomic():
        user = (
            User.objects.select_for_update(of=("self",))
            .filter(email=normalized)
            .prefetch_related("groups")
            .first()
        )
        if user is None:
            User().set_password(password)  # equalise timing with the existing-user path
            password_ok = False
        else:
            password_ok = _check_password(user, password)
        if user is None:
            record(
                "auth.login_failed",
                outcome=Outcome.FAILURE,
                context=context,
                metadata={"reason": "unknown_email"},
            )
        elif policy.is_locked(user.locked_until, now) or source_locked(user, context):
            record(
                "auth.login_failed",
                target=user,
                outcome=Outcome.DENIED,
                context=context,
                metadata={"reason": "locked"},
            )
        elif not password_ok:
            _register_failure(user, context, "bad_password")
        elif not user.is_active or role_of(user) is None:
            reason = "inactive" if not user.is_active else "no_role"
            if user.is_superuser or user.is_staff:
                reason = "native_superuser"  # not an application account (T005)
            record(
                "auth.login_failed",
                target=user,
                outcome=Outcome.DENIED,
                context=context,
                metadata={"reason": reason},
            )
        elif _session_limit_reached(request, user, context):
            limit_reached = True  # checked before MFA so the employee is told at once
        elif requires_mfa(role_of(user)):
            enrolled = MfaDevice.objects.filter(
                user=user, revoked_at__isnull=True, confirmed_at__isnull=False
            ).exists()
            request.session.cycle_key()
            request.session[PENDING_LOGIN_KEY] = {
                "user_id": str(user.pk),
                "started": now.timestamp(),
                "attempts": 0,
                "stage": "verify" if enrolled else "enroll",
            }
            record("auth.password_verified", target=user, context=context)
            return LoginResult("mfa_required" if enrolled else "mfa_enrollment_required", user)
        else:
            _start_session(request, user, mfa_verified=False, context=context)
            return LoginResult("authenticated", user)
    if limit_reached:  # the refusal is audited (committed) before the error is returned
        raise SessionLimitReached()
    raise AuthenticationFailed()


def _pending_user(request, *, stage: str) -> tuple[User, dict]:
    pending = request.session.get(PENDING_LOGIN_KEY)
    if not pending or pending.get("stage") != stage:
        raise LoginStepExpired()
    started = datetime.fromtimestamp(pending["started"], tz=UTC)
    if timezone.now() - started > policy.MFA_PENDING_TTL:
        request.session.pop(PENDING_LOGIN_KEY, None)
        raise LoginStepExpired()
    user = (
        User.objects.select_for_update(of=("self",))
        .filter(pk=pending["user_id"], is_active=True)
        .prefetch_related("groups")
        .first()
    )
    if user is None or role_of(user) is None:
        request.session.pop(PENDING_LOGIN_KEY, None)
        raise LoginStepExpired()
    if policy.is_locked(user.locked_until, timezone.now()):
        # The account locked after this challenge started (for example through failures in a
        # parallel challenge): every open challenge for the account ends.
        request.session.pop(PENDING_LOGIN_KEY, None)
        raise LoginStepExpired()
    return user, pending


def _mfa_failure(request, user: User, pending: dict, context: RequestContext) -> None:
    """Every wrong code counts against the account's lockout counter (B013), not only against
    this challenge, so concurrent challenges cannot multiply the number of guesses."""
    pending["attempts"] += 1
    _register_failure(
        user,
        context,
        "mfa_code",
        action="auth.mfa_failed",
        metadata={"attempt": pending["attempts"]},
        account_threshold=policy.LOCKOUT_THRESHOLD,
    )
    if pending["attempts"] >= policy.MFA_MAX_ATTEMPTS or policy.is_locked(
        user.locked_until, timezone.now()
    ):
        request.session.pop(PENDING_LOGIN_KEY, None)
    else:
        request.session[PENDING_LOGIN_KEY] = pending


def verify_mfa(request, *, code: str = "", recovery_code: str = "") -> User:
    """Second step for enrolled users: a TOTP code or a single-use recovery code."""
    context = RequestContext.from_request(request)
    # Failure bookkeeping must survive the error: the transaction commits, then we raise.
    limit_reached = False
    with transaction.atomic():
        user, pending = _pending_user(request, stage="verify")
        # Another device may have signed in since the password step (the limit is re-checked
        # under the user row lock before the code is accepted).
        limit_reached = _session_limit_reached(request, user, context)
    if limit_reached:
        raise SessionLimitReached()
    with transaction.atomic():
        user, pending = _pending_user(request, stage="verify")
        device = (
            MfaDevice.objects.select_for_update()
            .filter(user=user, revoked_at__isnull=True, confirmed_at__isnull=False)
            .first()
        )
        if device is None:
            request.session.pop(PENDING_LOGIN_KEY, None)
            raise LoginStepExpired()
        if recovery_code:
            if _use_recovery_code(user, recovery_code):
                _start_session(request, user, mfa_verified=True, context=context)
                record("auth.mfa_recovery_code_used", actor=user, target=user, context=context)
                return user
        else:
            counter = totp.verify(
                crypto.decrypt(device.secret_encrypted),
                code,
                last_used_counter=device.last_used_counter,
            )
            if counter is not None:
                device.last_used_counter = counter
                device.save(update_fields=["last_used_counter"])
                _start_session(request, user, mfa_verified=True, context=context)
                return user
        _mfa_failure(request, user, pending, context)
    raise MfaRequired()


def _normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _hash_recovery_code(code: str) -> str:
    return hashlib.sha256(_normalize_recovery_code(code).encode("ascii")).hexdigest()


def _use_recovery_code(user: User, code: str) -> bool:
    if not _normalize_recovery_code(code):
        return False
    row = (
        MfaRecoveryCode.objects.select_for_update()
        .filter(
            user=user,
            code_hash=_hash_recovery_code(code),
            used_at__isnull=True,
            revoked_at__isnull=True,
        )
        .first()
    )
    if row is None:
        return False
    row.used_at = timezone.now()
    row.save(update_fields=["used_at"])
    return True


_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I


def _new_recovery_codes(user: User) -> list[str]:
    """Revoke existing codes and create a fresh set; returns the raw codes (shown once)."""
    now = timezone.now()
    MfaRecoveryCode.objects.filter(user=user, used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now
    )
    codes = []
    for _index in range(policy.RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(12))
        codes.append(f"{raw[:4]}-{raw[4:8]}-{raw[8:]}")
    MfaRecoveryCode.objects.bulk_create(
        [MfaRecoveryCode(user=user, code_hash=_hash_recovery_code(c)) for c in codes]
    )
    return codes


@dataclass(frozen=True)
class EnrollmentStart:
    secret: str
    provisioning_uri: str
    qr_svg: str  # rendered locally; the secret never leaves the server except to this user


def start_mfa_enrollment(request) -> EnrollmentStart:
    """Create (or replace) the unconfirmed TOTP device during the enrollment login step."""
    context = RequestContext.from_request(request)
    with transaction.atomic():
        user, _pending = _pending_user(request, stage="enroll")
        if MfaDevice.objects.filter(
            user=user, revoked_at__isnull=True, confirmed_at__isnull=False
        ).exists():
            request.session.pop(PENDING_LOGIN_KEY, None)
            raise LoginStepExpired()
        secret = totp.generate_secret()
        device = MfaDevice.objects.select_for_update().filter(
            user=user, revoked_at__isnull=True
        ).first() or MfaDevice(user=user)
        device.secret_encrypted = crypto.encrypt(secret)
        device.created_at = timezone.now()
        device.last_used_counter = None
        device.save()
        record("auth.mfa_enrollment_started", target=user, context=context)
    uri = totp.provisioning_uri(secret, user.email)
    return EnrollmentStart(secret, uri, totp.qr_svg(uri))


def confirm_mfa_enrollment(request, code: str) -> tuple[User, list[str]]:
    context = RequestContext.from_request(request)
    with transaction.atomic():
        user, _pending = _pending_user(request, stage="enroll")
        limit_reached = _session_limit_reached(request, user, context)
    if limit_reached:
        raise SessionLimitReached()
    with transaction.atomic():
        user, pending = _pending_user(request, stage="enroll")
        device = (
            MfaDevice.objects.select_for_update()
            .filter(user=user, revoked_at__isnull=True, confirmed_at__isnull=True)
            .first()
        )
        if device is None:
            raise DomainError(_("Start the authenticator setup first."), code="mfa_not_started")
        counter = totp.verify(crypto.decrypt(device.secret_encrypted), code)
        if counter is not None:
            device.confirmed_at = timezone.now()
            device.last_used_counter = counter
            device.save(update_fields=["confirmed_at", "last_used_counter"])
            codes = _new_recovery_codes(user)
            record("auth.mfa_enrolled", actor=user, target=user, context=context)
            _start_session(request, user, mfa_verified=True, context=context)
            return user, codes
        _mfa_failure(request, user, pending, context)
    raise MfaRequired()


def regenerate_recovery_codes(request, user: User, code: str) -> list[str]:
    """Signed-in user replaces their recovery codes; requires a current TOTP code."""
    context = RequestContext.from_request(request)
    with transaction.atomic():
        device = (
            MfaDevice.objects.select_for_update()
            .filter(user=user, revoked_at__isnull=True, confirmed_at__isnull=False)
            .first()
        )
        if device is None:
            raise Conflict(_("Two-factor authentication is not set up."), code="mfa_not_enrolled")
        counter = totp.verify(
            crypto.decrypt(device.secret_encrypted),
            code,
            last_used_counter=device.last_used_counter,
        )
        if counter is None:
            record(
                "auth.mfa_failed",
                actor=user,
                target=user,
                outcome=Outcome.FAILURE,
                context=context,
                metadata={"purpose": "regenerate_codes"},
            )
        else:
            device.last_used_counter = counter
            device.save(update_fields=["last_used_counter"])
            codes = _new_recovery_codes(user)
            record("auth.mfa_recovery_codes_regenerated", actor=user, target=user, context=context)
            return codes
    raise MfaRequired()


def logout(request) -> None:
    context = RequestContext.from_request(request)
    user = request.user if request.user.is_authenticated else None
    with transaction.atomic():
        if user is not None and request.session.session_key:
            UserSession.objects.filter(
                session_key=request.session.session_key, revoked_at__isnull=True
            ).update(revoked_at=timezone.now(), revoked_reason=RevokedReason.LOGOUT)
            record("auth.logout", actor=user, target=user, context=context)
            # Only this device signs out; another device stays signed in.
            _signal_if_no_session_left(user, RevokedReason.LOGOUT)
    django_logout(request)


def change_own_password(request, current_password: str, new_password: str) -> None:
    user = request.user
    context = RequestContext.from_request(request)
    wrong_current = False
    old_key = request.session.session_key
    with transaction.atomic():
        locked = User.objects.select_for_update().get(pk=user.pk)
        if not locked.check_password(current_password):
            record(
                "accounts.password_change_failed",
                actor=user,
                target=user,
                outcome=Outcome.FAILURE,
                context=context,
            )
            wrong_current = True
        else:
            _password_errors(new_password, locked)
            locked.set_password(new_password)
            locked.save(update_fields=["password", "updated_at"])
            _revoke_sessions(
                locked, RevokedReason.PASSWORD_CHANGED, except_key=request.session.session_key
            )
            record("accounts.password_changed", actor=user, target=user, context=context)
    if wrong_current:
        message = _("The current password is incorrect.")
        raise DomainError(
            message, code="invalid_current_password", fields={"current_password": [str(message)]}
        )
    update_session_auth_hash(request, locked)
    # The session key rotates; keep this device's UserSession row pointing at its live session.
    UserSession.objects.filter(user=locked, session_key=old_key, revoked_at__isnull=True).update(
        session_key=request.session.session_key
    )


def set_own_language(user: User, language: str) -> User:
    if language not in Language.values:
        raise DomainError(code="invalid_language", fields={"preferred_language": ["ar | en"]})
    User.objects.filter(pk=user.pk).update(preferred_language=language)
    user.preferred_language = language
    return user


# ---------------------------------------------------------------------------------------------
# Invitations and password recovery (B011; B012 option C — manual single-use links)
# ---------------------------------------------------------------------------------------------
def _issue_invitation(
    user: User, actor: User | None, context: RequestContext
) -> tuple[Invitation, str]:
    now = timezone.now()
    Invitation.objects.select_for_update().filter(
        user=user, accepted_at__isnull=True, revoked_at__isnull=True
    ).update(revoked_at=now, revoked_by=actor)
    raw, digest = new_token()
    invitation = Invitation.objects.create(
        user=user,
        token_hash=digest,
        created_at=now,
        expires_at=now + policy.INVITATION_TTL,
        created_by=actor,
    )
    record(
        "accounts.invitation_issued",
        actor=actor,
        system=actor is None,
        target=user,
        context=context,
        metadata={
            "invitation_id": str(invitation.pk),
            "expires_at": invitation.expires_at.isoformat(),
        },
    )
    return invitation, raw


def _open_token(model, raw: str):
    """Lock the open token row matching `raw`, or raise InvalidLink."""
    if not raw or len(raw) > 128:
        raise InvalidLink()
    used_field = "accepted_at" if model is Invitation else "used_at"
    row = (
        model.objects.select_for_update()
        .select_related("user")
        .filter(
            token_hash=hash_token(raw), revoked_at__isnull=True, **{f"{used_field}__isnull": True}
        )
        .first()
    )
    if row is None or row.expires_at <= timezone.now():
        raise InvalidLink()
    return row


def inspect_invitation(raw: str) -> User:
    with transaction.atomic():
        invitation = _open_token(Invitation, raw)
        if invitation.user.is_active or invitation.user.suspended_at:
            raise InvalidLink()
        return invitation.user


def accept_invitation(request, raw: str, password: str) -> User:
    context = RequestContext.from_request(request)
    with transaction.atomic():
        invitation = _open_token(Invitation, raw)
        user = User.objects.select_for_update().get(pk=invitation.user_id)
        if user.is_active or user.suspended_at:
            raise InvalidLink()
        _password_errors(password, user)
        now = timezone.now()
        user.set_password(password)
        user.is_active = True
        user.failed_login_count = 0
        user.locked_until = None
        user.save()
        invitation.accepted_at = now
        invitation.save(update_fields=["accepted_at"])
        record("accounts.invitation_accepted", actor=user, target=user, context=context)
        record("accounts.user_activated", actor=user, target=user, context=context)
    return user


def inspect_password_reset(raw: str) -> User:
    with transaction.atomic():
        reset = _open_token(PasswordReset, raw)
        if not reset.user.is_active:
            raise InvalidLink()
        return reset.user


def complete_password_reset(request, raw: str, password: str) -> User:
    context = RequestContext.from_request(request)
    with transaction.atomic():
        reset = _open_token(PasswordReset, raw)
        user = User.objects.select_for_update().get(pk=reset.user_id)
        if not user.is_active:
            raise InvalidLink()
        _password_errors(password, user)
        user.set_password(password)
        user.failed_login_count = 0
        user.locked_until = None
        user.save()
        reset.used_at = timezone.now()
        reset.save(update_fields=["used_at"])
        _revoke_sessions(user, RevokedReason.PASSWORD_CHANGED)
        record("accounts.password_reset_completed", actor=None, target=user, context=context)
    return user


def _issue_password_reset(
    user: User, actor: User | None, context: RequestContext
) -> tuple[PasswordReset, str]:
    now = timezone.now()
    PasswordReset.objects.select_for_update().filter(
        user=user, used_at__isnull=True, revoked_at__isnull=True
    ).update(revoked_at=now)
    raw, digest = new_token()
    reset = PasswordReset.objects.create(
        user=user,
        token_hash=digest,
        created_at=now,
        expires_at=now + policy.PASSWORD_RESET_TTL,
        created_by=actor,
    )
    record(
        "accounts.password_reset_issued",
        actor=actor,
        system=actor is None,
        target=user,
        context=context,
        metadata={"expires_at": reset.expires_at.isoformat()},
    )
    return reset, raw


# ---------------------------------------------------------------------------------------------
# User management by the Super Admin (B011, T005; requires accounts.manage_users)
# ---------------------------------------------------------------------------------------------
def _role_group(role: str) -> Group:
    if role not in ROLES:
        raise DomainError(_("Unknown role."), code="invalid_role", fields={"role": [role]})
    try:
        return Group.objects.get(name=role)
    except Group.DoesNotExist as exc:  # seeded by migration accounts.0003
        raise Conflict(_("Roles are not configured."), code="roles_missing") from exc


def _lock_user(user_id) -> User:
    user = (
        User.objects.select_for_update(of=("self",))
        .filter(pk=user_id)
        .prefetch_related("groups")
        .first()
    )
    if user is None:
        raise NotFound()
    return user


# Transaction-scoped PostgreSQL advisory lock that serialises changes to who holds the
# Super Admin role or is active (role changes, suspension, reactivation, bootstrap, recovery).
# Taking it first, before any row lock, gives every such transaction the same lock order, so two
# administrators acting on each other at the same time wait instead of deadlocking. It is
# released automatically at commit or rollback (safe with Neon's transaction pooling).
PRIVILEGED_CHANGE_LOCK_ID = 4_604_544_302_000_001


def _serialize_privileged_changes() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [PRIVILEGED_CHANGE_LOCK_ID])


def _is_privileged(user: User) -> bool:
    """Accounts recovered only through break-glass (review finding S2); see the selector."""
    from apps.accounts.selectors import is_privileged

    return is_privileged(user)


def _deny_privileged_recovery(actor: User, user: User, action: str, context) -> None:
    record(
        "accounts.privileged_recovery_denied",
        actor=actor,
        target=user,
        outcome=Outcome.DENIED,
        context=context,
        metadata={"requested": action},
    )


def _ensure_not_last_super_admin(user: User) -> None:
    """Raise if `user` is the only active Super Admin. Locks all active Super Admin rows."""
    if role_of(user) != SUPER_ADMIN or not user.is_active:
        return
    others = list(
        User.objects.select_for_update(of=("self",))
        .filter(groups__name=SUPER_ADMIN, is_active=True)
        .exclude(pk=user.pk)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if not others:
        raise LastSuperAdmin()


@dataclass(frozen=True)
class IssuedLink:
    user: User
    path: str
    expires_at: datetime


def create_user(
    actor: User,
    *,
    email: str,
    full_name: str,
    role: str,
    preferred_language: str = Language.ARABIC,
    context: RequestContext,
) -> IssuedLink:
    from apps.accounts.tokens import invitation_path

    email = User.objects.normalize_email(email)
    full_name = (full_name or "").strip()
    if not email or not full_name:
        raise DomainError(code="validation_error", fields={"email": [], "full_name": []})
    group = _role_group(role)
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email, full_name=full_name, preferred_language=preferred_language
            )
            user.groups.set([group])
            record(
                "accounts.user_created",
                actor=actor,
                target=user,
                context=context,
                metadata={"role": role},
            )
            invitation, raw = _issue_invitation(user, actor, context)
    except IntegrityError as exc:
        raise Conflict(
            _("An account with this email address already exists."),
            code="email_taken",
            fields={"email": [str(_("An account with this email address already exists."))]},
        ) from exc
    return IssuedLink(user, invitation_path(raw), invitation.expires_at)


def update_user_profile(
    actor: User,
    user_id,
    *,
    full_name: str | None = None,
    preferred_language: str | None = None,
    context: RequestContext,
) -> User:
    with transaction.atomic():
        user = _lock_user(user_id)
        changes = {}
        if full_name is not None and full_name.strip() and full_name.strip() != user.full_name:
            changes["full_name"] = [user.full_name, full_name.strip()]
            user.full_name = full_name.strip()
        if preferred_language is not None and preferred_language != user.preferred_language:
            if preferred_language not in Language.values:
                raise DomainError(code="invalid_language")
            changes["preferred_language"] = [user.preferred_language, preferred_language]
            user.preferred_language = preferred_language
        if changes:
            user.save()
            record(
                "accounts.user_updated",
                actor=actor,
                target=user,
                context=context,
                metadata={"fields": sorted(changes)},
            )
        return user


def reissue_invitation(actor: User, user_id, *, context: RequestContext) -> IssuedLink:
    from apps.accounts.tokens import invitation_path

    with transaction.atomic():
        user = _lock_user(user_id)
        if user.is_active or user.suspended_at or user.has_usable_password():
            raise Conflict(
                _("Invitations can only be issued to accounts that have never been activated."),
                code="invitation_not_allowed",
            )
        invitation, raw = _issue_invitation(user, actor, context)
    return IssuedLink(user, invitation_path(raw), invitation.expires_at)


def revoke_invitation(actor: User, user_id, *, context: RequestContext) -> None:
    with transaction.atomic():
        user = _lock_user(user_id)
        count = (
            Invitation.objects.select_for_update()
            .filter(user=user, accepted_at__isnull=True, revoked_at__isnull=True)
            .update(revoked_at=timezone.now(), revoked_by=actor)
        )
        if not count:
            raise Conflict(_("There is no open invitation."), code="no_open_invitation")
        record("accounts.invitation_revoked", actor=actor, target=user, context=context)


def change_role(actor: User, user_id, role: str, *, context: RequestContext) -> User:
    if str(actor.pk) == str(user_id):
        raise SelfAction()
    group = _role_group(role)
    with transaction.atomic():
        _serialize_privileged_changes()
        user = _lock_user(user_id)
        previous = role_of(user)
        if previous == role:
            return user
        if previous == SUPER_ADMIN:
            _ensure_not_last_super_admin(user)
        user.groups.set([group])
        _revoke_sessions(user, RevokedReason.ROLE_CHANGED)
        # A reset link issued under the previous role must not survive the change (S-04).
        PasswordReset.objects.select_for_update().filter(
            user=user, used_at__isnull=True, revoked_at__isnull=True
        ).update(revoked_at=timezone.now())
        record(
            "accounts.role_changed",
            actor=actor,
            target=user,
            context=context,
            metadata={"from": previous, "to": role},
        )
        user = _lock_user(user_id)
    return user


def suspend_user(actor: User, user_id, *, context: RequestContext) -> User:
    if str(actor.pk) == str(user_id):
        raise SelfAction()
    with transaction.atomic():
        _serialize_privileged_changes()
        user = _lock_user(user_id)
        if user.suspended_at:
            raise Conflict(_("The account is already suspended."), code="already_suspended")
        _ensure_not_last_super_admin(user)
        now = timezone.now()
        user.is_active = False
        user.suspended_at = now
        user.save()
        _revoke_sessions(user, RevokedReason.DEACTIVATED)
        Invitation.objects.filter(
            user=user, accepted_at__isnull=True, revoked_at__isnull=True
        ).update(revoked_at=now, revoked_by=actor)
        PasswordReset.objects.filter(
            user=user, used_at__isnull=True, revoked_at__isnull=True
        ).update(revoked_at=now)
        record("accounts.user_suspended", actor=actor, target=user, context=context)
    return user


def reactivate_user(actor: User, user_id, *, context: RequestContext) -> User:
    """Lift a suspension.

    An account that was never activated (no password set) returns to the invitation state
    instead of becoming active without a password; the administrator then issues a new
    invitation link (review finding S3).
    """
    with transaction.atomic():
        _serialize_privileged_changes()
        user = _lock_user(user_id)
        if not user.suspended_at:
            raise Conflict(_("Only suspended accounts can be reactivated."), code="not_suspended")
        activated = user.has_usable_password()
        user.is_active = activated
        user.suspended_at = None
        user.failed_login_count = 0
        user.locked_until = None
        user.save()
        record(
            "accounts.user_reactivated",
            actor=actor,
            target=user,
            context=context,
            metadata={"state": "active" if activated else "awaiting_invitation"},
        )
    return user


def issue_password_reset(actor: User | None, user_id, *, context: RequestContext) -> IssuedLink:
    from apps.accounts.tokens import password_reset_path

    denied = False
    with transaction.atomic():
        user = _lock_user(user_id)
        if not user.is_active:
            raise Conflict(
                _("Password recovery is only available for active accounts."),
                code="account_not_active",
            )
        if actor is not None and _is_privileged(user):
            _deny_privileged_recovery(actor, user, "password_reset", context)
            denied = True
        else:
            reset, raw = _issue_password_reset(user, actor, context)
    if denied:  # the denial is audited (committed) before the error is returned
        raise PrivilegedRecoveryForbidden()
    return IssuedLink(user, password_reset_path(raw), reset.expires_at)


def reset_mfa(actor: User | None, user_id, *, context: RequestContext) -> User:
    if actor is not None and str(actor.pk) == str(user_id):
        raise SelfAction()
    denied = False
    with transaction.atomic():
        user = _lock_user(user_id)
        if actor is not None and _is_privileged(user):
            _deny_privileged_recovery(actor, user, "mfa_reset", context)
            denied = True
        else:
            _reset_mfa_locked(actor, user, context)
    if denied:
        raise PrivilegedRecoveryForbidden()
    return user


def _reset_mfa_locked(actor: User | None, user: User, context: RequestContext) -> None:
    """Revoke the device, unused recovery codes and sessions. Caller holds the user row lock."""
    now = timezone.now()
    devices = MfaDevice.objects.select_for_update().filter(user=user, revoked_at__isnull=True)
    if not devices.exists():
        raise Conflict(_("Two-factor authentication is not set up."), code="mfa_not_enrolled")
    devices.update(revoked_at=now)
    MfaRecoveryCode.objects.filter(user=user, used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now
    )
    _revoke_sessions(user, RevokedReason.MFA_RESET)
    record("accounts.mfa_reset", actor=actor, system=actor is None, target=user, context=context)


def revoke_user_sessions(actor: User, user_id, *, context: RequestContext) -> int:
    with transaction.atomic():
        user = _lock_user(user_id)
        count = _revoke_sessions(user, RevokedReason.ADMIN)
        record(
            "accounts.sessions_revoked",
            actor=actor,
            target=user,
            context=context,
            metadata={"count": count},
        )
    return count


def unlock_user(actor: User, user_id, *, context: RequestContext) -> User:
    with transaction.atomic():
        user = _lock_user(user_id)
        user.failed_login_count = 0
        user.locked_until = None
        user.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
        record("accounts.user_unlocked", actor=actor, target=user, context=context)
    return user


# ---------------------------------------------------------------------------------------------
# Break-glass (T019 option A, approved): run only through management commands on the server
# ---------------------------------------------------------------------------------------------
def bootstrap_super_admin(*, email: str, full_name: str, preferred_language: str) -> IssuedLink:
    """Create the first Super Admin (inactive) and an activation link. Refuses when an active
    Super Admin already exists: further accounts are created in the application."""
    from apps.accounts.tokens import invitation_path

    email = User.objects.normalize_email(email)
    with transaction.atomic():
        _serialize_privileged_changes()  # two concurrent bootstraps cannot both succeed
        group = _role_group(SUPER_ADMIN)
        if (
            User.objects.select_for_update(of=("self",))
            .filter(groups__name=SUPER_ADMIN, is_active=True)
            .exists()
        ):
            raise Conflict(
                _("An active Super Admin already exists; create accounts in the application."),
                code="super_admin_exists",
            )
        user = User.objects.select_for_update().filter(email=email).first()
        if user is None:
            user = User.objects.create_user(
                email=email, full_name=full_name.strip(), preferred_language=preferred_language
            )
            user.groups.set([group])
            record(
                "accounts.user_created",
                system=True,
                target=user,
                context=SYSTEM_CONTEXT,
                metadata={"role": SUPER_ADMIN, "via": "bootstrap_super_admin"},
            )
        elif role_of(user) != SUPER_ADMIN or user.has_usable_password() or user.suspended_at:
            raise Conflict(
                _("This email belongs to an existing account that cannot be bootstrapped."),
                code="bootstrap_conflict",
            )
        invitation, raw = _issue_invitation(user, None, SYSTEM_CONTEXT)
    return IssuedLink(user, invitation_path(raw), invitation.expires_at)


def recover_super_admin(*, email: str) -> IssuedLink:
    """Break-glass recovery: revoke sessions and MFA, clear lockout, reactivate if suspended,
    and issue a password-reset link. The user re-enrolls MFA at the next sign-in.

    This is the only recovery path for privileged accounts: Super Admins and accounts that
    have held the role (S2). It runs only from a server shell, never from the application."""
    from apps.accounts.tokens import password_reset_path

    email = User.objects.normalize_email(email)
    with transaction.atomic():
        _serialize_privileged_changes()
        user = (
            User.objects.select_for_update(of=("self",))
            .filter(email=email)
            .prefetch_related("groups")
            .first()
        )
        if user is None or not user.has_usable_password() or not _is_privileged(user):
            raise NotFound(_("No activated Super Admin account has this email address."))
        now = timezone.now()
        user.is_active = True
        user.suspended_at = None
        user.failed_login_count = 0
        user.locked_until = None
        user.save()
        MfaDevice.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=now)
        MfaRecoveryCode.objects.filter(
            user=user, used_at__isnull=True, revoked_at__isnull=True
        ).update(revoked_at=now)
        _revoke_sessions(user, RevokedReason.ADMIN)
        record("accounts.super_admin_recovered", system=True, target=user, context=SYSTEM_CONTEXT)
        reset, raw = _issue_password_reset(user, None, SYSTEM_CONTEXT)
    return IssuedLink(user, password_reset_path(raw), reset.expires_at)
