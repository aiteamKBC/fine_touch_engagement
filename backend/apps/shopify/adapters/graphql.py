# ruff: noqa: E501  (GraphQL query documents are kept on readable single lines)
"""Shopify GraphQL Admin API adapter (T037 §5.5). Read-only queries only: this module contains no
mutation. Standard library HTTPS (urllib), no new dependency.

- Endpoint: POST https://{shop}.myshopify.com/admin/api/{version}/graphql.json, header
  X-Shopify-Access-Token (shopify.dev, GraphQL Admin API, accessed 2026-12-30).
- Token: client-credentials grant of the store's own Dev Dashboard app (merchant's organisation):
  POST https://{shop}/admin/oauth/access_token (form-encoded) with client_id, client_secret,
  grant_type=client_credentials; answer access_token, scope, expires_in (86399 s). Works only when
  the app and the store belong to the same Shopify organisation (shopify.dev, "Using the client
  credentials grant", verified 2026-12-30). Cached in process memory only, never stored or logged.
- Protected customer data not granted (plan or approval): the field is null with a field-level
  error; the page is kept and the withheld fields are counted on the run.
- Rate limits: cost-based; on THROTTLED the call waits for the bucket and retries (bounded).
- Pagination: first/after cursors, 100 nodes per page.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from apps.shopify import activation
from apps.shopify import vocabulary as v
from apps.shopify.adapters.base import Page, ProviderUnavailable, ShopifyProvider

PROVIDER_CODE = "graphql"
WITHHELD = "__withheld_fields"
TIMEOUT_SECONDS = 20
MAX_THROTTLE_RETRIES = 5
_TOKENS: dict[str, tuple[str, float]] = {}
_LOCK = threading.Lock()

_MONEY = "shopMoney { amount currencyCode }"

QUERIES = {
    "customers": """
query Customers($first: Int!, $after: String, $query: String) {
  customers(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id legacyResourceId firstName lastName state tags createdAt updatedAt
      defaultEmailAddress { emailAddress marketingState }
      defaultPhoneNumber { phoneNumber }
      defaultAddress { id }
      addressesV2(first: 20) { nodes { id name phone address1 address2 city province countryCodeV2 zip } }
    }
  }
}""",
    "products": """
query Products($first: Int!, $after: String, $query: String) {
  products(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id legacyResourceId title handle descriptionHtml productType vendor status tags createdAt updatedAt
      media(first: 50) { nodes { ... on MediaImage { image { url altText } } } }
      variants(first: 100) {
        nodes {
          id legacyResourceId title sku price compareAtPrice position inventoryQuantity
          selectedOptions { name value }
          inventoryItem { legacyResourceId tracked }
        }
      }
    }
  }
}""",
    "orders": f"""
query Orders($first: Int!, $after: String, $query: String) {{
  orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {{
    pageInfo {{ hasNextPage endCursor }}
    nodes {{
      id legacyResourceId name email phone createdAt updatedAt processedAt cancelledAt cancelReason
      closedAt test sourceName note displayFinancialStatus displayFulfillmentStatus
      paymentGatewayNames currencyCode presentmentCurrencyCode
      customer {{ legacyResourceId firstName lastName }}
      subtotalPriceSet {{ {_MONEY} }} totalPriceSet {{ {_MONEY} }}
      currentTotalPriceSet {{ {_MONEY} }} totalDiscountsSet {{ {_MONEY} }}
      totalShippingPriceSet {{ {_MONEY} }} totalTaxSet {{ {_MONEY} }}
      shippingAddress {{ name phone address1 address2 city province countryCodeV2 }}
      customerJourneySummary {{ ready lastVisit {{ landingPage referrerUrl utmParameters {{ source medium campaign }} }} }}
      lineItems(first: 100) {{
        nodes {{
          id quantity title variantTitle sku
          product {{ legacyResourceId }} variant {{ legacyResourceId }}
          originalUnitPriceSet {{ {_MONEY} }} totalDiscountSet {{ {_MONEY} }}
        }}
      }}
      transactions(first: 50) {{
        id kind status gateway manualPaymentGateway test processedAt createdAt
        amountSet {{ {_MONEY} }} parentTransaction {{ id }}
      }}
      refunds(first: 20) {{ id note createdAt }}
      fulfillments(first: 20) {{ id status displayStatus createdAt updatedAt trackingInfo(first: 1) {{ company number }} }}
    }}
  }}
}}""",
    "abandoned_checkouts": f"""
query Checkouts($first: Int!, $after: String, $query: String) {{
  abandonedCheckouts(first: $first, after: $after, query: $query) {{
    pageInfo {{ hasNextPage endCursor }}
    nodes {{
      id createdAt updatedAt completedAt abandonedCheckoutUrl
      customer {{ legacyResourceId firstName lastName }}
      totalPriceSet {{ {_MONEY} }}
      lineItems(first: 50) {{ nodes {{ title quantity originalUnitPriceSet {{ {_MONEY} }} }} }}
    }}
  }}
}}""",
}
SHOP_QUERY = "query { shop { name currencyCode } }"
ROOTS = {
    "customers": "customers",
    "products": "products",
    "orders": "orders",
    "abandoned_checkouts": "abandonedCheckouts",
}


def credential(credential_ref: str, name: str) -> str:
    return (os.environ.get(f"FTEC_SHOPIFY_{name}_{credential_ref}") or "").strip()


def credentials_configured(credential_ref: str) -> bool:
    return bool(
        credential(credential_ref, "CLIENT_ID") and credential(credential_ref, "CLIENT_SECRET")
    )


def _post(url: str, body: dict, headers: dict, *, form: bool = False) -> dict:
    if form:  # OAuth token requests are form-encoded (RFC 6749 §4.4)
        payload = urllib.parse.urlencode(body).encode("utf-8")
        content_type = "application/x-www-form-urlencoded"
    else:
        payload = json.dumps(body).encode("utf-8")
        content_type = "application/json"
    request = urllib.request.Request(  # noqa: S310  (https URL built from a validated domain)
        url,
        data=payload,
        headers={"Content-Type": content_type, "Accept": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ProviderUnavailable(f"http_{exc.code}") from None
    except urllib.error.URLError, TimeoutError, ValueError:
        raise ProviderUnavailable("connection_failed") from None


class GraphqlProvider(ShopifyProvider):
    code = PROVIDER_CODE

    def _token(self, store) -> str:
        with _LOCK:
            cached = _TOKENS.get(store.shop_domain)
            if cached and cached[1] > time.monotonic() + 300:
                return cached[0]
        client_id = credential(store.credential_ref, "CLIENT_ID")
        secret = credential(store.credential_ref, "CLIENT_SECRET")
        if not client_id or not secret:
            raise ProviderUnavailable("credentials_missing")
        if not v.SHOP_DOMAIN_RE.match(store.shop_domain):
            raise ProviderUnavailable("invalid_domain")
        data = _post(
            f"https://{store.shop_domain}/admin/oauth/access_token",
            {"client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"},
            {},
            form=True,
        )
        token = data.get("access_token")
        if not token:
            raise ProviderUnavailable("token_refused")
        lifetime = float(data.get("expires_in") or 86_400)
        with _LOCK:
            _TOKENS[store.shop_domain] = (token, time.monotonic() + lifetime)
        return token

    def _graphql(self, store, query: str, variables: dict) -> dict:
        url = f"https://{store.shop_domain}/admin/api/{activation.api_version()}/graphql.json"
        for _attempt in range(MAX_THROTTLE_RETRIES):
            data = _post(
                url,
                {"query": query, "variables": variables},
                {"X-Shopify-Access-Token": self._token(store)},
            )
            errors = data.get("errors") or []
            if any((e.get("extensions") or {}).get("code") == "THROTTLED" for e in errors):
                status = ((data.get("extensions") or {}).get("cost") or {}).get(
                    "throttleStatus"
                ) or {}
                rate = float(status.get("restoreRate") or 50) or 50.0
                time.sleep(min(10.0, 1000.0 / rate))
                continue
            result = data.get("data")
            if errors and (result is None or any(not e.get("path") for e in errors)):
                raise ProviderUnavailable("query_refused")
            # Field-level errors only (the field comes back null): typically protected customer
            # data not granted to the app or not included in the store's plan. The page is kept
            # (amounts and statuses still synchronise) and the withheld fields are counted.
            return {**(result or {}), WITHHELD: len(errors)}
        raise ProviderUnavailable("throttled")

    def fetch_page(self, store, resource, *, since, cursor):
        query = QUERIES.get(resource)
        if query is None:
            raise ProviderUnavailable("unknown_resource")
        search = f"updated_at:>='{since.isoformat()}'" if since else None
        data = self._graphql(store, query, {"first": v.PAGE_SIZE, "after": cursor, "query": search})
        connection = data.get(ROOTS[resource]) or {}
        info = connection.get("pageInfo") or {}
        return Page(
            connection.get("nodes") or [],
            info.get("endCursor") if info.get("hasNextPage") else None,
            data.get(WITHHELD, 0),
        )

    def check_connection(self, store):
        try:
            self._graphql(store, SHOP_QUERY, {})
        except ProviderUnavailable as exc:
            return exc.code
        return None
