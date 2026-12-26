"""Page-number paging of operational lists (2026-12-18): agent callbacks and follow-ups,
recordings, the quality queue and evaluations. Offline: services are mocked."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.calls.api import views as call_views
from apps.calls.permissions import HANDLE_CALLS, VIEW_OPERATIONS
from apps.calls.tests.test_api_offline import call_view, person
from apps.core import paging
from apps.quality.api import views as quality_views
from apps.recordings.api import views as recording_views

AGENT = person({HANDLE_CALLS})
ADMIN = person({VIEW_OPERATIONS})


class WindowTests(SimpleTestCase):
    def test_window_and_info(self):
        self.assertEqual(paging.window(1, 25), (0, 25))
        self.assertEqual(paging.window(3, 10), (20, 10))
        self.assertEqual(paging.window(0, 0), (0, 25))
        self.assertEqual(paging.window(2, 1000), (100, 100))
        self.assertEqual(paging.info(42, 2, 10), {"count": 42, "page": 2, "page_size": 10})


class ListPagingTests(SimpleTestCase):
    def test_agent_callbacks(self):
        with (
            mock.patch.object(call_views.callbacks, "list_for_agent", return_value=[]) as rows,
            mock.patch.object(call_views.callbacks, "count_for_agent", return_value=31),
        ):
            response = call_view(
                call_views.CallbackListView, AGENT, "get", {"page": 2, "page_size": 10}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(rows.call_args.kwargs, {"limit": 10, "offset": 10})
        self.assertEqual((response.data["count"], response.data["page"]), (31, 2))
        self.assertEqual(response.data["callbacks"], [])

    def test_agent_follow_ups(self):
        with (
            mock.patch.object(call_views.leads_selectors, "follow_ups_of", return_value=[]) as rows,
            mock.patch.object(call_views.leads_selectors, "follow_ups_count", return_value=3),
        ):
            response = call_view(
                call_views.FollowUpListView, AGENT, "get", {"page": 3, "page_size": 1}
            )
        self.assertEqual(rows.call_args.kwargs["offset"], 2)
        self.assertEqual(rows.call_args.kwargs["limit"], 1)
        self.assertEqual(response.data["count"], 3)

    def test_invalid_paging_is_refused(self):
        for bad in ({"page": 0}, {"page_size": 101}, {"page": "x"}):
            response = call_view(call_views.CallbackListView, AGENT, "get", bad)
            self.assertEqual(response.status_code, 400, bad)

    def test_recordings(self):
        with (
            mock.patch.object(recording_views.services, "recordings_list", return_value=[]) as rows,
            mock.patch.object(recording_views.services, "recordings_count", return_value=60),
            mock.patch.object(recording_views, "_capture", return_value={}),
        ):
            response = call_view(
                recording_views.RecordingListView, ADMIN, "get", {"page": 2, "status": "failed"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(rows.call_args.kwargs["offset"], 25)
        self.assertEqual(rows.call_args.kwargs["status"], "failed")
        self.assertEqual(response.data["count"], 60)

    def test_quality_queue_and_evaluations(self):
        with (
            mock.patch.object(quality_views.services, "evaluation_queue", return_value=[]) as queue,
            mock.patch.object(quality_views.services, "queue_count", return_value=7),
            mock.patch.object(quality_views.services, "evaluations_list", return_value=[]) as rows,
            mock.patch.object(quality_views.services, "evaluations_count", return_value=9),
        ):
            response = call_view(quality_views.EvaluationQueueView, ADMIN, "get", {"page": 2})
            self.assertEqual(queue.call_args.kwargs["offset"], 25)
            self.assertEqual(response.data["count"], 7)
            response = call_view(
                quality_views.EvaluationListView, ADMIN, "get", {"page": 1, "status": "draft"}
            )
            self.assertEqual(rows.call_args.kwargs["status"], "draft")
            self.assertEqual(response.data["count"], 9)


class SupervisionReadsStillWork(SimpleTestCase):
    def test_callback_list_service_offsets(self):
        from apps.calls import callbacks

        qs = mock.MagicMock()
        with mock.patch.object(callbacks, "_for_agent", return_value=qs):
            callbacks.list_for_agent(SimpleNamespace(pk=1), limit=5, offset=10)
        qs.select_related.return_value.order_by.return_value.__getitem__.assert_called_once_with(
            slice(10, 15)
        )
