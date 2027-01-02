/**
 * Business dashboard (view_reports). Every figure comes from the backend rules (finance.py,
 * API_CONTRACTS §6); this screen only lays them out. "Needs attention" comes first: each count
 * opens the matching list (company-wide, the same scope as the count) or, for a financial figure,
 * the records behind it in the side drawer (DashboardDrill) with the same channel and date range.
 * The remaining figures are grouped in views kept in the address (`?view=`); explanatory text and
 * data-currency details are not clickable.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import {
  Banknote,
  Calculator,
  CircleDollarSign,
  HandCoins,
  History,
  Percent,
  Receipt,
  RotateCcw,
  ShoppingBag,
  UserRoundCheck,
  Users,
  UsersRound,
} from "lucide-react";
import { type KeyboardEvent, type ReactNode, useRef } from "react";
import { dateOrEmpty, useUrlState } from "../../lib/urlState";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import {
  type Dashboard,
  fetchDashboard,
  type Query,
  type StatusScope,
} from "../../features/crm/api";
import { useLang } from "../../features/calls/components";
import { useChannel } from "../../features/crm/channel";
import {
  BarList,
  DateFilter,
  Filters,
  MetricCard,
  Money,
  Num,
  OrderStatusBadge,
  PERM,
  PeriodChart,
  TestBadge,
  useBilingual,
  useCan,
} from "../../features/crm/components";
import { type SalesDrillAmount, useDrill } from "../../features/crm/drill";
import {
  FinancialClassBadge,
  FinancialNotes,
  Incomplete,
  newReasons,
} from "../../features/crm/finance";
import { SourceStatusText } from "../../features/crm/OrderFinancial";
import { ORDER_PERM, useHasAny } from "../../features/orders/components";
import { formatDateTime, formatMoney, monthRange } from "../../lib/format";
import { DrillProvider } from "./DashboardDrill";
import { unrecognised } from "../../lib/labels";
import {
  AttentionTile,
  type AttentionItem,
  SalesOperationsError,
  SalesOperationsReport,
  useOperationItems,
  useSalesOperations,
} from "./SalesOperations";

export function DashboardPage() {
  return (
    <DrillProvider>
      <DashboardContent />
    </DrillProvider>
  );
}

type Range = { date_from: string; date_to: string };

export const DASHBOARD_VIEWS = [
  "sales",
  "customers",
  "sources",
  "operations",
  "freshness",
] as const;
type View = (typeof DASHBOARD_VIEWS)[number];

function monthBounds(month: string, range: Range): Range {
  const year = Number(month.slice(0, 4));
  const mon = Number(month.slice(5, 7));
  const last = new Date(Date.UTC(year, mon, 0)).getUTCDate();
  const start = `${month}-01`;
  const end = `${month}-${String(last).padStart(2, "0")}`;
  return {
    date_from: range.date_from && range.date_from > start ? range.date_from : start,
    date_to: range.date_to && range.date_to < end ? range.date_to : end,
  };
}

function DashboardContent() {
  const { t } = useTranslation();
  const { channel } = useChannel();
  // Kept in the address: a reload, a shared link or "back" shows the same period and view.
  const { values: range, update: setRange } = useUrlState<Range>(
    { date_from: "", date_to: "" },
    (v) => ({ date_from: dateOrEmpty(v.date_from), date_to: dateOrEmpty(v.date_to) }),
  );
  const { values: shown, update: setShown } = useUrlState({ view: "sales" }, (v) => ({
    view: (DASHBOARD_VIEWS as readonly string[]).includes(v.view) ? v.view : "sales",
  }));
  const view = shown.view as View;
  const query = useQuery({
    queryKey: ["crm", "dashboard", channel, range],
    queryFn: () => fetchDashboard({ channel, ...range }),
    placeholderData: keepPreviousData,
  });
  const operations = useSalesOperations(range);
  const data = query.data;
  return (
    <div className="space-y-4">
      <PageHeader title={t("crm.dashboard.title")} description={t("crm.dashboard.subtitle")} />
      <Filters>
        <DateFilter
          label={t("crm.filters.from")}
          value={range.date_from}
          onChange={(date_from) => setRange({ date_from })}
        />
        <DateFilter
          label={t("crm.filters.to")}
          value={range.date_to}
          onChange={(date_to) => setRange({ date_to })}
        />
      </Filters>
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <DashboardBody
          data={data}
          range={range}
          channel={channel}
          view={view}
          onView={(next) => setShown({ view: next })}
          operations={operations}
        />
      )}
    </div>
  );
}

/** Segmented views of the dashboard (tabs, arrow keys move between them). */
function ViewTabs({ view, onView }: { view: View; onView: (view: View) => void }) {
  const { t } = useTranslation();
  const refs = useRef<Partial<Record<View, HTMLButtonElement | null>>>({});
  const onKeyDown = (event: KeyboardEvent) => {
    const index = DASHBOARD_VIEWS.indexOf(view);
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const rtl = document.documentElement.dir === "rtl";
    const count = DASHBOARD_VIEWS.length;
    const next = DASHBOARD_VIEWS[(index + (rtl ? -step : step) + count) % count] as View;
    onView(next);
    refs.current[next]?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label={t("crm.dashboard.viewsLabel")}
      className="-mx-1 flex gap-1 overflow-x-auto border-b border-line px-1"
      onKeyDown={onKeyDown}
      data-testid="dashboard-views"
    >
      {DASHBOARD_VIEWS.map((key) => {
        const selected = key === view;
        return (
          <button
            key={key}
            ref={(element) => {
              refs.current[key] = element;
            }}
            type="button"
            role="tab"
            id={`dashboard-tab-${key}`}
            aria-selected={selected}
            aria-controls="dashboard-panel"
            tabIndex={selected ? 0 : -1}
            onClick={() => onView(key)}
            data-testid={`dashboard-view-${key}`}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-gold ${
              selected ? "border-walnut text-fg" : "border-transparent text-fg-muted hover:text-fg"
            }`}
          >
            {t(`crm.dashboard.views.${key}`)}
          </button>
        );
      })}
    </div>
  );
}

function DashboardBody({
  data,
  range,
  channel,
  view,
  onView,
  operations,
}: {
  data: Dashboard;
  range: Range;
  channel: string;
  view: View;
  onView: (view: View) => void;
  operations: ReturnType<typeof useSalesOperations>;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const can = useCan();
  const drill = useDrill();
  const navigate = useNavigate();
  const base: Query = { channel, ...range };
  const totals = data.totals;
  const currency = totals.currency;
  const canSales = can(PERM.sales);
  const canCustomers = can(PERM.customers);
  const canReview = can(PERM.review);
  const canQuotes = can(PERM.quotes);
  const viewRecords = t("crm.drill.viewRecords");

  const sales = (title: string, params: Query, amount: SalesDrillAmount = "net") =>
    canSales
      ? () => drill?.open({ kind: "sales", title, params: { ...base, ...params }, amount })
      : undefined;
  const payments = (title: string, basis: string) =>
    canSales
      ? () => drill?.open({ kind: "payments", title, params: { ...base, basis } })
      : undefined;
  const flags = totals.incomplete ?? {};
  const suspectedNote = (count: number) =>
    count > 0 ? t("crm.dashboard.includesSuspected", { count }) : undefined;

  return (
    <>
      {totals.suspected_test_orders > 0 && (
        <SuspectedBanner
          data={data}
          onOrders={sales(t("crm.drill.suspectedOrders"), {
            suspected_test: true,
            orders_only: true,
          })}
          onReview={
            canReview
              ? () =>
                  drill?.open({
                    kind: "identityReviews",
                    title: t("crm.review.identities"),
                    params: { channel },
                  })
              : undefined
          }
        />
      )}

      <NeedsAttention
        data={data}
        currency={currency}
        operations={operations}
        onAwaitingCollection={sales(
          t("crm.dashboard.awaitingCollection"),
          { receivable: "due_or_unverified" },
          "receivable",
        )}
        onToVerify={payments(t("crm.dashboard.toVerify"), "to_verify")}
        onRefundReview={sales(
          t("crm.dashboard.refundReview"),
          { collection: "refund_review" },
          "collected",
        )}
        onVerifiedNotRecorded={sales(
          t("crm.dashboard.verifiedNotRecorded"),
          { collection: "verified_not_recorded" },
          "collected",
        )}
        onUndated={sales(t("crm.dashboard.undatedRecords"), {
          undated: true,
          date_from: undefined,
          date_to: undefined,
        })}
        onSuspected={sales(t("crm.drill.suspectedOrders"), {
          suspected_test: true,
          orders_only: true,
        })}
        onQuotes={
          // The list's open-only filter applies the same rule as this count (B044).
          canQuotes ? () => navigate("/crm/quotes?open_only=true") : undefined
        }
      />

      <ViewTabs view={view} onView={onView} />

      <div
        role="tabpanel"
        id="dashboard-panel"
        aria-labelledby={`dashboard-tab-${view}`}
        className="space-y-4"
        data-testid={`dashboard-panel-${view}`}
      >
        {view === "sales" && (
          <>
            <section
              aria-label={t("crm.dashboard.salesSection")}
              className="space-y-3"
              data-testid="section-sales"
            >
              <h2 className="ui-section-title">{t("crm.dashboard.salesSection")}</h2>
              <div
                className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3"
                data-testid="financial-figures"
              >
                <MetricCard
                  testId="figure-confirmed"
                  icon={CircleDollarSign}
                  label={t("crm.figures.confirmedSales")}
                  value={
                    <Value
                      value={totals.confirmed_sales_value}
                      currency={currency}
                      reasons={flags.confirmed_sales_value}
                    />
                  }
                  detail={
                    <>
                      {t("crm.dashboard.salesCount", { count: totals.confirmed_sales })}
                      {suspectedNote(totals.suspected_test_confirmed_sales) && (
                        <> · {suspectedNote(totals.suspected_test_confirmed_sales)}</>
                      )}
                    </>
                  }
                  onOpen={sales(t("crm.figures.confirmedSales"), {
                    financial_classes: "confirmed",
                  })}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-completed-collected"
                  icon={Banknote}
                  label={t("crm.figures.completedCollected")}
                  value={
                    <Value
                      value={totals.completed_collected_value}
                      currency={currency}
                      reasons={flags.completed_collected_value}
                    />
                  }
                  detail={
                    <>
                      {t("crm.dashboard.salesCount", { count: totals.completed_collected })}
                      {totals.completed_collected_unverified > 0 && (
                        <span
                          className="block text-gold"
                          title={t("crm.dashboard.recordedCollectionsHint")}
                          data-testid="includes-unverified"
                        >
                          {t("crm.dashboard.includesUnverified")}
                        </span>
                      )}
                      <BasisSplit totals={totals} currency={currency} />
                    </>
                  }
                  onOpen={sales(
                    t("crm.figures.completedCollected"),
                    { collection: "completed_collected" },
                    "collected",
                  )}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-receivables"
                  icon={Receipt}
                  label={t("crm.figures.outstanding")}
                  value={
                    <Value
                      value={totals.receivables_value}
                      currency={currency}
                      reasons={flags.receivables_value}
                    />
                  }
                  detail={
                    <>
                      {t("crm.dashboard.salesCount", { count: totals.receivables })}
                      {totals.receivables_unverified > 0 && (
                        <>
                          {" · "}
                          {t("crm.dashboard.receivablesUnverified", {
                            count: totals.receivables_unverified,
                          })}
                        </>
                      )}
                      {totals.suspected_test_receivables_value ? (
                        <>
                          {" · "}
                          {t("crm.dashboard.suspectedReceivables")}{" "}
                          <Money
                            value={totals.suspected_test_receivables_value}
                            currency={currency}
                          />
                        </>
                      ) : null}
                    </>
                  }
                  onOpen={sales(
                    t("crm.figures.outstanding"),
                    { receivable: "due_or_unverified" },
                    "receivable",
                  )}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-collection-rate"
                  icon={Percent}
                  label={t("crm.figures.collectionRate")}
                  value={
                    <span className="flex flex-col">
                      <bdi dir="ltr" className="tabular-nums">
                        {totals.collection_rate === null || totals.collection_rate === undefined
                          ? t("crm.dashboard.notAvailable")
                          : `${totals.collection_rate}%`}
                      </bdi>
                      <Incomplete reasons={flags.collection_rate} />
                    </span>
                  }
                  detail={t("crm.dashboard.collectionRateDetail")}
                  onOpen={sales(
                    t("crm.figures.collectionRate"),
                    { financial_classes: "confirmed" },
                    "collected",
                  )}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-average-order"
                  icon={Calculator}
                  label={t("crm.figures.averageCompleted")}
                  value={
                    <Value
                      value={totals.average_completed_value}
                      currency={currency}
                      reasons={flags.average_completed_value}
                    />
                  }
                  detail={t("crm.dashboard.averageDetail")}
                  onOpen={sales(t("crm.figures.averageCompleted"), {
                    financial_classes: "confirmed",
                  })}
                  openLabel={viewRecords}
                />
              </div>
              <p className="ui-hint" data-testid="recorded-note">
                {t("crm.dashboard.recordedNote")}
              </p>
              <p className="ui-hint">{t("crm.dashboard.datesNote")}</p>
            </section>

            <OrderOverview
              totals={totals}
              currency={currency}
              open={(title, params) => sales(title, { orders_only: true, ...params })}
            />

            <MonthlyCard
              data={data}
              range={range}
              onMonth={
                canSales
                  ? (month) =>
                      drill?.open({
                        kind: "sales",
                        title: t("crm.dashboard.monthDrillTitle", { month }),
                        params: {
                          channel,
                          financial_classes: "confirmed",
                          ...monthBounds(month, range),
                        },
                      })
                  : undefined
              }
            />

            <section
              aria-label={t("crm.dashboard.financialSection")}
              className="space-y-3"
              data-testid="section-financial"
            >
              <h2 className="ui-section-title">{t("crm.dashboard.financialSection")}</h2>
              <div
                className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3"
                data-testid="collection-figures"
              >
                <MetricCard
                  testId="figure-gross-collections"
                  icon={Banknote}
                  label={t("crm.figures.grossCollections")}
                  value={
                    <Value
                      value={totals.gross_collections_value}
                      currency={totals.collections_currency}
                      reasons={flags.gross_collections_value}
                    />
                  }
                  detail={
                    <>
                      {t("crm.dashboard.paymentsCount", { count: totals.gross_collections })}
                      {totals.gross_unverified > 0 && (
                        <span
                          className="block text-gold"
                          title={t("crm.dashboard.recordedCollectionsHint")}
                        >
                          {t("crm.dashboard.includesUnverified")}
                        </span>
                      )}
                      <GrossSplit totals={totals} />
                    </>
                  }
                  onOpen={payments(t("crm.figures.grossCollections"), "collected")}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-refunds"
                  icon={RotateCcw}
                  label={t("crm.figures.confirmedRefunds")}
                  value={
                    <Value
                      value={totals.confirmed_refunds_value}
                      currency={totals.collections_currency}
                      reasons={flags.net_collections_value?.filter(
                        (r) => r.startsWith("refund") || r.startsWith("returned"),
                      )}
                    />
                  }
                  detail={t("crm.dashboard.refundsCount", { count: totals.confirmed_refunds })}
                  onOpen={payments(t("crm.figures.confirmedRefunds"), "refund_confirmed")}
                  openLabel={viewRecords}
                />
                <MetricCard
                  testId="figure-net-collections"
                  icon={HandCoins}
                  label={t("crm.figures.netCollections")}
                  value={
                    <Value
                      value={totals.net_collections_value}
                      currency={totals.collections_currency}
                      reasons={newReasons(
                        flags.net_collections_value,
                        flags.gross_collections_value,
                      )}
                    />
                  }
                  // The unverified share is stated once, on gross collections.
                  detail={t("crm.dashboard.netDetail")}
                  onOpen={payments(t("crm.figures.netCollections"), "net")}
                  openLabel={viewRecords}
                />
              </div>
              <FinancialNotes figures={totals} />
              <p className="ui-hint">{t("crm.figures.note")}</p>
            </section>
          </>
        )}

        {view === "customers" && (
          <CustomerFigures
            data={data}
            onContacts={
              canCustomers
                ? () =>
                    drill?.open({
                      kind: "contacts",
                      title: t("crm.dashboard.crmContacts"),
                      params: { channel },
                    })
                : undefined
            }
            onBuyers={
              canCustomers
                ? (min: number) =>
                    drill?.open({
                      kind: "buyers",
                      title: min > 1 ? t("crm.dashboard.repeatBuyers") : t("crm.dashboard.buyers"),
                      params: { ...base, min_purchases: min },
                    })
                : undefined
            }
          />
        )}

        {view === "sources" && (
          <>
            <div
              className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3"
              data-testid="dashboard-figures"
            >
              <MetricCard
                testId="figure-website-orders"
                icon={ShoppingBag}
                label={t("crm.dashboard.websiteOrders")}
                value={<Num value={totals.website_orders} />}
                detail={
                  <>
                    <Money value={totals.website_order_value} currency={currency} />
                    {totals.suspected_test_orders > 0 && (
                      <> · {suspectedNote(totals.suspected_test_orders)}</>
                    )}
                  </>
                }
                onOpen={sales(t("crm.dashboard.websiteOrders"), {
                  source: "channels",
                  orders_only: true,
                })}
                openLabel={viewRecords}
              />
              {!channel && (
                <MetricCard
                  testId="figure-historical-sales"
                  icon={History}
                  label={t("crm.dashboard.historicalSales")}
                  value={<Num value={totals.historical_sales} />}
                  detail={
                    <>
                      <Money value={totals.historical_sales_value} />
                      {" · "}
                      {t("crm.dashboard.historicalSalesDetail")}
                    </>
                  }
                  onOpen={sales(t("crm.dashboard.historicalSales"), {
                    source: "historical",
                    orders_only: true,
                  })}
                  openLabel={viewRecords}
                />
              )}
              {totals.direct_orders > 0 && (
                <MetricCard
                  testId="figure-direct-sales"
                  icon={ShoppingBag}
                  label={t("crm.channel.direct")}
                  value={<Num value={totals.direct_orders} />}
                  detail={
                    <>
                      <Money value={totals.direct_order_value} currency={currency} />
                      {" · "}
                      {t("orders.report.confirmedSalesCount", {
                        count: totals.direct_confirmed_sales,
                      })}{" "}
                      <Money value={totals.direct_confirmed_sales_value} currency={currency} />
                    </>
                  }
                  onOpen={sales(t("crm.channel.direct"), { channel: "direct", orders_only: true })}
                  openLabel={viewRecords}
                />
              )}
            </div>

            <BySourceTable data={data} base={base} canOpen={canSales} />

            <StatusBreakdown
              breakdown={data.status_breakdown}
              onOpen={
                canSales
                  ? (scope, row) =>
                      drill?.open({
                        kind: "sales",
                        title: t("crm.dashboard.statusDrillTitle", {
                          status:
                            scope === "historical"
                              ? t(`crm.financialClass.${row.financial_class}`, {
                                  defaultValue: unrecognised(t, row.financial_class),
                                })
                              : t(`crm.orderStatus.${row.status}`, {
                                  defaultValue: unrecognised(t, row.status),
                                }),
                        }),
                        params: {
                          ...base,
                          orders_only: true,
                          source: scope === "historical" ? "historical" : "channels",
                          financial_classes: row.financial_class,
                          order_status: scope === "historical" ? undefined : row.status,
                        },
                      })
                  : undefined
              }
            />

            <TopProducts
              data={data}
              onProduct={
                canSales
                  ? (ref, title) =>
                      drill?.open({
                        kind: "productSales",
                        title,
                        params: { ...base, product_ref: ref },
                      })
                  : undefined
              }
            />
          </>
        )}

        {view === "operations" && <SalesOperationsReport query={operations} />}

        {view === "freshness" && (
          <Card title={t("crm.dashboard.dataSources")}>
            <ul className="space-y-3 text-sm" data-testid="data-sources">
              {data.data_sources.map((source) => (
                <DataSourceItem key={source.code} source={source} lang={lang} />
              ))}
            </ul>
            {data.data_sources.length === 0 && (
              <p className="ui-hint">{t("crm.dashboard.notAvailable")}</p>
            )}
            <p className="ui-hint mt-4">{t("crm.dashboard.historicalNote")}</p>
          </Card>
        )}
      </div>
    </>
  );
}

function Value({
  value,
  currency,
  reasons,
}: {
  value: number | null | undefined;
  currency?: string | null;
  reasons?: string[];
}) {
  const { t } = useTranslation();
  return (
    <span className="flex flex-col">
      {value === null || value === undefined ? (
        <span className="text-base font-normal text-fg-muted">
          {t("crm.dashboard.notAvailable")}
        </span>
      ) : (
        <Money value={value} currency={currency} />
      )}
      <Incomplete reasons={reasons} />
    </span>
  );
}

function SuspectedBanner({
  data,
  onOrders,
  onReview,
}: {
  data: Dashboard;
  onOrders?: () => void;
  onReview?: () => void;
}) {
  const { t } = useTranslation();
  const totals = data.totals;
  return (
    <div data-testid="suspected-banner">
      <Alert tone="warning">
        <p className="font-semibold">{t("crm.dashboard.suspectedTitle")}</p>
        <p className="mt-1">
          {t("crm.dashboard.suspectedBody", { count: totals.suspected_test_orders })} (
          <Money value={totals.suspected_test_order_value} currency={totals.currency} />
          ).{" "}
          {t("crm.dashboard.suspectedImpact", {
            count: totals.suspected_test_confirmed_sales,
          })}{" "}
          (<Money value={totals.suspected_test_confirmed_value} currency={totals.currency} />
          {" · "}
          {t("crm.figures.receivables")}{" "}
          <Money value={totals.suspected_test_receivables_value} currency={totals.currency} />)
        </p>
        {data.suspected_related_customers > 0 && (
          <p className="mt-1">
            {t("crm.dashboard.suspectedRelated", { count: data.suspected_related_customers })}
          </p>
        )}
        {(onOrders || onReview) && (
          <div className="mt-3 flex flex-wrap gap-2">
            {onOrders && (
              <Button variant="secondary" onClick={onOrders}>
                {t("crm.dashboard.viewSuspected")}
              </Button>
            )}
            {onReview && (
              <Button variant="secondary" onClick={onReview}>
                {t("crm.dashboard.openReview")}
              </Button>
            )}
          </div>
        )}
      </Alert>
    </div>
  );
}

function CustomerFigures({
  data,
  onContacts,
  onBuyers,
}: {
  data: Dashboard;
  onContacts?: () => void;
  onBuyers?: (minPurchases: number) => void;
}) {
  const { t } = useTranslation();
  const customers = data.customers;
  const totals = data.totals;
  const viewRecords = t("crm.drill.viewRecords");
  return (
    <section aria-label={t("crm.dashboard.customersSection")} className="space-y-2">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="customer-figures">
        <MetricCard
          testId="figure-contacts"
          icon={Users}
          label={t("crm.dashboard.crmContacts")}
          value={<Num value={customers.contacts} />}
          detail={t("crm.dashboard.crmContactsDetail", {
            leads: customers.leads + customers.prospects,
            customers: customers.customers + customers.repeat_customers,
          })}
          onOpen={onContacts}
          openLabel={viewRecords}
        />
        <MetricCard
          testId="figure-buyers"
          icon={UserRoundCheck}
          label={t("crm.dashboard.buyers")}
          value={<Num value={customers.buyers} />}
          detail={t("crm.dashboard.buyersDetail", { count: customers.qualifying_purchases })}
          onOpen={onBuyers ? () => onBuyers(1) : undefined}
          openLabel={viewRecords}
        />
        <MetricCard
          testId="figure-repeat-buyers"
          icon={UsersRound}
          label={t("crm.dashboard.repeatBuyers")}
          value={<Num value={customers.repeat_buyers} />}
          detail={t("crm.dashboard.repeatBuyersDetail")}
          onOpen={onBuyers ? () => onBuyers(2) : undefined}
          openLabel={viewRecords}
        />
      </div>
      <p className="ui-hint" data-testid="buyers-reconciliation">
        {t("crm.dashboard.buyersReconciliation", {
          confirmed: totals.confirmed_sales,
          qualifying: totals.qualifying_purchases,
          suspected: totals.suspected_test_confirmed_sales,
          unidentified: totals.confirmed_unidentified,
        })}
      </p>
    </section>
  );
}

function StatusBreakdown({
  breakdown,
  onOpen,
}: {
  breakdown: Dashboard["status_breakdown"];
  onOpen?: (scope: string, row: StatusScope["rows"][number]) => void;
}) {
  const { t } = useTranslation();
  const scopes = (["website", "historical"] as const).filter((scope) => breakdown[scope]);
  return (
    <Card title={t("crm.dashboard.statusBreakdown")}>
      {scopes.length === 0 && <p className="ui-hint">{t("crm.empty.sales")}</p>}
      <div className="space-y-4">
        {scopes.map((scope) => {
          const data = breakdown[scope] as StatusScope;
          return (
            <div key={scope}>
              <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-fg-muted uppercase rtl:tracking-normal">
                {scope === "website"
                  ? t("crm.dashboard.websiteOrders")
                  : t("crm.dashboard.historicalSales")}
              </h3>
              <div className="ui-table-wrap">
                <table className="ui-table" data-testid={`status-breakdown-${scope}`}>
                  <thead>
                    <tr>
                      <th>{t("crm.columns.status")}</th>
                      <th>{t("crm.dashboard.sourceStatus")}</th>
                      <th>
                        {scope === "website"
                          ? t("crm.figures.orders")
                          : t("crm.dashboard.salesColumn")}
                      </th>
                      <th>{t("crm.dashboard.shareOfOrders")}</th>
                      <th>{t("crm.columns.amount")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((row) => {
                      const badge =
                        scope === "website" ? (
                          <span className="flex flex-wrap gap-1">
                            <OrderStatusBadge status={row.status} />
                            {row.financial_class !== row.status && (
                              <FinancialClassBadge value={row.financial_class} />
                            )}
                          </span>
                        ) : (
                          <FinancialClassBadge value={row.financial_class} />
                        );
                      return (
                        <tr key={`${row.status}-${row.financial_class}`} data-testid="status-row">
                          <td>
                            {onOpen ? (
                              <button
                                type="button"
                                className="ui-link text-start"
                                onClick={() => onOpen(scope, row)}
                                aria-label={t("crm.drill.viewRecordsFor", {
                                  name: t(`crm.orderStatus.${row.status}`, {
                                    defaultValue: unrecognised(t, row.status),
                                  }),
                                })}
                              >
                                {badge}
                              </button>
                            ) : (
                              badge
                            )}
                            {row.suspected_test_orders > 0 && (
                              <span className="mt-1 block">
                                <TestBadge suspected />
                              </span>
                            )}
                          </td>
                          <td>
                            <span className="flex flex-col gap-0.5 text-xs">
                              {row.source_statuses.map((code) => (
                                <SourceStatusText key={code} code={code} domain="order" />
                              ))}
                            </span>
                          </td>
                          <td>
                            <Num value={row.orders} />
                          </td>
                          <td className="tabular-nums">
                            {row.orders_share === null ? "—" : `${row.orders_share}%`}
                          </td>
                          <td>
                            <Money value={row.value} currency={row.currency} />
                            {row.without_amount > 0 && (
                              <span className="block text-xs text-gold">
                                {t("crm.dashboard.withoutAmount", { count: row.without_amount })}
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    <tr className="font-semibold">
                      <td>{t("crm.dashboard.total")}</td>
                      <td />
                      <td>
                        <Num value={data.orders} />
                      </td>
                      <td>{data.orders ? "100%" : "—"}</td>
                      <td>
                        <Money value={data.value} currency={data.currency} />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          );
        })}
      </div>
      <p className="ui-hint mt-4">{t("crm.dashboard.statusNote")}</p>
    </Card>
  );
}

function MonthlyCard({
  data,
  range,
  onMonth,
}: {
  data: Dashboard;
  range: Range;
  onMonth?: (month: string) => void;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const byMonth = new Map<string, { value: number; count: number }>();
  for (const row of data.monthly) {
    const current = byMonth.get(row.month) ?? { value: 0, count: 0 };
    current.value += row.confirmed_sales_value ?? 0;
    current.count += row.confirmed_sales ?? 0;
    byMonth.set(row.month, current);
  }
  const known = [...byMonth.keys()].sort();
  const first = range.date_from ? range.date_from.slice(0, 7) : known[0];
  const last = range.date_to ? range.date_to.slice(0, 7) : known[known.length - 1];
  const months = first && last && first <= last ? monthRange(first, last) : [];
  const items = months.map((month) => {
    const entry = byMonth.get(month) ?? { value: 0, count: 0 };
    return {
      key: month,
      label: month,
      value: entry.value,
      title: t("crm.dashboard.monthTitle", {
        month,
        value: formatMoney(entry.value, lang, data.totals.currency || null),
        count: entry.count,
      }),
    };
  });
  const undated = data.monthly_undated;
  return (
    <Card title={t("crm.dashboard.monthly")}>
      {items.length ? (
        <PeriodChart items={items} label={t("crm.dashboard.monthly")} onSelect={onMonth} />
      ) : (
        <p className="ui-hint">{t("crm.empty.sales")}</p>
      )}
      <p className="ui-hint mt-3">{t("crm.dashboard.monthlyNote")}</p>
      {undated.confirmed_sales > 0 && (
        <p className="ui-hint mt-1">
          {t("crm.dashboard.undated", { count: undated.confirmed_sales })} (
          <Money value={undated.confirmed_sales_value} currency={data.totals.currency} />)
        </p>
      )}
    </Card>
  );
}

/** Collection evidence behind the money recorded for completed sales (only non-zero parts). */
function BasisSplit({
  totals,
  currency,
}: {
  totals: Dashboard["totals"];
  currency?: string | null;
}) {
  const { t } = useTranslation();
  const parts: [string, string, number | null | undefined, number][] = [
    [
      "verified",
      "gateway_verified",
      totals.completed_collected_verified_value,
      totals.completed_collected_verified,
    ],
    [
      // Staff cash verification (D-A): its value may include partly verified orders.
      "staff",
      "staff_verified",
      totals.completed_collected_staff_verified_value,
      (totals.completed_collected_staff_verified_value ?? 0) > 0
        ? Math.max(totals.completed_collected_staff_verified, 1)
        : totals.completed_collected_staff_verified,
    ],
    [
      "ledger",
      "historical_ledger",
      totals.completed_collected_ledger_value,
      totals.completed_collected_ledger,
    ],
    [
      "settlement",
      "historical_settlement",
      totals.completed_collected_settlement_value,
      totals.completed_collected_settlement,
    ],
    [
      "acceptance",
      "historical_acceptance",
      totals.completed_collected_acceptance_value,
      totals.completed_collected_acceptance,
    ],
    [
      "unverified",
      "recorded_unverified",
      totals.completed_collected_unverified_value,
      totals.completed_collected_unverified,
    ],
  ];
  const shown = parts.filter(([, , , count]) => count > 0);
  if (shown.length === 0) return null;
  return (
    <span className="mt-1 block space-y-0.5" data-testid="basis-split">
      <BasisGroups
        parts={shown.map(([key, basis, value]) => ({ key, basis, value }))}
        currency={currency}
      />
      {totals.completed_collected_partially_verified > 0 && (
        <span className="block text-fg-muted" data-testid="basis-partial">
          {t("crm.verification.partiallyVerifiedOrders", {
            count: totals.completed_collected_partially_verified,
          })}
        </span>
      )}
    </span>
  );
}

const BASIS_GROUPS: [string, string[]][] = [
  ["verifiedCollections", ["gateway_verified", "staff_verified"]],
  [
    "historicalCollections",
    ["historical_ledger", "historical_settlement", "historical_acceptance"],
  ],
  ["awaitingVerification", ["recorded_unverified"]],
];

/**
 * Recorded money grouped by its evidence: verified collections, historical records and money
 * awaiting verification (labels only; every amount is the backend's).
 */
function BasisGroups({
  parts,
  currency,
}: {
  parts: { key: string; basis: string; value: number | null | undefined }[];
  currency?: string | null;
}) {
  const { t } = useTranslation();
  return (
    <>
      {BASIS_GROUPS.map(([group, bases]) => {
        const rows = parts.filter((part) => bases.includes(part.basis));
        if (rows.length === 0) return null;
        return (
          <span key={group} className="block" data-testid={`basis-group-${group}`}>
            <span className="block font-medium text-fg">{t(`crm.dashboard.${group}`)}</span>
            {rows.map((part) => (
              <span
                key={part.key}
                className={`block ps-2 ${part.basis === "recorded_unverified" ? "text-gold" : ""}`}
                data-testid={`basis-${part.key}`}
              >
                {t(`crm.collectionBasis.${part.basis}`)}:{" "}
                <Money value={part.value} currency={currency} />
              </span>
            ))}
          </span>
        );
      })}
    </>
  );
}

/** Evidence behind gross recorded collections (only non-zero parts). */
function GrossSplit({ totals }: { totals: Dashboard["totals"] }) {
  const currency = totals.collections_currency;
  const parts: [string, number | null | undefined, number][] = [
    ["gateway_verified", totals.gross_verified_value, totals.gross_verified],
    ["staff_verified", totals.gross_staff_verified_value, totals.gross_staff_verified],
    ["historical_ledger", totals.gross_ledger_value, totals.gross_ledger],
    ["historical_settlement", totals.gross_settlement_value, totals.gross_settlement],
    ["historical_acceptance", totals.gross_acceptance_value, totals.gross_acceptance],
    ["recorded_unverified", totals.gross_unverified_value, totals.gross_unverified],
  ];
  const shown = parts.filter(([, , count]) => count > 0);
  if (shown.length === 0) return null;
  return (
    <span className="mt-1 block space-y-0.5" data-testid="gross-split">
      <BasisGroups
        parts={shown.map(([basis, value]) => ({ key: `gross-${basis}`, basis, value }))}
        currency={currency}
      />
    </span>
  );
}

const sum = (...values: (number | null | undefined)[]) =>
  values.some((value) => value === null || value === undefined)
    ? null
    : values.reduce<number>((total, value) => total + (value as number), 0);

/** Orders by financial class: the rows add up to the total (count and value). */
function OrderOverview({
  totals,
  currency,
  open,
}: {
  totals: Dashboard["totals"];
  currency?: string | null;
  open: (title: string, params: Query) => (() => void) | undefined;
}) {
  const { t } = useTranslation();
  const otherCount = totals.payment_unknown + totals.not_paid + totals.unclassified;
  const rows: {
    key: string;
    count: number;
    value: number | null;
    classes?: string;
    extra?: Query;
  }[] = [
    { key: "total", count: totals.orders, value: totals.order_value },
    {
      key: "completed",
      count: totals.confirmed_sales,
      value: totals.confirmed_sales_value,
      classes: "confirmed",
    },
    { key: "inProgress", count: totals.open_orders, value: totals.open_value, classes: "open" },
    {
      key: "cancelled",
      count: totals.cancelled,
      value: totals.cancelled_value,
      classes: "cancelled",
    },
    {
      key: "returned",
      count: totals.returns,
      value: totals.returns_value,
      classes: "returned",
      extra: { source: "channels" },
    },
  ];
  // Historical return entries are corrections in the imported ledger, not website returns:
  // they are listed apart so the two are never added together (C-02).
  if (totals.historical_return_entries > 0) {
    rows.push({
      key: "historicalReturned",
      count: totals.historical_return_entries,
      value: totals.historical_return_entries_value,
      classes: "returned",
      extra: { source: "historical" },
    });
  }
  if (otherCount > 0) {
    rows.push({
      key: "other",
      count: otherCount,
      value: sum(totals.payment_unknown_value, totals.not_paid_value, totals.unclassified_value),
      classes: "payment_unknown,not_paid,unclassified",
    });
  }
  return (
    <section
      aria-label={t("crm.dashboard.overviewSection")}
      className="space-y-3"
      data-testid="section-overview"
    >
      <Card title={t("crm.dashboard.overviewSection")}>
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="order-overview">
            <thead>
              <tr>
                <th>{t("crm.columns.status")}</th>
                <th>{t("crm.drill.records")}</th>
                <th>{t("crm.columns.amount")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const label = t(`crm.overview.${row.key}`);
                const onOpen = open(
                  label,
                  row.classes ? { financial_classes: row.classes, ...row.extra } : {},
                );
                return (
                  <tr
                    key={row.key}
                    data-testid={`overview-${row.key}`}
                    className={row.key === "total" ? "font-semibold" : undefined}
                  >
                    <td>
                      {onOpen ? (
                        <button
                          type="button"
                          className="ui-link text-start"
                          onClick={onOpen}
                          data-testid={row.key === "total" ? "figure-order-value" : undefined}
                        >
                          {label}
                        </button>
                      ) : (
                        <span data-testid={row.key === "total" ? "figure-order-value" : undefined}>
                          {label}
                        </span>
                      )}
                    </td>
                    <td>
                      <Num value={row.count} />
                    </td>
                    <td>
                      <Money value={row.value} currency={currency} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {totals.orders_without_amount > 0 && (
          <p className="ui-hint mt-3">
            {t("crm.dashboard.ordersWithoutAmount", { count: totals.orders_without_amount })}
          </p>
        )}
      </Card>
    </section>
  );
}

/**
 * "Needs attention": the dashboard's action items and the Engagement Center's open work in one
 * place. Each count opens the matching list (company-wide, like the count) or, for a financial
 * figure, the records behind it in the drawer.
 */
function NeedsAttention({
  data,
  currency,
  operations,
  onAwaitingCollection,
  onToVerify,
  onRefundReview,
  onVerifiedNotRecorded,
  onUndated,
  onSuspected,
  onQuotes,
}: {
  data: Dashboard;
  currency?: string | null;
  operations: ReturnType<typeof useSalesOperations>;
  onAwaitingCollection?: () => void;
  onToVerify?: () => void;
  onRefundReview?: () => void;
  onVerifiedNotRecorded?: () => void;
  onUndated?: () => void;
  onSuspected?: () => void;
  onQuotes?: () => void;
}) {
  const { t } = useTranslation();
  const work = data.work;
  const totals = data.totals;
  const can = useCan();
  const hasAny = useHasAny();
  const ops = useOperationItems(operations.data);
  const collections = totals.collections_currency;
  // Website payments to verify open the verification queue for those who verify payments.
  const verifies = hasAny([ORDER_PERM.verifyPayments, ORDER_PERM.recordPayments]);

  const money: AttentionItem[] = [
    {
      key: "awaiting-collection",
      testId: "action-awaiting-collection",
      label: t("crm.dashboard.awaitingCollection"),
      value: totals.receivable_records,
      amount: <Money value={totals.receivables_value} currency={currency} />,
      detail:
        totals.receivables_unverified > 0
          ? `${t("crm.dashboard.awaitingCollectionDetail")} ${t(
              "crm.dashboard.receivablesUnverified",
              { count: totals.receivables_unverified },
            )}`
          : t("crm.dashboard.awaitingCollectionDetail"),
      onOpen: onAwaitingCollection,
    },
    {
      key: "to-verify",
      testId: "action-to-verify",
      label: t("crm.dashboard.toVerify"),
      value: totals.payments_to_verify,
      amount: <Money value={totals.payments_to_verify_value} currency={collections} />,
      detail:
        totals.payments_to_verify_without_amount > 0
          ? t("crm.financeNotes.paidWithoutAmount", {
              count: totals.payments_to_verify_without_amount,
            })
          : t("crm.dashboard.toVerifyDetail"),
      to: verifies ? "/finance/verify?tab=website" : undefined,
      onOpen: verifies ? undefined : onToVerify,
      attention: true,
    },
    ...ops.money,
    {
      key: "refund-review",
      testId: "action-refund-review",
      label: t("crm.dashboard.refundReview"),
      value: totals.returned_without_refund_record,
      amount: <Money value={totals.returned_without_refund_value} currency={currency} />,
      detail: t("crm.dashboard.refundReviewDetail"),
      onOpen: onRefundReview,
    },
  ];
  if (totals.verified_not_recorded > 0) {
    money.push({
      key: "verified-not-recorded",
      testId: "action-verified-not-recorded",
      label: t("crm.dashboard.verifiedNotRecorded"),
      value: totals.verified_not_recorded,
      amount: <Money value={totals.verified_not_recorded_value} currency={currency} />,
      detail: t("crm.dashboard.verifiedNotRecordedDetail"),
      onOpen: onVerifiedNotRecorded,
    });
  }

  const review: AttentionItem[] = [];
  if (can(PERM.quotes)) {
    review.push({
      key: "open-quotes",
      testId: "action-open-quotes",
      label: t("crm.dashboard.openQuotes"),
      value: work.quote_requests_open,
      detail:
        work.quote_requests_suspected_test > 0
          ? t("crm.dashboard.quotesSuspected", { count: work.quote_requests_suspected_test })
          : t("crm.dashboard.openQuotesDetail", { count: work.quote_requests }),
      // The list (open-only filter) shows exactly the open requests this count covers.
      onOpen: onQuotes,
    });
  }
  if (can(PERM.review)) {
    review.push(
      {
        key: "identity-reviews",
        testId: "action-identity-reviews",
        label: t("crm.review.identities"),
        value: work.identity_reviews,
        detail: t("crm.dashboard.identityDetail", {
          quotes: work.identity_reviews_quote_contacts,
          suspected: work.identity_reviews_suspected_test,
        }),
        to: "/crm/review/identities",
      },
      {
        key: "product-suggestions",
        testId: "action-product-suggestions",
        label: t("crm.review.products"),
        value: work.product_suggestions,
        detail: t("crm.dashboard.productDetail", { links: work.product_suggestion_links }),
        to: "/crm/review/products",
      },
    );
  }
  if (data.undated.records > 0) {
    review.push({
      key: "undated",
      testId: "action-undated",
      label: t("crm.dashboard.undatedRecords"),
      value: data.undated.records,
      detail: data.undated.excluded_by_date_range
        ? t("crm.dashboard.undatedExcluded")
        : t("crm.dashboard.undatedDetail"),
      onOpen: onUndated,
    });
  }
  if (totals.suspected_test_orders > 0) {
    review.push({
      key: "suspected",
      testId: "action-suspected",
      label: t("crm.dashboard.suspectedItems"),
      value: totals.suspected_test_orders,
      amount: <Money value={totals.suspected_test_order_value} currency={currency} />,
      detail: t("crm.dashboard.suspectedItemsDetail"),
      onOpen: onSuspected,
    });
  }

  const groups: [string, AttentionItem[]][] = [
    ["money", money],
    ["sales", ops.documents],
    ["service", ops.service],
    ["review", review],
  ];
  return (
    <section
      aria-labelledby="needs-attention-title"
      className="space-y-3"
      data-testid="section-actions"
    >
      <h2 id="needs-attention-title" className="ui-section-title">
        {t("crm.dashboard.actionSection")}
      </h2>
      <SalesOperationsError error={operations.error} />
      <div className="space-y-3" data-testid="work-items">
        {groups
          .filter(([, items]) => items.length > 0)
          .map(([key, items]) => (
            <div key={key} data-testid={`attention-group-${key}`}>
              <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-fg-muted uppercase rtl:tracking-normal">
                {t(`crm.dashboard.attentionGroups.${key}`)}
              </h3>
              <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                {items.map((item) => (
                  <AttentionTile key={item.key} item={item} />
                ))}
              </ul>
            </div>
          ))}
      </div>
      <p className="ui-hint">{t("crm.dashboard.actionNote")}</p>
    </section>
  );
}

function BySourceTable({
  data,
  base,
  canOpen,
}: {
  data: Dashboard;
  base: Query;
  canOpen: boolean;
}) {
  const { t } = useTranslation();
  const { channelName } = useChannel();
  const drill = useDrill();
  const cell = (
    source: string,
    label: string,
    count: number,
    content: ReactNode,
    params: Query,
    amount: "net" | "receivable" = "net",
  ) => {
    const scope: Query = source === "historical" ? { source: "historical" } : { channel: source };
    const inner = (
      <>
        {content}
        <span className="block text-xs text-fg-muted">
          <Num value={count} />
        </span>
      </>
    );
    if (!canOpen || count === 0) return inner;
    return (
      <button
        type="button"
        className="text-start hover:text-walnut focus-visible:outline-2 focus-visible:outline-gold"
        aria-label={t("crm.drill.viewRecordsFor", {
          name: `${label} · ${source === "historical" ? t("crm.source.historical") : channelName(source)}`,
        })}
        onClick={() =>
          drill?.open({
            kind: "sales",
            title: `${label} · ${source === "historical" ? t("crm.source.historical") : channelName(source)}`,
            params: { ...base, ...scope, ...params },
            amount,
          })
        }
      >
        {inner}
      </button>
    );
  };
  return (
    <Card title={t("crm.dashboard.bySource")}>
      <div className="ui-table-wrap">
        <table className="ui-table" data-testid="by-source">
          <thead>
            <tr>
              <th>{t("crm.columns.source")}</th>
              <th>{t("crm.figures.orders")}</th>
              <th>{t("crm.figures.confirmedSales")}</th>
              <th>{t("crm.figures.receivables")}</th>
              <th>{t("crm.figures.notConfirmed")}</th>
              <th>{t("crm.figures.returns")}</th>
              <th>{t("crm.figures.cancelled")}</th>
            </tr>
          </thead>
          <tbody>
            {data.by_source.map((row) => (
              <tr key={row.source}>
                <td className="font-medium">
                  {row.source === "historical"
                    ? t("crm.source.historical")
                    : channelName(row.source)}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.orders"),
                    row.orders,
                    <Money value={row.order_value} currency={row.currency} />,
                    { orders_only: true },
                  )}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.confirmedSales"),
                    row.confirmed_sales,
                    <>
                      <Money value={row.confirmed_sales_value} currency={row.currency} />
                      <Incomplete reasons={row.incomplete.confirmed_sales_value} />
                    </>,
                    { financial_classes: "confirmed" },
                  )}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.receivables"),
                    row.receivable_records,
                    <>
                      <Money value={row.receivables_value} currency={row.currency} />
                      <Incomplete reasons={row.incomplete.receivables_value} />
                    </>,
                    { receivable: "due_or_unverified" },
                    "receivable",
                  )}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.notConfirmed"),
                    row.payment_unknown + row.not_paid + row.unclassified + row.open_orders,
                    <Money
                      value={
                        (row.payment_unknown_value ?? 0) +
                        (row.not_paid_value ?? 0) +
                        (row.unclassified_value ?? 0) +
                        (row.open_value ?? 0)
                      }
                      currency={row.currency}
                    />,
                    { financial_classes: "payment_unknown,not_paid,unclassified,open" },
                  )}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.returns"),
                    row.returns,
                    <Money value={row.returns_value} currency={row.currency} />,
                    { financial_classes: "returned" },
                  )}
                </td>
                <td>
                  {cell(
                    row.source,
                    t("crm.figures.cancelled"),
                    row.cancelled,
                    <Money value={row.cancelled_value} currency={row.currency} />,
                    { financial_classes: "cancelled" },
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="ui-hint mt-3">{t("crm.dashboard.bySourceNote")}</p>
    </Card>
  );
}

function TopProducts({
  data,
  onProduct,
}: {
  data: Dashboard;
  onProduct?: (ref: string, title: string) => void;
}) {
  const { t } = useTranslation();
  const name = useBilingual();
  const coverage = data.product_coverage;
  return (
    <Card title={t("crm.dashboard.topProducts")}>
      <p className="ui-hint mb-3" data-testid="product-coverage">
        {coverage
          ? t("crm.dashboard.productCoverage", {
              with: coverage.with_product_lines,
              total: coverage.confirmed_sales,
            })
          : t("crm.dashboard.productScope")}
        {coverage && coverage.historical_without_lines > 0 && (
          <> {t("crm.dashboard.productHistorical", { count: coverage.historical_without_lines })}</>
        )}{" "}
        {t("crm.dashboard.productShipping")}
        {coverage?.shipping_value ? (
          <>
            {" "}
            (<Money value={coverage.shipping_value} currency={data.totals.currency} />)
          </>
        ) : null}
      </p>
      {data.top_products.length ? (
        <BarList
          items={data.top_products.map((row) => {
            const title = name(row.title_ar, row.title_en, t("crm.dashboard.unlinkedProduct"));
            return {
              key: row.product_ref,
              label: (
                <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
                  {onProduct ? (
                    <button
                      type="button"
                      className="ui-link text-start"
                      onClick={() => onProduct(row.product_ref, title)}
                    >
                      {title}
                    </button>
                  ) : (
                    title
                  )}
                  {row.suspected_test_orders > 0 && <TestBadge suspected />}
                </span>
              ),
              value: row.value ?? 0,
              display: (
                <span className="text-end">
                  <Money value={row.value} />
                  <span className="block text-xs font-normal text-fg-muted">
                    {t("crm.dashboard.unitsOrders", { units: row.units, orders: row.orders })}
                  </span>
                </span>
              ),
            };
          })}
        />
      ) : (
        <p className="ui-hint">{t("crm.empty.sales")}</p>
      )}
    </Card>
  );
}

function DataSourceItem({
  source,
  lang,
}: {
  source: Dashboard["data_sources"][number];
  lang: ReturnType<typeof useLang>;
}) {
  const { t } = useTranslation();
  const name = useBilingual();
  const when = source.updated_at || source.copied_at;
  return (
    <li className="space-y-1" data-testid="data-source">
      <p className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium text-fg">{name(source.name_ar, source.name_en)}</span>
        <span className="text-fg-muted">
          {when
            ? t("crm.dashboard.updatedAt", { when: formatDateTime(when, lang) })
            : t("crm.dashboard.notCopied")}
        </span>
      </p>
      {/* Update mechanics (automatic updates, pending changes) are shown on System status only. */}
      {source.last_update_failed && (
        <p className="text-xs text-danger">{t("crm.dashboard.lastUpdateFailed")}</p>
      )}
    </li>
  );
}
