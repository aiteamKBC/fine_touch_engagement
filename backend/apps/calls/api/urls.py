from django.urls import path

from apps.calls.api import views

app_name = "calls"

_call = "agent/calls/<uuid:call_id>/"

urlpatterns = [
    # Agent workspace (own data only)
    path("agent/workspace/", views.WorkspaceView.as_view(), name="workspace"),
    path("agent/presence/", views.AvailabilityView.as_view(), name="presence"),
    path("agent/telephony/", views.TelephonyStateView.as_view(), name="telephony-state"),
    path("agent/presence/ready/", views.WrapUpDoneView.as_view(), name="presence-ready"),
    path("agent/devices/", views.DeviceStatusView.as_view(), name="devices"),
    path("agent/transfer-targets/", views.TransferTargetsView.as_view(), name="transfer-targets"),
    path("agent/preview/next/", views.PreviewNextView.as_view(), name="preview-next"),
    path("agent/callbacks/", views.CallbackListView.as_view(), name="callbacks"),
    path(
        "agent/callbacks/<uuid:callback_id>/<str:action>/",
        views.CallbackActionView.as_view(),
        name="callback-action",
    ),
    path("agent/follow-ups/", views.FollowUpListView.as_view(), name="follow-ups"),
    path(
        "agent/follow-ups/<uuid:opportunity_id>/<str:action>/",
        views.FollowUpActionView.as_view(),
        name="follow-up-action",
    ),
    path("agent/calls/", views.AgentCallListView.as_view(), name="agent-calls"),
    path(_call, views.AgentCallDetailView.as_view(), name="agent-call"),
    # Before the generic action route, which would otherwise capture these paths.
    path(f"{_call}customer/", views.AgentCallCustomerView.as_view(), name="agent-call-customer"),
    path(f"{_call}outcome/", views.AgentCallOutcomeView.as_view(), name="agent-call-outcome"),
    path(f"{_call}dtmf/", views.AgentCallDtmfView.as_view(), name="agent-call-dtmf"),
    path(f"{_call}transfer/", views.AgentTransferView.as_view(), name="agent-call-transfer"),
    path(
        f"{_call}transfer/<str:step>/",
        views.AgentTransferStepView.as_view(),
        name="agent-call-transfer-step",
    ),
    path(
        f"{_call}simulate/<str:event>/",
        views.AgentCallSimulateView.as_view(),
        name="agent-call-simulate",
    ),
    path(f"{_call}<str:action>/", views.AgentCallActionView.as_view(), name="agent-call-action"),
    # Operations (Super Admin)
    path("operations/overview/", views.OverviewView.as_view(), name="overview"),
    path("operations/analytics/", views.AnalyticsView.as_view(), name="analytics"),
    path("operations/agents/", views.OperationsAgentsView.as_view(), name="operations-agents"),
    path(
        "operations/follow-ups/",
        views.OperationsFollowUpListView.as_view(),
        name="operations-follow-ups",
    ),
    path(
        "operations/follow-ups/<uuid:opportunity_id>/<str:action>/",
        views.OperationsFollowUpActionView.as_view(),
        name="operations-follow-up-action",
    ),
    path(
        "operations/callbacks/",
        views.OperationsCallbackListView.as_view(),
        name="operations-callbacks",
    ),
    path(
        "operations/callbacks/<uuid:callback_id>/<str:action>/",
        views.OperationsCallbackActionView.as_view(),
        name="operations-callback-action",
    ),
    path("operations/diagnostics/", views.TelephonyDiagnosticsView.as_view(), name="diagnostics"),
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
    # Provider event intake (closed unless a provider adapter with signed webhooks is configured)
    path(
        "telephony/providers/<slug:provider_code>/events/",
        views.ProviderEventsView.as_view(),
        name="provider-events",
    ),
]
