from django.urls import path, re_path

from apps.business.api import views as v

KEY = r"(?P<{name}>[a-z_]+:[A-Za-z0-9_:.\-]{{1,200}})"

urlpatterns = [
    path("crm/channels/", v.ChannelsView.as_view()),
    path("crm/dashboard/", v.DashboardView.as_view()),
    path("crm/dashboard/buyers/", v.BuyersView.as_view()),
    path("crm/dashboard/product-sales/", v.ProductSalesView.as_view()),
    path("crm/reports/sales/", v.SalesReportView.as_view()),
    path("crm/reports/sales/export/", v.SalesReportExportView.as_view()),
    path("crm/sales/", v.SalesView.as_view()),
    path("crm/sales/export/", v.SalesExportView.as_view()),
    re_path(rf"^crm/sales/{KEY.format(name='sale_key')}/$", v.SaleDetailView.as_view()),
    re_path(
        rf"^crm/sales/{KEY.format(name='sale_key')}/financial-actions/"
        r"(?P<action>confirm_delivery_and_collection|confirm_collection|confirm_manual_refund)/$",
        v.SaleFinancialActionView.as_view(),
    ),
    re_path(
        rf"^crm/sales/{KEY.format(name='sale_key')}/corrections/$", v.SaleCorrectionView.as_view()
    ),
    re_path(
        rf"^crm/sales/{KEY.format(name='sale_key')}/collection-verifications/$",
        v.SaleCollectionVerificationView.as_view(),
    ),
    re_path(
        rf"^crm/sales/{KEY.format(name='sale_key')}/collection-verifications/"
        r"(?P<verification_id>[0-9a-f-]{36})/correct/$",
        v.SaleCollectionVerificationCorrectView.as_view(),
    ),
    path("crm/collection-staff/", v.CollectionStaffView.as_view()),
    path("crm/payments/", v.PaymentsView.as_view()),
    path("crm/payments/export/", v.PaymentsExportView.as_view()),
    re_path(rf"^crm/payments/{KEY.format(name='payment_key')}/$", v.PaymentDetailView.as_view()),
    path("crm/customers/", v.CustomersView.as_view()),
    path("crm/customers/export/", v.CustomersExportView.as_view()),
    path("crm/customers/<uuid:customer_id>/", v.CustomerDetailView.as_view()),
    path("crm/customers/<uuid:customer_id>/contacts/", v.CustomerContactsView.as_view()),
    re_path(
        r"^crm/customers/(?P<customer_id>[0-9a-f-]{36})/contacts/(?P<contact_id>[0-9a-f-]{36})/(?P<action>primary|remove)/$",
        v.CustomerContactActionView.as_view(),
    ),
    re_path(
        r"^crm/customers/(?P<customer_id>[0-9a-f-]{36})/(?P<action>archive|restore)/$",
        v.CustomerLifecycleView.as_view(),
    ),
    path("crm/customers/<uuid:customer_id>/merge/preview/", v.CustomerMergePreviewView.as_view()),
    path("crm/customers/<uuid:customer_id>/merge/", v.CustomerMergeView.as_view()),
    path("crm/merges/<uuid:merge_id>/reversal/preview/", v.MergeReversalPreviewView.as_view()),
    path("crm/merges/<uuid:merge_id>/reversal/", v.MergeReversalView.as_view()),
    path("crm/uat-cleanup/", v.UatCleanupView.as_view()),
    path("crm/uat-cleanup/preview/", v.UatCleanupPreviewView.as_view()),
    path("crm/uat-cleanup/<uuid:batch_id>/restore/", v.UatCleanupRestoreView.as_view()),
    path("crm/customers/<uuid:customer_id>/notes/", v.CustomerNotesView.as_view()),
    path(
        "crm/customers/<uuid:customer_id>/notes/<uuid:note_id>/withdraw/",
        v.CustomerNoteWithdrawView.as_view(),
    ),
    path("crm/customers/<uuid:customer_id>/history/", v.CustomerHistoryView.as_view()),
    path("crm/customers/<uuid:customer_id>/timeline/", v.CustomerTimelineView.as_view()),
    path(
        "crm/customers/<uuid:customer_id>/website-accounts/",
        v.CustomerWebsiteAccountsView.as_view(),
    ),
    path(
        "crm/customers/<uuid:customer_id>/website-accounts/<uuid:request_id>/cancel/",
        v.CustomerWebsiteRequestCancelView.as_view(),
    ),
    path("crm/customers/<uuid:customer_id>/sales/", v.CustomerSalesView.as_view()),
    path("crm/products/", v.ProductsView.as_view()),
    re_path(rf"^crm/products/{KEY.format(name='product_key')}/$", v.ProductDetailView.as_view()),
    re_path(rf"^crm/products/{KEY.format(name='product_key')}/link/$", v.ProductLinkView.as_view()),
    path("crm/catalogue/", v.MasterCatalogueView.as_view()),
    path("crm/quotes/", v.QuotesView.as_view()),
    re_path(rf"^crm/quotes/{KEY.format(name='quote_key')}/$", v.QuoteDetailView.as_view()),
    re_path(rf"^crm/quotes/{KEY.format(name='quote_key')}/assign/$", v.QuoteAssignView.as_view()),
    path("crm/opportunities/", v.OpportunitiesView.as_view()),
    path("crm/opportunities/<uuid:opportunity_id>/", v.OpportunityDetailView.as_view()),
    path("crm/review/identities/", v.IdentityReviewsView.as_view()),
    re_path(
        r"^crm/review/identities/(?P<review_id>[0-9a-f-]{36})/(?P<action>link|create|dismiss)/$",
        v.IdentityReviewActionView.as_view(),
    ),
    path("crm/review/products/", v.ProductSuggestionsView.as_view()),
    path("crm/review/products/<uuid:master_id>/decide/", v.MasterDecisionView.as_view()),
    path("crm/review/test-records/", v.TestRecordsView.as_view()),
    path("crm/review/test-records/<uuid:mark_id>/withdraw/", v.TestRecordWithdrawView.as_view()),
    path("crm/review/historical/", v.HeldHistoricalRowsView.as_view()),
]
