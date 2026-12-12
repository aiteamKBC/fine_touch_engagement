"""Rate limiting keyed on the trusted client IP (review finding B1, fixed 2026-12-12).

DRF's default identification trusts the whole X-Forwarded-For header when NUM_PROXIES is unset,
so a client could send a new value on every request and never be throttled. Here the client is
identified by `apps.core.request_context.client_ip`, the same rule the audit log uses.
"""

from rest_framework.throttling import ScopedRateThrottle

from apps.core.request_context import client_ip


class ClientIpScopedRateThrottle(ScopedRateThrottle):
    def get_ident(self, request):
        return client_ip(request.META) or "unknown"
