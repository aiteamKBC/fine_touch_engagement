from django.urls import path

from apps.messaging.api import views as v

P = "messaging/"

urlpatterns = [
    path(f"{P}vocabulary/", v.VocabularyView.as_view()),
    path(f"{P}staff/", v.StaffView.as_view()),
    path(f"{P}conversations/", v.ConversationsView.as_view()),
    path(f"{P}conversations/<uuid:pk>/", v.ConversationDetailView.as_view()),
    path(f"{P}conversations/<uuid:pk>/timeline/", v.TimelineView.as_view()),
    path(f"{P}conversations/<uuid:pk>/messages/", v.MessagesView.as_view()),
    path(f"{P}conversations/<uuid:pk>/notes/", v.NotesView.as_view()),
    path(f"{P}conversations/<uuid:pk>/assign/", v.AssignView.as_view()),
    path(f"{P}conversations/<uuid:pk>/transfer/", v.TransferView.as_view()),
    path(f"{P}conversations/<uuid:pk>/status/", v.StatusView.as_view()),
    path(f"{P}conversations/<uuid:pk>/link-customer/", v.LinkCustomerView.as_view()),
    path(f"{P}conversations/<uuid:pk>/create-customer/", v.CreateCustomerView.as_view()),
    path(f"{P}conversations/<uuid:pk>/lead/", v.LeadView.as_view()),
    path(f"{P}conversations/<uuid:pk>/case/", v.CaseView.as_view()),
    path(f"{P}conversations/<uuid:pk>/consent/", v.ConsentView.as_view()),
    path(f"{P}conversations/<uuid:pk>/take-over/", v.TakeOverView.as_view()),
    path(f"{P}conversations/<uuid:pk>/release/", v.ReleaseView.as_view()),
    path(f"{P}conversations/<uuid:pk>/assist/", v.AssistView.as_view()),
    path(f"{P}messages/<uuid:pk>/retry/", v.MessageRetryView.as_view()),
    path(f"{P}customers/<uuid:customer_id>/conversations/", v.CustomerConversationsView.as_view()),
    path(f"{P}my-stats/", v.MyStatsView.as_view()),
    path(f"{P}channel-accounts/", v.ChannelAccountsView.as_view()),
    path(f"{P}channel-accounts/<uuid:pk>/", v.ChannelAccountDetailView.as_view()),
    path(f"{P}health/", v.HealthView.as_view()),
    path(f"{P}channels/status/", v.ChannelStatusView.as_view()),
    path(f"{P}webhook-events/", v.WebhookEventsView.as_view()),
    path(f"{P}webhook-events/<uuid:pk>/reprocess/", v.WebhookEventReprocessView.as_view()),
    path(f"{P}templates/", v.TemplatesView.as_view()),
    path(f"{P}templates/<uuid:pk>/", v.TemplateDetailView.as_view()),
    path(f"{P}lead-ads/", v.LeadAdsView.as_view()),
    path(f"{P}lead-ads/<uuid:pk>/assign/", v.LeadAdAssignView.as_view()),
    path(f"{P}lead-ads/<uuid:pk>/retry/", v.LeadAdRetryView.as_view()),
    path(f"{P}analytics/overview/", v.OverviewView.as_view()),
    path(f"{P}analytics/employees/", v.EmployeesView.as_view()),
    path(f"{P}analytics/marketing/", v.MarketingView.as_view()),
    # Public machine endpoints (signed; no session).
    path(f"{P}webhooks/meta/", v.MetaWebhookView.as_view()),
    path(f"{P}webhooks/meta/data-deletion/", v.DataDeletionView.as_view()),
    path(
        f"{P}data-deletion/<str:code>/",
        v.DataDeletionStatusView.as_view(),
    ),
    path(f"{P}privacy/deletion-requests/", v.DeletionRequestsView.as_view()),
    path(
        f"{P}privacy/deletion-requests/<uuid:pk>/status/",
        v.DeletionRequestStatusView.as_view(),
    ),
    path(f"{P}conversations/<uuid:pk>/erase-contact/", v.EraseContactView.as_view()),
    path(f"{P}automation/events/", v.AutomationEventsView.as_view()),
]
