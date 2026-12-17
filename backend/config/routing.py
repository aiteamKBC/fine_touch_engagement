"""WebSocket URL routing (T009). Each module contributes its own patterns."""

from apps.calls.routing import websocket_urlpatterns as calls_ws
from apps.core.routing import websocket_urlpatterns as core_ws

websocket_urlpatterns = [*core_ws, *calls_ws]
