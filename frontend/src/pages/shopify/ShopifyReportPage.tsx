/**
 * Shopify store report (report viewers): orders, confirmed sales (delivery confirmed by the
 * carrier), collections by evidence, refunds, payments waiting for verification and abandoned
 * checkouts, per store, for a chosen store and period (kept in the address), and the sales by
 * advertising campaign. Figures are the server's: nothing is calculated here.
 */
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import {
  DateFilter,
  Filters,
  MetricCard,
  Money,
  Num,
  SelectFilter,
  useListState,
} from "../../features/crm/components";
import {
  type ReportStore,
  useShopifyReport,
  useShopifyStoreOptions,
} from "../../features/shopify/api";
import { useStoreName } from "../../features/shopify/components";

export function ShopifyReportPage() {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const options = useShopifyStoreOptions();
  const { filters, update } = useListState({ store: "", date_from: "", date_to: "" });
  const invalidRange = Boolean(
    filters.date_from && filters.date_to && filters.date_from > filters.date_to,
  );
  const report = useShopifyReport(filters, !invalidRange);
  const names = new Map((report.data?.stores ?? []).map((store) => [store.store_ref, store]));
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
      {invalidRange ? (
        <p className="text-sm text-danger" role="alert" data-testid="report-range-error">
          {t("shopify.fieldErrors.date_to")}
        </p>
      ) : (
        <>
          <ErrorAlert error={report.error} />
          {report.isPending && <Spinner />}
        </>
      )}
      {!invalidRange && report.data && report.data.stores.length === 0 && (
        <EmptyState>{t("shopify.report.empty")}</EmptyState>
      )}
      {!invalidRange &&
        report.data?.stores.map((store) => <StoreFigures key={store.store_ref} store={store} />)}
      {!invalidRange && report.data && (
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
                    const store = names.get(row.store_ref);
                    return (
                      <tr
                        key={`${row.store_ref}|${row.utm_source}|${row.utm_medium}|${row.utm_campaign}`}
                      >
                        <td>{storeName(store ?? { store_ref: row.store_ref })}</td>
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
                          <Money value={row.confirmed_sales_value} currency={store?.currency} />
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

function StoreFigures({ store }: { store: ReportStore }) {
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
            {card("orders", <Num value={store.orders} />, money(store.order_value))}
            {card(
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
            {card("collected", money(store.collected_value))}
            {card("gatewayVerified", money(store.gateway_verified_value))}
            {card("staffVerified", money(store.staff_verified_value))}
            {card("paymentsToVerify", <Num value={store.payments_to_verify} />)}
            {card("refunds", <Num value={store.refunds} />, money(store.refund_value))}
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
