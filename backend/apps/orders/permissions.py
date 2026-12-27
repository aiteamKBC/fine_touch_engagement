"""Native sales permission classes (seeded by orders.0002; T005: codenames, never role names).

Defaults (BD-8 / BD-9, owner may change by role):
- Agent: manage_orders (own documents, including their amounts), record_payments, manage_cases.
- Super Admin: every permission below.
"""

from apps.accounts.permissions import require

VIEW_ORDERS = "orders.view_orders"
MANAGE_ORDERS = "orders.manage_orders"
OVERRIDE_PRICE = "orders.override_price"
APPLY_DISCOUNT = "orders.apply_discount"
CANCEL_ORDERS = "orders.cancel_orders"
RECORD_PAYMENTS = "orders.record_payments"
VERIFY_PAYMENTS = "orders.verify_payments"
MANAGE_REFUNDS = "orders.manage_refunds"
MANAGE_CASES = "orders.manage_cases"
SUPERVISE_WORK = "orders.supervise_work"

CanManageOrders = require(MANAGE_ORDERS)
CanRecordPayments = require(RECORD_PAYMENTS)
CanVerifyPayments = require(VERIFY_PAYMENTS)
CanManageRefunds = require(MANAGE_REFUNDS)
CanCancelOrders = require(CANCEL_ORDERS)
CanManageCases = require(MANAGE_CASES)
CanSuperviseWork = require(SUPERVISE_WORK)


def sees_all(user) -> bool:
    """Whether the user sees every native document, not only the ones they own or created."""
    return user.has_perm(VIEW_ORDERS) or user.has_perm(SUPERVISE_WORK)


def can_read_orders(user) -> bool:
    return any(
        user.has_perm(p) for p in (VIEW_ORDERS, MANAGE_ORDERS, RECORD_PAYMENTS, SUPERVISE_WORK)
    )
