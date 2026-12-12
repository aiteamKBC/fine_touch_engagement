"""Foundation tests for the custom user model (T004, T006, B009, B011)."""

import uuid

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, tag

User = get_user_model()
STRONG = "Correct-Horse-Battery-9"


@tag("cloud")
class UserModelTests(TestCase):
    def test_custom_user_model_is_active(self):
        self.assertEqual(settings.AUTH_USER_MODEL, "accounts.User")
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_primary_key_is_uuid_version_7(self):
        user = User.objects.create_user("agent@example.com", "Agent One")
        self.assertIsInstance(user.pk, uuid.UUID)
        self.assertEqual(user.pk.version, 7)

    def test_new_user_defaults(self):
        user = User.objects.create_user("Agent@Example.COM ", "Agent One")
        self.assertEqual(user.email, "agent@example.com")
        self.assertFalse(user.is_active, "B011: accounts are inactive until activated")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.preferred_language, "ar", "B009: Arabic is the default")
        self.assertFalse(user.has_usable_password(), "B011: no default passwords")

    def test_password_is_hashed_with_argon2(self):
        user = User.objects.create_user("agent@example.com", "Agent One", STRONG)
        self.assertTrue(user.password.startswith("argon2$argon2id$"))
        self.assertTrue(user.check_password(STRONG))

    def test_email_unique_case_insensitively(self):
        User.objects.create_user("agent@example.com", "Agent One")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("AGENT@example.com", "Agent Two")

    def test_database_rejects_non_lowercase_email(self):
        user = User.objects.create_user("agent@example.com", "Agent One")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=user.pk).update(email="Agent@Example.com")

    def test_database_rejects_unknown_language(self):
        user = User.objects.create_user("agent@example.com", "Agent One")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=user.pk).update(preferred_language="fr")

    def test_lookup_by_email_is_case_insensitive(self):
        user = User.objects.create_user("agent@example.com", "Agent One")
        self.assertEqual(User.objects.get_by_natural_key("AGENT@EXAMPLE.COM"), user)

    def test_authenticate_requires_active_account(self):
        User.objects.create_user("agent@example.com", "Agent One", STRONG)
        self.assertIsNone(authenticate(email="agent@example.com", password=STRONG))
        User.objects.filter(email="agent@example.com").update(is_active=True)
        self.assertIsNotNone(authenticate(email="AGENT@example.com", password=STRONG))

    def test_native_superusers_are_disabled(self):
        # Review 2026-12-12: superusers bypass roles and MFA; bootstrap_super_admin is the path.
        for password in (None, STRONG):
            with self.assertRaises(NotImplementedError):
                User.objects.create_superuser("root@example.com", "Root", password=password)
        self.assertFalse(User.objects.filter(email="root@example.com").exists())

    def test_required_fields(self):
        with self.assertRaises(ValueError):
            User.objects.create_user("", "No Email")
        with self.assertRaises(ValueError):
            User.objects.create_user("x@example.com", "")

    def test_password_policy_minimum_length_12(self):
        with self.assertRaises(ValidationError):
            validate_password("Short-pw-1")
        validate_password(STRONG)
