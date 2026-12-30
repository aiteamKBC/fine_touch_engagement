"""Media handling (T033): storage is disabled (T012 pending). Metadata only (MIME type, provider
media ID, caption, size) is kept; files are never downloaded. Instagram story media must never be
stored (platform rule), whatever the storage setting."""

from apps.messaging import vocabulary as v


def storage_enabled() -> bool:
    return False  # FTEC_MESSAGING_MEDIA_STORAGE has the single value "disabled"


def media_state_for(kind: str, has_media: bool) -> str:
    if kind == v.K_STORY_MENTION:
        return v.MEDIA_NOT_STORED_POLICY
    if not has_media and kind not in v.MEDIA_KINDS:
        return v.MEDIA_NONE
    return v.MEDIA_PENDING if storage_enabled() else v.MEDIA_NOT_STORED
