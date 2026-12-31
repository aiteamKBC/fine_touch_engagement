"""Identity and access models (T004, T005, T006; B011–B015; Phase 2 approved 2026-12-12).

Design and constraints: Engineering/schema/identity-access.md.
"""

import uuid

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.managers import UserManager


class Language(models.TextChoices):
    ARABIC = "ar", _("Arabic")
    ENGLISH = "en", _("English")


class User(AbstractBaseUser, PermissionsMixin):
    """The single, unified identity for every person using the system.

    Roles are Django Groups (`super_admin`, `agent`; T005). `is_superuser`/`is_staff` are not
    the Super Admin role and stay False for application users.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    email = models.EmailField(_("email address"), max_length=254, unique=True)
    full_name = models.CharField(_("full name"), max_length=150)
    preferred_language = models.CharField(
        _("preferred language"),
        max_length=5,
        choices=Language.choices,
        default=Language.ARABIC,  # B009: Arabic is the default
    )
    is_active = models.BooleanField(
        _("active"),
        default=False,  # B011: inactive until activated through an invitation
        help_text=_("Inactive accounts cannot sign in. Deactivate instead of deleting."),
    )
    is_staff = models.BooleanField(_("staff status"), default=False)
    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)
    # Phase 2 (B011, B013)
    suspended_at = models.DateTimeField(_("suspended at"), null=True, blank=True)
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = _("user")
        verbose_name_plural = _("users")
        permissions = [
            ("manage_users", "Can manage employee accounts"),
            ("access_agent_workspace", "Can use the agent workspace"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="accounts_user_email_lowercase",
            ),
            models.CheckConstraint(
                condition=models.Q(preferred_language__in=Language.values),
                name="accounts_user_preferred_language_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(suspended_at__isnull=True) | models.Q(is_active=False),
                name="accounts_user_suspended_inactive",
            ),
        ]

    def __str__(self) -> str:
        return self.email

    def clean(self) -> None:
        super().clean()
        self.email = UserManager.normalize_email(self.email)

    def save(self, *args, **kwargs) -> None:
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)


class DeliveryChannel(models.TextChoices):
    MANUAL_LINK = "manual_link"  # B012 option C: copied by the Super Admin (approved)
    EMAIL = "email"  # later, when an email channel exists


class OneTimeToken(models.Model):
    """Shared shape of single-use, expiring, hashed tokens (only the SHA-256 is stored)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    delivery_channel = models.CharField(
        max_length=20, choices=DeliveryChannel.choices, default=DeliveryChannel.MANUAL_LINK
    )

    class Meta:
        abstract = True

    def is_open(self, now=None) -> bool:
        now = now or timezone.now()
        return self.used_at is None and self.revoked_at is None and self.expires_at > now


class Invitation(OneTimeToken):
    """Account-activation link (B011). NULL `created_by` = issued by the bootstrap command."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invitations"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="accounts_invitation_expiry_after_creation",
            ),
            models.CheckConstraint(
                condition=models.Q(accepted_at__isnull=True) | models.Q(revoked_at__isnull=True),
                name="accounts_invitation_single_terminal_state",
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_channel__in=DeliveryChannel.values),
                name="accounts_invitation_channel_valid",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="accounts_invitation_one_open_per_user",
            ),
        ]

    def __str__(self) -> str:
        return f"Invitation {self.pk} for {self.user_id}"

    @property
    def used_at(self):
        return self.accepted_at


class PasswordReset(OneTimeToken):
    """Password-recovery link issued by a Super Admin or the recovery command (B012 manual)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="password_resets"
    )
    used_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="accounts_passwordreset_expiry_after_creation",
            ),
            models.CheckConstraint(
                condition=models.Q(used_at__isnull=True) | models.Q(revoked_at__isnull=True),
                name="accounts_passwordreset_single_terminal_state",
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_channel__in=DeliveryChannel.values),
                name="accounts_passwordreset_channel_valid",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(used_at__isnull=True, revoked_at__isnull=True),
                name="accounts_passwordreset_one_open_per_user",
            ),
        ]

    def __str__(self) -> str:
        return f"PasswordReset {self.pk} for {self.user_id}"


class RevokedReason(models.TextChoices):
    NONE = "", "—"
    LOGOUT = "logout"
    SUPERSEDED = "superseded"
    ADMIN = "admin"
    DEACTIVATED = "deactivated"
    EXPIRED = "expired"
    PASSWORD_CHANGED = "password_changed"  # noqa: S105 (a reason code, not a secret)
    ROLE_CHANGED = "role_changed"
    MFA_RESET = "mfa_reset"


class UserSession(models.Model):
    """Links a Django session to its user: concurrent-session limit and revocation (B013).

    Each live session holds one numbered slot per user (1..MAX_ACTIVE_SESSIONS); the partial
    unique constraint on (user, slot) makes the database the final arbiter of the limit, even
    for concurrent sign-ins (B013 revision 2026-12-31)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sessions"
    )
    session_key = models.CharField(max_length=40, unique=True)
    slot = models.PositiveSmallIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()  # absolute limit (B013)
    mfa_verified = models.BooleanField(default=False)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(
        max_length=20, choices=RevokedReason.choices, blank=True, default=""
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["user", "slot"],
                condition=models.Q(revoked_at__isnull=True),
                name="accounts_usersession_one_active_per_slot",
            ),
            models.CheckConstraint(
                condition=models.Q(slot__gte=1, slot__lte=2),
                name="accounts_usersession_slot_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(revoked_reason__in=RevokedReason.values),
                name="accounts_usersession_reason_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(revoked_at__isnull=True, revoked_reason="")
                    | (models.Q(revoked_at__isnull=False) & ~models.Q(revoked_reason=""))
                ),
                name="accounts_usersession_revocation_consistent",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="accounts_usersession_expiry_after_creation",
            ),
        ]

    def __str__(self) -> str:
        return f"UserSession {self.pk} for {self.user_id}"


class MfaDevice(models.Model):
    """TOTP authenticator (RFC 6238). The secret is encrypted at rest (Fernet)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mfa_devices"
    )
    secret_encrypted = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_counter = models.BigIntegerField(null=True, blank=True)  # TOTP replay protection
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(revoked_at__isnull=True),
                name="accounts_mfadevice_one_active_per_user",
            ),
        ]

    def __str__(self) -> str:
        return f"MfaDevice {self.pk} for {self.user_id}"


class MfaRecoveryCode(models.Model):
    """Single-use MFA recovery code; only its SHA-256 digest is stored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mfa_recovery_codes"
    )
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["user", "code_hash"], name="accounts_mfarecoverycode_unique"
            ),
        ]
        indexes = [
            models.Index(
                fields=["user"],
                condition=models.Q(used_at__isnull=True, revoked_at__isnull=True),
                name="mfa_code_usable_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"MfaRecoveryCode {self.pk} for {self.user_id}"
