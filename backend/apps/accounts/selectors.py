"""Read-side queries for identity and access (data-access layer, T003)."""

from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.accounts.models import Invitation, MfaDevice, User, UserSession
from apps.accounts.roles import ROLES, SUPER_ADMIN, role_of

STATUSES = ("active", "invited", "invitation_expired", "suspended")


def users_with_state() -> QuerySet[User]:
    now = timezone.now()
    open_invitation = Invitation.objects.filter(
        user=OuterRef("pk"), accepted_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now
    )
    mfa = MfaDevice.objects.filter(
        user=OuterRef("pk"), revoked_at__isnull=True, confirmed_at__isnull=False
    )
    active_session = UserSession.objects.filter(user=OuterRef("pk"), revoked_at__isnull=True)
    return User.objects.prefetch_related("groups").annotate(
        has_open_invitation=Exists(open_invitation),
        mfa_enabled=Exists(mfa),
        has_active_session=Exists(active_session),
    )


def account_status(user) -> str:
    if user.suspended_at:
        return "suspended"
    if user.is_active:
        return "active"
    if getattr(user, "has_open_invitation", False):
        return "invited"
    return "invitation_expired"


def search_users(*, search: str = "", role: str = "", status: str = "") -> QuerySet[User]:
    qs = users_with_state()
    search = search.strip()
    if search:
        qs = qs.filter(Q(email__icontains=search) | Q(full_name__icontains=search))
    if role in ROLES:
        qs = qs.filter(groups__name=role)
    if status == "suspended":
        qs = qs.filter(suspended_at__isnull=False)
    elif status == "active":
        qs = qs.filter(is_active=True)
    elif status == "invited":
        qs = qs.filter(is_active=False, suspended_at__isnull=True, has_open_invitation=True)
    elif status == "invitation_expired":
        qs = qs.filter(is_active=False, suspended_at__isnull=True, has_open_invitation=False)
    return qs.distinct()


def user_detail(user_id) -> User | None:
    return users_with_state().filter(pk=user_id).first()


def open_invitation(user) -> Invitation | None:
    return (
        Invitation.objects.filter(user=user, accepted_at__isnull=True, revoked_at__isnull=True)
        .order_by("-created_at")
        .first()
    )


def active_session(user) -> UserSession | None:
    """The user's most recently used active session (a user may hold up to
    `policy.MAX_ACTIVE_SESSIONS`, e.g. web and mobile)."""
    return (
        UserSession.objects.filter(user=user, revoked_at__isnull=True)
        .order_by("-last_seen_at")
        .first()
    )


def has_held_role(user, role: str) -> bool:
    """Whether the audit trail shows the account was ever created with, or moved to, `role`.

    The audit log is append-only, so this history cannot be erased through the application.
    """
    from apps.audit.selectors import audit_events

    events = audit_events(target_type="accounts.user", target_id=str(user.pk))
    return (
        events.filter(action="accounts.user_created", metadata__role=role).exists()
        or events.filter(action="accounts.role_changed")
        .filter(Q(metadata__to=role) | Q(metadata__from=role))
        .exists()
    )


def is_privileged(user) -> bool:
    """True for a Super Admin, and for any account that has ever been one or ever had an MFA
    device (MFA exists only for Super Admins).

    Password and MFA recovery for these accounts is available only through the audited
    break-glass command, never from the application. Otherwise one Super Admin could take over
    another: demote, issue a recovery link, set the password, promote again (review S2).
    """
    if role_of(user) == SUPER_ADMIN:
        return True
    if MfaDevice.objects.filter(user=user).exists():
        return True
    return has_held_role(user, SUPER_ADMIN)


def is_mfa_enabled(user) -> bool:
    return MfaDevice.objects.filter(
        user=user, revoked_at__isnull=True, confirmed_at__isnull=False
    ).exists()


def session_is_mfa_verified(user, session_key: str | None) -> bool:
    """True when `session_key` is the user's live, MFA-verified application session."""
    if not session_key:
        return False
    return UserSession.objects.filter(
        user=user, session_key=session_key, revoked_at__isnull=True, mfa_verified=True
    ).exists()


def active_users_with_permission(app_label: str, codename: str) -> QuerySet[User]:
    """Active, non-suspended application accounts holding a permission through their role.

    Used by operational modules (presence, calls) to list agents without reading group names
    (T005). Native superuser/staff accounts are excluded: they hold no application role.
    """
    return (
        User.objects.filter(
            is_active=True,
            suspended_at__isnull=True,
            is_superuser=False,
            is_staff=False,
            groups__permissions__content_type__app_label=app_label,
            groups__permissions__codename=codename,
        )
        .distinct()
        .order_by("full_name", "id")
    )
