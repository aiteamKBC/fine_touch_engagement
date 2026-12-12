"""WebSocket URL routing (T009). Each module contributes its own patterns."""

from apps.core.routing import websocket_urlpatterns as core_ws

websocket_urlpatterns = [*core_ws]
