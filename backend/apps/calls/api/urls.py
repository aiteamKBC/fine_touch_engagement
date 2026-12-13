from django.urls import path

from apps.calls.api import views

app_name = "calls"

urlpatterns = [
    # Agent workspace (own data only)
    path("agent/workspace/", views.WorkspaceView.as_view(), name="workspace"),
    path("agent/presence/", views.AvailabilityView.as_view(), name="presence"),
    path("agent/calls/", views.AgentCallListView.as_view(), name="agent-calls"),
    path("agent/calls/<uuid:call_id>/", views.AgentCallDetailView.as_view(), name="agent-call"),
    path(
        "agent/calls/<uuid:call_id>/simulate/<str:event>/",
        views.AgentCallSimulateView.as_view(),
        name="agent-call-simulate",
    ),
    path(
        "agent/calls/<uuid:call_id>/<str:action>/",
        views.AgentCallActionView.as_view(),
        name="agent-call-action",
    ),
    # Operations (Super Admin)
    path("operations/overview/", views.OverviewView.as_view(), name="overview"),
    path("operations/calls/", views.OperationsCallListView.as_view(), name="operations-calls"),
    path(
        "operations/calls/<uuid:call_id>/",
        views.OperationsCallDetailView.as_view(),
        name="operations-call",
    ),
    path(
        "operations/simulation/incoming-calls/",
        views.SimulateIncomingView.as_view(),
        name="simulate-incoming",
    ),
    path(
        "operations/simulation/calls/<uuid:call_id>/<str:event>/",
        views.SimulateRemoteEventView.as_view(),
        name="simulate-remote",
    ),
]
