/**
 * Shopify store figures (report viewers): orders, confirmed sales, recorded payments and their
 * verification evidence, refunds, abandoned checkouts per store, and the sales by advertising
 * campaign. Figures are the server's (`/api/v1/shopify/report/`): nothing is calculated here.
 *
 * Since 2027-01-01 (owner prompt "Unified Reports and Global Data Source Selector") these figures
 * are part of the main Reports page when the Shopify source is selected (`ShopifyReportSection`,
 * compact: the figures the unified report already shows are left out). `/commerce/report` stays
 * for old links: it opens Reports with the Shopify source, or this page for a viewer who has the
 * Shopify report permission but not the business reports.
 */
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useSearchParams } from "react-router";

import { Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import {
  DateFilter,
  Filters,
  MetricCard,
  Money,
  Num,
  SelectFilter,
  useCan,
  useListState,
} from "../../features/crm/components";
import {
  type ReportStore,
  useShopifyReport,
  useShopifyStoreOptions,
} from "../../features/shopify/api";
import { useStoreName } from "../../features/shopify/components";
import { dateOrEmpty } from "../../lib/urlState";

/** Source code of Shopify in the global data source selector. */
export const SHOPIFY_CHANNEL = "shopify";

/** Old address of the Shopify report: Reports with the Shopify source, same dates. */
export function ShopifyReportRoute() {
  const can = useCan();
  const [params] = useSearchParams();
  if (!can("business.view_reports")) return <ShopifyReportPage />;
  const next = new URLSearchParams({ channel: SHOPIFY_CHANNEL });
  for (const key of ["date_from", "date_to"]) {
    const value = dateOrEmpty(params.get(key) ?? "");
    if (value) next.set(key, value);
  }
  return <Navigate to={`/crm/reports?${next.toString()}`} replace />;
}

/** Stand-alone Shopify report (viewers without the business reports). */
export function ShopifyReportPage() {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const options = useShopifyStoreOptions();
  const { filters, update } = useListState({ store: "", date_from: "", date_to: "" });
  return (
    <div className="space-y-4" data-testid="shopify-report">
      <PageHeader title={t("shopify.report.title")} description={t("shopify.report.subtitle")} />
      <Card>
        <Filters>
          <SelectFilter
            label={t("shopify.report.store")}
            value={filters.store}
            onChange={(store) => update({ store })}
            options={[
              ["", t("shopify.report.allStores")],
              ...(options.data?.stores ?? []).map((store): [string, string] => [
                store.ref,
                storeName(store),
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
        <p className="ui-hint">{t("shopify.report.hint")}</p>
      </Card>
      <ShopifyReportSection
        store={filters.store}
        dateFrom={filters.date_from}
        dateTo={filters.date_to}
      />
    </div>
  );
}

/**
 * Per-store Shopify figures and the campaign table for a period. `compact` (inside Reports):
 * only the figures the unified report does not already show.
 */
export function ShopifyReportSection({
  store = "",
  dateFrom,
  dateTo,
  compact = false,
}: {
  store?: string;
  dateFrom: string;
  dateTo: string;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const invalidRange = Boolean(dateFrom && dateTo && dateFrom > dateTo);
  const report = useShopifyReport({ store, date_from: dateFrom, date_to: dateTo }, !invalidRange);
  const names = new Map((report.data?.stores ?? []).map((row) => [row.store_ref, row]));
  if (invalidRange) {
    return (
      <p className="text-sm text-danger" role="alert" data-testid="report-range-error">
        {t("shopify.fieldErrors.date_to")}
      </p>
    );
  }
  return (
    <div className="space-y-4" data-testid="shopify-report-section">
      <ErrorAlert error={report.error} />
      {report.isPending && <Spinner />}
      {report.data && report.data.stores.length === 0 && (
        <EmptyState>{t("shopify.report.empty")}</EmptyState>
      )}
      {report.data?.stores.map((row) => (
        <StoreFigures key={row.store_ref} store={row} compact={compact} />
      ))}
      {report.data && (
        <Card title={t("shopify.report.campaigns.title")}>
          <p className="ui-hint mb-3">{t("shopify.report.campaigns.hint")}</p>
          {report.data.campaigns.length === 0 ? (
            <p className="ui-hint" data-testid="campaigns-empty">
              {t("shopify.report.campaigns.empty")}
            </p>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="campaigns-table">
                <thead>
                  <tr>
                    <th>{t("shopify.report.store")}</th>
                    <th>{t("shopify.report.campaigns.source")}</th>
                    <th>{t("shopify.report.campaigns.medium")}</th>
                    <th>{t("shopify.report.campaigns.campaign")}</th>
                    <th className="text-end">{t("shopify.report.orders")}</th>
                    <th className="text-end">{t("shopify.report.confirmedSales")}</th>
                    <th className="text-end">{t("shopify.report.confirmedSalesValue")}</th>
                  </tr>
                </thead>
                <tbody>
                  {report.data.campaigns.map((row) => {
                    const owner = names.get(row.store_ref);
                    return (
                      <tr
                        key={`${row.store_ref}|${row.utm_source}|${row.utm_medium}|${row.utm_campaign}`}
                      >
                        <td>{storeName(owner ?? { store_ref: row.store_ref })}</td>
                        <td>
                          <bdi dir="ltr">{row.utm_source || "—"}</bdi>
                        </td>
                        <td>
                          <bdi dir="ltr">{row.utm_medium || "—"}</bdi>
                        </td>
                        <td>
                          <bdi dir="ltr">{row.utm_campaign || "—"}</bdi>
                        </td>
                        <td className="text-end">
                          <Num value={row.orders} />
                        </td>
                        <td className="text-end">
                          <Num value={row.confirmed_sales} />
                        </td>
                        <td className="text-end">
                          <Money value={row.confirmed_sales_value} currency={owner?.currency} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}

function StoreFigures({ store, compact }: { store: ReportStore; compact: boolean }) {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const money = (value: number) => <Money value={value} currency={store.currency} />;
  const card = (key: string, value: ReactNode, detail?: ReactNode) => (
    <MetricCard
      key={key}
      label={t(`shopify.report.${key}`)}
      value={value}
      detail={detail}
      testId={`report-${store.store_ref}-${key}`}
    />
  );
  return (
    <Card title={storeName(store)}>
      <div className="space-y-4" data-testid={`report-store-${store.store_ref}`}>
        <section>
          <h3 className="ui-section-title mb-2">{t("shopify.report.salesTitle")}</h3>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {!compact && card("orders", <Num value={store.orders} />, money(store.order_value))}
            {!compact &&
              card(
                "confirmedSales",
                <Num value={store.confirmed_sales} />,
                money(store.confirmed_sales_value),
              )}
            {card("openOrders", <Num value={store.open_orders} />)}
            {card("customers", <Num value={store.customers} />)}
            {card("cancelledOrders", <Num value={store.cancelled_orders} />)}
            {card("returnedOrders", <Num value={store.returned_orders} />)}
          </div>
        </section>
        <section>
          <h3 className="ui-section-title mb-2">{t("shopify.report.paymentsTitle")}</h3>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {!compact &&
              card("collected", money(store.collected_value), t("shopify.report.collectedDetail"))}
            {card("gatewayVerified", money(store.gateway_verified_value))}
            {card("staffVerified", money(store.staff_verified_value))}
            {card("paymentsToVerify", <Num value={store.payments_to_verify} />)}
            {card(
              "refunds",
              <Num value={store.refunds} />,
              compact ? undefined : money(store.refund_value),
            )}
            {card("ordersWithRefunds", <Num value={store.orders_with_refunds} />)}
          </div>
        </section>
        <section>
          <h3 className="ui-section-title mb-2">{t("shopify.report.checkoutsTitle")}</h3>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {card(
              "abandonedCheckouts",
              <Num value={store.abandoned_checkouts} />,
              money(store.abandoned_value),
            )}
            {card("recoveredCheckouts", <Num value={store.recovered_checkouts} />)}
            {card("followedUpCheckouts", <Num value={store.followed_up_checkouts} />)}
          </div>
        </section>
      </div>
    </Card>
  );
}
