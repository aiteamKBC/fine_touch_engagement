"""Omnichannel permission codenames (seeded by messaging.0002; T005: codenames, never roles).

Defaults: Agent -> handle_conversations (only the conversations assigned to them); Super Admin
-> every permission below.
"""

from rest_framework.permissions import BasePermission

from apps.accounts.permissions import require

VIEW_ALL = "messaging.view_all_conversations"
HANDLE = "messaging.handle_conversations"
ASSIGN = "messaging.assign_conversations"
MANAGE_CHANNELS = "messaging.manage_channels"
VIEW_MARKETING = "messaging.view_marketing"
ALL = (VIEW_ALL, HANDLE, ASSIGN, MANAGE_CHANNELS, VIEW_MARKETING)

CanViewAll = require(VIEW_ALL)
CanAssign = require(ASSIGN)
CanManageChannels = require(MANAGE_CHANNELS)
CanViewMarketing = require(VIEW_MARKETING)


def _application_user(user) -> bool:
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and not getattr(user, "is_superuser", False)
        and not getattr(user, "is_staff", False)
    )


def sees_all(user) -> bool:
    return _application_user(user) and user.has_perm(VIEW_ALL)


def can_use_inbox(user) -> bool:
    return _application_user(user) and (user.has_perm(HANDLE) or user.has_perm(VIEW_ALL))


class CanUseInbox(BasePermission):
    def has_permission(self, request, view):
        return can_use_inbox(request.user)


def can_access(user, conversation) -> bool:
    """Agents see only the conversations assigned to them; view_all sees every conversation."""
    if not can_use_inbox(user):
        return False
    if user.has_perm(VIEW_ALL):
        return True
    return user.has_perm(HANDLE) and str(conversation.assigned_to_id or "") == str(user.pk)
