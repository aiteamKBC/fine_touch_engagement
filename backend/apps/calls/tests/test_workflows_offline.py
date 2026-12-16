"""Preview dialling, recording access, engine-result validation and the QA workflow (offline).

No database: querysets and services are replaced with in-memory stand-ins. Database behaviour
(reservation races under real locking) is not proven here; see the BLOCKED `cloud` tests.
"""

import uuid
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.calls import callbacks, preview
from apps.calls.permissions import HANDLE_CALLS, VIEW_OPERATIONS
from apps.calls.tests.test_api_offline import person
from apps.quality import scorecard
from apps.quality import services as quality_services
from apps.recordings import engines
from apps.recordings import services as recording_services

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
AGENT = person({"accounts.access_agent_workspace", HANDLE_CALLS})
ADMIN = person({VIEW_OPERATIONS}, pk=uuid.uuid4())


def _callback_manager(*, held=None, holds_any=False, open_ids=()):
    manager = mock.MagicMock()
    manager.filter.return_value.exclude.return_value.first.return_value = held
    manager.filter.return_value.exists.return_value = holds_any
    (
        manager.filter.return_value.exclude.return_value.order_by.return_value.values_list.return_value.__getitem__.return_value
    ) = list(open_ids)
    return manager


class PreviewOrderTests(SimpleTestCase):
    def setUp(self):
        history = mock.patch.object(preview, "_history", return_value=[])
        self.addCleanup(history.stop)
        history.start()
        self.agent = SimpleNamespace(pk="agent-1")

    def _run(self, manager, follow_ups=(), **kwargs):
        with (
            mock.patch.object(preview.Callback, "objects", manager),
            mock.patch.object(preview, "follow_ups_of", return_value=list(follow_ups)),
        ):
            return preview.next_preview(self.agent, now=NOW, **kwargs)

    def test_the_callback_the_agent_holds_comes_first_and_its_hold_is_extended(self):
        held = SimpleNamespace(pk="cb-held", number_e164="+201000000001")
        with mock.patch.object(callbacks, "reserve", return_value=held) as reserve:
            result = self._run(_callback_manager(held=held))
        self.assertEqual((result.kind, result.callback), ("callback", held))
        reserve.assert_called_once_with(self.agent, "cb-held", NOW)

    def test_the_oldest_open_callback_is_reserved_skipping_ones_taken_by_colleagues(self):
        taken, free = "cb-1", "cb-2"
        reserved = SimpleNamespace(pk=free, number_e164="+201000000002")

        def reserve(agent, callback_id, now):
            if callback_id == taken:
                raise callbacks.CallbackUnavailable()
            return reserved

        with mock.patch.object(callbacks, "reserve", side_effect=reserve):
            result = self._run(_callback_manager(open_ids=[taken, free]))
        self.assertEqual((result.kind, result.callback.pk), ("callback", free))

    def test_due_follow_ups_come_after_callbacks_skipping_skipped_and_numberless(self):
        due = SimpleNamespace(pk="fu-due", contact_e164="+201000000003", follow_up_due_at=NOW)
        follow_ups = [
            SimpleNamespace(pk="fu-skip", contact_e164="+201000000004", follow_up_due_at=NOW),
            SimpleNamespace(pk="fu-none", contact_e164="", follow_up_due_at=NOW),
            due,
        ]
        result = self._run(
            _callback_manager(), follow_ups=follow_ups, skip_follow_ups=frozenset({"fu-skip"})
        )
        self.assertEqual((result.kind, result.follow_up), ("follow_up", due))

    def test_follow_ups_not_yet_due_are_not_offered(self):
        later = SimpleNamespace(
            pk="fu-later", contact_e164="+201000000005", follow_up_due_at=NOW + timedelta(hours=1)
        )
        result = self._run(_callback_manager(), follow_ups=[later])
        self.assertIsNone(result.kind)

    def test_an_agent_holding_a_skipped_callback_is_not_given_a_second_one(self):
        with mock.patch.object(callbacks, "reserve") as reserve:
            result = self._run(_callback_manager(holds_any=True, open_ids=["cb-9"]))
        reserve.assert_not_called()
        self.assertIsNone(result.kind)


class EngineResultValidationTests(SimpleTestCase):
    def test_segments_are_normalised_and_sorted(self):
        segments = engines.normalise_segments(
            [
                {"start": 4, "end": 6.123, "speaker": "customer", "text": "  أريد طلب  "},
                {"start": 0, "end": 3, "speaker": "agent", "text": "Good morning"},
                {"start": 7, "end": 8, "speaker": "", "text": "   "},
            ]
        )
        self.assertEqual(
            segments,
            [
                {"start": 0.0, "end": 3.0, "speaker": "agent", "text": "Good morning"},
                {"start": 4.0, "end": 6.12, "speaker": "customer", "text": "أريد طلب"},
            ],
        )

    def test_malformed_segments_are_refused(self):
        for bad in (
            "text",
            [{"start": 3, "end": 1, "speaker": "agent", "text": "x"}],
            [{"start": -1, "end": 1, "speaker": "agent", "text": "x"}],
            [{"start": 0, "end": 1, "speaker": "supervisor", "text": "x"}],
            [{"start": True, "end": 1, "speaker": "agent", "text": "x"}],
        ):
            with self.subTest(bad=bad), self.assertRaises(engines.InvalidEngineResult):
                engines.normalise_segments(bad)

    def test_summary_has_one_shape_and_limits(self):
        summary = engines.normalise_summary(
            {
                "summary": "Customer asked about delivery.",
                "sentiment": "neutral",
                "key_points": ["delivery time", "", "x" * 400],
                "follow_up_actions": None,
                "extra": "dropped",
            }
        )
        self.assertEqual(summary["key_points"], ["delivery time", "x" * engines.MAX_ITEM_TEXT])
        self.assertEqual(summary["follow_up_actions"], [])
        self.assertNotIn("extra", summary)

    def test_summary_without_text_or_with_unknown_sentiment_is_refused(self):
        for bad in ({"summary": ""}, {"summary": "ok", "sentiment": "angry"}, ["summary"]):
            with self.subTest(bad=bad), self.assertRaises(engines.InvalidEngineResult):
                engines.normalise_summary(bad)


class RecordingAccessAuditTests(SimpleTestCase):
    def test_download_is_audited_under_its_own_action(self):
        recording = SimpleNamespace(
            pk="r-1",
            call_id="c-1",
            status="available",
            storage_backend="filesystem",
            storage_key="k",
            content_type="audio/wav",
            size_bytes=4,
        )
        storage = SimpleNamespace(code="filesystem", open=lambda key: BytesIO(b"RIFF"))
        manager = mock.MagicMock()
        manager.filter.return_value.first.return_value = recording
        with (
            mock.patch.object(recording_services.Recording, "objects", manager),
            mock.patch.object(recording_services, "get_storage", return_value=storage),
            mock.patch.object(recording_services, "record") as record,
        ):
            recording_services.open_for_playback(ADMIN, "r-1", context=None, purpose="download")
        self.assertEqual(record.call_args.args[0], "recordings.download")
        self.assertEqual(record.call_args.kwargs["outcome"], "success")

    def test_unknown_purpose_is_rejected(self):
        with self.assertRaises(ValueError):
            recording_services.open_for_playback(ADMIN, "r-1", context=None, purpose="share")


class ScorecardApprovalTests(SimpleTestCase):
    def test_the_proposed_scorecard_is_not_approved(self):
        self.assertFalse(scorecard.is_approved("v1"))

    def test_submission_is_refused_until_the_scorecard_is_approved(self):
        call = SimpleNamespace(pk="c-1", agent_id="agent-2")
        with (
            mock.patch.object(quality_services, "_call", return_value=call),
            self.assertRaises(scorecard.ScorecardNotApproved) as ctx,
        ):
            quality_services.save_evaluation(
                SimpleNamespace(pk="evaluator"), "c-1", scores={}, submit=True
            )
        self.assertEqual(
            (ctx.exception.status_code, ctx.exception.code), (409, "scorecard_not_approved")
        )


class NewEndpointAuthorisationTests(SimpleTestCase):
    def _client(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_preview_requires_call_handling(self):
        response = self._client(ADMIN).post(reverse("calls:preview-next"), {}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_management_lists_require_operations_access(self):
        for name in ("recordings:recordings", "quality:queue", "quality:evaluations"):
            with self.subTest(name=name):
                self.assertEqual(self._client(AGENT).get(reverse(name)).status_code, 403)

    def test_download_requires_the_playback_permission(self):
        url = reverse("recordings:recording-download", args=[uuid.uuid4()])
        self.assertEqual(self._client(ADMIN).get(url).status_code, 403)
