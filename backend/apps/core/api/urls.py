from django.urls import path

from apps.core.api.views import HealthView, SystemStatusView

app_name = "core"

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("system/status/", SystemStatusView.as_view(), name="system-status"),
]
