"""Request metadata used for audit records and rate limiting (B015, T014, T018).

Client IP (review finding B1, fixed 2026-12-12): one rule for the audit log and the throttles.
- `FTEC_TRUSTED_PROXY_COUNT` = 0 (default, and the local preview): X-Forwarded-For is ignored
  and REMOTE_ADDR is the client. A client cannot choose its own address.
- `FTEC_TRUSTED_PROXY_COUNT` = N on the server: the N-th address from the right of
  X-Forwarded-For is the client (the address the outermost trusted proxy saw). The reverse
  proxy must append to the header (nginx `$proxy_add_x_forwarded_for`). Entries further left
  are client-controlled and never used. An invalid or missing entry falls back to REMOTE_ADDR.
"""

import ipaddress
import re
import uuid
from dataclasses import dataclass

from django.conf import settings

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(meta, trusted_proxies: int | None = None) -> str | None:
    """The client's IP address under the trusted-proxy rule above."""
    if trusted_proxies is None:
        trusted_proxies = getattr(settings, "FTEC_TRUSTED_PROXY_COUNT", 0)
    remote = _valid_ip(meta.get("REMOTE_ADDR") or "")
    if trusted_proxies <= 0:
        return remote
    hops = [hop for hop in (meta.get("HTTP_X_FORWARDED_FOR") or "").split(",") if hop.strip()]
    if len(hops) < trusted_proxies:
        return remote
    return _valid_ip(hops[-trusted_proxies]) or remote


@dataclass(frozen=True)
class RequestContext:
    ip_address: str | None = None
    user_agent: str = ""
    request_id: str = ""

    @classmethod
    def from_request(cls, request) -> RequestContext:
        if request is None:
            return cls()
        meta = getattr(request, "META", {})
        return cls(
            ip_address=client_ip(meta),
            user_agent=(meta.get("HTTP_USER_AGENT") or "")[:255],
            request_id=getattr(request, "request_id", ""),
        )


SYSTEM_CONTEXT = RequestContext(request_id="system")


class RequestIdMiddleware:
    """Assign every request an id (reused from a well-formed X-Request-ID header)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.META.get("HTTP_X_REQUEST_ID", "")
        request.request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response
