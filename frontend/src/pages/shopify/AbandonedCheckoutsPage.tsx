/**
 * Abandoned checkouts of every source that provides them (Sales operations; owner prompt "Unified
 * Abandoned Checkouts", 2027-01-01). Today only Shopify stores provide abandoned checkouts: the
 * Kent WNL and Kent Fine Touch websites keep no cart or checkout data, so the source selector
 * offers only the sources that actually hold some (reported by the server). Filtered by source,
 * store, status and dates (kept in the address), with paging.
 *
 * Every row opens the checkout's details in the record drawer (reference or "View details");
 * opening changes nothing. Nothing is followed up automatically: from the details a Super Admin
 * who also supervises work may create the checkout's follow-up for an employee they choose, or
 * reassign it. The server decides whether the checkout can still be followed up.
 */
import { ShoppingCart } from "lucide-react";
import { useTranslation } from "react-i18next";

import { SearchableSelect } from "../../components/SearchableSelect";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { ALL_CHANNELS, useChannel } from "../../features/crm/channel";
import {
  DateFilter,
  DateText,
  Filters,
  Ltr,
  Money,
  Pagination,
  SelectFilter,
  useListState,
} from "../../features/crm/components";
import { useDrill } from "../../features/crm/drill";
import {
  CHECKOUT_STATES,
  useShopifyCheckouts,
  useShopifyOverview,
} from "../../features/shopify/api";
import {
  CheckoutStateBadge,
  useCheckoutItems,
  useShopifyLabel,
  useStoreName,
} from "../../features/shopify/components";

const PAGE_SIZE = 25;

export function AbandonedCheckoutsPage() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const storeName = useStoreName();
  const items = useCheckoutItems();
  const drill = useDrill();
  const { channelName } = useChannel();
  const overview = useShopifyOverview();
  const { filters, update, page, setPage } = useListState({
    source: "",
    store: "",
    state: "",
    date_from: "",
    date_to: "",
  });
  const checkouts = useShopifyCheckouts({ ...filters, page, page_size: PAGE_SIZE });
  const stores = overview.data?.stores ?? [];
  const data = checkouts.data;
  // Only the sources that hold abandoned checkouts (dynamic), plus the one chosen in the address.
  const sources = [
    ...new Set([...(data?.sources ?? []), ...(filters.source ? [filters.source] : [])]),
  ];
  const open = (key: string) => drill?.open({ kind: "checkout", key });
  return (
    <div className="space-y-4" data-testid="shopify-checkouts">
      <PageHeader
        title={t("shopify.checkouts.title")}
        description={t("shopify.checkouts.subtitle")}
      />
      <Card>
        <Filters>
          <SearchableSelect
            label={t("crm.channel.label")}
            value={filters.source || ALL_CHANNELS}
            options={[ALL_CHANNELS, ...sources].map((code) => ({
              value: code,
              label: channelName(code),
            }))}
            onChange={(next) => update({ source: next === ALL_CHANNELS ? "" : next })}
            searchLabel={t("crm.channel.search")}
            noResults={t("crm.channel.noResults")}
            testId="checkout-source"
          />
          <SelectFilter
            label={t("shopify.checkouts.store")}
            value={filters.store}
            onChange={(store) => update({ store })}
            options={[
              ["", t("shopify.checkouts.allStores")],
              ...stores.map((store): [string, string] => [store.ref, storeName(store)]),
            ]}
          />
          <SelectFilter
            label={t("crm.columns.status")}
            value={filters.state}
            onChange={(state) => update({ state })}
            options={[
              ["", t("common.all")],
              ...CHECKOUT_STATES.map((code): [string, string] => [
                code,
                label("checkoutState", code),
              ]),
            ]}
          />
          <DateFilter
            label={t("crm.filters.from")}
            value={filters.date_from}
            onChange={(date_from) => update({ date_from })}
          />
          <DateFilter
            label={t("crm.filters.to")}
            value={filters.date_to}
            onChange={(date_to) => update({ date_to })}
          />
        </Filters>
        <p className="ui-hint mb-3">{t("shopify.checkouts.sourcesHint")}</p>
        <ErrorAlert error={checkouts.error} />
        {checkouts.isPending && <Spinner />}
        {data && data.results.length === 0 && (
          <EmptyState icon={ShoppingCart}>{t("shopify.checkouts.empty")}</EmptyState>
        )}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="checkouts-table">
              <thead>
                <tr>
                  <th>{t("shopify.checkouts.detail.reference")}</th>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("shopify.checkouts.store")}</th>
                  <th>{t("shopify.checkouts.contact")}</th>
                  <th>{t("shopify.checkouts.items")}</th>
                  <th>{t("crm.columns.status")}</th>
                  <th className="text-end">{t("shopify.checkouts.value")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((row) => (
                  <tr key={row.key} data-testid={`checkout-${row.key}`}>
                    <td>
                      <button
                        type="button"
                        className="ui-link text-start"
                        onClick={() => open(row.key)}
                        data-testid={`checkout-open-${row.key}`}
                      >
                        <Ltr>{row.reference || row.key}</Ltr>
                      </button>
                    </td>
                    <td>
                      <DateText value={row.created_at} />
                    </td>
                    <td>
                      {storeName({
                        store_ref: row.store_ref,
                        name_ar: row.store_name_ar,
                        name_en: row.store_name_en,
                      })}
                    </td>
                    <td>
                      {row.customer_name || row.contact_name || "—"}
                      {row.customer_id && (
                        <span className="block text-xs text-fg-muted">
                          {t("shopify.checkouts.knownCustomer")}
                        </span>
                      )}
                    </td>
                    <td className="max-w-xs text-sm break-words">{items(row) || "—"}</td>
                    <td>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <CheckoutStateBadge state={row.state} />
                        {row.followed_up_at && (
                          <span data-testid="checkout-followed-up">
                            <Badge tone="sky">{t("shopify.checkouts.followedUp")}</Badge>
                          </span>
                        )}
                      </span>
                      {row.follow_up_owner_name && (
                        <span className="block text-xs text-fg-muted">
                          {row.follow_up_owner_name}
                        </span>
                      )}
                    </td>
                    <td className="text-end">
                      <Money value={row.total_price} currency={row.currency} />
                    </td>
                    <td className="text-end">
                      <Button
                        variant="secondary"
                        className="!px-2 !py-1 text-xs"
                        onClick={() => open(row.key)}
                        data-testid={`checkout-details-${row.key}`}
                      >
                        {t("shopify.checkouts.viewDetails")}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}
