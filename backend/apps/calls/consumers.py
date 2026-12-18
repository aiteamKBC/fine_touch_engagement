"""WebSocket `/ws/live/` (T009; T025 §7.5): data-free refresh hints.

The browser joins its own agent group (permission `calls.handle_calls`) and/or the operations
group (`calls.view_operations`). Messages are only {"type": "refresh", "topic": ...}; the
browser then reloads through the authorised REST API, which enforces sessions, MFA and
ownership. Without a channel layer the socket is closed with code 4503, and the browser keeps
polling.

The connection follows the session policy (S-05, 2026-12-18): it is accepted only for a valid
registered session (single session, idle and absolute limits, MFA for roles that need it) and is
closed once that session is revoked or expires (checked again before each message, at most once
a minute). Socket traffic never extends the idle timeout.
"""

from __future__ import annotations

import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.calls import realtime

CLOSE_UNAUTHORISED = 4401
CLOSE_UNAVAILABLE = 4503
SESSION_RECHECK_SECONDS = 60


class LiveUpdatesConsumer(AsyncJsonWebsocketConsumer):
    groups_joined: tuple[str, ...] = ()
    session_checked_at: float = 0.0

    async def connect(self) -> None:
        user = self.scope.get("user")
        if user is None or not user.is_authenticated or not user.is_active:
            await self.close(code=CLOSE_UNAUTHORISED)
            return
        if not await self._session_valid(user):
            await self.close(code=CLOSE_UNAUTHORISED)
            return
        self.session_checked_at = time.monotonic()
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
    def _session_valid(self, user) -> bool:
        from apps.accounts.services import validate_active_session

        session = self.scope.get("session")
        key = getattr(session, "session_key", None)
        return validate_active_session(user, key, activity=False) is not None

    async def _still_valid(self) -> bool:
        """Re-check the session at most once a minute; close the socket when it has ended."""
        if time.monotonic() - self.session_checked_at < SESSION_RECHECK_SECONDS:
            return True
        self.session_checked_at = time.monotonic()
        if await self._session_valid(self.scope.get("user")):
            return True
        await self.close(code=CLOSE_UNAUTHORISED)
        return False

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
        if not await self._still_valid():
            return
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def live_refresh(self, event) -> None:
        if not await self._still_valid():
            return
        await self.send_json({"type": "refresh", "topic": event.get("topic", "")})
