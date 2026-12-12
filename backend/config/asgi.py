"""ASGI entry point: HTTP (Django) + WebSocket (Channels) on one origin (T009, T018)."""

from django.core.asgi import get_asgi_application

from config.env import load_dotenv

load_dotenv()  # DJANGO_SETTINGS_MODULE must be set explicitly (environment or .env)
django_asgi_app = get_asgi_application()  # must run before importing consumers/models

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from config.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        # Origin must match ALLOWED_HOSTS; session-cookie auth populates scope["user"].
        "websocket": AllowedHostsOriginValidator(
            AuthMiddlewareStack(URLRouter(websocket_urlpatterns))
        ),
    }
)
