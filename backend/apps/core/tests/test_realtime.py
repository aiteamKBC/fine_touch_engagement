"""Channels compatibility tests on Django 6.1 (T001 owner condition, T009 foundation).

Exercises the real ASGI application: origin validation, session-cookie authentication
through AuthMiddlewareStack, the JSON consumer, and the Redis channel layer.
"""

import unittest

from asgiref.sync import sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TransactionTestCase, tag

from config.asgi import application

ORIGIN = (b"origin", b"http://localhost:5173")


@tag("cloud")
class WebSocketHealthTests(TransactionTestCase):
    async def _ping(self, headers):
        communicator = WebsocketCommunicator(application, "/ws/health/", headers=headers)
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await communicator.send_json_to({"type": "ping"})
        reply = await communicator.receive_json_from(timeout=5)
        await communicator.disconnect()
        return reply

    async def test_anonymous_ping(self):
        reply = await self._ping([ORIGIN])
        self.assertEqual(reply, {"type": "pong", "authenticated": False})

    async def test_session_cookie_authenticates_websocket(self):
        user = await sync_to_async(get_user_model().objects.create_user)(
            "agent@example.com", "Agent One", is_active=True
        )
        await sync_to_async(self.client.force_login)(user)
        session_key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        cookie = (b"cookie", f"{settings.SESSION_COOKIE_NAME}={session_key}".encode())
        reply = await self._ping([ORIGIN, cookie])
        self.assertEqual(reply, {"type": "pong", "authenticated": True})

    async def test_foreign_origin_rejected(self):
        communicator = WebsocketCommunicator(
            application, "/ws/health/", headers=[(b"origin", b"https://evil.example")]
        )
        connected, _ = await communicator.connect()
        self.assertFalse(connected)

    async def test_unsupported_message(self):
        communicator = WebsocketCommunicator(application, "/ws/health/", headers=[ORIGIN])
        await communicator.connect()
        await communicator.send_json_to({"type": "unknown"})
        reply = await communicator.receive_json_from(timeout=5)
        await communicator.disconnect()
        self.assertEqual(reply["type"], "error")


class RedisChannelLayerTests(SimpleTestCase):
    @unittest.skipUnless(
        settings.REDIS_URL, "BLOCKED: no isolated test Redis (FTEC_TEST_REDIS_URL)"
    )
    async def test_round_trip_through_redis(self):
        layer = get_channel_layer()
        self.assertEqual(type(layer).__name__, "RedisChannelLayer")
        channel = await layer.new_channel()
        await layer.send(channel, {"type": "health.check", "value": "٠١٢ / 012"})
        message = await layer.receive(channel)
        self.assertEqual(message["value"], "٠١٢ / 012")
        await layer.flush()
