"""Offline tests for O-04 (performance metric definitions), O-05 (recording capture policy) and
O-06 (evaluation draft visibility); owner prompt "Final Remediation and Deployment Readiness",
2026-12-18. Database behaviour of the analytics queries is covered by the cloud-tagged tests
(BLOCKED: no isolated test database)."""

from __future__ import annotations

import inspect
import uuid
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.calls import analytics
from apps.quality import services as quality
from apps.quality.models import DRAFT, SUBMITTED
from apps.recordings import models as recording_models
from apps.recordings import services as recordings


class MetricDefinitionTests(SimpleTestCase):
    """O-04: offered, missed and handled count the same kinds of calls; averages use ended calls."""

    def setUp(self):
        self.source = " ".join(inspect.getsource(analytics.agent_performance).split())

    def test_offers_exclude_consultation_legs(self):
        self.assertIn(
            "events.filter(event_type=lc.EV_OFFERED) .exclude(call__leg=lc.LEG_CONSULT)",
            self.source,
        )

    def test_offers_abandoned_by_the_caller_are_counted(self):
        self.assertIn("answered_at__isnull=True, end_reason=lc.CALLER_ABANDONED", self.source)
        self.assertIn('rows[row["agent_id"]]["offers_abandoned"]', self.source)

    def test_averages_use_handled_calls_that_ended(self):
        self.assertIn('rows[agent_id]["handled_in_progress"] += 1', self.source)
        self.assertIn('row["talk_seconds"] // ended_count if ended_count else None', self.source)

    def test_abandoned_transfers_are_reported_apart(self):
        source = " ".join(inspect.getsource(analytics._queue_summary).split())
        self.assertIn(
            "leg=lc.LEG_TRANSFER, answered_at__isnull=True, end_reason=lc.CALLER_ABANDONED",
            source,
        )
        self.assertIn('"transfers_abandoned": transfers_abandoned', source)


class RecordingPolicyTests(SimpleTestCase):
    """O-05: while the capture policy is off, an announcement stores nothing and fetches nothing."""

    @override_settings(RECORDING_POLICY="off")
    def test_announcement_is_ignored_while_capture_is_off(self):
        call = SimpleNamespace(provider="x", is_test=False)
        with (
            mock.patch.object(recordings, "Recording") as model,
            mock.patch.object(recordings, "get_storage") as storage,
        ):
            result = recordings.register_provider_recording(call, {"recording_id": "r1"}, None)
        self.assertIsNone(result)
        model.assert_not_called()
        storage.assert_not_called()

    @override_settings(RECORDING_POLICY="off")
    def test_audio_is_never_fetched_while_capture_is_off(self):
        pending = SimpleNamespace(status=recording_models.PENDING)
        with (
            mock.patch.object(recordings.Recording.objects, "get", return_value=pending),
            mock.patch.object(recordings, "get_storage") as storage,
            mock.patch.object(recordings, "get_provider") as provider,
            self.assertRaises(recordings.RecordingNotAvailable),
        ):
            recordings.fetch_and_store(uuid.uuid4())
        storage.assert_not_called()
        provider.assert_not_called()


class DraftVisibilityTests(SimpleTestCase):
    """O-06: a draft is visible only to its evaluator; submitted evaluations to reviewers."""

    def test_visibility_rule(self):
        viewer = SimpleNamespace(pk=7)
        rule = str(quality.visible_to(viewer))
        self.assertIn(f"('status', '{SUBMITTED}')", rule)
        self.assertIn(f"('status', '{DRAFT}')", rule)
        self.assertIn("('evaluator_id', 7)", rule)
        self.assertIn("OR", rule)

    def test_call_evaluations_apply_the_rule(self):
        viewer = SimpleNamespace(pk=7)
        with mock.patch.object(quality.QualityEvaluation, "objects") as manager:
            quality.evaluations_of_call(uuid.uuid4(), viewer)
        args = manager.filter.call_args.args
        self.assertEqual(str(args[0]), str(quality.visible_to(viewer)))

    def test_evaluation_list_applies_the_rule(self):
        viewer = SimpleNamespace(pk=7)
        with mock.patch.object(quality.QualityEvaluation, "objects") as manager:
            quality.evaluations_list(viewer, status=DRAFT)
        args = manager.filter.call_args.args
        self.assertEqual(str(args[0]), str(quality.visible_to(viewer)))
