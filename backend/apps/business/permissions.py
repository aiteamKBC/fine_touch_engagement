"""Business CRM permission classes (seeded by business.0002)."""

from apps.accounts.permissions import require

VIEW_CUSTOMERS = "business.view_customers"
MANAGE_CUSTOMERS = "business.manage_customers"
VIEW_CATALOGUE = "business.view_catalogue"
VIEW_SALES = "business.view_sales"
VIEW_QUOTES = "business.view_quotes"
VIEW_REPORTS = "business.view_reports"
REVIEW_DATA = "business.review_data"
CONFIRM_PAYMENTS = "business.confirm_payments"
CORRECT_HISTORY = "business.correct_history"
MERGE_CUSTOMERS = "business.merge_customers"
UAT_CLEANUP = "business.uat_cleanup"

CanViewCustomers = require(VIEW_CUSTOMERS)
CanManageCustomers = require(MANAGE_CUSTOMERS)
CanViewCatalogue = require(VIEW_CATALOGUE)
CanViewSales = require(VIEW_SALES)
CanViewQuotes = require(VIEW_QUOTES)
CanViewReports = require(VIEW_REPORTS)
CanReviewData = require(REVIEW_DATA)
CanConfirmPayments = require(CONFIRM_PAYMENTS)
CanCorrectHistory = require(CORRECT_HISTORY)
CanMergeCustomers = require(MERGE_CUSTOMERS)
CanCleanUpUat = require(UAT_CLEANUP)
