"""Customer-directory use cases for other modules (B038 / T025 §7.6).

Calls through the test telephony adapter are never written to any customer directory (no
fictional customers in a shared system of record); their identification is not checked against
the real directory either. Every other call uses the configured adapter.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.customer_directory import ports
from apps.customer_directory.adapters import LocalCrmDirectory, UnconfiguredDirectory
from apps.customer_directory.ports import (
    CallerIdentity,
    CustomerDirectory,
    DirectoryUnavailable,
    LeadRegistration,
)

logger = logging.getLogger(__name__)

ADAPTERS = {"local_crm": LocalCrmDirectory, "none": UnconfiguredDirectory}


@cache
def get_directory() -> CustomerDirectory:
    code = getattr(settings, "CUSTOMER_DIRECTORY", "local_crm")
    adapter = ADAPTERS.get(code)
    if adapter is None:
        raise ImproperlyConfigured(f"Customer directory {code!r} has no adapter.")
    return adapter()


@dataclass(frozen=True)
class Identification:
    state: str  # ports.IDENTIFIED | UNIDENTIFIED | UNAVAILABLE | NOT_CHECKED_TEST
    identity: CallerIdentity | None = None


def identify_caller(phone: str, *, test_call: bool) -> Identification:
    if test_call:
        return Identification(ports.NOT_CHECKED_TEST)
    if not phone:
        return Identification(ports.UNIDENTIFIED)
    try:
        identity = get_directory().identify(phone)
    except DirectoryUnavailable:
        return Identification(ports.UNAVAILABLE)
    if identity is None:
        return Identification(ports.UNIDENTIFIED)
    return Identification(ports.IDENTIFIED, identity)


@dataclass(frozen=True)
class Registration:
    state: str  # ports.REGISTERED | PENDING | NOT_REGISTERED_TEST
    lead: LeadRegistration | None = None


def register_lead(
    *,
    phone: str,
    full_name: str,
    preferred_language: str,
    idempotency_key: str,
    source_reference: str,
    test_call: bool,
    actor=None,
    context=None,
) -> Registration:
    """Register the caller in the directory. An unavailable directory never loses the lead:
    the caller keeps the opportunity with registration pending."""
    if test_call:
        return Registration(ports.NOT_REGISTERED_TEST)
    try:
        lead = get_directory().register_lead(
            phone=phone,
            full_name=full_name,
            preferred_language=preferred_language,
            idempotency_key=idempotency_key,
            source_reference=source_reference,
            actor=actor,
            context=context,
        )
    except DirectoryUnavailable:
        logger.warning("Customer directory unavailable: lead kept with registration pending")
        return Registration(ports.PENDING)
    return Registration(ports.REGISTERED, lead)


def qualify(reference: str, *, stage: str, reason: str, actor=None, context=None) -> None:
    """Best effort: a qualification that cannot reach the directory is not an error for the
    agent (the opportunity already records the business result)."""
    if not reference:
        return
    try:
        get_directory().qualify(reference, stage=stage, reason=reason, actor=actor, context=context)
    except DirectoryUnavailable:
        logger.warning("Customer directory unavailable: qualification not recorded")


def directory_code() -> str:
    return get_directory().code
