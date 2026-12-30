"""Meta Graph API adapter (Messenger, Instagram messaging and comments, WhatsApp Cloud API,
Lead Ads retrieval). Standard library only (urllib); Graph API version from
FTEC_META_GRAPH_VERSION (default v27.0).

DISABLED BY DEFAULT and NOT VERIFIED against the live API (owner authorisation 2026-12-29 covers
local implementation with mocked events only). It refuses to send unless
FTEC_MESSAGING_LIVE_SENDING is on, the account has sending enabled and its access token is
configured (environment variable FTEC_META_TOKEN_<CREDENTIAL_REF>, read at call time, never
stored or logged). Lead retrieval additionally needs FTEC_META_LEADS_RETRIEVAL_APPROVED.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from urllib.parse import quote

from django.conf import settings

from apps.messaging import vocabulary as v
from apps.messaging.adapters.base import (
    ControlResult,
    LeadFetch,
    MessagingProvider,
    OutboundRequest,
    SendResult,
)

logger = logging.getLogger(__name__)

PROVIDER_CODE = "meta"
GRAPH_HOST = "https://graph.facebook.com"
TIMEOUT_SECONDS = 10
# Meta's Page Inbox app: the documented default target when the CRM releases a thread.
PAGE_INBOX_APP_ID = "263902037430900"
# Graph error codes worth retrying (rate limits, temporary errors).
TRANSIENT_CODES = {"1", "2", "4", "17", "32", "341", "613", "130429", "131000", "131016"}


def token_env_name(credential_ref: str) -> str:
    return f"FTEC_META_TOKEN_{(credential_ref or '').upper()}"


def token_configured(credential_ref: str) -> bool:
    return bool(credential_ref) and bool(os.environ.get(token_env_name(credential_ref)))


def _token(credential_ref: str) -> str:
    return os.environ.get(token_env_name(credential_ref), "") if credential_ref else ""


def graph_url(path: str) -> str:
    version = getattr(settings, "FTEC_META_GRAPH_VERSION", "v27.0") or "v27.0"
    return f"{GRAPH_HOST}/{version}/{path.lstrip('/')}"


def build_send(account, request: OutboundRequest) -> tuple[str, dict]:
    """(url, JSON body) of a send request. Pure apart from the Graph version setting."""
    if request.channel == v.WHATSAPP_CHANNEL:
        body: dict = {"messaging_product": "whatsapp", "recipient_type": "individual"}
        if request.recipient_phone:
            body["to"] = request.recipient_phone.lstrip("+")
        else:  # a WhatsApp username contact: addressed by its business-scoped user ID
            body["recipient"] = request.recipient
        if request.reply_to_provider_id:
            body["context"] = {"message_id": request.reply_to_provider_id}
        if request.mode == v.M_TEMPLATE:
            template: dict = {
                "name": request.template_name,
                "language": {"code": request.template_language},
            }
            if request.template_params:
                template["components"] = [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": str(p)} for p in request.template_params
                        ],
                    }
                ]
            body.update({"type": "template", "template": template})
        else:
            body.update({"type": "text", "text": {"body": request.body, "preview_url": False}})
        return graph_url(f"{account.external_id}/messages"), body
    if request.mode == v.M_COMMENT_REPLY:
        edge = "replies" if request.channel == v.INSTAGRAM_COMMENT else "comments"
        return graph_url(f"{quote(request.recipient)}/{edge}"), {"message": request.body}
    if request.mode == v.M_PRIVATE_REPLY:
        return graph_url(f"{account.external_id}/messages"), {
            "recipient": {"comment_id": request.recipient},
            "message": {"text": request.body},
        }
    body = {"recipient": {"id": request.recipient}, "message": {"text": request.body}}
    if request.mode == v.M_HUMAN_AGENT:
        body.update({"messaging_type": "MESSAGE_TAG", "tag": "HUMAN_AGENT"})
    else:
        body["messaging_type"] = "RESPONSE"
    return graph_url(f"{account.external_id}/messages"), body


def _call(method: str, url: str, token: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 (fixed https host)
    req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read() or b"{}")
        except ValueError:
            payload = {}
        return exc.code, payload
    except urllib.error.URLError, TimeoutError, OSError:
        return 0, {"error": {"code": "network", "message": ""}}


def _error(status: int, payload: dict) -> SendResult:
    error = payload.get("error") or {}
    code = str(error.get("code") or status or "network")
    transient = status == 0 or status >= 500 or code in TRANSIENT_CODES or code == "network"
    # The provider's message may echo user content: only a short title, never logged.
    return SendResult(
        ok=False,
        error_code=f"meta_{code}"[:60],
        error_title=str(error.get("error_user_title") or error.get("type") or "")[:200],
        transient=transient,
    )


class MetaProvider(MessagingProvider):
    code = PROVIDER_CODE

    def can_send(self, account) -> bool:
        return bool(
            getattr(settings, "FTEC_MESSAGING_LIVE_SENDING", False)
            and account.sending_enabled
            and token_configured(account.credential_ref)
        )

    def send(self, account, request: OutboundRequest) -> SendResult:
        if not self.can_send(account):
            return SendResult(ok=False, error_code="sending_unavailable")
        url, body = build_send(account, request)
        status, payload = _call("POST", url, _token(account.credential_ref), body)
        if 200 <= status < 300:
            provider_id = (
                payload.get("message_id")
                or ((payload.get("messages") or [{}])[0].get("id"))
                or payload.get("id")
                or ""
            )
            return SendResult(ok=True, provider_message_id=str(provider_id)[:255])
        logger.warning("Meta send refused (status %s)", status)
        return _error(status, payload)

    def _control(self, account, path: str, body: dict) -> ControlResult:
        if not self.can_send(account):
            return ControlResult(ok=False, error_code="sending_unavailable")
        status, payload = _call("POST", graph_url(path), _token(account.credential_ref), body)
        if 200 <= status < 300 and payload.get("success", True):
            return ControlResult(ok=True)
        return ControlResult(ok=False, error_code=_error(status, payload).error_code)

    def take_thread_control(self, account, scoped_id) -> ControlResult:
        return self._control(
            account, f"{account.external_id}/take_thread_control", {"recipient": {"id": scoped_id}}
        )

    def pass_thread_control(self, account, scoped_id) -> ControlResult:
        return self._control(
            account,
            f"{account.external_id}/pass_thread_control",
            {"recipient": {"id": scoped_id}, "target_app_id": PAGE_INBOX_APP_ID},
        )

    def fetch_lead(self, account, leadgen_id) -> LeadFetch:
        if not getattr(settings, "FTEC_META_LEADS_RETRIEVAL_APPROVED", False):
            return LeadFetch(ok=False, not_approved=True, error_code="retrieval_not_approved")
        if not token_configured(account.credential_ref):
            return LeadFetch(ok=False, error_code="token_not_configured")
        url = graph_url(
            f"{quote(leadgen_id)}?fields=field_data,ad_id,adset_id,campaign_id,form_id,created_time"
        )
        status, payload = _call("GET", url, _token(account.credential_ref))
        if not 200 <= status < 300:
            return LeadFetch(ok=False, error_code=_error(status, payload).error_code)
        return LeadFetch(
            ok=True,
            field_data=list(payload.get("field_data") or []),
            campaign_id=str(payload.get("campaign_id") or ""),
            adset_id=str(payload.get("adset_id") or ""),
            ad_id=str(payload.get("ad_id") or ""),
            form_id=str(payload.get("form_id") or ""),
        )
