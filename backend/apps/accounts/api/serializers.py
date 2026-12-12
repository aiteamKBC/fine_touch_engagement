"""Input validation and output shapes for the identity API (T007, T008).

Serializers validate shape only; business rules live in services.
"""

from rest_framework import serializers

from apps.accounts import selectors
from apps.accounts.models import Language
from apps.accounts.roles import ROLES, role_of

MAX_PASSWORD = 128


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=MAX_PASSWORD, trim_whitespace=False)


class MfaVerifySerializer(serializers.Serializer):
    code = serializers.CharField(max_length=10, required=False, allow_blank=True)
    recovery_code = serializers.CharField(max_length=20, required=False, allow_blank=True)

    def validate(self, attrs):
        if not attrs.get("code") and not attrs.get("recovery_code"):
            raise serializers.ValidationError("Enter a verification code or a recovery code.")
        return attrs


class MfaCodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=10)


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=128)


class TokenPasswordSerializer(TokenSerializer):
    password = serializers.CharField(max_length=MAX_PASSWORD, trim_whitespace=False)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=MAX_PASSWORD, trim_whitespace=False)
    new_password = serializers.CharField(max_length=MAX_PASSWORD, trim_whitespace=False)


class PreferencesSerializer(serializers.Serializer):
    preferred_language = serializers.ChoiceField(choices=Language.values)


class CreateUserSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    full_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=ROLES)
    preferred_language = serializers.ChoiceField(choices=Language.values, default=Language.ARABIC)


class UpdateUserSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False)
    preferred_language = serializers.ChoiceField(choices=Language.values, required=False)


class RoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=ROLES)


def current_user_payload(user) -> dict:
    return {
        "id": str(user.pk),
        "email": user.email,
        "full_name": user.full_name,
        "role": role_of(user),
        "preferred_language": user.preferred_language,
        "permissions": sorted(user.get_all_permissions()),
        "mfa_enabled": selectors.is_mfa_enabled(user),
        "last_login": user.last_login,
    }


class UserListSerializer(serializers.Serializer):
    """Output shape for user lists (annotated queryset from selectors.users_with_state)."""

    id = serializers.CharField(source="pk")
    email = serializers.EmailField()
    full_name = serializers.CharField()
    role = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    preferred_language = serializers.CharField()
    mfa_enabled = serializers.BooleanField()
    locked = serializers.SerializerMethodField()
    has_active_session = serializers.BooleanField()
    last_login = serializers.DateTimeField()
    date_joined = serializers.DateTimeField()

    def get_role(self, user):
        return role_of(user)

    def get_status(self, user):
        return selectors.account_status(user)

    def get_locked(self, user):
        from django.utils import timezone

        return bool(user.locked_until and user.locked_until > timezone.now())


class UserDetailSerializer(UserListSerializer):
    suspended_at = serializers.DateTimeField()
    locked_until = serializers.DateTimeField()
    invitation = serializers.SerializerMethodField()
    session = serializers.SerializerMethodField()
    # Password/MFA recovery for this account is break-glass only (S2); the UI hides the actions.
    privileged = serializers.SerializerMethodField()

    def get_privileged(self, user):
        return selectors.is_privileged(user)

    def get_invitation(self, user):
        inv = selectors.open_invitation(user)
        if inv is None:
            return None
        return {"created_at": inv.created_at, "expires_at": inv.expires_at}

    def get_session(self, user):
        session = selectors.active_session(user)
        if session is None:
            return None
        return {
            "created_at": session.created_at,
            "last_seen_at": session.last_seen_at,
            "mfa_verified": session.mfa_verified,
        }
