"""Create the first Super Admin and print a one-time activation link (T019 option A, B011).

Run on the server (or by the owner in a controlled shell). No password or MFA secret is ever
typed here or generated for the person: they set their own password through the link and enroll
MFA at first sign-in. Refuses when an active Super Admin already exists.

    python manage.py bootstrap_super_admin --email owner@company.example --full-name "Name"
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from apps.accounts.models import Language
from apps.accounts.services import bootstrap_super_admin
from apps.core.errors import DomainError


class Command(BaseCommand):
    help = "Create the first Super Admin account and print a one-time activation link."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--full-name", required=True)
        parser.add_argument("--language", choices=Language.values, default=Language.ARABIC)

    def handle(self, *args, **options):
        try:
            validate_email(options["email"])
        except ValidationError as exc:
            raise CommandError("Enter a valid email address.") from exc
        if not options["full_name"].strip():
            raise CommandError("Enter the person's full name.")
        try:
            issued = bootstrap_super_admin(
                email=options["email"],
                full_name=options["full_name"],
                preferred_language=options["language"],
            )
        except DomainError as exc:
            raise CommandError(str(exc.message)) from exc
        base = (getattr(settings, "FTEC_APP_BASE_URL", "") or "").rstrip("/")
        self.stdout.write("Super Admin account prepared (inactive until activated).")
        self.stdout.write(
            f"Activation link (single use, expires {issued.expires_at:%Y-%m-%d %H:%M} UTC):"
        )
        self.stdout.write(
            f"  {base}{issued.path}" if base else f"  <application origin>{issued.path}"
        )
        self.stdout.write(
            "Deliver it privately. It is shown only once and is not stored. "
            "MFA enrollment is required at first sign-in."
        )
