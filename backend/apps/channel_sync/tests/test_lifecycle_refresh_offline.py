"""Regression tests for the lifecycle refresh after website synchronisation (B049 finalisation,
2026-12-30).

Defect: B042 removed the test-sign column from the identity queries, but `_live_identities` still
unpacked five columns, so `detect_changes` raised on every cycle with a linked identity and
`tasks._after_changes` never reached the lifecycle evaluation. Offline: the cursor is mocked with
rows shaped like the real four-column queries; the previous tests mocked `_live_identities` itself
and so could not see the defect.
"""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.channel_sync import identity, tasks

ROW = ("A", "Mona Adel", "01012345678", "mona@example.com")


def _cursor(rows):
    cur = mock.MagicMock()
    cur.fetchall.return_value = rows
    ctx = mock.MagicMock()
    ctx.__enter__.return_value = cur
    ctx.__exit__.return_value = False
    return ctx


def _conn(rows):
    return SimpleNamespace(cursor=lambda: _cursor(rows))


class LiveIdentitiesTests(SimpleTestCase):
    def test_reads_the_four_column_identity_queries(self):
        with mock.patch.object(identity, "connection", _conn([ROW])):
            found = identity._live_identities("kent_fine_touch")
        self.assertTrue(found)
        key = next(iter(found))
        self.assertEqual(key[0], "kent_fine_touch")
        ident = found[key]
        self.assertEqual((ident.name, ident.phone_raw, ident.email_raw), ROW[1:])

    def test_explicit_sources_are_not_read_by_website_cycles(self):
        with mock.patch.object(identity, "connection", _conn([ROW])):
            found = identity._live_identities(None)
        self.assertFalse({code for (code, _, _) in found} & identity.EXPLICIT_ONLY)


class LifecycleAfterChangesTests(SimpleTestCase):
    def _links(self):
        links = mock.MagicMock()
        links.values_list.return_value = [("L1", "kent_fine_touch", "customer_account", "A", "C1")]
        return links

    def test_lifecycle_evaluation_runs_after_change_detection(self):
        """End to end through the real `detect_changes` and `_live_identities`: the cycle's
        follow-up completes and the lifecycle evaluation runs for the channel."""
        cache = mock.MagicMock()
        with (
            mock.patch.object(identity, "connection", _conn([ROW])),
            mock.patch.object(
                identity.ExternalReference.objects, "filter", return_value=self._links()
            ),
            mock.patch.object(identity.IdentityBaseline.objects, "filter", return_value=[]),
            mock.patch.object(identity, "save_baseline") as saved,
            mock.patch.object(identity, "transaction", SimpleNamespace(atomic=nullcontext)),
            mock.patch.object(tasks.identity, "resolve", return_value={}),
            mock.patch.object(tasks, "cache", cache),
            mock.patch("apps.business.lifecycle.qualify_safely") as qualify,
        ):
            tasks._after_changes("kent_fine_touch")
        saved.assert_called()  # first observation records the baseline
        qualify.assert_called_once_with(channel="kent_fine_touch")
        cache.delete.assert_called_once()  # the pending marker is cleared

    def test_assess_changes_reports_rules_and_never_applies(self):
        ident = identity.Identity(
            "shopify", "customer_account", "s:1", "customer_account", "Mona", "01012345678", ""
        )
        with (
            mock.patch.object(
                identity, "_crm_hashes", return_value={"name": "n", "phone": "p", "email": "e"}
            ),
            mock.patch.object(identity, "_owned_by_other", return_value=True),
        ):
            facts = identity.assess_changes(ident, "C1", ["name", "phone"])
        self.assertEqual(
            [f["rule"] for f in facts], ["channel_name_changed", "channel_phone_on_other_customer"]
        )
        self.assertEqual(facts[1]["crm_hash"], "p")
        self.assertEqual(len(facts[1]["source_hash"]), 64)
