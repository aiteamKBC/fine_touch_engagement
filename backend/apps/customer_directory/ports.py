"""Customer-directory port (B038 / T025 §7.6).

The e-commerce platform is the customer system of record. The Engagement Center asks a
directory three things, and nothing else:
- identify(phone): who owns this number (read-only; never creates);
- register_lead(...): make sure the caller exists as a customer/lead in the directory;
- qualify(reference, ...): record a staff qualification step (e.g. "wants to order").

References are opaque strings owned by the adapter ("crm:<uuid>" for the interim local CRM).
Engagement Center records store the reference, never the directory's internal data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from apps.core.errors import DomainError

# Registration state of a lead captured by an agent (stored on outcomes and opportunities).
REGISTERED = "registered"  # the directory knows the customer (reference set)
PENDING = "pending"  # the directory was unavailable; the lead waits for registration
NOT_REGISTERED_TEST = "not_registered_test"  # captured on a test call: never registered
REGISTRATION_STATES = (REGISTERED, PENDING, NOT_REGISTERED_TEST)

# Identification outcome shown to the agent.
IDENTIFIED = "identified"
UNIDENTIFIED = "unidentified"
UNAVAILABLE = "unavailable"  # the directory could not be asked (not configured, unreachable)
NOT_CHECKED_TEST = "not_checked_test"  # test call: the real directory is not consulted


class DirectoryUnavailable(DomainError):
    status_code = 503
    code = "customer_directory_unavailable"
    default_message = "The customer directory is not available right now."


@dataclass(frozen=True)
class CallerIdentity:
    """The minimum an agent needs to greet an identified caller. A number match is not proof of
    identity: no contact details, addresses, orders or payments are disclosed."""

    reference: str
    display_name: str
    customer_type: str
    lifecycle_stage: str
    status: str
    preferred_language: str
    # The local CRM customer behind the reference (interim adapter only), for its foreign keys.
    local_customer_id: UUID | None = None


@dataclass(frozen=True)
class LeadRegistration:
    reference: str
    created: bool  # the directory created a new customer/lead for this number
    local_customer_id: UUID | None = None


class CustomerDirectory(Protocol):
    code: str

    def identify(self, phone: str) -> CallerIdentity | None:
        """The caller's identity, or None if the number is unknown. Raises DirectoryUnavailable."""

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
        """The number's existing customer, or a new lead. Retry-safe through the key."""

    def qualify(self, reference: str, *, stage: str, reason: str, actor=None, context=None) -> None:
        """Record a staff qualification step; never a purchase stage. No-op if not applicable."""
