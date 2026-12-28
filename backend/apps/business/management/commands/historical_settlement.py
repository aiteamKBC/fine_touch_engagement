"""Owner-approved historical payment settlement (final B042 owner decision, 2026-12-28).

    manage.py historical_settlement                 read-only preview: eligible sales and the
                                                    exact figures before and after (JSON)
    manage.py historical_settlement --apply --actor <email> --approval-reference "<text>"
        --reason "<text>" --expected-count N --expected-total X
                                                    settle every eligible imported sale
    manage.py historical_settlement --void-batch <id> --actor <email> --reason "<text>"
                                                    void one settlement batch (rows kept)

The preview runs in a read-only transaction. `--apply` and `--void-batch` write to the central
CRM: they need migration business.0009 applied and an explicit owner approval for that run;
`--apply` is refused unless the count and total repeat the reviewed preview exactly. The actor
must be an active Super Admin (checked through `business.merge_customers`, which only the Super
Admin role holds). Output: counts and amounts only.
"""

import json
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.business import historical_settlement as settlement
from apps.business import permissions as p
from apps.core.errors import DomainError


class Command(BaseCommand):
    help = "Preview (default), apply or void the owner-approved historical payment settlement."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--void-batch", default=None)
        parser.add_argument("--actor", default=None, help="E-mail of the approving Super Admin")
        parser.add_argument("--approval-reference", default="")
        parser.add_argument("--reason", default="")
        parser.add_argument("--expected-count", type=int, default=None)
        parser.add_argument("--expected-total", default=None)

    def _actor(self, email):
        if not email:
            raise CommandError("--actor is required.")
        user = get_user_model().objects.filter(email__iexact=email, is_active=True).first()
        if user is None or not user.has_perm(p.MERGE_CUSTOMERS):
            raise CommandError("The actor must be an active Super Admin.")
        return user

    def handle(self, *args, **opts):
        try:
            if opts["void_batch"]:
                voided = settlement.void_batch(
                    opts["void_batch"], actor=self._actor(opts["actor"]), reason=opts["reason"]
                )
                self.stdout.write(json.dumps({"voided": voided}))
                return
            if opts["apply"]:
                if opts["expected_count"] is None or opts["expected_total"] is None:
                    raise CommandError("--expected-count and --expected-total are required.")
                try:
                    total = Decimal(opts["expected_total"])
                except InvalidOperation as exc:
                    raise CommandError("--expected-total must be a number.") from exc
                result = settlement.apply(
                    actor=self._actor(opts["actor"]),
                    approval_reference=opts["approval_reference"],
                    reason=opts["reason"],
                    expected_count=opts["expected_count"],
                    expected_total=total,
                )
                self.stdout.write(json.dumps(result, default=str))
                return
        except DomainError as exc:
            raise CommandError(f"Refused: {exc.code} {exc.fields or ''}".strip()) from exc
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            report = settlement.impact()
        self.stdout.write(json.dumps(report, default=str, indent=2, ensure_ascii=False))
