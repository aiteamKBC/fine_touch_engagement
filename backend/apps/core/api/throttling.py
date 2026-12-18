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


class AccountScopedRateThrottle(ClientIpScopedRateThrottle):
    """Sign-in attempts per account and client address (owner decision 2026-12-18, shared office
    network). The account is the normalised e-mail of the request, hashed; requests without one
    are limited per address only. Scope `auth_account`."""

    scope_attr = "account_throttle_scope"

    def get_cache_key(self, request, view):
        import hashlib

        email = ""
        try:
            email = str(request.data.get("email") or "").strip().lower()
        except AttributeError:
            email = ""
        ident = self.get_ident(request)
        if email:
            ident += ":" + hashlib.sha256(email.encode()).hexdigest()[:32]
        return self.cache_format % {"scope": self.scope, "ident": ident}
