from django.urls import path

from apps.shopify.api import views

urlpatterns = [
    path("shopify/webhooks/", views.WebhookView.as_view(), name="shopify-webhooks"),
    path("shopify/overview/", views.OverviewView.as_view(), name="shopify-overview"),
    path("shopify/stores/", views.StoresView.as_view(), name="shopify-stores"),
    path("shopify/stores/options/", views.StoreOptionsView.as_view(), name="shopify-store-options"),
    path("shopify/stores/<uuid:store_id>/", views.StoreDetailView.as_view(), name="shopify-store"),
    path(
        "shopify/stores/<uuid:store_id>/switches/",
        views.StoreSwitchesView.as_view(),
        name="shopify-store-switches",
    ),
    path(
        "shopify/stores/<uuid:store_id>/sync/",
        views.StoreSyncView.as_view(),
        name="shopify-store-sync",
    ),
    path("shopify/events/", views.EventsView.as_view(), name="shopify-events"),
    path(
        "shopify/events/<uuid:event_id>/reprocess/",
        views.EventReprocessView.as_view(),
        name="shopify-event-reprocess",
    ),
    path(
        "shopify/identity-changes/",
        views.IdentityChangesView.as_view(),
        name="shopify-identity-changes",
    ),
    path(
        "shopify/identity-changes/<uuid:change_id>/review/",
        views.IdentityChangeReviewView.as_view(),
        name="shopify-identity-change-review",
    ),
    path("shopify/privacy-requests/", views.PrivacyRequestsView.as_view(), name="shopify-privacy"),
    path(
        "shopify/privacy-requests/<uuid:request_id>/complete/",
        views.PrivacyCompleteView.as_view(),
        name="shopify-privacy-complete",
    ),
    path("shopify/checkouts/", views.CheckoutsView.as_view(), name="shopify-checkouts"),
    path(
        "shopify/checkouts/<str:checkout_key>/",
        views.CheckoutDetailView.as_view(),
        name="shopify-checkout-detail",
    ),
    path(
        "shopify/checkouts/<str:checkout_key>/follow-up/",
        views.CheckoutFollowUpView.as_view(),
        name="shopify-checkout-follow-up",
    ),
    path("shopify/report/", views.ReportView.as_view(), name="shopify-report"),
    path(
        "shopify/customers/<uuid:customer_id>/checkouts/",
        views.CustomerCheckoutsView.as_view(),
        name="shopify-customer-checkouts",
    ),
    # Historical data of closed stores (read-only business dashboard; shopify.view_reports).
    path(
        "shopify/history/stores/", views.HistoryStoresView.as_view(), name="shopify-history-stores"
    ),
    path(
        "shopify/history/overview/",
        views.HistoryOverviewView.as_view(),
        name="shopify-history-overview",
    ),
    path(
        "shopify/history/orders/", views.HistoryOrdersView.as_view(), name="shopify-history-orders"
    ),
    path(
        "shopify/history/orders/<str:order_key>/",
        views.HistoryOrderDetailView.as_view(),
        name="shopify-history-order",
    ),
    path(
        "shopify/history/customers/",
        views.HistoryCustomersView.as_view(),
        name="shopify-history-customers",
    ),
    path(
        "shopify/history/products/",
        views.HistoryProductsView.as_view(),
        name="shopify-history-products",
    ),
    path(
        "shopify/history/transactions/",
        views.HistoryTransactionsView.as_view(),
        name="shopify-history-transactions",
    ),
    path(
        "shopify/history/checkouts/",
        views.HistoryCheckoutsView.as_view(),
        name="shopify-history-checkouts",
    ),
    path(
        "shopify/history/discounts/",
        views.HistoryDiscountsView.as_view(),
        name="shopify-history-discounts",
    ),
]
