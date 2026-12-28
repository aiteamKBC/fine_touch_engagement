"""Identity review dismissal (D-05, 2026-12-18): a reason is required and the decision is audited
in the same transaction. Offline: the review service, transaction and audit write are mocked."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.business import services
from apps.business.tests.test_api_offline import ADMIN, CHANNELS, REVIEW_ID, call
from apps.core.errors import DomainError

PATH = f"/api/v1/crm/review/identities/{REVIEW_ID}/dismiss/"


def review():
    return SimpleNamespace(
        pk=REVIEW_ID,
        status="dismissed",
        customer_id=None,
        source_system_id="kent_fine_touch",
        reference_type="customer_account",
        external_id="acct-9",
    )


class DismissServiceTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "dismiss": mock.patch.object(
                services.review_services, "dismiss_review", return_value=review()
            ),
            "mark": mock.patch.object(services.review_services, "mark_test_record"),
            "audit": mock.patch.object(services, "audit"),
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)

    def test_a_reason_is_required(self):
        for reason in ("", "   "):
            with self.assertRaises(DomainError) as raised:
                services.review_dismiss(REVIEW_ID, mark_test=False, reason=reason, actor=ADMIN)
            self.assertEqual(raised.exception.code, "reason_required")
        with self.assertRaises(DomainError) as raised:
            services.review_dismiss(REVIEW_ID, mark_test=False, reason="x" * 501, actor=ADMIN)
        self.assertEqual(raised.exception.code, "too_long")
        self.m.dismiss.assert_not_called()
        self.m.audit.record.assert_not_called()

    def test_dismissal_is_audited_with_its_reason(self):
        services.review_dismiss(
            REVIEW_ID, mark_test=False, reason=" Duplicate account ", actor=ADMIN
        )
        self.m.mark.assert_not_called()
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "business.identity_review_dismissed")
        self.assertIs(kwargs["actor"], ADMIN)
        self.assertEqual(
            kwargs["metadata"],
            {
                "reason": "Duplicate account",
                "mark_test": False,
                "channel": "kent_fine_touch",
                "reference_type": "customer_account",
            },
        )

    def test_confirming_a_test_record_is_retired(self):
        """B042 final decision: no record is classified as a test, not even by review."""
        with self.assertRaises(DomainError) as raised:
            services.review_dismiss(
                REVIEW_ID, mark_test=True, reason="Staff test order", actor=ADMIN
            )
        self.assertEqual(raised.exception.code, "test_classification_retired")
        self.m.dismiss.assert_not_called()
        self.m.mark.assert_not_called()
        self.m.audit.record.assert_not_called()


@mock.patch("apps.business.selectors.channels", return_value=CHANNELS)
class DismissApiTests(SimpleTestCase):
    def test_reason_is_passed_to_the_service(self, _channels):
        with mock.patch.object(services, "review_dismiss", return_value=review()) as dismiss:
            response = call(ADMIN, "post", PATH, {"mark_test": True, "reason": " Duplicate "})
        self.assertEqual(response.status_code, 200)
        kwargs = dismiss.call_args.kwargs
        self.assertEqual((kwargs["mark_test"], kwargs["reason"]), (True, "Duplicate"))
        self.assertIn("context", kwargs)

    def test_missing_reason_is_refused(self, _channels):
        with mock.patch.object(services.review_services, "dismiss_review") as dismiss:
            response = call(ADMIN, "post", PATH, {"mark_test": False})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], "reason_required")
        dismiss.assert_not_called()
