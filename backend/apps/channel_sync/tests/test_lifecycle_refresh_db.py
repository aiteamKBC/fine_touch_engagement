"""Database-backed regression of the lifecycle refresh after website synchronisation (B049
finalisation, 2026-12-30). Tagged `cloud`: isolated database only (AGENTS.md §5); synthetic mirror
rows written directly into the Kent Fine Touch mirror schema (no channel database is contacted).

Before the fix, `detect_changes` raised on every linked identity (five-column unpack of the
four-column identity queries), so `tasks._after_changes` stopped before the lifecycle evaluation
and the pending marker was never cleared.
"""

from __future__ import annotations

import uuid
from unittest import mock

from django.db import connection
from django.test import TestCase, tag

from apps.channel_sync import identity, tasks
from apps.channel_sync.models import Conflict
from apps.crm.models import ContactPoint, ExternalReference

KFT = "kent_fine_touch"


def mirror_customer(phone: str, *, first="Synthetic", last="Customer") -> str:
    row_id = str(uuid.uuid4())
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO src_kent_fine_touch.customer"
            " (id, first_name, last_name, phone, created_at,"
            " sync_row_hash, sync_first_seen_at, sync_updated_at)"
            " VALUES (%s, %s, %s, %s, now(), repeat('a', 64), now(), now())",
            [row_id, first, last, phone],
        )
    return row_id


def set_phone(row_id: str, phone: str) -> None:
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE src_kent_fine_touch.customer SET phone = %s, sync_updated_at = now()"
            " WHERE id = %s",
            [phone, row_id],
        )


@tag("cloud")
class LifecycleRefreshAfterWebsiteCycleTests(TestCase):
    def test_follow_up_reaches_the_lifecycle_evaluation(self):
        row = mirror_customer("01005550101")
        identity.resolve(KFT)
        link = ExternalReference.objects.get(system=KFT, external_id=row, status="active")
        from apps.business import lifecycle

        with mock.patch.object(
            lifecycle, "qualify_safely", wraps=lifecycle.qualify_safely
        ) as qualify:
            tasks._after_changes(KFT)
        qualify.assert_called_once_with(channel=KFT)
        self.assertFalse(tasks.follow_up_pending(KFT))
        self.assertEqual(identity.detect_changes(KFT)["unchanged"], 1)
        self.assertEqual(ExternalReference.objects.get(pk=link.pk).customer_id, link.customer_id)

    def test_later_phone_change_opens_one_conflict_and_is_not_applied(self):
        row = mirror_customer("01005550202")
        identity.resolve(KFT)
        link = ExternalReference.objects.get(system=KFT, external_id=row, status="active")
        identity.detect_changes(KFT)  # baseline
        contacts = sorted(
            ContactPoint.objects.filter(customer_id=link.customer_id).values_list(
                "value", flat=True
            )
        )
        set_phone(row, "01005550299")
        self.assertEqual(identity.detect_changes(KFT)["conflict:phone"], 1)
        self.assertEqual(identity.detect_changes(KFT)["conflict:phone"], 0)  # once per value
        conflict = Conflict.objects.get(source_id=KFT, source_pk=row)
        self.assertEqual(conflict.rule, "channel_phone_changed")
        self.assertEqual(
            sorted(
                ContactPoint.objects.filter(customer_id=link.customer_id).values_list(
                    "value", flat=True
                )
            ),
            contacts,
        )
