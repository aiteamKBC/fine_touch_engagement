"""User persistence helpers (data-access layer for identity, T003/T004)."""

from django.contrib.auth.base_user import BaseUserManager


class UserManager(BaseUserManager):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email: str | None) -> str:
        # The whole address is lower-cased, so the DB-level unique + lowercase check
        # constraints give case-insensitive uniqueness (DATABASE_SCHEMA.md §3.1).
        return (email or "").strip().lower()

    def get_by_natural_key(self, username: str):
        return self.get(**{self.model.USERNAME_FIELD: self.normalize_email(username)})

    def _create_user(self, email: str, full_name: str, password: str | None, **extra):
        if not email:
            raise ValueError("An email address is required.")
        if not full_name:
            raise ValueError("A full name is required.")
        user = self.model(email=self.normalize_email(email), full_name=full_name, **extra)
        if password:
            user.set_password(password)
        else:
            # No default/shared passwords (B011): the user sets one via invitation (Phase 2).
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, full_name: str, password: str | None = None, **extra):
        """New accounts are inactive until activated (B011)."""
        extra.setdefault("is_active", False)
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, full_name, password, **extra)

    def create_superuser(self, email: str, full_name: str, password: str | None = None, **extra):
        """Disabled (review 2026-12-12). A Django superuser passes every permission check
        without an application role or MFA. The first Super Admin is created with
        `manage.py bootstrap_super_admin`; recovery uses `recover_super_admin` (T019)."""
        raise NotImplementedError(
            "Django superusers are not supported. Use `manage.py bootstrap_super_admin`."
        )
