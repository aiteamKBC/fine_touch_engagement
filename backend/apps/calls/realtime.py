"""Live update hints (T009; T025 §7.5).

After a change commits, the affected screens receive a data-free hint over the WebSocket
(`/ws/live/`) and refresh through the authorised REST API. Hints never carry call, customer or
agent data.

Groups:
- `ftec.agent.<user id>`: the agent's own workspace;
- `ftec.operations`: the operations overview and diagnostics.

Without a channel layer (no cloud Redis) nothing is sent and the browsers keep polling.
"""

from __future__ import annotations

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

logger = logging.getLogger(__name__)

OPERATIONS_GROUP = "ftec.operations"
MESSAGE_TYPE = "live.refresh"  # consumer handler: live_refresh


def agent_group(user_id) -> str:
    return f"ftec.agent.{user_id}"


def available() -> bool:
    return get_channel_layer() is not None


def _send(groups: tuple[str, ...], topic: str) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    for group in groups:
        try:
            async_to_sync(layer.group_send)(group, {"type": MESSAGE_TYPE, "topic": topic})
        except Exception:  # a hint is best effort: polling still refreshes the screens
            logger.warning("Live update could not be sent", exc_info=True)


def notify(groups: tuple[str, ...], topic: str) -> None:
    """Send the hint after the current transaction commits (immediately outside one)."""
    transaction.on_commit(lambda: _send(groups, topic))


def call_changed(agent_id) -> None:
    groups = (OPERATIONS_GROUP,) if agent_id is None else (agent_group(agent_id), OPERATIONS_GROUP)
    notify(groups, "calls")


def presence_changed(agent_id) -> None:
    notify((agent_group(agent_id), OPERATIONS_GROUP), "presence")


def operations_changed() -> None:
    notify((OPERATIONS_GROUP,), "operations")
