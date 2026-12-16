"""Customer-directory adapters (B038 / T025 §7.6).

- LocalCrmDirectory: the interim adapter over the existing `crm` schema (B035/B036 rules:
  one customer per normalised phone number; existing customers are never changed).
- UnconfiguredDirectory: no directory is configured; identification reports "unavailable" and
  lead registration stays pending.
The e-commerce adapter is added when its integration contract exists.
"""

from __future__ import annotations

from uuid import UUID

from apps.crm import selectors as crm_selectors
from apps.crm import services as crm_services
from apps.crm import vocabulary as crm_v
from apps.customer_directory.ports import (
    CallerIdentity,
    DirectoryUnavailable,
    LeadRegistration,
)

LOCAL_PREFIX = "crm:"


def local_reference(customer_id: UUID) -> str:
    return f"{LOCAL_PREFIX}{customer_id}"


def local_customer_id(reference: str) -> UUID | None:
    if not reference.startswith(LOCAL_PREFIX):
        return None
    try:
        return UUID(reference[len(LOCAL_PREFIX) :])
    except ValueError:
        return None


class LocalCrmDirectory:
    code = "local_crm"

    def identify(self, phone: str) -> CallerIdentity | None:
        caller = crm_selectors.identify_caller(phone)
        if caller is None:
            return None
        return CallerIdentity(
            reference=local_reference(caller.customer_id),
            display_name=caller.display_name,
            customer_type=caller.customer_type,
            lifecycle_stage=caller.lifecycle_stage,
            status=caller.status,
            preferred_language=caller.preferred_language,
            local_customer_id=caller.customer_id,
        )

    def register_lead(
        self,
        *,
        phone: str,
        full_name: str,
        preferred_language: str,
        idempotency_key: str,
        source_reference: str,
        actor=None,
        context=None,
    ) -> LeadRegistration:
        resolution = crm_services.resolve_customer_by_phone(
            phone=phone,
            full_name=full_name,
            preferred_language=preferred_language,
            idempotency_key=idempotency_key,
            source_reference=source_reference,
            actor=actor,
            context=context,
        )
        return LeadRegistration(
            reference=local_reference(resolution.customer_id),
            created=resolution.created,
            local_customer_id=resolution.customer_id,
        )

    def qualify(self, reference: str, *, stage: str, reason: str, actor=None, context=None) -> None:
        customer_id = local_customer_id(reference)
        if customer_id is None or crm_selectors.customer_status(customer_id) != crm_v.ACTIVE:
            return  # archived or merged customers are not requalified
        crm_services.advance_lifecycle_stage(
            customer_id, to_stage=stage, reason=reason, actor=actor, context=context
        )


class UnconfiguredDirectory:
    code = "none"

    def identify(self, phone: str) -> CallerIdentity | None:
        raise DirectoryUnavailable()

    def register_lead(self, **kwargs) -> LeadRegistration:
        raise DirectoryUnavailable()

    def qualify(self, reference: str, **kwargs) -> None:
        raise DirectoryUnavailable()
