"""Root URL configuration. API under /api/v1/ (T008, approved 2026-12-12)."""

from django.urls import include, path

urlpatterns = [
    path("api/v1/", include("apps.core.api.urls")),
    path("api/v1/", include("apps.accounts.api.urls")),
    path("api/v1/", include("apps.audit.api.urls")),
    path("api/v1/", include("apps.calls.api.urls")),
    path("api/v1/", include("apps.recordings.api.urls")),
    path("api/v1/", include("apps.quality.api.urls")),
    path("api/v1/", include("apps.business.api.urls")),
    path("api/v1/", include("apps.orders.api.urls")),
    path("api/v1/", include("apps.channel_sync.api.urls")),
    path("api/v1/", include("apps.messaging.api.urls")),
    path("api/v1/", include("apps.shopify.api.urls")),
]
