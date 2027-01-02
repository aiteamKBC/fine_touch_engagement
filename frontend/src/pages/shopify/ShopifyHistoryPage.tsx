/**
 * Shopify — Historical Data (Digital Channels): the business dashboard of the former store, kept
 * as history only. Overview, orders, customers, products, payments, abandoned checkouts and
 * discounts from the records of the one-time historical import, with filters kept in the
 * address and links to the CRM customer and sale. Independent of the live Shopify integration:
 * no connection, activation or store settings appear here (they stay in System administration).
 * Figures are the server's; nothing is calculated here.
 */
import {
  Archive,
  Banknote,
  CalendarRange,
  ChevronRight,
  Receipt,
  ShoppingBag,
  ShoppingCart,
  TrendingUp,
  Users,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router";

import { Badge, Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import {
  BarList,
  DateFilter,
  DateText,
  Filters,
  Item,
  Ltr,
  MetricCard,
  Money,
  Num,
  Pagination,
  PERM,
  PeriodChart,
  ProductImage,
  SearchBox,
  SelectFilter,
  StageBadge,
  useCan,
  useListState,
} from "../../features/crm/components";
import { useShopifyAccess, useStoreName } from "../../features/shopify/components";
import {
  type HistoryOverview,
  useHistoryCheckouts,
  useHistoryCustomers,
  useHistoryDiscounts,
  useHistoryOrder,
  useHistoryOrders,
  useHistoryOverview,
  useHistoryProducts,
  useHistoryStores,
  useHistoryTransactions,
} from "../../features/shopify/history";
import { formatDate, formatMoney } from "../../lib/format";
import { useLang } from "../../features/calls/components";
import { RecordLink } from "../../features/crm/drill";
import { AccessError } from "../../features/crm/access";
import { fetchSale } from "../../features/crm/api";
import { OrderFinancial } from "../../features/crm/OrderFinancial";
import { useMethodLabel } from "../crm/SalesPages";

const TABS = [
  "overview",
  "orders",
  "customers",
  "products",
  "payments",
  "checkouts",
  "discounts",
] as const;
type Tab = (typeof TABS)[number];
const BASE = "/channels/shopify-history";

function useLabel() {
  const { t } = useTranslation();
  return (group: string, code: string | null | undefined) =>
    code ? t(`shopifyHistory.${group}.${code}`, { defaultValue: code }) : "—";
}

const CLASS_TONES: Record<string, "green" | "amber" | "red" | "neutral" | "sky"> = {
  confirmed: "green",
  open: "amber",
  cancelled: "red",
  returned: "red",
  not_imported: "neutral",
};

function ClassBadge({ value, recognised }: { value: string | null; recognised?: boolean }) {
  const label = useLabel();
  const code = value ?? "not_imported";
  return (
    <Badge tone={CLASS_TONES[code] ?? "neutral"}>
      {code === "confirmed" && recognised ? label("class", "recognised") : label("class", code)}
    </Badge>
  );
}

export function ShopifyHistoryPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") ?? "overview";
  const tab: Tab = (TABS as readonly string[]).includes(raw) ? (raw as Tab) : "overview";
  const stores = useHistoryStores();
  const storeName = useStoreName();
  const select = (next: Tab) =>
    setParams(
      (current) => {
        const out = new URLSearchParams();
        if (next !== "overview") out.set("tab", next);
        // Keep the period and store across tabs; drop tab-specific filters.
        for (const key of ["store", "date_from", "date_to"]) {
          const value = current.get(key);
          if (value) out.set(key, value);
        }
        return out;
      },
      { replace: true },
    );
  const list = stores.data?.stores ?? [];
  return (
    <div className="space-y-4" data-testid="shopify-history">
      <PageHeader title={t("shopifyHistory.title")} description={t("shopifyHistory.subtitle")} />
      <ErrorAlert error={stores.error} />
      {stores.isPending && <Spinner />}
      {stores.data && list.length === 0 && (
        <EmptyState>
          <span data-testid="history-empty">{t("shopifyHistory.noData")}</span>
        </EmptyState>
      )}
      {list.length > 0 && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="history-stores">
            {list.map((store) => (
              <span
                key={store.ref}
                className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-card border border-line bg-surface px-3 py-1.5"
              >
                <Archive aria-hidden className="size-4 text-gold" />
                <span className="font-medium">{storeName(store)}</span>
                <Badge tone="neutral">{t("shopifyHistory.closedStore")}</Badge>
                {store.imported_at && (
                  <span className="text-fg-muted">
                    {t("shopifyHistory.importedOn")} <DateText value={store.imported_at} />
                  </span>
                )}
                {store.held_orders > 0 && (
                  <Badge tone="amber">
                    {t("shopifyHistory.heldOrders", { count: store.held_orders })}
                  </Badge>
                )}
              </span>
            ))}
          </div>
          <div
            role="tablist"
            aria-label={t("shopifyHistory.title")}
            className="flex gap-1 overflow-x-auto border-b border-line"
          >
            {TABS.map((key) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
                  tab === key
                    ? "border-walnut text-fg"
                    : "border-transparent text-fg-muted hover:text-fg"
                }`}
                onClick={() => select(key)}
                data-testid={`history-tab-${key}`}
              >
                {t(`shopifyHistory.tabs.${key}`)}
              </button>
            ))}
          </div>
          {tab === "overview" && <OverviewTab stores={list.length > 1 ? list : []} />}
          {tab === "orders" && <OrdersTab />}
          {tab === "customers" && <CustomersTab />}
          {tab === "products" && <ProductsTab />}
          {tab === "payments" && <PaymentsTab />}
          {tab === "checkouts" && <CheckoutsTab />}
          {tab === "discounts" && <DiscountsTab />}
        </>
      )}
    </div>
  );
}

// --- shared filters -----------------------------------------------------------------------------
function PeriodFilters({
  filters,
  update,
  children,
}: {
  filters: { date_from: string; date_to: string };
  update: (patch: { date_from?: string; date_to?: string }) => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <Filters>
      {children}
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
  );
}

function invalid(filters: { date_from?: string; date_to?: string }) {
  return Boolean(filters.date_from && filters.date_to && filters.date_from > filters.date_to);
}

function RangeError() {
  const { t } = useTranslation();
  return (
    <p className="text-sm text-danger" role="alert" data-testid="history-range-error">
      {t("shopify.fieldErrors.date_to")}
    </p>
  );
}

// --- overview -----------------------------------------------------------------------------------
function OverviewTab({ stores }: { stores: { ref: string; name_ar: string; name_en: string }[] }) {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const { filters, update } = useListState({ store: "", date_from: "", date_to: "" });
  const bad = invalid(filters);
  const overview = useHistoryOverview(filters, !bad);
  return (
    <div className="space-y-4">
      <Card>
        <PeriodFilters filters={filters} update={update}>
          {stores.length > 0 && (
            <SelectFilter
              label={t("shopify.report.store")}
              value={filters.store}
              onChange={(store) => update({ store })}
              options={[
                ["", t("shopify.report.allStores")],
                ...stores.map((s): [string, string] => [s.ref, storeName(s)]),
              ]}
            />
          )}
        </PeriodFilters>
        <p className="ui-hint">{t("shopifyHistory.overview.hint")}</p>
      </Card>
      {bad ? <RangeError /> : <ErrorAlert error={overview.error} />}
      {!bad && overview.isPending && <Spinner />}
      {!bad && overview.data && <OverviewBody data={overview.data} filters={filters} />}
    </div>
  );
}

function OverviewBody({
  data,
  filters,
}: {
  data: HistoryOverview;
  filters: { store: string; date_from: string; date_to: string };
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const lang = useLang();
  const totals = data.totals;
  const currency = totals.currency || "EGP";
  const money = (value: number | null) => <Money value={value} currency={currency} />;
  const keep = new URLSearchParams(
    Object.entries(filters).filter(([, value]) => value) as [string, string][],
  );
  const to = (tab: Tab, extra: Record<string, string> = {}) => {
    const search = new URLSearchParams(keep);
    search.set("tab", tab);
    for (const [key, value] of Object.entries(extra)) search.set(key, value);
    return `${BASE}?${search.toString()}`;
  };
  if (totals.orders === 0) {
    return <EmptyState>{t("shopifyHistory.overview.empty")}</EmptyState>;
  }
  return (
    <div className="space-y-4" data-testid="history-overview">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Link to={to("orders", { recognised: "true" })} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.recognisedSales")}
            value={money(totals.recognised_value)}
            detail={t("shopifyHistory.overview.ordersCount", { count: totals.recognised_sales })}
            icon={TrendingUp}
            testId="history-recognised"
          />
        </Link>
        <Link to={to("orders")} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.totalOrders")}
            value={<Num value={totals.orders} />}
            detail={money(totals.order_value)}
            icon={ShoppingCart}
            testId="history-orders"
          />
        </Link>
        <Link to={to("customers")} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.customers")}
            value={<Num value={totals.store_customers} />}
            detail={t("shopifyHistory.overview.buyers", { count: totals.buyers })}
            icon={Users}
            testId="history-customers"
          />
        </Link>
        <MetricCard
          label={t("shopifyHistory.overview.averageSale")}
          value={money(totals.average_recognised_value)}
          detail={
            <>
              {t("shopifyHistory.overview.averageOrder")} {money(totals.average_order_value)}
            </>
          }
          icon={Receipt}
          testId="history-average"
        />
        <Link to={to("payments")} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.collected")}
            value={money(totals.collected_value)}
            detail={t("shopifyHistory.overview.collectedHint")}
            icon={Banknote}
            testId="history-collected"
          />
        </Link>
        <Link to={to("orders", { recognised: "true" })} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.outstanding")}
            value={money(totals.outstanding_value)}
            detail={t("shopifyHistory.overview.ordersCount", {
              count: totals.outstanding_orders,
            })}
            icon={CalendarRange}
            testId="history-outstanding"
          />
        </Link>
        <Link to={to("orders", { financial_class: "open" })} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.openOrders")}
            value={<Num value={totals.open_orders} />}
            detail={t("shopifyHistory.overview.openOrdersHint")}
            icon={ShoppingBag}
            testId="history-open"
          />
        </Link>
        <Link to={to("orders", { financial_class: "cancelled" })} className="block">
          <MetricCard
            label={t("shopifyHistory.overview.cancelled")}
            value={<Num value={totals.cancelled_orders} />}
            detail={money(totals.cancelled_value)}
            icon={Archive}
            testId="history-cancelled"
          />
        </Link>
      </div>
      <p className="ui-hint" data-testid="history-period">
        {totals.first_order_at &&
          totals.last_order_at &&
          t("shopifyHistory.overview.period", {
            from: formatDate(totals.first_order_at, lang),
            to: formatDate(totals.last_order_at, lang),
          })}{" "}
        {t("shopifyHistory.overview.recognitionNote")}
      </p>
      <Card title={t("shopifyHistory.overview.trendTitle")}>
        <PeriodChart
          label={t("shopifyHistory.overview.trendTitle")}
          items={data.trend.map((row) => ({
            key: row.month,
            label: row.month,
            value: row.recognised_value,
            title: t("shopifyHistory.overview.trendBar", {
              month: row.month,
              value: formatMoney(row.recognised_value, lang, currency),
              sales: row.recognised_sales,
              orders: row.orders,
            }),
          }))}
        />
        <p className="ui-hint mt-2">{t("shopifyHistory.overview.trendHint")}</p>
      </Card>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3 [&>*]:min-w-0">
        <Card title={t("shopifyHistory.overview.statusTitle")}>
          <StatusTable
            rows={data.by_class.map((row) => ({
              key: row.financial_class,
              label: <ClassBadge value={row.financial_class} recognised />,
              orders: row.orders,
              value: row.value,
              to: to("orders", { financial_class: row.financial_class }),
            }))}
            currency={currency}
          />
        </Card>
        <Card title={t("shopifyHistory.overview.paymentTitle")}>
          <StatusTable
            rows={data.by_payment_status.map((row) => ({
              key: row.status,
              label: label("paymentStatus", row.status),
              orders: row.orders,
              value: row.value,
              to: to("orders", { payment_status: row.status }),
            }))}
            currency={currency}
          />
        </Card>
        <Card title={t("shopifyHistory.overview.fulfilmentTitle")}>
          <StatusTable
            rows={data.by_fulfilment_status.map((row) => ({
              key: row.status,
              label: label("fulfilment", row.status),
              orders: row.orders,
              value: row.value,
              to: to("orders", { fulfilment_status: row.status }),
            }))}
            currency={currency}
          />
        </Card>
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        <Card title={t("shopifyHistory.overview.topProducts")}>
          {data.top_products.length === 0 ? (
            <p className="ui-hint">{t("shopifyHistory.none")}</p>
          ) : (
            <BarList
              items={data.top_products.map((row, index) => ({
                key: `${index}-${row.title}`,
                label: (
                  <span title={row.title}>
                    {row.title}{" "}
                    <span className="text-fg-muted">
                      · {t("shopifyHistory.overview.units", { count: row.quantity })}
                    </span>
                  </span>
                ),
                value: row.value,
                display: money(row.value),
              }))}
            />
          )}
        </Card>
        <Card title={t("shopifyHistory.overview.discountsTitle")}>
          <p className="mb-2 text-sm">
            {t("shopifyHistory.overview.discountsSummary", {
              count: totals.discounted_orders,
            })}{" "}
            {money(totals.discount_value)}
          </p>
          {data.discount_codes.length > 0 && (
            <BarList
              items={data.discount_codes.map((row) => ({
                key: row.code,
                label: <bdi>{row.code}</bdi>,
                value: row.orders,
                display: t("shopifyHistory.overview.ordersCount", { count: row.orders }),
              }))}
            />
          )}
          <Link
            to={to("discounts")}
            className="ui-link mt-3 inline-flex items-center gap-1 text-sm"
          >
            {t("shopifyHistory.tabs.discounts")}
            <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
          </Link>
        </Card>
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        <Card title={t("shopifyHistory.overview.checkoutsTitle")}>
          <p className="text-sm" data-testid="history-checkouts-summary">
            {t("shopifyHistory.overview.checkoutsSummary", {
              count: data.checkouts?.checkouts ?? 0,
            })}{" "}
            {money(data.checkouts?.value ?? 0)}
          </p>
          <p className="ui-hint mt-1">{t("shopifyHistory.checkouts.hint")}</p>
          <Link
            to={to("checkouts")}
            className="ui-link mt-3 inline-flex items-center gap-1 text-sm"
          >
            {t("shopifyHistory.tabs.checkouts")}
            <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
          </Link>
        </Card>
        <Card title={t("shopifyHistory.overview.campaignsTitle")}>
          {data.campaigns.length === 0 ? (
            <p className="ui-hint" data-testid="history-campaigns-empty">
              {t("shopifyHistory.overview.campaignsEmpty")}
            </p>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>{t("shopify.report.campaigns.source")}</th>
                    <th>{t("shopify.report.campaigns.campaign")}</th>
                    <th className="text-end">{t("shopifyHistory.columns.orders")}</th>
                    <th className="text-end">{t("shopifyHistory.overview.recognisedSales")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.campaigns.map((row) => (
                    <tr key={`${row.utm_source}|${row.utm_medium}|${row.utm_campaign}`}>
                      <td>
                        <Ltr>{row.utm_source || "—"}</Ltr>
                      </td>
                      <td>
                        <Ltr>{row.utm_campaign || "—"}</Ltr>
                      </td>
                      <td className="text-end">
                        <Num value={row.orders} />
                      </td>
                      <td className="text-end">{money(row.recognised_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

function StatusTable({
  rows,
  currency,
}: {
  rows: { key: string; label: ReactNode; orders: number; value: number; to: string }[];
  currency: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="ui-table-wrap">
      <table className="ui-table">
        <thead>
          <tr>
            <th>{t("shopifyHistory.columns.status")}</th>
            <th className="text-end">{t("shopifyHistory.columns.orders")}</th>
            <th className="text-end">{t("shopifyHistory.columns.value")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <td>
                <Link to={row.to} className="ui-link">
                  {row.label}
                </Link>
              </td>
              <td className="text-end">
                <Num value={row.orders} />
              </td>
              <td className="text-end">
                <Money value={row.value} currency={currency} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- orders -------------------------------------------------------------------------------------
function OrdersTab() {
  const { t } = useTranslation();
  const label = useLabel();
  const { filters, update, page, setPage } = useListState({
    q: "",
    financial_class: "",
    payment_status: "",
    fulfilment_status: "",
    recognised: "",
    date_from: "",
    date_to: "",
  });
  const bad = invalid(filters);
  const query = useHistoryOrders({ ...filters, page }, !bad);
  return (
    <Card>
      <PeriodFilters filters={filters} update={update}>
        <SearchBox
          label={t("shopifyHistory.orders.search")}
          value={filters.q}
          onChange={(q) => update({ q })}
        />
        <SelectFilter
          label={t("shopifyHistory.columns.businessStatus")}
          value={filters.financial_class}
          onChange={(financial_class) => update({ financial_class })}
          options={[
            ["", t("common.all")],
            ...["confirmed", "open", "cancelled", "returned"].map((code): [string, string] => [
              code,
              label("class", code === "confirmed" ? "recognised" : code),
            ]),
          ]}
        />
        <SelectFilter
          label={t("shopifyHistory.columns.paymentStatus")}
          value={filters.payment_status}
          onChange={(payment_status) => update({ payment_status })}
          options={[
            ["", t("common.all")],
            ...["paid", "pending", "voided", "refunded", "partially_refunded"].map(
              (code): [string, string] => [code, label("paymentStatus", code)],
            ),
          ]}
        />
        <SelectFilter
          label={t("shopifyHistory.columns.fulfilment")}
          value={filters.fulfilment_status}
          onChange={(fulfilment_status) => update({ fulfilment_status })}
          options={[
            ["", t("common.all")],
            ...["fulfilled", "partial", "unfulfilled"].map((code): [string, string] => [
              code,
              label("fulfilment", code),
            ]),
          ]}
        />
        <SelectFilter
          label={t("shopifyHistory.orders.recognition")}
          value={filters.recognised}
          onChange={(recognised) => update({ recognised })}
          options={[
            ["", t("common.all")],
            ["true", t("shopifyHistory.orders.recognisedOnly")],
            ["false", t("shopifyHistory.orders.notRecognised")],
          ]}
        />
      </PeriodFilters>
      {bad ? <RangeError /> : <ErrorAlert error={query.error} />}
      {!bad && query.isPending && <Spinner />}
      {!bad && query.data && query.data.count === 0 && (
        <EmptyState>{t("shopifyHistory.none")}</EmptyState>
      )}
      {!bad && query.data && query.data.count > 0 && (
        <>
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="history-orders-table">
              <thead>
                <tr>
                  <th>{t("shopifyHistory.columns.order")}</th>
                  <th>{t("shopifyHistory.columns.date")}</th>
                  <th>{t("shopifyHistory.columns.customer")}</th>
                  <th>{t("shopifyHistory.columns.businessStatus")}</th>
                  <th>{t("shopifyHistory.columns.paymentStatus")}</th>
                  <th>{t("shopifyHistory.columns.fulfilment")}</th>
                  <th className="text-end">{t("shopifyHistory.columns.total")}</th>
                  <th className="text-end">{t("shopifyHistory.columns.outstanding")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.key}>
                    <td>
                      <RecordLink
                        to={{ kind: "shopifyOrder", key: row.key }}
                        className="ui-link font-medium"
                      >
                        <Ltr>{row.name || "—"}</Ltr>
                      </RecordLink>
                    </td>
                    <td>
                      <DateText value={row.placed_at} />
                    </td>
                    <td>
                      {row.customer_id ? (
                        <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                          {row.customer_name || row.contact_name || "—"}
                        </RecordLink>
                      ) : (
                        row.contact_name || "—"
                      )}
                    </td>
                    <td>
                      <ClassBadge
                        value={row.financial_class}
                        recognised={row.is_historical_recognition}
                      />
                    </td>
                    <td>{label("paymentStatus", row.financial_status)}</td>
                    <td>{label("fulfilment", row.fulfilment_status)}</td>
                    <td className="text-end">
                      <Money value={row.total} currency={row.currency} />
                    </td>
                    <td className="text-end">
                      {row.receivable_amount ? (
                        <Money value={row.receivable_amount} currency={row.currency} />
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={query.data.page}
            pageSize={query.data.page_size}
            count={query.data.count}
            onPage={setPage}
          />
        </>
      )}
    </Card>
  );
}

// --- order detail -------------------------------------------------------------------------------
export function ShopifyHistoryOrderPage() {
  const { t } = useTranslation();
  const { orderKey = "" } = useParams();
  return (
    <div className="space-y-4">
      <Link to={`${BASE}?tab=orders`} className="ui-link inline-flex items-center gap-1 text-sm">
        <ChevronRight aria-hidden className="size-3.5 rotate-180 rtl:rotate-0" />
        {t("shopifyHistory.orders.back")}
      </Link>
      <ShopifyHistoryOrderView orderKey={orderKey} />
    </div>
  );
}

/**
 * A historical order: what the closed store recorded (never changed), then its payment and
 * collection in the CRM with the existing verification actions (the sale's own section), so a
 * collection is confirmed without leaving the list (2027-01-01). Its own page or the drawer.
 */
export function ShopifyHistoryOrderView({
  orderKey,
  layout = "page",
}: {
  orderKey: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const storeName = useStoreName();
  const query = useHistoryOrder(orderKey);
  const order = query.data;
  const page = layout === "page";
  const can = useCan();
  // With the CRM collection section shown, the amount due is read there only (one definition).
  const crmCollection = Boolean(order?.sale_key) && can(PERM.sales);
  return (
    <div className="space-y-4" data-testid="history-order">
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {order && (
        <>
          {page ? (
            <PageHeader
              title={`${t("shopifyHistory.columns.order")} ${order.name}`}
              description={storeName({
                ref: order.store_ref,
                name_ar: order.store_name_ar,
                name_en: order.store_name_en,
              })}
            />
          ) : (
            <div>
              <h3 className="ui-section-title" data-testid="record-title">
                {t("shopifyHistory.columns.order")} <Ltr>{order.name}</Ltr>
              </h3>
              <p className="text-sm text-fg-muted">
                {storeName({
                  ref: order.store_ref,
                  name_ar: order.store_name_ar,
                  name_en: order.store_name_en,
                })}
              </p>
            </div>
          )}
          <Card title={t("shopifyHistory.detail.storeRecord")}>
            <dl
              className={`ui-dl grid gap-3 sm:grid-cols-2 ${page ? "lg:grid-cols-4" : ""}`}
              data-testid="history-order-store-record"
            >
              <Item label={t("shopifyHistory.columns.date")}>
                <DateText value={order.placed_at} />
              </Item>
              <Item label={t("shopifyHistory.columns.customer")}>
                {order.customer_id ? (
                  <RecordLink to={{ kind: "customer", id: order.customer_id }}>
                    {order.customer_name || order.contact_name || "—"}
                  </RecordLink>
                ) : (
                  order.contact_name || "—"
                )}
              </Item>
              <Item label={t("shopifyHistory.columns.businessStatus")}>
                <ClassBadge
                  value={order.financial_class}
                  recognised={order.is_historical_recognition}
                />
              </Item>
              <Item label={t("shopifyHistory.columns.paymentStatus")}>
                {label("paymentStatus", order.financial_status)}
              </Item>
              <Item label={t("shopifyHistory.columns.fulfilment")}>
                {label("fulfilment", order.fulfillment_status || "unfulfilled")}
              </Item>
              <Item label={t("shopifyHistory.columns.total")}>
                <Money value={order.current_total} currency={order.currency} />
              </Item>
              {(Number(order.total_discounts) !== 0 || order.discount_codes.length > 0) && (
                <Item label={t("shopifyHistory.detail.discounts")}>
                  <Money value={order.total_discounts} currency={order.currency} />
                  {order.discount_codes.length > 0 && (
                    <span className="text-fg-muted"> · {order.discount_codes.join(", ")}</span>
                  )}
                </Item>
              )}
              {Number(order.total_shipping) !== 0 && (
                <Item label={t("shopifyHistory.detail.shipping")}>
                  <Money value={order.total_shipping} currency={order.currency} />
                </Item>
              )}
              {!crmCollection && (
                <Item label={t("shopifyHistory.columns.outstanding")}>
                  {order.receivable_amount ? (
                    <Money value={order.receivable_amount} currency={order.currency} />
                  ) : (
                    "—"
                  )}
                </Item>
              )}
              <Item label={t("shopifyHistory.detail.paymentMethod")}>
                {label("paymentMethod", order.payment_method || "none")}
              </Item>
              <Item label={t("shopifyHistory.detail.city")}>
                {[order.shipping_city, order.shipping_province].filter(Boolean).join(" — ") || "—"}
              </Item>
              {order.cancelled_at && (
                <Item label={t("shopifyHistory.detail.cancelledOn")}>
                  <DateText value={order.cancelled_at} />
                </Item>
              )}
            </dl>
            {/* The sale status badge above already says whether the order counts as a sale;
                one short note says what an approved historical sale does not change. */}
            {order.recognition && (
              <p className="ui-hint mt-2" data-testid="history-order-recognition">
                {t("shopifyHistory.detail.recognised", {
                  date: order.recognition.recognised_at ?? "",
                })}
              </p>
            )}
          </Card>
          <HistoryOrderCollection saleKey={order.sale_key} />
          <Card title={t("shopifyHistory.detail.lines")}>
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>{t("shopifyHistory.columns.product")}</th>
                    <th className="text-end">{t("shopifyHistory.columns.quantity")}</th>
                    <th className="text-end">{t("shopifyHistory.columns.price")}</th>
                    <th className="text-end">{t("shopifyHistory.columns.value")}</th>
                  </tr>
                </thead>
                <tbody>
                  {order.lines.map((line) => (
                    <tr key={line.key}>
                      <td>
                        {line.title}
                        {line.variant_title && (
                          <span className="text-fg-muted"> · {line.variant_title}</span>
                        )}
                      </td>
                      <td className="text-end">
                        <Num value={line.quantity} />
                      </td>
                      <td className="text-end">
                        <Money value={line.price} currency={order.currency} />
                      </td>
                      <td className="text-end">
                        <Money value={line.value} currency={order.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title={t("shopifyHistory.detail.transactions")}>
            {order.transactions.length === 0 ? (
              <p className="ui-hint">{t("shopifyHistory.detail.noTransactions")}</p>
            ) : (
              <TransactionsTable rows={order.transactions} />
            )}
          </Card>
        </>
      )}
    </div>
  );
}

/** The order's payment and collection in the CRM (the sale's own section and actions). */
function HistoryOrderCollection({ saleKey }: { saleKey: string | null }) {
  const { t } = useTranslation();
  const can = useCan();
  const method = useMethodLabel();
  const allowed = Boolean(saleKey) && can(PERM.sales);
  const query = useQuery({
    queryKey: ["crm", "sale", saleKey ?? ""],
    queryFn: () => fetchSale(saleKey ?? ""),
    enabled: allowed,
  });
  if (!allowed || !saleKey) return null;
  return (
    <div className="space-y-2" data-testid="history-order-collection">
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data?.financial && (
        <OrderFinancial
          saleKey={saleKey}
          financial={query.data.financial}
          methodLabel={method}
          orderFactsShown
        />
      )}
      <RecordLink
        to={{ kind: "sale", key: saleKey }}
        className="ui-link inline-flex items-center gap-1 text-sm"
        testId="history-order-sale-link"
      >
        {t("shopifyHistory.detail.openSale")}
        <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
      </RecordLink>
    </div>
  );
}

function TransactionsTable({
  rows,
  showOrder = false,
}: {
  rows: {
    key: string;
    kind: string;
    status: string;
    gateway: string;
    amount: number | null;
    currency: string;
    processed_at: string | null;
    accepted?: boolean;
    order_key?: string;
    order_name?: string;
    contact_name?: string;
  }[];
  showOrder?: boolean;
}) {
  const { t } = useTranslation();
  const label = useLabel();
  return (
    <div className="ui-table-wrap">
      <table className="ui-table" data-testid="history-transactions-table">
        <thead>
          <tr>
            <th>{t("shopifyHistory.columns.date")}</th>
            {showOrder && <th>{t("shopifyHistory.columns.order")}</th>}
            {showOrder && <th>{t("shopifyHistory.columns.customer")}</th>}
            <th>{t("shopifyHistory.columns.kind")}</th>
            <th>{t("shopifyHistory.columns.status")}</th>
            <th>{t("shopifyHistory.columns.gateway")}</th>
            <th className="text-end">{t("shopifyHistory.columns.amount")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <td>
                <DateText value={row.processed_at} />
              </td>
              {showOrder && (
                <td>
                  {row.order_key ? (
                    <RecordLink to={{ kind: "shopifyOrder", key: row.order_key }}>
                      <Ltr>{row.order_name || "—"}</Ltr>
                    </RecordLink>
                  ) : (
                    "—"
                  )}
                </td>
              )}
              {showOrder && <td>{row.contact_name || "—"}</td>}
              <td>{label("transactionKind", row.kind)}</td>
              <td>
                {label("transactionStatus", row.status)}
                {row.accepted && (
                  <>
                    {" "}
                    <Badge tone="sky">{t("shopifyHistory.acceptedPayment")}</Badge>
                  </>
                )}
              </td>
              <td>{label("gateway", row.gateway || "none")}</td>
              <td className="text-end">
                <Money value={row.amount} currency={row.currency} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- customers ----------------------------------------------------------------------------------
function CustomersTab() {
  const { t } = useTranslation();
  const { filters, update, page, setPage } = useListState({ q: "", linked: "" });
  const query = useHistoryCustomers({ ...filters, page });
  return (
    <Card>
      <Filters>
        <SearchBox
          label={t("shopifyHistory.customers.search")}
          value={filters.q}
          onChange={(q) => update({ q })}
        />
        <SelectFilter
          label={t("shopifyHistory.customers.crm")}
          value={filters.linked}
          onChange={(linked) => update({ linked })}
          options={[
            ["", t("common.all")],
            ["true", t("shopifyHistory.customers.linked")],
            ["false", t("shopifyHistory.customers.notLinked")],
          ]}
        />
      </Filters>
      <p className="ui-hint mb-3">{t("shopifyHistory.customers.hint")}</p>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && query.data.count === 0 && <EmptyState>{t("shopifyHistory.none")}</EmptyState>}
      {query.data && query.data.count > 0 && (
        <>
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="history-customers-table">
              <thead>
                <tr>
                  <th>{t("shopifyHistory.columns.customer")}</th>
                  <th>{t("shopifyHistory.columns.phone")}</th>
                  <th>{t("shopifyHistory.customers.crm")}</th>
                  <th className="text-end">{t("shopifyHistory.columns.orders")}</th>
                  <th className="text-end">{t("shopifyHistory.overview.recognisedSales")}</th>
                  <th>{t("shopifyHistory.columns.lastOrder")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.key}>
                    <td>
                      <span className="font-medium">{row.name || "—"}</span>
                      {row.email && (
                        <span className="block text-xs text-fg-muted">
                          <Ltr>{row.email}</Ltr>
                        </span>
                      )}
                    </td>
                    <td>{row.phone ? <Ltr>{row.phone}</Ltr> : "—"}</td>
                    <td>
                      {row.customer_id ? (
                        <span className="inline-flex flex-wrap items-center gap-1.5">
                          <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                            {row.crm_name || t("shopifyHistory.customers.open")}
                          </RecordLink>
                          {row.lifecycle_stage && <StageBadge stage={row.lifecycle_stage} />}
                        </span>
                      ) : (
                        <span className="text-fg-muted">
                          {t("shopifyHistory.customers.inReview")}
                        </span>
                      )}
                    </td>
                    <td className="text-end">
                      <Num value={row.orders} />
                    </td>
                    <td className="text-end">
                      <Money value={row.recognised_value} currency="EGP" />
                    </td>
                    <td>
                      <DateText value={row.last_order_at} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={query.data.page}
            pageSize={query.data.page_size}
            count={query.data.count}
            onPage={setPage}
          />
        </>
      )}
    </Card>
  );
}

// --- products -----------------------------------------------------------------------------------
function ProductsTab() {
  const { t } = useTranslation();
  const label = useLabel();
  const { filters, update, page, setPage } = useListState({ q: "", status: "" });
  const query = useHistoryProducts({ ...filters, page });
  return (
    <Card>
      <Filters>
        <SearchBox
          label={t("shopifyHistory.products.search")}
          value={filters.q}
          onChange={(q) => update({ q })}
        />
        <SelectFilter
          label={t("shopifyHistory.products.status")}
          value={filters.status}
          onChange={(status) => update({ status })}
          options={[
            ["", t("common.all")],
            ...["active", "draft", "archived", "unlisted"].map((code): [string, string] => [
              code,
              label("productStatus", code),
            ]),
          ]}
        />
      </Filters>
      <p className="ui-hint mb-3">{t("shopifyHistory.products.hint")}</p>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && query.data.count === 0 && <EmptyState>{t("shopifyHistory.none")}</EmptyState>}
      {query.data && query.data.count > 0 && (
        <>
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="history-products-table">
              <thead>
                <tr>
                  <th>{t("shopifyHistory.columns.product")}</th>
                  <th>{t("shopifyHistory.products.status")}</th>
                  <th className="text-end">{t("shopifyHistory.products.historicalPrice")}</th>
                  <th className="text-end">{t("shopifyHistory.products.sold")}</th>
                  <th className="text-end">{t("shopifyHistory.products.soldValue")}</th>
                  <th className="text-end">{t("shopifyHistory.products.stock")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.key}>
                    <td>
                      <span className="flex items-center gap-2">
                        <ProductImage url={null} alt={row.title} size="sm" />
                        <span className="min-w-0">
                          <span className="block font-medium">{row.title || "—"}</span>
                          <span className="block text-xs text-fg-muted">
                            {t("shopifyHistory.products.variantsImages", {
                              variants: row.variants,
                              images: row.images,
                            })}
                          </span>
                        </span>
                      </span>
                    </td>
                    <td>{label("productStatus", row.status)}</td>
                    <td className="text-end">
                      {row.price_min === null ? (
                        "—"
                      ) : row.price_min === row.price_max ? (
                        <Money value={row.price_min} currency="EGP" />
                      ) : (
                        <>
                          <Money value={row.price_min} currency="EGP" /> –{" "}
                          <Money value={row.price_max} currency="EGP" />
                        </>
                      )}
                    </td>
                    <td className="text-end">
                      <Num value={row.sold_quantity} />
                    </td>
                    <td className="text-end">
                      <Money value={row.sold_value} currency="EGP" />
                    </td>
                    <td className="text-end">
                      <Num value={row.inventory} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={query.data.page}
            pageSize={query.data.page_size}
            count={query.data.count}
            onPage={setPage}
          />
        </>
      )}
    </Card>
  );
}

// --- payments -----------------------------------------------------------------------------------
function PaymentsTab() {
  const { t } = useTranslation();
  const label = useLabel();
  const { filters, update, page, setPage } = useListState({
    q: "",
    kind: "",
    status: "",
    date_from: "",
    date_to: "",
  });
  const bad = invalid(filters);
  const query = useHistoryTransactions({ ...filters, page }, !bad);
  return (
    <Card>
      <PeriodFilters filters={filters} update={update}>
        <SearchBox
          label={t("shopifyHistory.orders.search")}
          value={filters.q}
          onChange={(q) => update({ q })}
        />
        <SelectFilter
          label={t("shopifyHistory.columns.kind")}
          value={filters.kind}
          onChange={(kind) => update({ kind })}
          options={[
            ["", t("common.all")],
            ...["sale", "refund", "void"].map((code): [string, string] => [
              code,
              label("transactionKind", code),
            ]),
          ]}
        />
        <SelectFilter
          label={t("shopifyHistory.columns.status")}
          value={filters.status}
          onChange={(status) => update({ status })}
          options={[
            ["", t("common.all")],
            ...["success", "pending", "failure"].map((code): [string, string] => [
              code,
              label("transactionStatus", code),
            ]),
          ]}
        />
      </PeriodFilters>
      <p className="ui-hint mb-3">{t("shopifyHistory.payments.hint")}</p>
      {bad ? <RangeError /> : <ErrorAlert error={query.error} />}
      {!bad && query.isPending && <Spinner />}
      {!bad && query.data && (
        <div className="mb-3 flex flex-wrap gap-2" data-testid="history-payments-summary">
          {query.data.summary.map((row) => (
            <span
              key={`${row.kind}-${row.status}`}
              className="rounded-card border border-line bg-surface-2 px-3 py-1.5 text-sm"
            >
              {label("transactionKind", row.kind)} · {label("transactionStatus", row.status)}:{" "}
              <Num value={row.records} /> · <Money value={row.amount} currency="EGP" />
            </span>
          ))}
        </div>
      )}
      {!bad && query.data && query.data.count === 0 && (
        <EmptyState>{t("shopifyHistory.none")}</EmptyState>
      )}
      {!bad && query.data && query.data.count > 0 && (
        <>
          <TransactionsTable rows={query.data.results} showOrder />
          <Pagination
            page={query.data.page}
            pageSize={query.data.page_size}
            count={query.data.count}
            onPage={setPage}
          />
        </>
      )}
    </Card>
  );
}

// --- abandoned checkouts -------------------------------------------------------------------------
function CheckoutsTab() {
  const { t } = useTranslation();
  const access = useShopifyAccess();
  const { filters, update, page, setPage } = useListState({ q: "", date_from: "", date_to: "" });
  const bad = invalid(filters);
  const query = useHistoryCheckouts({ ...filters, page }, !bad);
  return (
    <Card>
      <PeriodFilters filters={filters} update={update}>
        <SearchBox
          label={t("shopifyHistory.customers.search")}
          value={filters.q}
          onChange={(q) => update({ q })}
        />
      </PeriodFilters>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <p className="ui-hint">{t("shopifyHistory.checkouts.hint")}</p>
        {/* The same abandoned checkouts in the Sales operations workspace (details, follow-up). */}
        {access.manageStores && (
          <Link
            to={`/commerce/checkouts?source=shopify${
              filters.date_from ? `&date_from=${filters.date_from}` : ""
            }${filters.date_to ? `&date_to=${filters.date_to}` : ""}`}
            className="ui-link text-sm"
            data-testid="history-checkouts-workspace"
          >
            {t("shopifyHistory.checkouts.openWorkspace")}
          </Link>
        )}
      </div>
      {bad ? <RangeError /> : <ErrorAlert error={query.error} />}
      {!bad && query.isPending && <Spinner />}
      {!bad && query.data && query.data.count === 0 && (
        <EmptyState>{t("shopifyHistory.none")}</EmptyState>
      )}
      {!bad && query.data && query.data.count > 0 && (
        <>
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="history-checkouts-table">
              <thead>
                <tr>
                  <th>{t("shopifyHistory.columns.date")}</th>
                  <th>{t("shopifyHistory.columns.customer")}</th>
                  <th>{t("shopifyHistory.columns.products")}</th>
                  <th className="text-end">{t("shopifyHistory.columns.total")}</th>
                  <th>{t("shopifyHistory.columns.status")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.key}>
                    <td>
                      <DateText value={row.created_at} />
                    </td>
                    <td>
                      {row.customer_id ? (
                        <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                          {row.customer_name || row.contact_name || "—"}
                        </RecordLink>
                      ) : (
                        row.contact_name || "—"
                      )}
                    </td>
                    <td className="max-w-md">
                      {row.lines
                        .map((line) =>
                          line.quantity && line.quantity > 1
                            ? `${line.title} × ${line.quantity}`
                            : line.title,
                        )
                        .join("، ") || "—"}
                    </td>
                    <td className="text-end">
                      <Money value={row.total_price} currency={row.currency} />
                    </td>
                    <td>
                      <Badge tone={row.state === "recovered" ? "green" : "neutral"}>
                        {t(`shopifyHistory.checkouts.${row.state}`, { defaultValue: row.state })}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={query.data.page}
            pageSize={query.data.page_size}
            count={query.data.count}
            onPage={setPage}
          />
        </>
      )}
    </Card>
  );
}

// --- discounts ----------------------------------------------------------------------------------
function DiscountsTab() {
  const { t } = useTranslation();
  const label = useLabel();
  const { page, setPage } = useListState({});
  const query = useHistoryDiscounts({ page });
  return (
    <div className="space-y-4">
      <Card title={t("shopifyHistory.discounts.title")}>
        <p className="ui-hint mb-3">{t("shopifyHistory.discounts.hint")}</p>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data && query.data.count === 0 && (
          <EmptyState>{t("shopifyHistory.none")}</EmptyState>
        )}
        {query.data && query.data.count > 0 && (
          <>
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="history-discounts-table">
                <thead>
                  <tr>
                    <th>{t("shopifyHistory.discounts.code")}</th>
                    <th className="text-end">{t("shopifyHistory.discounts.value")}</th>
                    <th>{t("shopifyHistory.columns.status")}</th>
                    <th>{t("shopifyHistory.discounts.validity")}</th>
                    <th className="text-end">{t("shopifyHistory.discounts.timesUsed")}</th>
                    <th className="text-end">{t("shopifyHistory.columns.orders")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.key}>
                      <td className="font-medium">
                        <bdi>{row.code}</bdi>
                      </td>
                      <td className="text-end">
                        {row.value_type === "percentage" ? (
                          <span className="tabular-nums">{Math.abs(row.value ?? 0)}%</span>
                        ) : (
                          <Money
                            value={row.value === null ? null : Math.abs(row.value)}
                            currency="EGP"
                          />
                        )}
                      </td>
                      <td>{label("discountStatus", row.status)}</td>
                      <td>
                        <DateText value={row.starts_at} /> – <DateText value={row.ends_at} />
                      </td>
                      <td className="text-end">
                        <Num value={row.times_used} />
                      </td>
                      <td className="text-end">
                        <Num value={row.orders} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={query.data.page}
              pageSize={query.data.page_size}
              count={query.data.count}
              onPage={setPage}
            />
          </>
        )}
      </Card>
      {query.data && query.data.codes_not_exported.length > 0 && (
        <Card title={t("shopifyHistory.discounts.usedOnOrders")}>
          <p className="ui-hint mb-3">{t("shopifyHistory.discounts.usedOnOrdersHint")}</p>
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="history-discount-codes-table">
              <thead>
                <tr>
                  <th>{t("shopifyHistory.discounts.code")}</th>
                  <th className="text-end">{t("shopifyHistory.columns.orders")}</th>
                  <th className="text-end">{t("shopifyHistory.discounts.orderDiscounts")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.codes_not_exported.map((row) => (
                  <tr key={row.code}>
                    <td>
                      <bdi>{row.code}</bdi>
                    </td>
                    <td className="text-end">
                      <Num value={row.orders} />
                    </td>
                    <td className="text-end">
                      <Money value={row.order_discount_value} currency="EGP" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
