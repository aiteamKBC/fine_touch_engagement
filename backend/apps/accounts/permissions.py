"""DRF permission classes (T005): checks are on permissions, never on group names."""

from rest_framework.permissions import BasePermission

from apps.accounts import selectors
from apps.accounts.roles import (
    ACCESS_AGENT_WORKSPACE,
    MANAGE_USERS,
    SUPER_ADMIN,
    VIEW_AUDIT,
    role_of,
)


def require(permission: str) -> type[BasePermission]:
    class _HasPermission(BasePermission):
        def has_permission(self, request, view):
            user = request.user
            # Superusers would pass every has_perm() check without a role or MFA: never allowed.
            return bool(
                user
                and user.is_authenticated
                and not getattr(user, "is_superuser", False)
                and not getattr(user, "is_staff", False)
                and user.has_perm(permission)
            )

    _HasPermission.__name__ = f"Has_{permission.replace('.', '_')}"
    return _HasPermission


CanManageUsers = require(MANAGE_USERS)
CanViewAudit = require(VIEW_AUDIT)
CanUseAgentWorkspace = require(ACCESS_AGENT_WORKSPACE)


class IsMfaVerifiedSuperAdmin(BasePermission):
    """System diagnostics (owner decision 2026-12-12, "Restrict System Status Access").

    A rule about the role itself (see roles.py): only a signed-in Super Admin whose current
    session completed MFA. The session middleware already rejects Super Admin sessions without
    MFA; this check repeats it at the view so the endpoint stays closed if that ever changes.
    """

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
            return False
        if role_of(user) != SUPER_ADMIN:
            return False
        return selectors.session_is_mfa_verified(user, request.session.session_key)
