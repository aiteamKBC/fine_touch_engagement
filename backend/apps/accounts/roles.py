"""Application roles (T005 option A, approved 2026-12-12): Django Groups + permissions.

Code checks permissions, never group names, except where a rule is about the role itself
(MFA requirement, last-Super-Admin protection, session policy).
"""

SUPER_ADMIN = "super_admin"
AGENT = "agent"
ROLES = (SUPER_ADMIN, AGENT)

MANAGE_USERS = "accounts.manage_users"
ACCESS_AGENT_WORKSPACE = "accounts.access_agent_workspace"
VIEW_AUDIT = "audit.view_auditevent"

# Seeded by migration accounts.0003; keep in sync with it.
ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    SUPER_ADMIN: (MANAGE_USERS, VIEW_AUDIT),
    AGENT: (ACCESS_AGENT_WORKSPACE,),
}

# B014 option C (approved): MFA is mandatory for Super Admin accounts.
MFA_REQUIRED_ROLES = frozenset({SUPER_ADMIN})


def role_of(user) -> str | None:
    """The user's single application role, or None. Uses prefetched groups when available.

    Django's native superuser/staff flags are not application roles: such an account has no
    role, so it cannot sign in, keep a session or pass permission checks (no MFA bypass).
    """
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return None
    names = [group.name for group in user.groups.all() if group.name in ROLES]
    return names[0] if len(names) == 1 else None


def requires_mfa(role: str | None) -> bool:
    return role in MFA_REQUIRED_ROLES
