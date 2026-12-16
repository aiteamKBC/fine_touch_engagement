from django.urls import path

from apps.channel_sync.api.views import SyncMonitorView

urlpatterns = [
    path("system/sync/", SyncMonitorView.as_view(), name="system-sync"),
]
