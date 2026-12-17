"""Kent WNL quotation request → CRM opportunity (B040 #8: quotation requests are leads or
opportunities, never sales; audit finding H4, hardening 2026-12-16).

One opportunity per quotation request (`leads.Opportunity` unique on channel + channel record),
so repeating the action never duplicates. **No assignment rule exists** (owner decision pending,
AGENTS §7): an opportunity is opened only when a person explicitly names its owner. Nothing here
assigns employees automatically, and synchronisation never creates opportunities by itself.
"""

from __future__ import annotations

from django.db import connection, transaction

from apps.channel_sync.identity import egyptian_phone
from apps.core.errors import DomainError
from apps.crm import vocabulary as cv
from apps.crm.models import ConfirmedTestRecord, ExternalReference
from apps.leads import services as lead_services
from apps.leads.models import Opportunity

CHANNEL = cv.SOURCE_KENT_WNL


def pending_count() -> dict:
    """Live quotation requests and how many still have no opportunity (counts only)."""
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM src_kent_wnl.quote_request WHERE sync_deleted_at IS NULL")
        live = cur.fetchone()[0]
    with_opportunity = Opportunity.objects.filter(channel_id=CHANNEL).exclude(channel_reference="")
    return {
        "quote_requests": live,
        "with_opportunity": with_opportunity.count(),
        "without_opportunity": max(live - with_opportunity.count(), 0),
    }


def _quote(quote_id: str):
    with connection.cursor() as cur:
        cur.execute(
            "SELECT q.id::text, coalesce(q.name, ''), coalesce(q.phone, ''),"
            " coalesce(nullif(p.name_en, ''), nullif(p.name, ''), '')"
            " FROM src_kent_wnl.quote_request q"
            " LEFT JOIN src_kent_wnl.product p ON p.id = q.product_id"
            " WHERE q.id::text = %s AND q.sync_deleted_at IS NULL",
            [quote_id],
        )
        return cur.fetchone()


def open_quote_opportunity(quote_id: str, *, owner, actor):
    """Open (or return) the opportunity of one quotation request with an explicitly chosen
    owner. Returns (opportunity, created)."""
    row = _quote(str(quote_id))
    if row is None:
        raise DomainError(code="channel_record_unavailable")
    key, name, phone, product = row
    link = ExternalReference.objects.filter(
        system=CHANNEL, reference_type="quote_contact", external_id=key, status=cv.ACTIVE
    ).first()
    is_test = ConfirmedTestRecord.objects.filter(
        channel_id=CHANNEL, entity="quote_request", source_pk=key, status=cv.TEST_MARK_ACTIVE
    ).exists()
    with transaction.atomic():
        return lead_services.open_channel_opportunity(
            channel_code=CHANNEL,
            channel_reference=key,
            owner=owner,
            created_by=actor,
            customer_id=link.customer_id if link else None,
            contact_e164=egyptian_phone(phone) or "",
            contact_name=name,
            interest_summary=product[:200],
            is_test=is_test,
        )
