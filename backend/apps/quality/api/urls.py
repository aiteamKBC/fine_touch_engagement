from django.urls import path

from apps.quality.api import views

app_name = "quality"

urlpatterns = [
    path("quality/scorecard/", views.ScorecardView.as_view(), name="scorecard"),
    path("operations/quality/queue/", views.EvaluationQueueView.as_view(), name="queue"),
    path("operations/quality/evaluations/", views.EvaluationListView.as_view(), name="evaluations"),
    path(
        "operations/calls/<uuid:call_id>/evaluations/",
        views.CallEvaluationsView.as_view(),
        name="call-evaluations",
    ),
    path("agent/evaluations/", views.OwnEvaluationsView.as_view(), name="own-evaluations"),
]
