# Shopify setup and activation requirements (B049 / T037)

**Status: prepared 2026-12-30; prerequisites verified against the official Shopify documentation on 2026-12-30 (§8). Nothing is connected.** Every Shopify switch ships off. No real store has been contacted and no credential exists. This document lists exactly what the owner, the store owner and the system administrator must provide before a store can be connected. Each step needs separate owner authorisation (B049 §8b SH-1).

Source documentation: shopify.dev and help.shopify.com, read on 2026-12-30 (pages and quotations in §8). Shopify changes its platform quarterly: re-check §8 at activation if more than three months have passed.

## 1. Switches and their defaults

| Setting | Default | Effect |
|---|---|---|
| `FTEC_SHOPIFY_PROVIDER` | `disabled` | `graphql` = the real GraphQL Admin API adapter (refused without the activation approval). `simulated` is refused outside the test environment |
| `FTEC_SHOPIFY_ACTIVATION_APPROVAL` | empty | The owner's written approval reference (date and source). Without it, no store can be activated, no webhook is accepted and no synchronisation runs. The checks warn at start-up (`shopify.W001`/`W002`) and refuse an inconsistent setup (`shopify.E001`) |
| `FTEC_SHOPIFY_WEBHOOKS_ENABLED` | false | Global webhook switch. While off, `POST /api/v1/shopify/webhooks/` answers 404 |
| `FTEC_SHOPIFY_SYNC_ENABLED` | false | Global import and reconciliation switch |
| `FTEC_SHOPIFY_API_VERSION` | `2026-10` | GraphQL Admin API version. 2026-10 is the latest stable version (released 2026-10-01, supported until 2027-10-16); 2027-01 is a release candidate due 2027-01-01. Review every quarter |
| `FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS` | 0 (kept) | Days before processed webhook payloads are blanked (decided under B025, SH-3) |
| `FTEC_SHOPIFY_WEBHOOK_RATE` | `1200/min` | Webhook endpoint throttle |

Each store also has its own switches in the administration screen: status (`disabled`/`active`/`paused`), webhooks and synchronisation. Turning any of them on needs the activation approval; turning them off never does.

## 2. Per-store credentials and app model (server environment only)

The store record holds only a **credential reference**, for example `CAIRO`. Secrets are never entered in the interface, stored in the database or logged. Set them as environment variables on the server (never in Git):

| Variable | Content |
|---|---|
| `FTEC_SHOPIFY_CLIENT_ID_<REF>` | Client ID of the store's app |
| `FTEC_SHOPIFY_CLIENT_SECRET_<REF>` | Client secret. Used for the access-token request and to verify webhook signatures |
| `FTEC_SHOPIFY_CLIENT_SECRET_PREVIOUS_<REF>` | Optional, during a secret rotation only: webhooks signed with the previous secret are still accepted. Remove it once the rotation is complete |

**App model (verified 2026-12-30).**
- Since 2026-01-01, new custom apps can no longer be created in the Shopify admin; they are built in the **Dev Dashboard** and installed on the store. Existing admin-created apps keep working but cannot use the app configuration file.
- Each store's app is created in the Dev Dashboard **under the same Shopify organisation as the store** (the Fine Touch merchant organisation). The Engagement Center is not a public app and is not listed in the App Store.
- **Access token: client-credentials grant.** `POST https://{shop}.myshopify.com/admin/oauth/access_token`, form-encoded, with `client_id`, `client_secret` and `grant_type=client_credentials` (no `scope` parameter: the token carries the scopes granted on the store). The answer contains `access_token`, `scope` and `expires_in` (always 86399, 24 hours). Requests send the token in `X-Shopify-Access-Token`. The token is kept in process memory only and renewed before expiry.
- **Restriction:** the grant works **only when the app and the store belong to the same Shopify organisation**. Owning or installing a store does not make it part of the organisation. A store outside the organisation would need the authorisation-code or token-exchange flow, which is not built (B049 SH-10).

## 3. Access scopes (read only)

| Scope | Why |
|---|---|
| `read_customers` | Customers and addresses |
| `read_customer_merge` | Needed for the `customers/merge` webhook (added 2026-12-30 after the documentation check) |
| `read_products` | Products, variants and images |
| `read_inventory` | Inventory levels |
| `read_locations` | Inventory locations |
| `read_orders` | Orders, transactions, refunds and fulfilments (orders of the last 60 days only); also abandoned checkouts, the `checkouts/*` webhooks and the order's customer journey (UTM) |
| `read_all_orders` | Orders older than 60 days, declared together with `read_orders`. A Dev Dashboard app under a **merchant** organisation needs **no Shopify approval** for it (apps under a Partner organisation request it under Settings → Access requests). How far back to import is decided under SH-4 |

Abandoned checkouts: the `abandonedCheckouts` query needs `read_orders`; Shopify also notes that the user must have the `manage_abandoned_checkouts` permission (for a client-credentials app this is the app's access, not a staff login). **From 2027-01-01 for custom apps**, the recovery link (`abandonedCheckoutUrl`, and `abandoned_checkout_url` in the checkout webhooks) is returned only when the app has all four protected customer fields (name, email, phone, address). Without them the link stays empty; the checkout itself is still recorded.

No `write_*` scope is requested. The adapter contains no mutation (the integration is inbound only). Webhook topics need only their matching read scopes.

## 4. Protected customer data

Names, emails, phone numbers and addresses are **protected customer data** (verified 2026-12-30).
- **Level 1** is customer data without name, address, phone and email; **Level 2** adds those fields, each requested separately in the Dev Dashboard. Request **all four** (name, email, phone, address) and complete Shopify's data-protection questions.
- **Plan restriction:** custom apps get Level 2 data **only on stores on the Grow plan or higher**. On the Basic plan, or after a downgrade to it, access is lost.
- **When not granted**, each protected field comes back `null` with a field-level error (for example "This app is not approved to use the phoneNumber field"), and webhook payloads are redacted the same way. The Engagement Center keeps the rest of the page (orders, amounts and statuses still synchronise) and counts the withheld fields on the run, but **identity matching by phone cannot work**, so a store must not be activated without them (SH-2).
- Before real personal data is received, the owner must settle B016 (hosting and cross-border processing) and B025 (retention) for Shopify data (SH-3).

## 5. Webhooks

- **Address:** `https://<production host>/api/v1/shopify/webhooks/` (HTTPS, public, behind the existing reverse proxy).
- **Format:** JSON. API version: as `FTEC_SHOPIFY_API_VERSION`.
- **Signature:** `X-Shopify-Hmac-Sha256` is the base64 HMAC-SHA256 of the raw body with the app's client secret, compared in constant time.
- **Store:** identified by `X-Shopify-Shop-Domain`.
- **Deduplication:** by `X-Shopify-Webhook-Id`, as Shopify recommends for individual deliveries (`X-Shopify-Event-Id` only groups deliveries of the same merchant action).
- **Response and retries:** Shopify allows one second to connect and five seconds for the whole request, and retries a failed delivery **8 times over 4 hours**. The endpoint answers at once and processes in the background (Celery). Failed processing retries after 1, 5, 15, 60 and 240 minutes, and failed events can be reprocessed from the screen. The hourly reconciliation recovers anything Shopify stopped retrying.
- **Subscriptions:** declare them as **app-specific subscriptions in the app configuration** (`shopify.app.toml`, Dev Dashboard / Shopify CLI). Shopify does not delete those after repeated failures (it does delete shop-specific subscriptions created through the Admin API). Declaring them needs only the read scopes of §3, no write scope. Admin-created legacy apps cannot use the configuration file.

Topics to subscribe to (all present and not deprecated in the 2026-10 `WebhookSubscriptionTopic` enum, verified 2026-12-30):
`customers/create`, `customers/update`, `customers/enable`, `customers/disable`, `customers/delete`, `customers/merge` (needs `read_customer_merge`), `products/create`, `products/update`, `products/delete`, `inventory_levels/update`, `inventory_levels/connect`, `inventory_levels/disconnect`, `orders/create`, `orders/updated`, `orders/paid`, `orders/cancelled`, `orders/fulfilled`, `orders/partially_fulfilled`, `orders/edited`, `orders/delete`, `order_transactions/create`, `refunds/create`, `fulfillments/create`, `fulfillments/update`, `checkouts/create`, `checkouts/update`, `checkouts/delete`, `app/uninstalled`, `shop/update`.

**Privacy webhooks** (configured in the app settings, same address): `customers/data_request`, `customers/redact`, `shop/redact`. Shopify makes them mandatory for App Store apps and does not state the rule for custom apps; they are configured anyway. Each must be acknowledged with a 2xx status (401 for an invalid signature) and **completed within 30 days**; `shop/redact` arrives 48 hours after the app is uninstalled. A redaction blanks the person's details at once (and the identity baselines of the redacted records). A data request is recorded for a Super Admin to answer within the 30 days.

The Engagement Center never creates or changes subscriptions, because it holds no write access.

## 6. Activation steps (each needs the owner's approval)

1. The owner decides SH-1 to SH-3 and SH-10 (activation, plan and protected data, B016/B025, stores in the Fine Touch organisation) and records the approval reference.
2. The owner approves the **five** migrations, which are applied in production through the guarded procedure (ENVIRONMENTS §4), in this order: `crm.0011`, `shopify.0001`, `shopify.0002`, `shopify.0003`, `unified.0007` (Django orders them from their dependencies). Nothing is visible until a store is activated.
3. In the Fine Touch organisation, the store owner creates the Dev Dashboard app with the scopes of §3, requests the four Level 2 protected fields (store on Grow or higher), declares the webhook subscriptions of §5 and the privacy webhooks in the app configuration, installs the app on the store, then gives the client ID and secret to the system administrator through a secure channel.
4. The system administrator sets `FTEC_SHOPIFY_CLIENT_ID_<REF>` and `FTEC_SHOPIFY_CLIENT_SECRET_<REF>`, `FTEC_SHOPIFY_ACTIVATION_APPROVAL`, and `FTEC_SHOPIFY_PROVIDER=graphql`, then restarts the backend, worker and Beat. The **Celery worker must be running**: manual imports run in it.
5. A Super Admin adds the store (reference, `*.myshopify.com` address, Arabic and English names, currency, credential reference). It starts disabled.
6. `FTEC_SHOPIFY_SYNC_ENABLED=true`. The Super Admin activates the store, which shows the Shopify channel in the selector, turns on its synchronisation and runs **Import now** (it runs in the background; the screen shows progress and the outcome). Check the run counts (including any withheld fields), the identity reviews and the customer changes to review.
7. `FTEC_SHOPIFY_WEBHOOKS_ENABLED=true`. The store's webhooks are switched on. Hourly reconciliation (Beat `shopify-reconcile`) repairs anything a webhook missed.
8. Watch the store health (events needing reprocessing, late reconciliation, failed runs, customer changes to review) for the first week.

**Rollback:** pause or disable the store, or set the global switches off. Data already copied stays (nothing is deleted), and Shopify sales stay in the figures.

## 7. Remaining uncertainties (do not block activation)
1. **Carrier delivery.** `Fulfillment.displayStatus` `DELIVERED` and the webhook `shipment_status` `delivered` are confirmed, but Shopify updates them automatically only for the carriers it tracks, and an app can also post fulfilment events. Orders delivered without tracking never become confirmed sales (SH-5).
2. **Cash-on-delivery gateway name.** `OrderTransaction.manualPaymentGateway` (Boolean, 2026-10) is confirmed and is the primary signal; the exact gateway text "Cash on Delivery (COD)" is only reported by the community. The code treats any manual gateway as recorded, not verified, and recognises COD by name variants.
3. **Privacy webhooks for custom apps** are mandatory by the documentation only for App Store apps; they are configured regardless (§5).

## 8. Verification against the official documentation (2026-12-30)

| # | Point | Verdict | Source (read 2026-12-30) |
|---|---|---|---|
| 1 | Client-credentials grant: endpoint, form body, `expires_in` 86399, same-organisation restriction; no new admin custom apps after 2026-01-01 | Confirmed; restriction added (SH-10); token request changed to form-encoded | shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant ("only works when the app and the store belong to the same Shopify organization"); shopify.dev/docs/apps/build/authentication-authorization/access-tokens; shopify.dev/changelog (legacy custom apps can't be created after January 1, 2026) |
| 2 | Protected customer data Level 2 for custom apps limited by plan | Confirmed: Grow or higher; fields `null` with an error otherwise; applies to webhooks | shopify.dev/docs/apps/launch/protected-customer-data; help.shopify.com/en/manual/apps/app-types/custom-apps ("your store must be on the Grow plan or higher") |
| 3 | `read_all_orders` approval | Corrected: no approval needed for a merchant-organisation Dev Dashboard app | shopify.dev/docs/api/usage/access-scopes |
| 4 | Scope for `abandonedCheckouts` | Confirmed `read_orders` (+ `manage_abandoned_checkouts` note); new 2027-01-01 rule for the recovery link | shopify.dev/docs/api/admin-graphql/2026-10/queries/abandonedCheckouts |
| 5 | `manualPaymentGateway` | Confirmed (Boolean, not deprecated) | shopify.dev/docs/api/admin-graphql/2026-10/objects/OrderTransaction |
| 6 | Carrier delivery status | Confirmed values; automatic only for tracked carriers (§7) | shopify.dev/docs/api/admin-graphql/2026-10/enums/FulfillmentDisplayStatus; shopify.dev/docs/api/admin-rest/latest/resources/fulfillment |
| 7 | Data request deadline | Confirmed 30 days; `shop/redact` 48 hours after uninstall | shopify.dev/docs/apps/build/compliance/privacy-law-compliance |
| 8 | `customerJourneySummary` (UTM) | Confirmed in 2026-10 with `read_orders` and protected customer data; no plan restriction stated | shopify.dev/docs/api/admin-graphql/2026-10/objects/CustomerJourneySummary |
| 9 | Webhook topics, headers, timeout, retries, subscriptions | Confirmed; `customers/merge` needs `read_customer_merge`; app-specific subscriptions are not deleted after failures | shopify.dev/docs/api/admin-graphql/2026-10/enums/WebhookSubscriptionTopic; shopify.dev/docs/apps/build/webhooks/delivery-structure; shopify.dev/docs/apps/build/webhooks/subscribe |
| 10 | API version | Confirmed: 2026-10 latest stable until 2027-10-16 | shopify.dev/docs/api/usage/versioning |
