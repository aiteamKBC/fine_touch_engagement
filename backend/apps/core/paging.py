"""Page-number paging for operational lists (2026-12-18): `page` (from 1) and `page_size`
(1–100, default 25). Responses add `count`, `page` and `page_size` next to their rows."""

from __future__ import annotations

from rest_framework import serializers

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100


class PageQuery(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=MAX_PAGE_SIZE, default=DEFAULT_PAGE_SIZE
    )


def window(page: int, page_size: int) -> tuple[int, int]:
    """(offset, limit) of a page."""
    size = max(1, min(int(page_size or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    return (max(1, int(page or 1)) - 1) * size, size


def info(count: int, page: int, page_size: int) -> dict:
    offset, size = window(page, page_size)
    return {"count": count, "page": offset // size + 1, "page_size": size}
