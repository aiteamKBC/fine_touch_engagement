"""Break-glass recovery for a Super Admin (T019 option A).

Revokes the account's sessions and MFA device, clears lockout, reactivates it if suspended, and
prints a one-time password-reset link. The person enrolls MFA again at the next sign-in.
Requires --confirm. Every step is written to the audit log as a system action.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.services import recover_super_admin
from apps.core.errors import DomainError


class Command(BaseCommand):
    help = "Recover access to a Super Admin account (prints a one-time password-reset link)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Required: confirms you are authorised to recover this account.",
        )

    def handle(self, *args, **options):
        if not options["confirm"]:
            raise CommandError(
                "Add --confirm to proceed. This revokes the account's MFA and sessions."
            )
        try:
            issued = recover_super_admin(email=options["email"])
        except DomainError as exc:
            raise CommandError(str(exc.message)) from exc
        base = (getattr(settings, "FTEC_APP_BASE_URL", "") or "").rstrip("/")
        self.stdout.write("Sessions and MFA revoked; account unlocked and active.")
        self.stdout.write(
            f"Password-reset link (single use, expires {issued.expires_at:%Y-%m-%d %H:%M} UTC):"
        )
        self.stdout.write(
            f"  {base}{issued.path}" if base else f"  <application origin>{issued.path}"
        )
        self.stdout.write("Deliver it privately. MFA enrollment is required at the next sign-in.")
