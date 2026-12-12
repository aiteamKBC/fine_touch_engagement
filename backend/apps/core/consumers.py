"""WebSocket health consumer (T009 foundation): verifies ASGI + Channels + session auth."""

from channels.generic.websocket import AsyncJsonWebsocketConsumer


class HealthConsumer(AsyncJsonWebsocketConsumer):
    """ws /ws/health/ — replies to {"type": "ping"} with {"type": "pong", ...}."""

    async def connect(self) -> None:
        await self.accept()

    async def receive_json(self, content, **kwargs) -> None:
        if isinstance(content, dict) and content.get("type") == "ping":
            user = self.scope.get("user")
            await self.send_json(
                {"type": "pong", "authenticated": bool(user and user.is_authenticated)}
            )
        else:
            await self.send_json({"type": "error", "code": "unsupported_message"})
