# ruff: noqa: E501 (bilingual reply texts)
"""Assistant port (B048 / T036): summaries, classification and suggested replies.

No external AI service is called. Engines:
- `disabled` (default): every request is refused with 409 `ai_unavailable`.
- `simulated` (test environment only; refused elsewhere, development included):
  deterministic, offline.
Results are stored as `AiSuggestion` and never sent automatically: the employee inserts a
suggestion into the composer, edits it and sends it.
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from apps.core.errors import Conflict, DomainError
from apps.messaging import vocabulary as v


class AiUnavailable(Conflict):
    code = "ai_unavailable"
    default_message = "The assistant is not available."


INTENT_KEYWORDS = (
    ("price", ("price", "cost", "how much", "سعر", "بكام", "كام", "تكلفة")),
    ("availability", ("available", "in stock", "stock", "متاح", "متوفر", "موجود")),
    ("order_status", ("order", "delivery", "shipping", "طلب", "طلبي", "توصيل", "شحن")),
    (
        "complaint",
        ("broken", "damaged", "complaint", "refund", "late", "شكوى", "مكسور", "تالف", "متأخر"),
    ),
)
NEGATIVE = ("bad", "angry", "terrible", "late", "broken", "سيء", "زعلان", "وحش", "متأخر", "مكسور")
POSITIVE = ("thanks", "thank you", "great", "perfect", "شكرا", "ممتاز", "جميل", "تمام")

REPLIES = {
    "price": {
        "en": "Thank you for your interest. Could you tell us which product and size you need so we can confirm the price?",
        "ar": "شكراً لاهتمامك. من فضلك أخبرنا بالمنتج والمقاس المطلوب لنؤكد لك السعر.",
    },
    "availability": {
        "en": "Thank you for reaching out. We will check the availability for you right away.",
        "ar": "شكراً لتواصلك. سنتحقق من التوفر ونرد عليك فوراً.",
    },
    "order_status": {
        "en": "Thank you. Please share your order number and we will update you on its status.",
        "ar": "شكراً لك. من فضلك أرسل رقم الطلب وسنوافيك بحالته.",
    },
    "complaint": {
        "en": "We are sorry for the inconvenience. Please share the details and we will resolve it as soon as possible.",
        "ar": "نعتذر عن الإزعاج. من فضلك أرسل التفاصيل وسنعمل على حلها في أسرع وقت.",
    },
    "other": {
        "en": "Thank you for contacting us. How can we help you today?",
        "ar": "شكراً لتواصلك معنا. كيف يمكننا مساعدتك اليوم؟",
    },
}


def classify(text: str) -> dict:
    lowered = (text or "").lower()
    intent = "other"
    for name, words in INTENT_KEYWORDS:
        if any(word in lowered for word in words):
            intent = name
            break
    if any(word in lowered for word in NEGATIVE):
        sentiment = "neg"
    elif any(word in lowered for word in POSITIVE):
        sentiment = "pos"
    else:
        sentiment = "neu"
    return {"intent": intent, "sentiment": sentiment}


class DisabledEngine:
    code = "disabled"
    available = False

    def run(self, kind: str, messages: list[dict]) -> dict:
        raise AiUnavailable()


class SimulatedEngine:
    """Deterministic: `messages` are dicts with direction and body, oldest first."""

    code = "simulated"
    available = True

    def run(self, kind: str, messages: list[dict]) -> dict:
        inbound = [m for m in messages if m.get("direction") == v.INBOUND]
        outbound = [m for m in messages if m.get("direction") == v.OUTBOUND]
        last_customer = next((m.get("body") or "" for m in reversed(inbound) if m.get("body")), "")
        if kind == "summary":
            return {
                "inbound_count": len(inbound),
                "outbound_count": len(outbound),
                "last_customer_message": last_customer[:200],
            }
        result = classify(last_customer)
        if kind == "classification":
            return result
        return {"intent": result["intent"], **REPLIES[result["intent"]]}


def get_engine():
    code = getattr(settings, "FTEC_MESSAGING_AI_ENGINE", "disabled") or "disabled"
    if code == "disabled":
        return DisabledEngine()
    if code == "simulated":
        if getattr(settings, "FTEC_ENVIRONMENT", "") != "test":
            raise ImproperlyConfigured(
                "The simulated assistant is used only in the test environment."
            )
        return SimulatedEngine()
    raise ImproperlyConfigured(f"Unknown assistant engine {code!r}.")


def engine_available() -> bool:
    try:
        return get_engine().available
    except ImproperlyConfigured:
        return False


def request_suggestion(actor, conversation, kind: str, *, context=None):
    """Run the engine on the conversation's recent messages and store the result."""
    from apps.audit import services as audit
    from apps.messaging.models import AiSuggestion, Message

    if kind not in v.AI_KINDS:
        raise DomainError(code="invalid_value", fields={"kind": ["invalid_choice"]})
    try:
        engine = get_engine()
    except ImproperlyConfigured as exc:
        raise AiUnavailable() from exc
    if not engine.available:
        raise AiUnavailable()
    recent = list(
        Message.objects.filter(conversation=conversation)
        .order_by("-occurred_at", "-id")
        .values("direction", "body")[:30]
    )
    content = engine.run(kind, list(reversed(recent)))
    suggestion = AiSuggestion.objects.create(
        conversation=conversation,
        kind=kind,
        engine=engine.code,
        content=content,
        requested_by=actor,
        created_at=timezone.now(),
    )
    audit.record(
        "messaging.ai_requested",
        actor=actor,
        target=conversation,
        context=context,
        metadata={"kind": kind, "engine": engine.code, "suggestion_id": str(suggestion.pk)},
    )
    return suggestion
