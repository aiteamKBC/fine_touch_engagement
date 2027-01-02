/**
 * Dashboard drill-down: the side drawer and what it shows for each figure.
 *
 * Every list is read from the same backend rules as the figure it opens from (API_CONTRACTS
 * §6.2), with the channel and date range of the dashboard. The record count and the total shown
 * at the top come from the backend summary of every matching record, never from the visible page.
 * Records open on top of the list inside the drawer; nothing navigates away from the dashboard.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CheckCheck, ExternalLink, Inbox } from "lucide-react";
import { type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";

import { type DrawerControl, SideDrawer } from "../../components/SideDrawer";
import { EmptyState, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import {
  fetchBuyers,
  fetchCustomers,
  fetchIdentityReviews,
  fetchPayments,
  fetchProductSales,
  fetchProductSuggestions,
  fetchQuotes,
  fetchSales,
} from "../../features/crm/api";
import {
  ChannelBadge,
  DateText,
  Money,
  Num,
  Pagination,
  StageBadge,
  TestBadge,
  useBilingual,
} from "../../features/crm/components";
import {
  DrillContext,
  type DrillTarget,
  InDrawerContext,
  RecordLink,
  type RecordTarget,
  recordPath,
  type SalesDrillAmount,
} from "../../features/crm/drill";
import { AuditEventView } from "../admin/AuditPage";
import { UserDetailView } from "../admin/UsersPages";
import { CallDrawerView, CallsDrill } from "../calls/CallHistoryPages";
import { FinancialClassBadge, Incomplete } from "../../features/crm/finance";
import {
  CollectionBasisBadge,
  NATIVE_SOURCE,
  PaymentRecordStatus,
  SaleOrderStatusBadge,
  SalePaymentStatusBadge,
  SaleVerification,
  SourceStatusText,
} from "../../features/crm/OrderFinancial";
import { CustomerDetailView } from "./CustomersPages";
import { ProductDetailView } from "./ProductsPages";
import { OpportunityDetailView, QuoteDetailView } from "./QuotesPages";
import { IdentityReviewItem, SuggestionItem } from "./ReviewPages";
import { PaymentDetailView, SaleDetailView, useMethodLabel } from "./SalesPages";
import { unrecognised } from "../../lib/labels";
import { CheckoutDetailView } from "../shopify/CheckoutDetail";
import { ShopifyHistoryOrderView } from "../shopify/ShopifyHistoryPage";
import { CaseDetailView } from "./CasesPages";
import { OrderDetailView } from "./OrdersPages";
import { QuotationDetailView } from "./QuotationsPages";
import { ReservationDetailView } from "./ReservationsPages";

const PAGE_SIZE = 25;
const NO_LAYERS: DrillTarget[] = [];

interface DrillState {
  path: string;
  /** Every opened layer, including those Back has hidden (kept for Forward). */
  entries: DrillTarget[];
  /** How many layers are shown. */
  depth: number;
}

function asObject(state: unknown): Record<string, unknown> {
  return state && typeof state === "object" ? (state as Record<string, unknown>) : {};
}

/** The drawer depth recorded in a history entry's state (0: no drawer). */
function drillDepth(state: unknown): number {
  const value = asObject(state).drill;
  return typeof value === "number" && Number.isInteger(value) && value > 0 ? value : 0;
}

const RECORD_KINDS = new Set([
  "sale",
  "customer",
  "product",
  "quote",
  "payment",
  "opportunity",
  "checkout",
  "order",
  "quotation",
  "reservation",
  "case",
  "shopifyOrder",
  "call",
  "user",
  "audit",
]);

function isRecordTarget(target: DrillTarget): target is RecordTarget {
  return RECORD_KINDS.has(target.kind);
}

/**
 * Hosts the drawer for a screen: `open` starts a drill-down, records stack on top of it.
 *
 * Browser history (2026-12-18): every layer is a history entry on the same page (`state.drill`
 * = the layer's depth), so the browser's Back and Forward buttons — and the drawer's own back
 * button — move between layers, and Back from the first layer closes the drawer instead of
 * leaving the page. Layers popped by Back stay available for Forward until a new record is
 * opened. When the content holds unsaved changes, Back asks first (the history position is
 * restored while the question is open). Closing the drawer unwinds its history entries. The
 * top record can be opened in a new tab (its own page), and record links inside the drawer are
 * real links (Ctrl/middle click opens a new tab).
 *
 * `keepLayers` (the application-wide drawer and the Customers page): records underneath stay
 * mounted while a record is open on top, so "back" returns to them exactly as left (open tab,
 * page, scroll position). The drawer closes when the route changes.
 */
export function DrillProvider({
  children,
  keepLayers = false,
}: {
  children: ReactNode;
  keepLayers?: boolean;
}) {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const { pathname } = location;
  const historyDepth = drillDepth(location.state);
  // The stack belongs to the page it was opened on: a link that leaves the page (for example
  // "open the review queue") closes the drawer.
  const [state, setState] = useState<DrillState>({ path: pathname, entries: [], depth: 0 });
  // The latest state for event handlers and the history effect (updated before effects run).
  const current = useRef(state);
  useLayoutEffect(() => {
    current.current = state;
  });
  const drawer = useRef<DrawerControl | null>(null);
  const skipGuard = useRef(false);
  // Follow the browser's Back and Forward (and our own history moves).
  useEffect(() => {
    const now = current.current;
    if (now.path !== pathname) {
      setState({ path: pathname, entries: [], depth: 0 });
      return;
    }
    const target = Math.min(historyDepth, now.entries.length);
    if (target === now.depth) return;
    if (target < now.depth && !skipGuard.current && drawer.current?.dirty()) {
      // Unsaved changes: return to the current layer and ask before going back.
      const steps = now.depth - target;
      navigate(steps);
      drawer.current.guard(() => {
        skipGuard.current = true;
        navigate(-steps);
      });
      return;
    }
    skipGuard.current = false;
    setState({ ...now, depth: target });
  }, [location.key, pathname, historyDepth, navigate]);
  const stack = state.path === pathname ? state.entries.slice(0, state.depth) : NO_LAYERS;
  const scrolls = useRef<number[]>([]);
  const depth = useRef(0);
  const api = useMemo(() => {
    const body = () =>
      document.querySelector<HTMLElement>('[data-testid="drill-drawer-body"]') ?? null;
    const enter = (entries: DrillTarget[]) => {
      setState({ path: pathname, entries, depth: entries.length });
      navigate(
        { pathname, search: location.search, hash: location.hash },
        { state: { ...asObject(location.state), drill: entries.length } },
      );
    };
    return {
      open: (target: DrillTarget) => {
        scrolls.current = [];
        enter([target]);
      },
      push: (target: DrillTarget) => {
        if (depth.current > 0) scrolls.current[depth.current - 1] = body()?.scrollTop ?? 0;
        const now = current.current;
        const kept = now.path === pathname ? now.entries.slice(0, now.depth) : NO_LAYERS;
        enter([...kept, target]);
      },
    };
  }, [pathname, location.search, location.hash, location.state, navigate]);
  useLayoutEffect(() => {
    const previous = depth.current;
    depth.current = stack.length;
    if (!keepLayers || stack.length === 0) return;
    const element = document.querySelector<HTMLElement>('[data-testid="drill-drawer-body"]');
    if (!element) return;
    // A new record starts at the top; going back restores where the record below was left.
    element.scrollTop = stack.length > previous ? 0 : (scrolls.current[stack.length - 1] ?? 0);
  }, [stack.length, keepLayers]);
  const close = () => {
    const now = current.current;
    skipGuard.current = true;
    if (historyDepth > 0 && historyDepth >= now.depth) navigate(-historyDepth);
    else setState({ ...now, depth: 0 });
  };
  const back = () => {
    skipGuard.current = true;
    if (historyDepth > 0) navigate(-1);
    else setState((now) => ({ ...now, depth: Math.max(0, now.depth - 1) }));
  };
  const top = stack[stack.length - 1];
  const titles: Record<string, string> = {
    sale: t("crm.drill.orderDetails"),
    customer: t("crm.customers.profile"),
    product: t("crm.products.details"),
    quote: t("crm.quotes.details"),
    payment: t("crm.payments.details"),
    opportunity: t("crm.opportunities.details"),
    checkout: t("shopify.checkouts.detail.title"),
    order: t("orders.orders.details"),
    quotation: t("orders.quotations.details"),
    reservation: t("orders.reservations.details"),
    case: t("orders.cases.details"),
    shopifyOrder: t("shopifyHistory.detail.title"),
    call: t("history.details"),
    user: t("users.details"),
    audit: t("audit.details"),
  };
  const title = top ? ("title" in top ? top.title : titles[top.kind]) : "";
  const topPath = top && isRecordTarget(top) ? recordPath(top) : null;
  return (
    <DrillContext.Provider value={api}>
      {children}
      <SideDrawer
        open={stack.length > 0}
        onClose={close}
        onBack={stack.length > 1 ? back : undefined}
        controlRef={drawer}
        headerActions={
          topPath ? (
            <a
              href={topPath}
              target="_blank"
              rel="noopener"
              className="inline-flex size-9 shrink-0 items-center justify-center rounded-control text-fg-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-gold"
              aria-label={t("drawer.openInNewTab")}
              title={t("drawer.openInNewTab")}
              data-testid="drill-drawer-new-tab"
            >
              <ExternalLink aria-hidden className="size-5" />
            </a>
          ) : undefined
        }
        title={title}
        testId="drill-drawer"
        focusKey={`${stack.length}:${JSON.stringify(stack.at(-1) ?? null)}`}
      >
        <InDrawerContext.Provider value={true}>
          {keepLayers
            ? stack.map((target, index) => (
                <div
                  key={index}
                  hidden={index !== stack.length - 1}
                  data-testid={`drill-layer-${index}`}
                >
                  <DrillContent target={target} />
                </div>
              ))
            : top && <DrillContent key={stack.length} target={top} />}
        </InDrawerContext.Provider>
      </SideDrawer>
    </DrillContext.Provider>
  );
}

function DrillContent({ target }: { target: DrillTarget }) {
  switch (target.kind) {
    case "sales":
      return <SalesDrill params={target.params} amount={target.amount ?? "net"} />;
    case "payments":
      return <PaymentsDrill params={target.params} />;
    case "buyers":
      return <BuyersDrill params={target.params} />;
    case "contacts":
      return <ContactsDrill params={target.params} />;
    case "productSales":
      return <ProductSalesDrill params={target.params} />;
    case "identityReviews":
      return <IdentityReviewsDrill params={target.params} />;
    case "productReviews":
      return <ProductReviewsDrill params={target.params} />;
    case "quotes":
      return <QuotesDrill params={target.params} />;
    case "calls":
      return <CallsDrill params={target.params} />;
    case "sale":
      return <SaleDetailView saleKey={target.key} layout="drawer" />;
    case "customer":
      return <CustomerDetailView customerId={target.id} layout="drawer" />;
    case "product":
      return <ProductDetailView productKey={target.key} layout="drawer" />;
    case "quote":
      return <QuoteDetailView quoteKey={target.key} layout="drawer" />;
    case "payment":
      return <PaymentDetailView paymentKey={target.key} />;
    case "opportunity":
      return <OpportunityDetailView opportunityId={target.id} />;
    case "checkout":
      return <CheckoutDetailView checkoutKey={target.key} />;
    case "order":
      return <OrderDetailView orderId={target.id} layout="drawer" />;
    case "quotation":
      return <QuotationDetailView quotationId={target.id} layout="drawer" />;
    case "reservation":
      return <ReservationDetailView reservationId={target.id} layout="drawer" />;
    case "case":
      return <CaseDetailView caseId={target.id} layout="drawer" />;
    case "shopifyOrder":
      return <ShopifyHistoryOrderView orderKey={target.key} layout="drawer" />;
    case "call":
      return <CallDrawerView callId={target.id} scope={target.scope} />;
    case "user":
      return <UserDetailView userId={target.id} layout="drawer" />;
    case "audit":
      return <AuditEventView event={target.event} />;
  }
}

/** Records and total of the whole selection (backend summary), above the list. */
function SummaryBar({ children }: { children: ReactNode }) {
  return (
    <div
      className="mb-3 flex flex-wrap items-baseline gap-x-6 gap-y-2 rounded-card border border-line bg-surface-2/60 px-4 py-3 text-sm"
      data-testid="drill-summary"
    >
      {children}
    </div>
  );
}

function SummaryItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="flex items-baseline gap-2">
      <span className="text-fg-muted">{label}</span>
      <span className="font-semibold text-fg">{children}</span>
    </span>
  );
}

function usePaged<T>(
  key: string,
  params: Record<string, unknown>,
  fetcher: (page: number) => Promise<T>,
) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["crm", "drill", key, params, page],
    queryFn: () => fetcher(page),
    placeholderData: keepPreviousData,
  });
  return { query, page, setPage };
}

function ListState({
  query,
  empty,
}: {
  query: { error: unknown; isPending: boolean };
  empty: boolean;
}) {
  const { t } = useTranslation();
  return (
    <>
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {!query.isPending && !query.error && empty && (
        <EmptyState icon={Inbox}>{t("crm.drill.empty")}</EmptyState>
      )}
    </>
  );
}

function SalesDrill({
  params,
  amount,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
  amount: SalesDrillAmount;
}) {
  const { t } = useTranslation();
  const method = useMethodLabel();
  const { query, page, setPage } = usePaged("sales", { ...params, amount }, (p) =>
    fetchSales({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  const summary = data?.summary;
  const total =
    amount === "receivable"
      ? summary?.receivables_value
      : amount === "collected"
        ? summary?.collected_value
        : summary?.order_value;
  const reasons =
    amount === "receivable"
      ? summary?.incomplete.receivables_value
      : amount === "collected"
        ? summary?.incomplete.completed_collected_value
        : summary?.incomplete.order_value;
  const amountLabel =
    amount === "receivable"
      ? t("crm.figures.receivables")
      : amount === "collected"
        ? t("crm.figures.recordedCollected")
        : null;
  return (
    <div>
      {summary && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.records")}>
            <Num value={data.count} />
          </SummaryItem>
          <SummaryItem label={amountLabel ?? t("crm.drill.total")}>
            <Money value={total} currency={summary.currency} />
          </SummaryItem>
          {summary.suspected_test_orders > 0 && (
            <SummaryItem label={t("crm.drill.suspectedIncluded")}>
              <Num value={summary.suspected_test_orders} />
            </SummaryItem>
          )}
          <Incomplete reasons={reasons} />
        </SummaryBar>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-sales">
            <thead>
              <tr>
                <th>{t("crm.columns.reference")}</th>
                <th>{t("crm.columns.date")}</th>
                <th>{t("crm.columns.source")}</th>
                <th>{t("crm.columns.status")}</th>
                <th>{amountLabel ?? t("crm.columns.amount")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.sale_key}>
                  <td>
                    <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                      {row.source_reference || t("crm.drill.openRecord")}
                    </RecordLink>
                    {row.is_suspected_test && (
                      <span className="ms-2">
                        <TestBadge suspected />
                      </span>
                    )}
                    {row.customer_name && (
                      <p className="text-xs text-fg-muted">{row.customer_name}</p>
                    )}
                  </td>
                  <td>
                    <DateText value={row.sale_date} />
                  </td>
                  <td>
                    {row.channel_code || row.source_system === "engagement_center" ? (
                      <ChannelBadge code={row.channel_code} source={row.source_system} />
                    ) : (
                      <span className="text-fg-muted">{t("crm.source.historical")}</span>
                    )}
                  </td>
                  <td>
                    <span className="flex flex-wrap gap-1">
                      {row.channel_code || row.source_system === NATIVE_SOURCE ? (
                        <SaleOrderStatusBadge sale={row} />
                      ) : (
                        <FinancialClassBadge
                          value={row.financial_class}
                          source={row.source_system}
                        />
                      )}
                      <SalePaymentStatusBadge sale={row} />
                      <SaleVerification status={row.verification_status} />
                    </span>
                    {/* Website codes as recorded there; a direct sale's statuses are the badges. */}
                    {row.source_system !== NATIVE_SOURCE &&
                      (row.source_order_status || row.source_payment_status) && (
                        <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-fg-muted">
                          {row.source_order_status && (
                            <SourceStatusText code={row.source_order_status} domain="order" />
                          )}
                          {row.source_payment_status && (
                            <SourceStatusText code={row.source_payment_status} domain="payment" />
                          )}
                        </p>
                      )}
                    {row.payment_method && (
                      <p className="text-xs text-fg-muted">{method(row.payment_method)}</p>
                    )}
                  </td>
                  <td>
                    <Money
                      value={
                        amount === "receivable"
                          ? row.receivable_amount
                          : amount === "collected"
                            ? row.collected_amount
                            : row.net_amount
                      }
                      currency={row.currency}
                    />
                    {amount === "collected" && (
                      <p className="mt-1">
                        <CollectionBasisBadge basis={row.collection_basis} />
                      </p>
                    )}
                    {amount === "receivable" && row.receivable_amount === null && (
                      <p className="text-xs text-gold">{t("crm.sales.notVerifiable")}</p>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function PaymentsDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const method = useMethodLabel();
  const { query, page, setPage } = usePaged("payments", params, (p) =>
    fetchPayments({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  const totals = data?.list_totals;
  const flags = data?.summary.incomplete ?? {};
  const toVerify = params.basis === "to_verify";
  const reasons = toVerify
    ? undefined
    : params.basis === "net"
      ? flags.net_collections_value
      : flags.gross_collections_value;
  return (
    <div>
      {data && totals && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.records")}>
            <Num value={totals.records} />
          </SummaryItem>
          <SummaryItem label={t("crm.drill.total")}>
            <Money value={totals.amount} currency={data.summary.collections_currency} />
          </SummaryItem>
          <Incomplete reasons={reasons} />
        </SummaryBar>
      )}
      {params.basis === "net" && (data?.summary.returned_without_refund_record ?? 0) > 0 && (
        <p className="ui-hint mb-3">
          {t("crm.financeNotes.returnedWithoutRefund", {
            count: data?.summary.returned_without_refund_record,
          })}
        </p>
      )}
      {toVerify && (data?.summary.payments_to_verify_without_amount ?? 0) > 0 && (
        <p className="ui-hint mb-3" data-testid="to-verify-without-amount">
          {t("crm.financeNotes.paidWithoutAmount", {
            count: data?.summary.payments_to_verify_without_amount,
          })}
        </p>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-payments">
            <thead>
              <tr>
                <th>{t("crm.columns.date")}</th>
                <th>{t("crm.columns.reference")}</th>
                <th>{t("crm.columns.type")}</th>
                <th>{t("crm.columns.status")}</th>
                <th>{t("crm.columns.amount")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.payment_key}>
                  <td>
                    <RecordLink
                      to={{ kind: "payment", key: row.payment_key }}
                      label={t("crm.payments.open")}
                    >
                      <DateText value={row.occurred_date} />
                    </RecordLink>
                  </td>
                  <td>
                    <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                      {row.sale_reference || t("crm.drill.openRecord")}
                    </RecordLink>
                    {row.channel_code || row.source_system === "engagement_center" ? (
                      <p className="mt-1">
                        <ChannelBadge code={row.channel_code} source={row.source_system} />
                      </p>
                    ) : (
                      <p className="text-xs text-fg-muted">{t("crm.source.historical")}</p>
                    )}
                  </td>
                  <td>
                    {t(`crm.paymentKind.${row.kind}`, { defaultValue: unrecognised(t, row.kind) })}
                    <p className="text-xs text-fg-muted">{method(row.method)}</p>
                  </td>
                  <td>
                    <PaymentRecordStatus row={row} withBasis={false} />
                    {row.verification && row.source_system !== NATIVE_SOURCE && (
                      <p className="mt-1">
                        <CollectionBasisBadge basis={row.verification} />
                      </p>
                    )}
                  </td>
                  <td>
                    <Money
                      value={
                        row.kind === "refund" && row.amount !== null
                          ? -Math.abs(row.amount)
                          : row.amount
                      }
                      currency={row.currency}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function BuyersDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const { query, page, setPage } = usePaged("buyers", params, (p) =>
    fetchBuyers({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  return (
    <div>
      <p className="ui-hint mb-3">
        {params.product ? t("crm.product360.buyersHint") : t("crm.drill.buyersHint")}
      </p>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.customers")}>
            <Num value={data.summary.customers} />
          </SummaryItem>
          <SummaryItem label={t("crm.drill.qualifyingPurchases")}>
            <Num value={data.summary.purchases} />
          </SummaryItem>
          {data.summary.value !== null && (
            <SummaryItem label={t("crm.drill.total")}>
              <Money value={data.summary.value} />
            </SummaryItem>
          )}
        </SummaryBar>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-buyers">
            <thead>
              <tr>
                <th>{t("crm.columns.customer")}</th>
                <th>{t("crm.columns.stage")}</th>
                <th>{t("crm.drill.qualifyingPurchases")}</th>
                <th>{t("crm.columns.lastSale")}</th>
                {data.summary.value !== null && <th>{t("crm.columns.amount")}</th>}
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.customer_id}>
                  <td>
                    <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                      {row.display_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  </td>
                  <td>
                    <StageBadge stage={row.lifecycle_stage} />
                  </td>
                  <td>
                    <Num value={row.purchases} />
                  </td>
                  <td>
                    <DateText value={row.last_purchase_date} />
                  </td>
                  {data.summary.value !== null && (
                    <td>
                      <Money value={row.value} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function ContactsDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const { query, page, setPage } = usePaged("contacts", params, (p) =>
    fetchCustomers({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  return (
    <div>
      <p className="ui-hint mb-3">{t("crm.drill.contactsHint")}</p>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.records")}>
            <Num value={data.count} />
          </SummaryItem>
        </SummaryBar>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-contacts">
            <thead>
              <tr>
                <th>{t("crm.columns.customer")}</th>
                <th>{t("crm.columns.stage")}</th>
                <th>{t("crm.columns.source")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.customer_id}>
                  <td>
                    <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                      {row.display_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  </td>
                  <td>
                    <StageBadge stage={row.lifecycle_stage} />
                  </td>
                  <td>
                    <span className="flex flex-wrap gap-1">
                      {(row.channel_codes ?? []).map((code) => (
                        <ChannelBadge key={code} code={code} />
                      ))}
                      {(row.channel_codes ?? []).length === 0 && (
                        <span className="text-fg-muted">
                          {t(`crm.source.${row.source_system}`, {
                            defaultValue: row.source_system,
                          })}
                        </span>
                      )}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function ProductSalesDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const name = useBilingual();
  const { query, page, setPage } = usePaged("productSales", params, (p) =>
    fetchProductSales({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  const productKey = data?.results[0]?.product_key;
  return (
    <div>
      <p className="ui-hint mb-3">
        {params.product ? t("crm.product360.linesHint") : t("crm.drill.productHint")}
      </p>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.orders")}>
            <Num value={data.summary.orders} />
          </SummaryItem>
          <SummaryItem label={t("crm.drill.units")}>
            <Num value={data.summary.units} />
          </SummaryItem>
          <SummaryItem label={t("crm.drill.lineTotal")}>
            <Money value={data.summary.value} currency={data.summary.currency} />
          </SummaryItem>
          {data.summary.suspected_test_orders > 0 && (
            <SummaryItem label={t("crm.drill.suspectedIncluded")}>
              <Num value={data.summary.suspected_test_orders} />
            </SummaryItem>
          )}
        </SummaryBar>
      )}
      {productKey && !params.product && (
        <p className="mb-3 text-sm">
          <RecordLink to={{ kind: "product", key: productKey }}>
            {t("crm.drill.openProduct")}
          </RecordLink>
        </p>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-product-sales">
            <thead>
              <tr>
                <th>{t("crm.columns.reference")}</th>
                <th>{t("crm.columns.date")}</th>
                <th>{t("crm.columns.product")}</th>
                <th>{t("crm.products.quantity")}</th>
                <th>{t("crm.sales.lineTotal")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.line_key}>
                  <td>
                    <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                      {row.source_reference || t("crm.drill.openRecord")}
                    </RecordLink>
                    {row.is_suspected_test && (
                      <span className="ms-2">
                        <TestBadge suspected />
                      </span>
                    )}
                  </td>
                  <td>
                    <DateText value={row.sale_date} />
                  </td>
                  <td>{name(row.title_ar, row.title_en)}</td>
                  <td>
                    <Num value={row.quantity ?? null} />
                  </td>
                  <td>
                    <Money value={row.line_total} currency={row.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function IdentityReviewsDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const { query, page, setPage } = usePaged("identityReviews", params, (p) =>
    fetchIdentityReviews({ ...params, status: "open", page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  return (
    <div>
      <p className="ui-hint mb-3">{t("crm.review.identitiesHint")}</p>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.openItems")}>
            <Num value={data.count} />
          </SummaryItem>
        </SummaryBar>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && data.results.length === 0 && (
        <EmptyState icon={CheckCheck}>{t("crm.empty.reviews")}</EmptyState>
      )}
      {data && data.results.length > 0 && (
        <ul className="space-y-4" data-testid="drill-identity-reviews">
          {data.results.map((review) => (
            <IdentityReviewItem key={review.id} review={review} />
          ))}
        </ul>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function ProductReviewsDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const { query, page, setPage } = usePaged("productReviews", params, (p) =>
    fetchProductSuggestions({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  return (
    <div>
      <p className="ui-hint mb-3">{t("crm.review.productsHint")}</p>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.proposedMasters")}>
            <Num value={data.count} />
          </SummaryItem>
        </SummaryBar>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && data.results.length === 0 && (
        <EmptyState icon={CheckCheck}>{t("crm.empty.reviews")}</EmptyState>
      )}
      {data && data.results.length > 0 && (
        <ul className="space-y-4" data-testid="drill-product-reviews">
          {data.results.map((suggestion) => (
            <SuggestionItem key={suggestion.master_product_id} suggestion={suggestion} />
          ))}
        </ul>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}

function QuotesDrill({
  params,
}: {
  params: Record<string, string | number | boolean | null | undefined>;
}) {
  const { t } = useTranslation();
  const name = useBilingual();
  const { query, page, setPage } = usePaged("quotes", params, (p) =>
    fetchQuotes({ ...params, page: p, page_size: PAGE_SIZE }),
  );
  const data = query.data;
  return (
    <div>
      {data && (
        <SummaryBar>
          <SummaryItem label={t("crm.drill.records")}>
            <Num value={data.count} />
          </SummaryItem>
        </SummaryBar>
      )}
      <ListState query={query} empty={data?.count === 0} />
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="drill-quotes">
            <thead>
              <tr>
                <th>{t("crm.columns.reference")}</th>
                <th>{t("crm.columns.date")}</th>
                <th>{t("crm.columns.product")}</th>
                <th>{t("crm.columns.status")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((row) => (
                <tr key={row.quote_key}>
                  <td>
                    <RecordLink to={{ kind: "quote", key: row.quote_key }}>
                      {row.source_reference || t("crm.drill.openRecord")}
                    </RecordLink>
                    <p className="mt-1">
                      <ChannelBadge code={row.channel_code} />
                    </p>
                  </td>
                  <td>
                    <DateText value={row.requested_at} />
                  </td>
                  <td>
                    {row.product_key
                      ? name(row.product_name_ar, row.product_name_en)
                      : t("crm.quotes.general")}
                  </td>
                  <td>
                    <span dir="ltr">{row.source_status || "—"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />}
    </div>
  );
}
