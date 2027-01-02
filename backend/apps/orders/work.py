# ruff: noqa: E501, S608
"""Personal and team work views (B044 / T032): read-only selectors over the existing records.

Nothing here creates, copies or changes a record. "My work" counts the work an employee already
owns (opportunities with a follow-up date, quotations, reservations, orders, cases, payments they
recorded) and, by permission, the company-wide items that need a supervisor, a verifier or a data
reviewer. Every count uses the same definition as the list it opens (the list filters of
apps.orders.selectors, the follow-up windows of apps.leads.selectors, the sales operations counts
of apps.orders.reports and the dashboard work counts of apps.business.selectors), so a count and
its list can never disagree.

The verification and refund queues list existing ledger rows only: verification stays one record
at a time through the existing services (segregation of duties unchanged), and nothing is summed
across currencies.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import selectors as sel
from apps.orders import vocabulary as v
from apps.orders.models import Order, Payment, Quotation, Refund, Reservation, ServiceCase

HANDLE_CALLS = "calls.handle_calls"
VIEW_OPERATIONS = "calls.view_operations"
VIEW_SALES = "business.view_sales"
VIEW_QUOTES = "business.view_quotes"
REVIEW_DATA = "business.review_data"
HANDLE_CONVERSATIONS = "messaging.handle_conversations"


def _messaging_available() -> bool:
    """Omnichannel conversations exist only once migration messaging.0001 is applied."""
    from apps.messaging import selectors as messaging

    return messaging.available()


def _day_bounds(now):
    local = timezone.localtime(now)  # settings.TIME_ZONE (Africa/Cairo)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def follow_up_counts(owner_id, now) -> dict:
    """The employee's open follow-ups by window (same windows as the supervision list:
    overdue = due before now, today = later today, upcoming = a later day)."""
    _start, tomorrow = _day_bounds(now)
    rows = Opportunity.objects.filter(
        owner_id=owner_id,
        status=lv.OPEN,
        follow_up_due_at__isnull=False,
        follow_up_done_at__isnull=True,
    )
    return rows.aggregate(
        overdue=Count("pk", filter=Q(follow_up_due_at__lt=now)),
        today=Count("pk", filter=Q(follow_up_due_at__gte=now, follow_up_due_at__lt=tomorrow)),
        upcoming=Count("pk", filter=Q(follow_up_due_at__gte=tomorrow)),
    )


def _sales_counts(user, now) -> dict:
    today = timezone.localdate()
    soon = today + timedelta(days=sel.QUOTATION_EXPIRING_DAYS)
    quotations = Quotation.objects.filter(responsible=user).aggregate(
        open=Count("pk", filter=Q(status__in=v.QUOTATION_OPEN)),
        accepted=Count("pk", filter=Q(status=v.Q_ACCEPTED)),
        expiring=Count(
            "pk",
            filter=Q(
                status__in=(v.Q_DRAFT, v.Q_SENT), valid_until__gte=today, valid_until__lte=soon
            ),
        ),
        past=Count("pk", filter=Q(status=v.Q_SENT, valid_until__lt=today)),
    )
    hold = now + timedelta(hours=sel.RESERVATION_EXPIRING_HOURS)
    reservations = Reservation.objects.filter(responsible=user).aggregate(
        active=Count("pk", filter=Q(status__in=v.RESERVATION_OPEN)),
        expiring=Count(
            "pk",
            filter=Q(status=v.R_CONFIRMED, reserved_until__gte=now, reserved_until__lte=hold),
        ),
        past=Count("pk", filter=Q(status=v.R_CONFIRMED, reserved_until__lt=now)),
    )
    awaiting = Q(status__in=v.ORDER_AWAITING_FULFILMENT)
    orders = Order.objects.filter(responsible=user).aggregate(
        awaiting_fulfilment=Count("pk", filter=awaiting),
        delivery_overdue=Count("pk", filter=awaiting & Q(scheduled_delivery_date__lt=today)),
        delivery_today=Count("pk", filter=awaiting & Q(scheduled_delivery_date=today)),
        delivery_exceptions=Count(
            "pk", filter=Q(status__in=(v.O_DELIVERY_FAILED, v.O_DELIVERY_POSTPONED))
        ),
    )
    opportunities = Opportunity.objects.filter(owner=user, status=lv.OPEN).count()
    return {
        "opportunities_open": opportunities,
        "quotations": quotations,
        "reservations": reservations,
        "orders": orders,
    }


def _case_counts(user, now) -> dict:
    return ServiceCase.objects.filter(owner=user, status__in=v.CASE_UNRESOLVED).aggregate(
        unresolved=Count("pk"),
        overdue=Count("pk", filter=Q(due_at__lt=now)),
        urgent=Count("pk", filter=Q(priority__in=("high", "urgent"))),
    )


def _website_to_verify() -> int:
    """Online store money recorded as received without verification evidence (the dashboard's
    `payments_to_verify` definition over the "All online stores" scope, which includes Shopify;
    native rows are counted from the ledger). Same scope as the finance queue's online store tab
    (2027-01-01: confirmed test records are excluded there too, so both counts agree)."""
    from apps.business import finance
    from apps.business.selectors import WEBSITES_SCOPE, one, sale_filter

    where, params = sale_filter(channel=WEBSITES_SCOPE, alias="p")
    row = one(
        f"""SELECT (count(*) FILTER (WHERE p.needs_verification))::int AS n
              FROM {finance.payment_facts_sql()} p
             WHERE {where}""",
        params,
    )
    return int((row or {}).get("n") or 0)


def my_work(user) -> dict:
    """Counts of the work waiting for this employee, by permission (None: not applicable)."""
    from apps.telephony import status as telephony_status

    now = timezone.now()
    result: dict = {
        "generated_at": now,
        "telephony": None,
        "follow_ups": None,
        "callbacks": None,
        "sales": None,
        "payments": None,
        "cases": None,
        "finance": None,
        "review": None,
        "team": None,
        "conversations": None,
    }
    if user.has_perm(HANDLE_CONVERSATIONS) and _messaging_available():
        from apps.messaging import selectors as messaging

        result["conversations"] = messaging.my_work_counts(user, now)
    if user.has_perm(HANDLE_CALLS):
        from apps.calls import callbacks

        telephony = telephony_status.summary()
        result["telephony"] = telephony
        result["follow_ups"] = follow_up_counts(user.pk, now)
        # Callbacks are offered only while calls can actually be placed (B044 D6).
        if telephony["configured"]:
            result["callbacks"] = {"open": callbacks.count_for_agent(user)}
    if user.has_perm(p.MANAGE_ORDERS):
        result["sales"] = _sales_counts(user, now)
    if user.has_perm(p.RECORD_PAYMENTS):
        mine = Payment.objects.filter(
            recorded_by=user, voided_at__isnull=True, verified_at__isnull=True
        )
        result["payments"] = {"recorded_awaiting_verification": mine.count()}
    if user.has_perm(p.MANAGE_CASES):
        result["cases"] = _case_counts(user, now)
    if user.has_perm(p.VERIFY_PAYMENTS) or user.has_perm(p.MANAGE_REFUNDS):
        finance_counts: dict = {}
        if user.has_perm(p.VERIFY_PAYMENTS):
            native = Payment.objects.filter(voided_at__isnull=True, verified_at__isnull=True)
            finance_counts["native_payments"] = native.exclude(recorded_by=user).count()
            finance_counts["native_payments_own"] = native.filter(recorded_by=user).count()
        if user.has_perm(p.MANAGE_REFUNDS):
            finance_counts["refunds"] = Refund.objects.filter(
                status__in=(v.REFUND_REQUESTED, v.REFUND_INITIATED)
            ).count()
        if user.has_perm(VIEW_SALES):
            finance_counts["website_payments"] = _website_to_verify()
        result["finance"] = finance_counts
    if user.has_perm(REVIEW_DATA) or user.has_perm(VIEW_QUOTES):
        from apps.business.selectors import work_counts

        work = work_counts(None)
        review: dict = {}
        if user.has_perm(REVIEW_DATA):
            review["identity_reviews"] = work.get("identity_reviews", 0)
            review["product_suggestions"] = work.get("product_suggestions", 0)
        if user.has_perm(VIEW_QUOTES):
            review["quote_requests_open"] = work.get("quote_requests_open", 0)
        result["review"] = review
    if user.has_perm(p.SUPERVISE_WORK):
        from apps.orders import reports

        team = dict(reports.operations())
        team_follow_ups = Opportunity.objects.filter(
            status=lv.OPEN,
            follow_up_due_at__isnull=False,
            follow_up_done_at__isnull=True,
            is_test=False,
        )
        team["follow_ups_overdue"] = team_follow_ups.filter(follow_up_due_at__lt=now).count()
        result["team"] = team
    return result


# --- team workload --------------------------------------------------------------------------------
def team_workload() -> dict:
    """Open work per active employee who can own sales work, calls or cases (supervision)."""
    from apps.accounts.selectors import active_users_with_permission

    User = get_user_model()
    ids: set = set()
    for app_label, codename in (
        ("orders", "manage_orders"),
        ("orders", "manage_cases"),
        ("calls", "handle_calls"),
        ("messaging", "handle_conversations"),
    ):
        ids.update(active_users_with_permission(app_label, codename).values_list("pk", flat=True))
    people = list(User.objects.filter(pk__in=ids).order_by("full_name"))
    now = timezone.now()
    today = timezone.localdate()
    _start, tomorrow = _day_bounds(now)

    def grouped(qs, field: str, **aggregates) -> dict:
        return {
            row[field]: row
            for row in qs.filter(**{f"{field}__in": ids}).values(field).annotate(**aggregates)
        }

    opportunities = grouped(
        Opportunity.objects.filter(status=lv.OPEN),
        "owner_id",
        opportunities=Count("pk"),
        follow_ups=Count(
            "pk", filter=Q(follow_up_due_at__isnull=False, follow_up_done_at__isnull=True)
        ),
        follow_ups_overdue=Count(
            "pk",
            filter=Q(follow_up_due_at__lt=now, follow_up_done_at__isnull=True),
        ),
        follow_ups_today=Count(
            "pk",
            filter=Q(
                follow_up_due_at__gte=now,
                follow_up_due_at__lt=tomorrow,
                follow_up_done_at__isnull=True,
            ),
        ),
    )
    quotations = grouped(
        Quotation.objects.filter(status__in=v.QUOTATION_OPEN),
        "responsible_id",
        quotations=Count("pk"),
        quotations_past=Count("pk", filter=Q(status=v.Q_SENT, valid_until__lt=today)),
    )
    reservations = grouped(
        Reservation.objects.filter(status__in=v.RESERVATION_OPEN),
        "responsible_id",
        reservations=Count("pk"),
    )
    orders = grouped(
        Order.objects.filter(status__in=v.ORDER_AWAITING_FULFILMENT),
        "responsible_id",
        orders=Count("pk"),
        delivery_overdue=Count("pk", filter=Q(scheduled_delivery_date__lt=today)),
    )
    cases = grouped(
        ServiceCase.objects.filter(status__in=v.CASE_UNRESOLVED),
        "owner_id",
        cases=Count("pk"),
        cases_overdue=Count("pk", filter=Q(due_at__lt=now)),
    )
    payments = grouped(
        Payment.objects.filter(voided_at__isnull=True, verified_at__isnull=True),
        "recorded_by_id",
        payments_awaiting_verification=Count("pk"),
    )
    keys = (
        ("opportunities", opportunities),
        ("follow_ups", opportunities),
        ("follow_ups_overdue", opportunities),
        ("follow_ups_today", opportunities),
        ("quotations", quotations),
        ("quotations_past", quotations),
        ("reservations", reservations),
        ("orders", orders),
        ("delivery_overdue", orders),
        ("cases", cases),
        ("cases_overdue", cases),
        ("payments_awaiting_verification", payments),
    )
    messaging_ready = _messaging_available()
    conversations: dict = {}
    if messaging_ready:
        from apps.messaging import selectors as messaging

        conversations = messaging.open_counts_by_assignee(ids)
    employees = []
    for person in people:
        row = {"employee": c.person(person)}
        for key, source in keys:
            row[key] = int((source.get(person.pk) or {}).get(key) or 0)
        row["open_items"] = sum(
            row[k] for k in ("opportunities", "quotations", "reservations", "orders", "cases")
        )
        # Omnichannel (B045): open and pending conversations; not part of open_items.
        row["conversations_open"] = int(conversations.get(person.pk) or 0)
        employees.append(row)
    return {
        "generated_at": now,
        "employees": employees,
        "conversations_unassigned": messaging.unassigned_count() if messaging_ready else None,
    }


# --- financial queues -----------------------------------------------------------------------------
def _queue_customer(order: Order) -> dict:
    return sel._customer(order.customer)


def payment_queue_row(payment: Payment, user) -> dict:
    order = payment.order
    return {
        **sel._payment(payment, user),
        "order": {
            "id": str(order.pk),
            "number": order.number,
            "status": order.status,
            "total": sel._money(order.total),
            "currency": order.currency,
        },
        "customer": _queue_customer(order),
    }


def payment_queue(
    user,
    *,
    page=1,
    page_size=25,
    q=None,
    method=None,
    recorded_by=None,
    date_from=None,
    date_to=None,
) -> dict:
    """Native payments recorded and not yet verified, oldest first (B044 "Payments to verify").

    Verifiers (`orders.verify_payments`) see every such payment; other employees who record
    payments see the ones they recorded (to know what is still awaiting verification). Totals
    are given per currency, never added across currencies."""
    qs = Payment.objects.filter(voided_at__isnull=True, verified_at__isnull=True).select_related(
        "order", "order__customer", "recorded_by"
    )
    if not user.has_perm(p.VERIFY_PAYMENTS):
        qs = qs.filter(recorded_by=user)
    if q:
        qs = qs.filter(
            Q(order__number__icontains=q)
            | Q(reference__icontains=q)
            | Q(order__customer__full_name__icontains=q)
            | Q(order__customer__organization_name__icontains=q)
        )
    if method:
        qs = qs.filter(method=method)
    if recorded_by:
        qs = qs.filter(recorded_by_id=recorded_by)
    if date_from:
        qs = qs.filter(received_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(received_at__date__lte=date_to)
    totals = [
        {"currency": row["currency"], "payments": row["n"], "amount": sel._money(row["amount"])}
        for row in qs.values("currency")
        .annotate(n=Count("pk"), amount=Sum("amount"))
        .order_by("currency")
    ]
    result = sel._page(
        qs.order_by("received_at", "id"),
        page,
        page_size,
        lambda payment: payment_queue_row(payment, user),
    )
    result["totals_by_currency"] = totals
    return result


def refund_queue(user, *, page=1, page_size=25, q=None, status=None) -> dict:
    """Native refunds requested or handed over for payment, oldest first. Refund holders
    (`orders.manage_refunds`) see all; other employees the refunds they requested. Website refunds
    are not listed: they cannot be carried out from the Engagement Center."""
    statuses = (status,) if status else (v.REFUND_REQUESTED, v.REFUND_INITIATED)
    qs = Refund.objects.filter(status__in=statuses).select_related(
        "order", "order__customer", "requested_by", "initiated_by", "completed_by", "cancelled_by"
    )
    manages = user.has_perm(p.MANAGE_REFUNDS)
    if not manages:
        qs = qs.filter(requested_by=user)
    if q:
        qs = qs.filter(
            Q(order__number__icontains=q)
            | Q(order__customer__full_name__icontains=q)
            | Q(order__customer__organization_name__icontains=q)
        )

    def row(refund: Refund) -> dict:
        data = sel._refund(refund)
        if not manages:
            data["allowed_transitions"] = []
        order = refund.order
        return {
            **data,
            "order": {
                "id": str(order.pk),
                "number": order.number,
                "status": order.status,
                "currency": order.currency,
            },
            "customer": _queue_customer(order),
        }

    totals = [
        {"currency": r["currency"], "refunds": r["n"], "amount": sel._money(r["amount"])}
        for r in qs.values("currency")
        .annotate(n=Count("pk"), amount=Sum("amount"))
        .order_by("currency")
    ]
    result = sel._page(qs.order_by("requested_at", "id"), page, page_size, row)
    result["totals_by_currency"] = totals
    return result


# --- opportunity documents ------------------------------------------------------------------------
def opportunity_documents(user, opportunity_id) -> dict:
    """Native quotations, reservations and orders created for one opportunity, visible to the
    user (same visibility as the document lists)."""

    def scoped(qs):
        qs = qs.filter(opportunity_id=opportunity_id).select_related(
            "customer", "responsible", "created_by"
        )
        return sel._scope(qs, user).order_by("-created_at")[:50]

    orders = scoped(
        Order.objects.annotate(
            paid_sum=Sum("payments__amount", filter=Q(payments__voided_at__isnull=True)),
            verified_sum=Sum(
                "payments__amount",
                filter=Q(payments__voided_at__isnull=True, payments__verified_at__isnull=False),
            ),
        )
    )
    return {
        "quotations": [sel.quotation_summary(x) for x in scoped(Quotation.objects.all())],
        "reservations": [sel.reservation_summary(x) for x in scoped(Reservation.objects.all())],
        "orders": [sel.order_summary(x) for x in orders],
    }


__all__ = [
    "follow_up_counts",
    "my_work",
    "opportunity_documents",
    "payment_queue",
    "refund_queue",
    "team_workload",
]
