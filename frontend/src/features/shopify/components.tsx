/**
 * Shared presentation of the Shopify stores screens: permission flags, translated labels, the
 * store status and health badges, the translated refusals of the Shopify endpoints and the
 * abandoned checkouts section of the customer profile. No business rules here: the server
 * decides what may be switched on, synchronised or followed up, and by whom.
 */
import { useTranslation } from "react-i18next";

import { Alert, Badge, useErrorMessage } from "../../components/ui";
import { ApiError } from "../../lib/http";
import { unrecognised } from "../../lib/labels";
import { useSession } from "../auth/api";
import { DateText, Money, useBilingual } from "../crm/components";
import { type AbandonedCheckout, SHOPIFY_PERM } from "./api";
import { RecordLink } from "../crm/drill";

// --- permissions -------------------------------------------------------------------------------
export interface ShopifyAccess {
  manageStores: boolean;
  viewReports: boolean;
  /** Turning an abandoned checkout into a follow-up assigns work: both permissions are needed. */
  followUp: boolean;
}

export function useShopifyAccess(): ShopifyAccess {
  const permissions = useSession().data?.user?.permissions ?? [];
  const has = (permission: string) => permissions.includes(permission);
  return {
    manageStores: has(SHOPIFY_PERM.manageStores),
    viewReports: has(SHOPIFY_PERM.viewReports),
    followUp: has(SHOPIFY_PERM.manageStores) && has(SHOPIFY_PERM.superviseWork),
  };
}

// --- labels ------------------------------------------------------------------------------------
/** Translated label of a Shopify code (an unknown code is shown as unrecognised). */
export function useShopifyLabel() {
  const { t } = useTranslation();
  return (group: string, code: string | null | undefined) =>
    code ? t(`shopify.${group}.${code}`, { defaultValue: unrecognised(t, code) }) : "—";
}

/** A store's name in the interface language (its reference when it has none). */
export function useStoreName() {
  const name = useBilingual();
  return (store: { ref?: string; store_ref?: string; name_ar?: string; name_en?: string }) =>
    name(store.name_ar, store.name_en, store.ref ?? store.store_ref ?? "—");
}

type Tone = "neutral" | "green" | "amber" | "red" | "sky";

const STATUS_TONES: Record<string, Tone> = {
  active: "green",
  paused: "amber",
  disabled: "neutral",
  uninstalled: "red",
  closed: "neutral",
};

export function StoreStatusBadge({ status }: { status: string }) {
  const label = useShopifyLabel();
  return <Badge tone={STATUS_TONES[status] ?? "neutral"}>{label("storeStatus", status)}</Badge>;
}

const HEALTH_TONES: Record<string, Tone> = {
  healthy: "green",
  degraded: "amber",
  failing: "red",
  unknown: "neutral",
};

export function StoreHealthBadge({ health }: { health: string }) {
  const label = useShopifyLabel();
  return (
    <span data-testid="store-health">
      <Badge tone={HEALTH_TONES[health] ?? "neutral"}>{label("health", health)}</Badge>
    </span>
  );
}

const CHECKOUT_TONES: Record<string, Tone> = { abandoned: "amber", recovered: "green" };

export function CheckoutStateBadge({ state }: { state: string }) {
  const label = useShopifyLabel();
  return <Badge tone={CHECKOUT_TONES[state] ?? "neutral"}>{label("checkoutState", state)}</Badge>;
}

// --- errors ------------------------------------------------------------------------------------
/** Refusals of the Shopify endpoints that have their own wording. */
const SHOPIFY_ERRORS = [
  "shopify_activation_not_approved",
  "shopify_store_exists",
  "shopify_sync_unavailable",
  "shopify_sync_busy",
  "shopify_checkout_completed",
  "checkout_completed",
  "event_not_reprocessable",
  "privacy_request_completed",
  "shopify_identity_change_reviewed",
];

/** The translated message of a failed Shopify action, with the field problems listed under it. */
export function ShopifyErrorAlert({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const generic = useErrorMessage();
  if (!error) return null;
  const code = error instanceof ApiError ? error.code : "";
  const fields = error instanceof ApiError ? error.fields : {};
  const message = SHOPIFY_ERRORS.includes(code) ? t(`shopify.errors.${code}`) : generic(error);
  const reason = code === "shopify_sync_unavailable" ? fields.store?.[0] : undefined;
  const details =
    code === "validation_error"
      ? Object.keys(fields).map((field) =>
          t(`shopify.fieldErrors.${field}`, { defaultValue: t("errors.invalid_value") }),
        )
      : [];
  return (
    <Alert tone={error instanceof ApiError && error.status === 409 ? "warning" : "error"}>
      <p data-testid="shopify-error">{message}</p>
      {reason && (
        <p className="mt-1 text-xs" data-testid="shopify-error-reason">
          {t(`shopify.syncReasons.${reason}`, { defaultValue: "" })}
        </p>
      )}
      {details.length > 0 && (
        <ul className="mt-1 list-inside list-disc text-xs">
          {[...new Set(details)].map((detail) => (
            <li key={detail}>{detail}</li>
          ))}
        </ul>
      )}
    </Alert>
  );
}

// --- customer profile --------------------------------------------------------------------------
/** The items of a checkout as one short line ("Dining table ×1, Chair ×4"). */
export function useCheckoutItems() {
  const { i18n } = useTranslation();
  const separator = i18n.language === "ar" ? "، " : ", ";
  return (checkout: Pick<AbandonedCheckout, "lines">) =>
    checkout.lines
      .filter((line) => line.title)
      .map((line) => (line.quantity ? `${line.title} ×${line.quantity}` : line.title))
      .join(separator);
}

/** Abandoned checkouts of the customer's linked Shopify accounts (Customer 360). */
export function CustomerCheckoutsTable({
  rows,
  showAmounts,
}: {
  rows: AbandonedCheckout[];
  showAmounts: boolean;
}) {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const items = useCheckoutItems();
  // Staff who manage the abandoned-checkout workspace open a checkout's details from here.
  const canOpen = useShopifyAccess().manageStores;
  return (
    <div className="ui-table-wrap">
      <table className="ui-table" data-testid="customer-checkouts-table">
        <thead>
          <tr>
            <th>{t("crm.columns.date")}</th>
            <th>{t("shopify.checkouts.store")}</th>
            <th>{t("shopify.checkouts.items")}</th>
            <th>{t("crm.columns.status")}</th>
            {showAmounts && <th className="text-end">{t("shopify.checkouts.value")}</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} data-testid="customer-checkout-row">
              <td>
                {canOpen ? (
                  <RecordLink
                    to={{ kind: "checkout", key: row.key }}
                    label={t("shopify.checkouts.viewDetails")}
                  >
                    <DateText value={row.created_at} />
                  </RecordLink>
                ) : (
                  <DateText value={row.created_at} />
                )}
              </td>
              <td>
                {storeName({
                  store_ref: row.store_ref,
                  name_ar: row.store_name_ar,
                  name_en: row.store_name_en,
                })}
              </td>
              <td className="max-w-xs text-sm break-words">{items(row) || "—"}</td>
              <td>
                <span className="flex flex-wrap items-center gap-1.5">
                  <CheckoutStateBadge state={row.state} />
                  {row.followed_up_at && (
                    <Badge tone="sky">{t("shopify.checkouts.followedUp")}</Badge>
                  )}
                </span>
              </td>
              {showAmounts && (
                <td className="text-end">
                  <Money value={row.total_price} currency={row.currency} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
