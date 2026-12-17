"""Speech-to-text and summary engine boundary (T026; T013; processor pending B026).

No engine is approved, so the only adapter is `disabled`, which refuses work. An approved
engine (self-hosted model or an external service with a data-processing agreement and an
approved processing location) implements `TranscriptionEngine`/`SummaryEngine` and is added to
the registry. No audio or transcript ever leaves the application through this module until then.
"""

from __future__ import annotations

from typing import BinaryIO, Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.core.errors import Conflict


class ProcessingUnavailable(Conflict):
    code = "processing_unavailable"
    default_message = "Transcription and summaries are not enabled."


class TranscriptionEngine(Protocol):
    code: str
    enabled: bool

    def transcribe(self, audio: BinaryIO, *, content_type: str, language: str) -> list[dict]:
        """Segments [{"start": s, "end": s, "speaker": "agent"|"customer"|"", "text": ...}]."""


class SummaryEngine(Protocol):
    code: str
    enabled: bool

    def summarise(self, segments: list[dict], *, language: str) -> dict:
        """{"summary", "key_points", "customer_intent", "sentiment", "follow_up_actions",
        "topics"} — see `normalise_summary`."""


class DisabledEngine:
    code = "disabled"
    enabled = False

    def transcribe(self, audio, *, content_type: str, language: str) -> list[dict]:
        raise ProcessingUnavailable()

    def summarise(self, segments, *, language: str) -> dict:
        raise ProcessingUnavailable()


# Approved engines are registered here by code. Until B026 decides a processor, none is.
TRANSCRIPTION_ENGINES: dict[str, type] = {"disabled": DisabledEngine}
SUMMARY_ENGINES: dict[str, type] = {"disabled": DisabledEngine}


def _engine(registry: dict[str, type], setting: str):
    code = getattr(settings, setting, "disabled")
    adapter = registry.get(code)
    if adapter is None:
        raise ImproperlyConfigured(f"{setting}={code!r} is not an approved engine.")
    return adapter()


def transcription_engine() -> TranscriptionEngine:
    return _engine(TRANSCRIPTION_ENGINES, "TRANSCRIPTION_ENGINE")


def summary_engine() -> SummaryEngine:
    return _engine(SUMMARY_ENGINES, "SUMMARY_ENGINE")


# --- Result validation --------------------------------------------------------------------------
# Every engine result is normalised before it is stored, so the UI and later analysis can rely on
# one shape whatever engine produced it, and oversized or malformed output is refused.


class InvalidEngineResult(Exception):
    code = "invalid_engine_result"


SPEAKERS = ("agent", "customer", "")
SENTIMENTS = ("positive", "neutral", "negative", "mixed", "")
MAX_SEGMENTS = 5000
MAX_SEGMENT_TEXT = 2000
MAX_SUMMARY_TEXT = 4000
MAX_LIST_ITEMS = 20
MAX_ITEM_TEXT = 300


def _number(value) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise InvalidEngineResult()
    return round(float(value), 2)


def _text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidEngineResult()
    return value.strip()[:limit]


def _texts(value) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidEngineResult()
    items = [_text(item, MAX_ITEM_TEXT) for item in value[:MAX_LIST_ITEMS]]
    return [item for item in items if item]


def normalise_segments(segments) -> list[dict]:
    """[{"start", "end", "speaker": agent|customer|"", "text"}], in time order."""
    if not isinstance(segments, list) or len(segments) > MAX_SEGMENTS:
        raise InvalidEngineResult()
    result = []
    for segment in segments:
        if not isinstance(segment, dict):
            raise InvalidEngineResult()
        start, end = _number(segment.get("start")), _number(segment.get("end"))
        speaker = segment.get("speaker") or ""
        if end < start or speaker not in SPEAKERS:
            raise InvalidEngineResult()
        text = _text(segment.get("text"), MAX_SEGMENT_TEXT)
        if text:
            result.append({"start": start, "end": end, "speaker": speaker, "text": text})
    result.sort(key=lambda s: (s["start"], s["end"]))
    return result


def normalise_summary(summary) -> dict:
    """Conversation summary and analysis in one shape:
    {"summary", "key_points", "customer_intent", "sentiment", "follow_up_actions", "topics"}."""
    if not isinstance(summary, dict):
        raise InvalidEngineResult()
    sentiment = summary.get("sentiment") or ""
    if sentiment not in SENTIMENTS:
        raise InvalidEngineResult()
    text = _text(summary.get("summary"), MAX_SUMMARY_TEXT)
    if not text:
        raise InvalidEngineResult()
    return {
        "summary": text,
        "key_points": _texts(summary.get("key_points")),
        "customer_intent": _text(summary.get("customer_intent"), MAX_ITEM_TEXT),
        "sentiment": sentiment,
        "follow_up_actions": _texts(summary.get("follow_up_actions")),
        "topics": _texts(summary.get("topics")),
    }
