"""Pre-telecom foundation (T025, T026): offline regression tests, no database.

Covers operating configuration, routing eligibility, signed provider-event intake, the live
updates socket, the customer-directory boundary, recordings and quality rules, analytics input
and the authorisation of the new endpoints. Database behaviour (locking, constraints, routing
under concurrency) is NOT proven here: see the `cloud`-tagged tests, BLOCKED without an isolated
test database.
"""

import json
import tempfile
import uuid
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.calls import analytics, dispatch, webhook_intake
from apps.calls.api import views
from apps.calls.config import CallCenterConfig, validate
from apps.calls.consumers import CLOSE_UNAUTHORISED, CLOSE_UNAVAILABLE, LiveUpdatesConsumer
from apps.calls.permissions import HANDLE_CALLS, VIEW_OPERATIONS
from apps.calls.tests.test_api_offline import AGENT_ID, CALL_ID, call_view, person
from apps.core.errors import DomainError, NotFound
from apps.customer_directory import ports as directory_ports
from apps.customer_directory import services as directory
from apps.customer_directory.adapters import UnconfiguredDirectory
from apps.presence import lifecycle as plc
from apps.quality import scorecard
from apps.recordings import engines, storage
from apps.telephony import webhooks
from apps.telephony.ports import ProviderEvent, WebhookRejected

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
SECRET = "test-secret-not-a-credential"  # noqa: S105
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
AGENT = person({"accounts.access_agent_workspace", HANDLE_CALLS})
ADMIN = person({VIEW_OPERATIONS}, pk=uuid.uuid4())


# ---------------------------------------------------------------------------------------------
# Operating configuration (T025 §7.8)
# ---------------------------------------------------------------------------------------------
class ConfigTests(SimpleTestCase):
    def test_defaults_are_the_specified_operating_rules(self):
        config = validate({})
        self.assertEqual(config, CallCenterConfig())
        self.assertEqual(
            (config.max_concurrent_calls, config.wrap_up_seconds, config.dialing_mode),
            (3, 60, "preview"),
        )

    def test_only_preview_dialling_is_allowed(self):
        for mode in ("predictive", "progressive", "power"):
            with self.subTest(mode=mode), self.assertRaises(ImproperlyConfigured):
                validate({"dialing_mode": mode})

    def test_unknown_keys_and_out_of_range_values_are_refused(self):
        for values in (
            {"campaigns": True},
            {"max_concurrent_calls": 0},
            {"wrap_up_seconds": -1},
            {"offer_timeout_seconds": 1},
            {"queue_max_wait_seconds": "300"},
        ):
            with self.subTest(values=values), self.assertRaises(ImproperlyConfigured):
                validate(values)

    def test_configurable_values(self):
        config = validate({"max_concurrent_calls": 10, "wrap_up_seconds": 0})
        self.assertEqual((config.max_concurrent_calls, config.wrap_up_seconds), (10, 0))


# ---------------------------------------------------------------------------------------------
# Routing eligibility and longest-idle selection (pure parts)
# ---------------------------------------------------------------------------------------------
def routable(**extra):
    values = {
        "state": plc.AVAILABLE,
        "last_heartbeat_at": NOW,
        "has_call": False,
        "device_status": plc.DEVICE_UNKNOWN,
        "requires_ready_device": False,
        "wrap_up_until": None,
        "return_state": "",
        "now": NOW,
    }
    values.update(extra)
    return plc.routable(**values)


class RoutingTests(SimpleTestCase):
    def test_only_connected_available_agents_without_a_call(self):
        self.assertTrue(routable())
        self.assertFalse(routable(has_call=True))
        self.assertFalse(routable(last_heartbeat_at=NOW - timedelta(minutes=5)))
        for state in (plc.BUSY, plc.BREAK, plc.OFFLINE, plc.ON_CALL):
            self.assertFalse(routable(state=state), state)

    def test_after_call_work_blocks_routing_until_it_ends(self):
        running = {"state": plc.WRAP_UP, "return_state": plc.AVAILABLE}
        self.assertFalse(routable(**running, wrap_up_until=NOW + timedelta(seconds=30)))
        self.assertTrue(routable(**running, wrap_up_until=NOW - timedelta(seconds=1)))
        # An agent who was busy before the call returns to busy, not to receiving calls.
        self.assertFalse(
            routable(
                state=plc.WRAP_UP, return_state=plc.BUSY, wrap_up_until=NOW - timedelta(seconds=1)
            )
        )

    def test_ready_device_requirement_is_configurable(self):
        self.assertFalse(routable(requires_ready_device=True))
        self.assertTrue(routable(requires_ready_device=True, device_status=plc.DEVICE_READY))

    def test_wrap_up_after_answered_calls_only_by_default(self):
        self.assertTrue(
            plc.wrap_up_target(answered=True, wrap_up_seconds=60, after_unanswered=False)
        )
        self.assertFalse(
            plc.wrap_up_target(answered=False, wrap_up_seconds=60, after_unanswered=False)
        )
        self.assertFalse(
            plc.wrap_up_target(answered=True, wrap_up_seconds=0, after_unanswered=True)
        )

    def test_longest_idle_eligible_agent_is_picked_skipping_excluded(self):
        candidates = [SimpleNamespace(user_id=i, ok=ok) for i, ok in ((1, True), (2, True))]
        self.assertEqual(dispatch.pick_agent(candidates, set(), lambda c: c.ok).user_id, 1)
        self.assertEqual(dispatch.pick_agent(candidates, {1}, lambda c: c.ok).user_id, 2)
        self.assertIsNone(dispatch.pick_agent(candidates, {1, 2}, lambda c: c.ok))

    def test_capacity(self):
        self.assertTrue(dispatch.has_capacity(in_use=2, max_concurrent=3))
        self.assertFalse(dispatch.has_capacity(in_use=3, max_concurrent=3))


# ---------------------------------------------------------------------------------------------
# Signed provider events (T025 §7.1)
# ---------------------------------------------------------------------------------------------
def signed_headers(body: bytes, *, at: datetime = NOW, secret: str = SECRET) -> dict:
    timestamp = str(int(at.timestamp()))
    return {
        webhooks.TIMESTAMP_HEADER: timestamp,
        webhooks.SIGNATURE_HEADER: webhooks.sign(secret, timestamp, body),
    }


@override_settings(CACHES=LOCMEM)
class WebhookSignatureTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def verify(self, headers, body=b"{}", now=NOW, secret=SECRET):
        webhooks.verify_hmac(headers, body, secret=secret, now=now)

    def test_valid_signature_is_accepted_once(self):
        headers = signed_headers(b"{}")
        self.verify(headers)
        with self.assertRaises(WebhookRejected) as raised:
            self.verify(headers)  # replayed
        self.assertEqual(raised.exception.reason, "replayed")

    def test_rejections(self):
        body = b'{"event": "answered"}'
        cases = {
            "bad_signature": (signed_headers(body, secret="other"), body, NOW),
            "stale_timestamp": (signed_headers(body, at=NOW - timedelta(minutes=10)), body, NOW),
            "missing_signature": ({}, body, NOW),
        }
        for reason, (headers, payload, now) in cases.items():
            with self.subTest(reason=reason), self.assertRaises(WebhookRejected) as raised:
                self.verify(headers, payload, now)
            self.assertEqual(raised.exception.reason, reason)

    def test_tampered_body_is_rejected(self):
        headers = signed_headers(b'{"a": 1}')
        with self.assertRaises(WebhookRejected):
            self.verify(headers, b'{"a": 2}')

    def test_no_secret_means_no_acceptance(self):
        with self.assertRaises(WebhookRejected):
            self.verify(signed_headers(b"{}"), secret="")


class FakeProvider:
    """A stand-in adapter with signed webhooks, to test the intake without any real provider."""

    code = "fake"
    webhooks_enabled = True

    def verify_webhook(self, headers, body, now):
        webhooks.verify_hmac(headers, body, secret=SECRET, now=now)

    def parse_webhook(self, body):
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise WebhookRejected("malformed") from exc
        return [
            ProviderEvent(
                provider=self.code,
                provider_call_id=item["call"],
                provider_event_id=item["id"],
                event_type=item["type"],
                occurred_at=NOW,
            )
            for item in data
        ]


@override_settings(CACHES=LOCMEM)
class WebhookIntakeTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        provider = FakeProvider()
        patches = [
            mock.patch.object(webhook_intake, "get_provider", return_value=provider),
            mock.patch.object(webhook_intake, "webhook_secret", return_value=SECRET),
            mock.patch.object(webhook_intake.timezone, "now", return_value=NOW),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def body(self, *events):
        return json.dumps(
            [{"call": "c1", "id": f"e{i}", "type": t} for i, t in enumerate(events)]
        ).encode()

    def test_endpoint_is_closed_for_another_provider_code(self):
        with self.assertRaises(NotFound):
            webhook_intake.receive("other", signed_headers(b"[]"), b"[]")

    def test_unsigned_request_is_rejected_and_nothing_is_ingested(self):
        with (
            mock.patch.object(webhook_intake.services, "ingest_provider_event") as ingest,
            self.assertRaises(webhook_intake.WebhookUnauthorized),
        ):
            webhook_intake.receive("fake", {}, self.body("answered"))
        ingest.assert_not_called()
        self.assertEqual(webhooks.statistics()["counts"]["rejected"], 1)

    def test_signed_events_are_ingested_duplicates_and_unknown_calls_counted(self):
        body = self.body("answered", "hangup", "ringing")
        outcomes = [(object(), True), (object(), False), NotFound()]
        with mock.patch.object(
            webhook_intake.services, "ingest_provider_event", side_effect=outcomes
        ) as ingest:
            result = webhook_intake.receive("fake", signed_headers(body), body)
        self.assertEqual(ingest.call_count, 3)
        self.assertEqual(
            (result.received, result.applied, result.duplicates, result.unknown_calls),
            (3, 1, 1, 1),
        )

    def test_oversized_and_malformed_bodies(self):
        big = b"[" + b" " * webhooks.MAX_BODY_BYTES + b"]"
        with self.assertRaises(webhook_intake.WebhookTooLarge):
            webhook_intake.receive("fake", signed_headers(big), big)
        with self.assertRaises(webhook_intake.WebhookMalformed):
            webhook_intake.receive("fake", signed_headers(b"not json"), b"not json")


class WebhookEndpointTests(SimpleTestCase):
    def test_closed_by_default(self):
        # The active adapter (test adapter) has no webhooks: the endpoint does not exist.
        url = reverse("calls:provider-events", kwargs={"provider_code": "simulated"})
        response = APIClient().post(url, data=b"{}", content_type="application/json")
        self.assertEqual(response.status_code, 404)

    def test_has_no_session_authentication(self):
        self.assertEqual(views.ProviderEventsView.authentication_classes, [])
        self.assertEqual(views.ProviderEventsView.throttle_scope, "telephony_webhook")


# ---------------------------------------------------------------------------------------------
# Live updates socket (T025 §7.5)
# ---------------------------------------------------------------------------------------------
class LiveSocketTests(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch(
            "apps.accounts.services.validate_active_session", return_value=object()
        )
        self.session_check = patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self, user):
        async def run():
            communicator = WebsocketCommunicator(LiveUpdatesConsumer.as_asgi(), "/ws/live/")
            communicator.scope["user"] = user
            connected, code = await communicator.connect()
            message = await communicator.receive_json_from() if connected else None
            await communicator.disconnect()
            return connected, code, message

        return async_to_sync(run)()

    def user(self, perms):
        return SimpleNamespace(
            pk=AGENT_ID, is_authenticated=True, is_active=True, has_perm=lambda p: p in perms
        )

    def test_anonymous_and_unauthorised_users_are_closed(self):
        anonymous = SimpleNamespace(is_authenticated=False, is_active=False)
        self.assertEqual(self.connect(anonymous)[1], CLOSE_UNAUTHORISED)
        self.assertEqual(self.connect(self.user(set()))[1], CLOSE_UNAUTHORISED)

    @override_settings(CHANNEL_LAYERS={})
    def test_without_a_channel_layer_the_browser_is_told_to_poll(self):
        self.assertEqual(self.connect(self.user({HANDLE_CALLS}))[1], CLOSE_UNAVAILABLE)

    @override_settings(
        CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    )
    def test_with_a_channel_layer_the_agent_joins_and_gets_ready(self):
        connected, _code, message = self.connect(self.user({HANDLE_CALLS}))
        self.assertTrue(connected)
        self.assertEqual(message, {"type": "ready"})
        self.assertFalse(self.session_check.call_args.kwargs["activity"])

    @override_settings(
        CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    )
    def test_an_ended_session_cannot_open_the_socket(self):
        """S-05: revoked, expired or not MFA-verified sessions are refused like anonymous users."""
        self.session_check.return_value = None
        connected, code, _message = self.connect(self.user({HANDLE_CALLS}))
        self.assertFalse(connected)
        self.assertEqual(code, CLOSE_UNAUTHORISED)


# ---------------------------------------------------------------------------------------------
# Customer directory boundary (B038 / T025 §7.6)
# ---------------------------------------------------------------------------------------------
class DirectoryTests(SimpleTestCase):
    def setUp(self):
        directory.get_directory.cache_clear()
        self.addCleanup(directory.get_directory.cache_clear)

    def register(self, test_call=False):
        return directory.register_lead(
            phone="+201000000000",
            full_name="Sample Customer",
            preferred_language="ar",
            idempotency_key="call:x:lead",
            source_reference="call:x",
            test_call=test_call,
        )

    def test_test_calls_never_reach_the_directory(self):
        with mock.patch.object(directory, "get_directory") as get_directory:
            self.assertEqual(
                self.register(test_call=True).state, directory_ports.NOT_REGISTERED_TEST
            )
            self.assertEqual(
                directory.identify_caller("+201000000000", test_call=True).state,
                directory_ports.NOT_CHECKED_TEST,
            )
        get_directory.assert_not_called()

    @override_settings(CUSTOMER_DIRECTORY="none")
    def test_unavailable_directory_never_loses_the_lead(self):
        self.assertIsInstance(directory.get_directory(), UnconfiguredDirectory)
        self.assertEqual(self.register().state, directory_ports.PENDING)
        self.assertEqual(
            directory.identify_caller("+201000000000", test_call=False).state,
            directory_ports.UNAVAILABLE,
        )
        directory.qualify("crm:x", stage="prospect", reason="r")  # best effort: no error

    @override_settings(CUSTOMER_DIRECTORY="ecommerce")
    def test_unknown_directory_is_a_configuration_error(self):
        with self.assertRaises(ImproperlyConfigured):
            directory.get_directory()


# ---------------------------------------------------------------------------------------------
# Recordings and quality (T026)
# ---------------------------------------------------------------------------------------------
class RecordingFoundationTests(SimpleTestCase):
    def test_storage_disabled_by_default(self):
        disabled = storage.get_storage()
        self.assertFalse(disabled.enabled)
        with self.assertRaises(storage.StorageUnavailable):
            disabled.open("any")

    def test_filesystem_storage_refuses_keys_outside_its_root(self):
        with tempfile.TemporaryDirectory() as root:
            fs = storage.FileSystemStorage(root)
            for key in ("../escape.wav", "a/../../escape.wav"):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    fs.save(key, BytesIO(b"x"))
            stored = fs.save("calls/x.wav", BytesIO(b"abc"))
            self.assertEqual(stored.size_bytes, 3)
            with fs.open("calls/x.wav") as handle:
                self.assertEqual(handle.read(), b"abc")

    def test_relative_storage_root_is_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            storage.FileSystemStorage("recordings")

    def test_no_processing_engine_is_enabled(self):
        self.assertFalse(engines.transcription_engine().enabled)
        self.assertFalse(engines.summary_engine().enabled)
        with (
            override_settings(TRANSCRIPTION_ENGINE="external"),
            self.assertRaises(ImproperlyConfigured),
        ):
            engines.transcription_engine()


class ScorecardTests(SimpleTestCase):
    def full(self, value):
        return {c["key"]: value for c in scorecard.describe()}

    def test_weighted_percent(self):
        self.assertEqual(scorecard.weighted_percent("v1", self.full(5)), 100)
        self.assertEqual(scorecard.weighted_percent("v1", self.full(0)), 0)

    def test_draft_may_be_partial_submission_must_be_complete(self):
        partial = {"greeting": 4}
        self.assertEqual(scorecard.validate_scores("v1", partial, complete=False), partial)
        with self.assertRaises(scorecard.InvalidScores):
            scorecard.validate_scores("v1", partial, complete=True)

    def test_out_of_range_and_unknown_criteria(self):
        for scores in ({"greeting": 6}, {"greeting": -1}, {"charm": 3}):
            with self.subTest(scores=scores), self.assertRaises(scorecard.InvalidScores):
                scorecard.validate_scores("v1", scores, complete=False)


# ---------------------------------------------------------------------------------------------
# Analytics input
# ---------------------------------------------------------------------------------------------
class AnalyticsRangeTests(SimpleTestCase):
    def test_range_rules(self):
        with self.assertRaises(DomainError):
            analytics._range(date(2026, 12, 14), date(2026, 12, 13))
        with self.assertRaises(DomainError):
            analytics._range(date(2026, 1, 1), date(2026, 12, 31))

    def test_endpoint_validates_before_computing(self):
        with mock.patch.object(views.analytics, "agent_performance") as compute:
            response = call_view(views.AnalyticsView, ADMIN, "get")
        self.assertEqual(response.status_code, 400)
        compute.assert_not_called()


# ---------------------------------------------------------------------------------------------
# Authorisation of the new endpoints
# ---------------------------------------------------------------------------------------------
NEW_AGENT_ROUTES = [
    ("post", "calls:presence-ready", {}),
    ("put", "calls:devices", {}),
    ("get", "calls:transfer-targets", {}),
    ("get", "calls:callbacks", {}),
    ("post", "calls:callback-action", {"callback_id": CALL_ID, "action": "reserve"}),
    ("get", "calls:follow-ups", {}),
    ("post", "calls:follow-up-action", {"opportunity_id": CALL_ID, "action": "done"}),
    ("post", "calls:agent-call-dtmf", {"call_id": CALL_ID}),
    ("post", "calls:agent-call-transfer", {"call_id": CALL_ID}),
    ("post", "calls:agent-call-transfer-step", {"call_id": CALL_ID, "step": "complete"}),
    ("get", "quality:own-evaluations", {}),
]
NEW_OPERATIONS_ROUTES = [
    ("get", "calls:analytics", {}),
    ("get", "calls:diagnostics", {}),
    ("get", "recordings:call-recordings", {"call_id": CALL_ID}),
    ("get", "recordings:recording-audio", {"recording_id": CALL_ID}),
    ("post", "recordings:recording-processing", {"recording_id": CALL_ID}),
    ("get", "quality:scorecard", {}),
    ("get", "quality:call-evaluations", {"call_id": CALL_ID}),
    ("put", "quality:call-evaluations", {"call_id": CALL_ID}),
]


class NewEndpointAuthorisationTests(SimpleTestCase):
    def test_anonymous_requests_are_refused(self):
        client = APIClient(enforce_csrf_checks=False)
        for method, name, kwargs in NEW_AGENT_ROUTES + NEW_OPERATIONS_ROUTES:
            with self.subTest(name=name, method=method):
                response = getattr(client, method)(reverse(name, kwargs=kwargs))
                self.assertEqual(response.status_code, 403)

    def test_agents_cannot_reach_operations_endpoints(self):
        targets = [
            (views.AnalyticsView, "get", {}),
            (views.OverviewView, "get", {}),
        ]
        for view_class, method, kwargs in targets:
            self.assertEqual(call_view(view_class, AGENT, method, **kwargs).status_code, 403)

    def test_diagnostics_need_an_mfa_verified_super_admin(self):
        with mock.patch("apps.accounts.permissions.role_of", return_value="agent"):
            response = call_view(views.TelephonyDiagnosticsView, ADMIN, "get")
        self.assertEqual(response.status_code, 403)

    def test_recording_playback_needs_its_own_permission(self):
        from apps.recordings.api import views as recording_views

        response = call_view(recording_views.RecordingAudioView, ADMIN, "get", recording_id=CALL_ID)
        self.assertEqual(response.status_code, 403)
