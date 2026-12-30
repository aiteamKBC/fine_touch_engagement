/**
 * Customer 360 sections: orders, payments and refunds, quotation requests and opportunities,
 * calls and follow-ups, and activity. Shown on the customer page and in the side drawer.
 *
 * Every list is one customer's records as the backend links them (`customer_id` only, never a
 * name match) under the selected sales channel; amounts and statuses follow the dashboard rules
 * (API_CONTRACTS §6.4). Records open on top of the customer inside the drawer (RecordLink).
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type KeyboardEvent, type ReactNode, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Badge, EmptyState, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import {
  fetchCustomerSales,
  fetchOpportunities,
  fetchPayments,
  fetchQuotes,
  fetchTimeline,
  type OpportunityRow,
  type SaleRow,
  type SalesPage,
} from "../../features/crm/api";
import { useChannel } from "../../features/crm/channel";
import {
  ChannelBadge,
  DateText,
  Ltr,
  Money,
  Num,
  OrderStatusBadge,
  Pagination,
  PERM,
  RemovedFromWebsiteBadge,
  TestBadge,
  useBilingual,
  useCan,
} from "../../features/crm/components";
import { RecordLink } from "../../features/crm/drill";
import { FinancialClassBadge, Incomplete } from "../../features/crm/finance";
import {
  CollectionBasisBadge,
  NATIVE_SOURCE,
  PaymentRecordStatus,
  SaleOrderStatusBadge,
  SalePaymentStatusBadge,
  SaleVerification,
  SourceStatusText,
  UnifiedPaymentStatusBadge,
} from "../../features/crm/OrderFinancial";
import { useCustomerCheckouts } from "../../features/shopify/api";
import { CustomerCheckoutsTable } from "../../features/shopify/components";
import { CustomerFollowUp } from "./CustomerFollowUp";
import { useMethodLabel } from "./SalesPages";
import { unrecognised } from "../../lib/labels";

const PAGE_SIZE = 10;

export type CustomerTab =
  | "overview"
  | "orders"
  | "salesDesk"
  | "payments"
  | "contacts"
  | "notes"
  | "quotes"
  | "calls"
  | "conversations"
  | "activity";

/** Accessible tab strip (arrow keys follow the reading direction); scrolls on small screens. */
export function ProfileTabs({
  tabs,
  active,
  onChange,
  idBase,
}: {
  tabs: { key: CustomerTab; label: string }[];
  active: CustomerTab;
  onChange: (tab: CustomerTab) => void;
  idBase: string;
}) {
  const { i18n } = useTranslation();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const onKeyDown = (event: KeyboardEvent) => {
    const index = tabs.findIndex((tab) => tab.key === active);
    const forward = i18n.dir() === "rtl" ? "ArrowLeft" : "ArrowRight";
    const back = i18n.dir() === "rtl" ? "ArrowRight" : "ArrowLeft";
    let next = -1;
    if (event.key === forward) next = (index + 1) % tabs.length;
    else if (event.key === back) next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    const key = tabs[next]?.key;
    if (!key) return;
    event.preventDefault();
    onChange(key);
    refs.current[key]?.focus();
  };
  return (
    <div
      role="tablist"
      className="-mx-1 flex gap-1 overflow-x-auto border-b border-line px-1"
      onKeyDown={onKeyDown}
      data-testid="customer-tabs"
    >
      {tabs.map((tab) => {
        const selected = tab.key === active;
        return (
          <button
            key={tab.key}
            ref={(element) => {
              refs.current[tab.key] = element;
            }}
            type="button"
            role="tab"
            id={`${idBase}-tab-${tab.key}`}
            aria-selected={selected}
            aria-controls={`${idBase}-panel-${tab.key}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(tab.key)}
            data-testid={`customer-tab-${tab.key}`}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-gold ${
              selected ? "border-walnut text-fg" : "border-transparent text-fg-muted hover:text-fg"
            }`}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

/** Page number that starts again at 1 whenever the selected sales channel changes. */
function useChannelPage(): [number, (page: number) => void, string] {
  const { channel } = useChannel();
  const [paging, setPaging] = useState({ channel, page: 1 });
  const page = paging.channel === channel ? paging.page : 1;
  return [page, (next: number) => setPaging({ channel, page: next }), channel];
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h4 className="mb-3 text-sm font-semibold text-fg">{children}</h4>;
}

export function Summary({ children }: { children: ReactNode }) {
  return (
    <div
      className="mb-4 flex flex-wrap items-baseline gap-x-6 gap-y-2 rounded-card border border-line bg-surface-2/60 px-4 py-3 text-sm"
      data-testid="customer-section-summary"
    >
      {children}
    </div>
  );
}

export function SummaryItem({
  label,
  children,
  testId,
}: {
  label: string;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <span className="flex items-baseline gap-2" data-testid={testId}>
      <span className="text-fg-muted">{label}</span>
      <span className="font-semibold text-fg">{children}</span>
    </span>
  );
}

function Loading({ query }: { query: { error: unknown; isPending: boolean } }) {
  return (
    <>
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
    </>
  );
}

function Source({ code, source }: { code: string | null | undefined; source?: string | null }) {
  const { t } = useTranslation();
  return code || source === "engagement_center" ? (
    <ChannelBadge code={code} source={source} />
  ) : (
    <span className="text-fg-muted">{t("crm.source.historical")}</span>
  );
}

// --- purchases -----------------------------------------------------------------------------------
/**
 * One row per sale key. The unified sales view already holds every source once — website orders
 * (`<channel>:…`), historical sales (`historical_import:…`) and direct Engagement Center orders
 * (`engagement_center:<order id>`, unified.0005) — and maps a merged customer's records to the
 * surviving customer (unified.0006). Native orders are therefore never fetched a second time from
 * the sales documents; this guard only protects the screen against a repeated row.
 */
export function uniquePurchases(rows: SaleRow[]): SaleRow[] {
  const seen = new Set<string>();
  return rows.filter((row) => {
    if (seen.has(row.sale_key)) return false;
    seen.add(row.sale_key);
    return true;
  });
}

/** Order status: the website's or the direct order's own status, never "Completed" for "Delivered". */
function PurchaseOrderStatus({ row }: { row: SaleRow }) {
  const native = row.source_system === NATIVE_SOURCE;
  if (!row.channel_code && !native) {
    return <FinancialClassBadge value={row.financial_class} source={row.source_system} />;
  }
  return (
    <span className="flex flex-col items-start gap-1">
      <SaleOrderStatusBadge sale={row} />
      {/* The website's own wording (e.g. Delivered) where the unified status groups it. */}
      {!native && row.source_order_status && (
        <span className="text-xs text-fg-muted">
          <SourceStatusText code={row.source_order_status} domain="order" />
        </span>
      )}
    </span>
  );
}

/**
 * Payment status, kept apart from verification:
 * - an owner-approved historical settlement is shown as such (never as money received now);
 * - money recorded as paid but not verified is never shown as "Paid";
 * - a partly paid order is never shown as unpaid (when the amounts are not visible, the grouped
 *   "Unpaid or partly paid" label is used).
 */
function PurchasePaymentStatus({ row }: { row: SaleRow }) {
  const { t } = useTranslation();
  const native = row.source_system === NATIVE_SOURCE;
  const shownStatus = native
    ? (row.source_payment_status ?? row.payment_status)
    : row.payment_status;
  let status: ReactNode;
  if (row.collection_basis === "historical_settlement") {
    status = (
      <>
        <Badge tone="sky">
          <span data-testid="purchase-settlement">
            {t("crm.customer360.purchases.settledHistorical")}
          </span>
        </Badge>
        <span className="text-xs text-fg-muted">
          {t("crm.customer360.purchases.originalPaymentStatus")}:{" "}
          {t(`crm.paymentStatus.${row.payment_status}`, {
            defaultValue: unrecognised(t, row.payment_status),
          })}
        </span>
      </>
    );
  } else if (shownStatus === "paid" && row.collection_basis === "recorded_unverified") {
    status = (
      <Badge tone="amber">
        <span data-testid="purchase-recorded-unverified">
          {t("crm.customer360.purchases.recordedPaidUnverified")}
        </span>
      </Badge>
    );
  } else if (!native && row.payment_status === "unpaid") {
    status =
      row.collected_amount === null ? (
        <UnifiedPaymentStatusBadge status="unpaid" />
      ) : row.collected_amount > 0 ? (
        <Badge tone="amber">
          <span data-testid="purchase-partly-paid">
            {t("crm.nativePaymentStatus.partially_paid")}
          </span>
        </Badge>
      ) : (
        <SalePaymentStatusBadge sale={row} />
      );
  } else {
    status = <SalePaymentStatusBadge sale={row} />;
  }
  return (
    <span className="flex flex-col items-start gap-1" data-testid="purchase-payment">
      <span className="flex flex-wrap items-center gap-1">
        {status}
        {row.collection_basis !== "historical_settlement" && (
          <SaleVerification status={row.verification_status} />
        )}
      </span>
    </span>
  );
}

function PurchasesSummary({ data }: { data: SalesPage }) {
  const { t } = useTranslation();
  const summary = data.summary;
  const parts = [
    ["websiteOrders", summary.website_orders],
    ["directOrders", summary.direct_orders],
    ["historicalSales", summary.historical_sales],
  ] as const;
  return (
    <Summary>
      <SummaryItem label={t("crm.drill.records")} testId="customer-orders-count">
        <Num value={data.count} />
      </SummaryItem>
      {parts
        .filter(([, value]) => (value ?? 0) > 0)
        .map(([key, value]) => (
          <SummaryItem
            key={key}
            label={t(`crm.customer360.purchases.${key}`)}
            testId={`customer-orders-${key}`}
          >
            <Num value={value} />
          </SummaryItem>
        ))}
    </Summary>
  );
}

export function CustomerOrders({
  customerId,
  showSales,
}: {
  customerId: string;
  showSales: boolean;
}) {
  const { t } = useTranslation();
  const method = useMethodLabel();
  const [page, setPage, channel] = useChannelPage();
  const query = useQuery({
    queryKey: ["crm", "customer", customerId, "orders", channel, page],
    queryFn: () => fetchCustomerSales(customerId, { channel, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const rows = data ? uniquePurchases(data.results) : [];
  return (
    <div className="space-y-3" data-testid="customer-orders">
      <p className="ui-hint">{t("crm.customer360.purchases.scope")}</p>
      {data && data.count > 0 && <PurchasesSummary data={data} />}
      <Loading query={query} />
      {data && data.count === 0 && <EmptyState>{t("crm.customer360.noOrders")}</EmptyState>}
      {rows.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="customer-orders-table">
            <thead>
              <tr>
                <th>{t("crm.columns.reference")}</th>
                <th>{t("crm.columns.date")}</th>
                {showSales && <th className="text-end">{t("crm.columns.amount")}</th>}
                <th>{t("crm.orderFinance.orderStatus")}</th>
                <th>{t("crm.orderFinance.paymentStatus")}</th>
                {showSales && <th className="text-end">{t("crm.orderFinance.recordedPaid")}</th>}
                {showSales && <th className="text-end">{t("crm.figures.outstanding")}</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={row.sale_key}
                  data-testid="customer-order-row"
                  data-source={row.source_system}
                >
                  <td>
                    <span className="flex flex-col items-start gap-1">
                      {/* Order details need the sales permission: agents see the reference only. */}
                      <span className="flex flex-wrap items-center gap-1">
                        {showSales ? (
                          <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                            <Ltr>{row.source_reference || t("crm.drill.openRecord")}</Ltr>
                          </RecordLink>
                        ) : (
                          <Ltr>{row.source_reference || "—"}</Ltr>
                        )}
                        {(row.is_test || row.is_suspected_test) && (
                          <TestBadge suspected={!row.is_test} />
                        )}
                        {row.removed_at_source && <RemovedFromWebsiteBadge />}
                      </span>
                      <Source code={row.channel_code} source={row.source_system} />
                    </span>
                  </td>
                  <td>
                    <DateText value={row.sale_date} />
                  </td>
                  {showSales && (
                    <td className="text-end">
                      <Money value={row.net_amount} currency={row.currency} />
                      {row.net_amount !== null && !row.currency && (
                        <p className="text-xs text-fg-muted" data-testid="purchase-no-currency">
                          {t("crm.customer360.purchases.currencyMissing")}
                        </p>
                      )}
                    </td>
                  )}
                  <td>
                    <PurchaseOrderStatus row={row} />
                  </td>
                  <td>
                    <PurchasePaymentStatus row={row} />
                    {row.payment_method && (
                      <p className="mt-1 text-xs text-fg-muted">{method(row.payment_method)}</p>
                    )}
                  </td>
                  {showSales && (
                    <td className="text-end">
                      <Money value={row.collected_amount} currency={row.currency} />
                      {row.collection_basis && (
                        <p className="mt-1">
                          <CollectionBasisBadge basis={row.collection_basis} />
                        </p>
                      )}
                      {row.collection_basis === "historical_settlement" && (
                        <p className="mt-1 text-xs text-fg-muted">
                          {t("crm.customer360.purchases.settlementNotCash")}
                        </p>
                      )}
                    </td>
                  )}
                  {showSales && (
                    <td className="text-end">
                      {row.financial_class === "confirmed" ? (
                        <>
                          <Money value={row.receivable_amount} currency={row.currency} />
                          {row.receivable_amount === null && (
                            <p className="text-xs text-gold">{t("crm.sales.notVerifiable")}</p>
                          )}
                        </>
                      ) : (
                        "—"
                      )}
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

// --- payments and refunds ------------------------------------------------------------------------
export function CustomerPayments({ customerId }: { customerId: string }) {
  const { t } = useTranslation();
  const method = useMethodLabel();
  const [page, setPage, channel] = useChannelPage();
  const query = useQuery({
    queryKey: ["crm", "customer", customerId, "payments", channel, page],
    queryFn: () => fetchPayments({ channel, customer: customerId, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const summary = data?.summary;
  // Collections in more than one currency are never added together into one total.
  const mixed =
    !!summary &&
    !summary.collections_currency &&
    summary.collections_without_currency === 0 &&
    summary.gross_collections > 0;
  const total = (value: number | null | undefined) => (mixed ? null : value);
  return (
    <div className="space-y-3" data-testid="customer-payments">
      {summary && (
        <Summary>
          <SummaryItem label={t("crm.figures.grossCollections")} testId="customer-gross">
            <Money
              value={total(summary.gross_collections_value)}
              currency={summary.collections_currency}
            />
          </SummaryItem>
          <SummaryItem label={t("crm.figures.confirmedRefunds")} testId="customer-refunds">
            <Money
              value={total(summary.confirmed_refunds_value)}
              currency={summary.collections_currency}
            />
          </SummaryItem>
          <SummaryItem label={t("crm.figures.netCollections")} testId="customer-net">
            <Money
              value={total(summary.net_collections_value)}
              currency={summary.collections_currency}
            />
          </SummaryItem>
          {summary.payments_to_verify > 0 && (
            <SummaryItem label={t("crm.customer360.toVerify")} testId="customer-to-verify">
              <Num value={summary.payments_to_verify} />
            </SummaryItem>
          )}
          <Incomplete reasons={summary.incomplete.net_collections_value} />
          {mixed && (
            <p className="w-full text-xs text-fg-muted" data-testid="customer-mixed-currency">
              {t("crm.customer360.purchases.mixedCurrency")}
            </p>
          )}
        </Summary>
      )}
      <Loading query={query} />
      {data && data.count === 0 && <EmptyState>{t("crm.customer360.noPayments")}</EmptyState>}
      {data && data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="customer-payments-table">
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
                      <Ltr>{row.sale_reference || t("crm.drill.openRecord")}</Ltr>
                    </RecordLink>
                    <p className="mt-1">
                      <Source code={row.channel_code} source={row.source_system} />
                    </p>
                  </td>
                  <td>
                    {t(`crm.paymentKind.${row.kind}`, { defaultValue: unrecognised(t, row.kind) })}
                    {row.method && <p className="text-xs text-fg-muted">{method(row.method)}</p>}
                  </td>
                  <td>
                    {/* A payment recorded here is "awaiting verification" until verified. */}
                    <PaymentRecordStatus row={row} />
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
                    {row.amount_basis === "order_total_due" && (
                      <p className="text-xs text-fg-muted">{t("crm.customer360.orderTotalDue")}</p>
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

// --- abandoned checkouts -------------------------------------------------------------------------
/**
 * Abandoned checkouts of the customer's linked Shopify accounts (shown only to employees who see
 * customers; amounts only to those who see sales amounts). Hidden while there are none.
 */
export function CustomerCheckouts({
  customerId,
  showAmounts,
}: {
  customerId: string;
  showAmounts: boolean;
}) {
  const { t } = useTranslation();
  const can = useCan();
  const allowed = can(PERM.customers);
  const checkouts = useCustomerCheckouts(customerId, allowed);
  if (!allowed || !checkouts.data || checkouts.data.results.length === 0) return null;
  return (
    <section data-testid="customer-checkouts">
      <SectionTitle>{t("shopify.customer360.title")}</SectionTitle>
      <p className="ui-hint mb-3">{t("shopify.customer360.hint")}</p>
      <CustomerCheckoutsTable rows={checkouts.data.results} showAmounts={showAmounts} />
    </section>
  );
}

// --- quotation requests and opportunities --------------------------------------------------------
export function CustomerQuotes({ customerId }: { customerId: string }) {
  const { t } = useTranslation();
  const name = useBilingual();
  const [page, setPage, channel] = useChannelPage();
  const [oppPage, setOppPage] = useChannelPage();
  const quotes = useQuery({
    queryKey: ["crm", "customer", customerId, "quotes", channel, page],
    queryFn: () =>
      fetchQuotes({
        channel,
        customer: customerId,
        include_test: true,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  const opportunities = useQuery({
    queryKey: ["crm", "customer", customerId, "opportunities", channel, oppPage],
    queryFn: () =>
      fetchOpportunities({ channel, customer: customerId, page: oppPage, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-8" data-testid="customer-quotes">
      <section>
        <SectionTitle>{t("crm.customer360.quotesTitle")}</SectionTitle>
        <Loading query={quotes} />
        {quotes.data && quotes.data.count === 0 && (
          <p className="ui-hint">{t("crm.customer360.noQuotes")}</p>
        )}
        {quotes.data && quotes.data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="customer-quotes-table">
              <thead>
                <tr>
                  <th>{t("crm.columns.reference")}</th>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("crm.columns.source")}</th>
                  <th>{t("crm.columns.product")}</th>
                  <th>{t("crm.columns.status")}</th>
                </tr>
              </thead>
              <tbody>
                {quotes.data.results.map((row) => (
                  <tr key={row.quote_key}>
                    <td>
                      <RecordLink to={{ kind: "quote", key: row.quote_key }}>
                        <Ltr>{row.source_reference || t("crm.drill.openRecord")}</Ltr>
                      </RecordLink>
                      {row.is_test && (
                        <span className="ms-2">
                          <TestBadge />
                        </span>
                      )}
                    </td>
                    <td>
                      <DateText value={row.requested_at} />
                    </td>
                    <td>
                      <ChannelBadge code={row.channel_code} />
                    </td>
                    <td>
                      {row.product_key
                        ? name(row.product_name_ar, row.product_name_en)
                        : t("crm.quotes.general")}
                    </td>
                    <td>
                      {row.awaiting_assignment ? (
                        <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>
                      ) : (
                        <Badge>
                          {t(`crm.activityStatus.${(row.source_status ?? "").toLowerCase()}`, {
                            defaultValue: unrecognised(t, row.source_status),
                          })}
                        </Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {quotes.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={quotes.data.count} onPage={setPage} />
        )}
      </section>
      <section>
        <SectionTitle>{t("crm.customer360.opportunitiesTitle")}</SectionTitle>
        <Loading query={opportunities} />
        {opportunities.data && opportunities.data.count === 0 && (
          <p className="ui-hint">{t("crm.customer360.noOpportunities")}</p>
        )}
        {opportunities.data && opportunities.data.results.length > 0 && (
          <OpportunityTable rows={opportunities.data.results} testId="customer-opportunities" />
        )}
        {opportunities.data && (
          <Pagination
            page={oppPage}
            pageSize={PAGE_SIZE}
            count={opportunities.data.count}
            onPage={setOppPage}
          />
        )}
      </section>
    </div>
  );
}

function FollowUpState({ row }: { row: OpportunityRow }) {
  const { t } = useTranslation();
  if (!row.follow_up_due_at) return <>—</>;
  return (
    <span className="flex flex-col gap-1">
      <DateText value={row.follow_up_due_at} />
      {row.follow_up_done_at ? (
        <Badge tone="green">{t("crm.customer360.followUpDone")}</Badge>
      ) : (
        <Badge tone="amber">{t("crm.customer360.followUpOpen")}</Badge>
      )}
    </span>
  );
}

function OpportunityTable({ rows, testId }: { rows: OpportunityRow[]; testId: string }) {
  const { t } = useTranslation();
  return (
    <div className="ui-table-wrap">
      <table className="ui-table" data-testid={testId}>
        <thead>
          <tr>
            <th>{t("crm.columns.date")}</th>
            <th>{t("crm.columns.type")}</th>
            <th>{t("crm.opportunities.interest")}</th>
            <th>{t("crm.columns.status")}</th>
            <th>{t("crm.opportunities.followUp")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>
                <RecordLink
                  to={{ kind: "opportunity", id: row.id }}
                  label={t("crm.opportunities.open")}
                >
                  <DateText value={row.created_at} />
                </RecordLink>
              </td>
              <td>
                {t(`crm.opportunityKind.${row.kind}`, { defaultValue: unrecognised(t, row.kind) })}
              </td>
              <td className="max-w-80 truncate">{row.interest_summary || "—"}</td>
              <td>
                <Badge>
                  {t(`crm.opportunityStatus.${row.status}`, {
                    defaultValue: unrecognised(t, row.status),
                  })}
                </Badge>
              </td>
              <td>
                <FollowUpState row={row} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- calls and follow-ups ------------------------------------------------------------------------
export function CustomerCalls({
  customerId,
  showFollowUps,
  scheduling = null,
}: {
  customerId: string;
  showFollowUps: boolean;
  /** For employees who handle calls: schedule their own follow-up without a call. */
  scheduling?: { active: boolean; hasPhone: boolean } | null;
}) {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  // Call details (with reviews) are an operations view: only those staff open them.
  const canOpenCalls = useCan()("calls.view_operations");
  // Calls belong to no sales channel: every call linked to this customer is listed.
  const calls = useQuery({
    queryKey: ["crm", "customer", customerId, "calls", page],
    queryFn: () =>
      fetchTimeline(customerId, { entry_type: "call_outcome", page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const followUps = useQuery({
    queryKey: ["crm", "customer", customerId, "follow-ups"],
    queryFn: () => fetchOpportunities({ customer: customerId, page: 1, page_size: 100 }),
    enabled: showFollowUps,
  });
  const due = (followUps.data?.results ?? []).filter((row) => row.follow_up_due_at);
  return (
    <div className="space-y-8" data-testid="customer-calls">
      {scheduling && (
        <CustomerFollowUp
          customerId={customerId}
          active={scheduling.active}
          hasPhone={scheduling.hasPhone}
        />
      )}
      <section>
        <SectionTitle>{t("crm.customer360.callsTitle")}</SectionTitle>
        <p className="ui-hint mb-3">{t("crm.customer360.callsScope")}</p>
        <Loading query={calls} />
        {calls.data && calls.data.count === 0 && (
          <p className="ui-hint" data-testid="customer-no-calls">
            {t("crm.customer360.noCalls")}
          </p>
        )}
        {calls.data && calls.data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="customer-calls-table">
              <thead>
                <tr>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("crm.customer360.outcome")}</th>
                </tr>
              </thead>
              <tbody>
                {calls.data.results.map((row) => (
                  <tr key={row.entry_key}>
                    <td>
                      {canOpenCalls && row.entry_key.startsWith("call:") ? (
                        <RecordLink
                          to={{ kind: "call", id: row.entry_key.slice(5), scope: "all" }}
                          label={t("history.details")}
                        >
                          <DateText value={row.occurred_at} />
                        </RecordLink>
                      ) : (
                        <DateText value={row.occurred_at} />
                      )}
                    </td>
                    <td>
                      {t(`outcome.options.${row.status ?? ""}`, {
                        defaultValue: unrecognised(t, row.status),
                      })}
                      {row.is_test && (
                        <span className="ms-2">
                          <TestBadge />
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {calls.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={calls.data.count} onPage={setPage} />
        )}
      </section>
      {showFollowUps && (
        <section>
          <SectionTitle>{t("crm.customer360.followUps")}</SectionTitle>
          <Loading query={followUps} />
          {followUps.data && due.length === 0 && (
            <p className="ui-hint">{t("crm.customer360.noFollowUps")}</p>
          )}
          {due.length > 0 && <OpportunityTable rows={due} testId="customer-follow-ups" />}
        </section>
      )}
    </div>
  );
}

// --- activity ------------------------------------------------------------------------------------
export function CustomerActivity({
  customerId,
  showSales,
  canOpenSales,
  canOpenQuotes,
}: {
  customerId: string;
  showSales: boolean;
  canOpenSales: boolean;
  canOpenQuotes: boolean;
}) {
  const { t } = useTranslation();
  const [page, setPage, channel] = useChannelPage();
  const timeline = useQuery({
    queryKey: ["crm", "customer", customerId, "timeline", channel, page],
    queryFn: () => fetchTimeline(customerId, { channel, page, page_size: 20 }),
    placeholderData: keepPreviousData,
  });
  return (
    <div data-testid="customer-activity">
      {channel !== "all" && <p className="ui-hint mb-3">{t("crm.customer360.activityScope")}</p>}
      <Loading query={timeline} />
      {timeline.data &&
        (timeline.data.results.length === 0 ? (
          <p className="ui-hint">{t("crm.empty.activity")}</p>
        ) : (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="customer-timeline">
              <thead>
                <tr>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("crm.columns.activity")}</th>
                  <th>{t("crm.columns.source")}</th>
                  <th>{t("crm.columns.status")}</th>
                  {showSales && <th>{t("crm.columns.amount")}</th>}
                </tr>
              </thead>
              <tbody>
                {timeline.data.results.map((row) => (
                  <tr key={row.entry_key}>
                    <td>
                      <DateText value={row.occurred_at} />
                    </td>
                    <td>
                      {row.entry_type === "sale" && canOpenSales ? (
                        <RecordLink to={{ kind: "sale", key: row.entry_key }}>
                          {t("crm.activity.sale")}
                        </RecordLink>
                      ) : row.entry_type === "quote_request" && canOpenQuotes ? (
                        <RecordLink to={{ kind: "quote", key: row.entry_key }}>
                          {t("crm.activity.quote_request")}
                        </RecordLink>
                      ) : row.entry_type === "opportunity" &&
                        canOpenQuotes &&
                        row.entry_key.startsWith("opportunity:") ? (
                        <RecordLink to={{ kind: "opportunity", id: row.entry_key.slice(12) }}>
                          {t("crm.activity.opportunity")}
                        </RecordLink>
                      ) : (
                        t(`crm.activity.${row.entry_type}`, { defaultValue: row.entry_type })
                      )}
                      {row.is_test && (
                        <span className="ms-2">
                          <TestBadge />
                        </span>
                      )}
                    </td>
                    <td>
                      {row.channel_code ? (
                        <ChannelBadge code={row.channel_code} />
                      ) : row.source_system === "engagement_center" ? (
                        <ChannelBadge code={null} source="engagement_center" />
                      ) : (
                        <ChannelBadge code={null} />
                      )}
                    </td>
                    <td>
                      {row.entry_type === "sale" && row.financial_class ? (
                        <FinancialClassBadge
                          value={row.financial_class}
                          source={row.source_system}
                        />
                      ) : row.entry_type === "sale" && row.status ? (
                        <OrderStatusBadge status={row.status} />
                      ) : row.entry_type === "call_outcome" ? (
                        t(`outcome.options.${row.status ?? ""}`, {
                          defaultValue: unrecognised(t, row.status),
                        })
                      ) : (
                        t(`crm.activityStatus.${(row.status ?? "").toLowerCase()}`, {
                          defaultValue: unrecognised(t, row.status),
                        })
                      )}
                    </td>
                    {showSales && (
                      <td>
                        <Money value={row.amount} />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      {timeline.data && (
        <Pagination page={page} pageSize={20} count={timeline.data.count} onPage={setPage} />
      )}
    </div>
  );
}
