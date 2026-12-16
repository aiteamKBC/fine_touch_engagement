"""WebSocket `/ws/live/` (T009; T025 §7.5): data-free refresh hints.

The browser joins its own agent group (permission `calls.handle_calls`) and/or the operations
group (`calls.view_operations`). Messages are only {"type": "refresh", "topic": ...}; the
browser then reloads through the authorised REST API, which enforces sessions, MFA and
ownership. Without a channel layer the socket is closed with code 4503, and the browser keeps
polling.
"""

from __future__ import annotations

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.calls import realtime

CLOSE_UNAUTHORISED = 4401
CLOSE_UNAVAILABLE = 4503


class LiveUpdatesConsumer(AsyncJsonWebsocketConsumer):
    groups_joined: tuple[str, ...] = ()

    async def connect(self) -> None:
        user = self.scope.get("user")
        if user is None or not user.is_authenticated or not user.is_active:
            await self.close(code=CLOSE_UNAUTHORISED)
            return
        groups = await self._groups_for(user)
        if not groups:
            await self.close(code=CLOSE_UNAUTHORISED)
            return
        if self.channel_layer is None:
            await self.close(code=CLOSE_UNAVAILABLE)
            return
        for group in groups:
            await self.channel_layer.group_add(group, self.channel_name)
        self.groups_joined = groups
        await self.accept()
        await self.send_json({"type": "ready"})

    @database_sync_to_async
    def _groups_for(self, user) -> tuple[str, ...]:
        groups = []
        if user.has_perm("calls.handle_calls"):
            groups.append(realtime.agent_group(user.pk))
        if user.has_perm("calls.view_operations"):
            groups.append(realtime.OPERATIONS_GROUP)
        return tuple(groups)

    async def disconnect(self, code) -> None:
        if self.channel_layer is None:
            return
        for group in self.groups_joined:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs) -> None:
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def live_refresh(self, event) -> None:
        await self.send_json({"type": "refresh", "topic": event.get("topic", "")})
