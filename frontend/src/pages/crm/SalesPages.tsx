/** Unified sales history (channels and historical records), sale details, payments and reports. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Receipt, Wallet } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { dateOrEmpty, useUrlState } from "../../lib/urlState";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";

import {
  Alert,
  Badge,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import {
  fetchPayment,
  fetchPayments,
  fetchSale,
  fetchSales,
  fetchSalesReport,
  type Figures,
  type Query,
  type SaleDetail,
} from "../../features/crm/api";
import { AccessError } from "../../features/crm/access";
import { HistoricalRecordCard } from "../../features/crm/HistoricalCorrection";
import {
  CollectionBasisBadge,
  NATIVE_SOURCE,
  OrderFinancial,
  PaymentRecordStatus,
  SaleOrderStatusBadge,
  SalePaymentStatusBadge,
  SaleVerification,
  SourceStatusText,
  UnifiedPaymentStatusBadge,
} from "../../features/crm/OrderFinancial";
import { RecordLink, type SalesDrillAmount, useDrill } from "../../features/crm/drill";
import { useLang } from "../../features/calls/components";
import { ALL_WEBSITES, HISTORICAL_ONLY, useChannel } from "../../features/crm/channel";
import { SHOPIFY_PERM } from "../../features/shopify/api";
import { SHOPIFY_CHANNEL, ShopifyReportSection } from "../shopify/ShopifyReportPage";
import {
  ChannelBadge,
  ColumnChart,
  DateFilter,
  DateText,
  Filters,
  Item,
  Ltr,
  Money,
  Num,
  OrderStatusBadge,
  Pagination,
  PaymentStatusBadge,
  PERM,
  ProductImage,
  SearchBox,
  SelectFilter,
  RemovedFromWebsiteBadge,
  TestBadge,
  useBilingual,
  useCan,
  useListState,
} from "../../features/crm/components";
import {
  ClassFigures,
  CollectionFigures,
  FINANCIAL_CLASSES,
  FinancialClassBadge,
  FinancialFigures,
  FinancialNotes,
  Incomplete,
} from "../../features/crm/finance";
import { formatDateTime, formatMoney } from "../../lib/format";
import { BackLink } from "./CustomersPages";
import { unrecognised } from "../../lib/labels";
import { ExportButtons } from "../../features/crm/ExportButtons";
import { orderIdFromSaleKey } from "../../features/orders/api";
import { Fact, FACTS_CLASS } from "../../features/orders/components";
import { NativeSaleNotice } from "./OrdersPages";

const PAGE_SIZE = 25;
const ORDER_STATUSES = ["open", "completed", "cancelled", "returned", "unknown"] as const;
const PAYMENT_STATUSES = ["paid", "unpaid", "refunded", "failed", "unknown"] as const;

function useSourceOptions(): [string, string][] {
  const { t } = useTranslation();
  return [
    ["all", t("crm.source.all")],
    ["channels", t("crm.source.channels")],
    ["historical", t("crm.source.historical")],
  ];
}

export function useMethodLabel() {
  const { t } = useTranslation();
  return (method: string | null | undefined) =>
    method ? t(`crm.paymentMethod.${method.toLowerCase()}`, { defaultValue: method }) : "—";
}

/** The figures every sales view distinguishes (never added together). */
export function FigureStrip({ figures }: { figures: Figures }) {
  return (
    <div className="space-y-4">
      <ClassFigures figures={figures} />
      <FinancialNotes figures={figures} />
    </div>
  );
}

export function SalesPage() {
  const { t } = useTranslation();
  const sources = useSourceOptions();
  const method = useMethodLabel();
  const canCustomers = useCan()(PERM.customers);
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    source: "all",
    order_status: "",
    payment_status: "",
    financial_class: "",
    date_from: "",
    date_to: "",
    undated: "",
    source_review: "",
    sort: "-sale_date",
  });
  const query = useQuery({
    queryKey: ["crm", "sales", channel, filters, page],
    queryFn: () => fetchSales({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.sales")}
        description={t("crm.sales.subtitle")}
        actions={
          <ExportButtons
            path="/api/v1/crm/sales/export/"
            params={{ channel, ...filters }}
            testId="sales-export"
          />
        }
      />
      {query.data && <FigureStrip figures={query.data.summary} />}
      <Card>
        <Filters>
          <SearchBox
            label={t("crm.sales.search")}
            value={filters.q}
            onChange={(q) => update({ q })}
          />
          <SelectFilter
            label={t("crm.columns.source")}
            value={filters.source}
            onChange={(source) => update({ source })}
            options={sources}
          />
          <SelectFilter
            label={t("crm.columns.orderStatus")}
            value={filters.order_status}
            onChange={(order_status) => update({ order_status })}
            options={[
              ["", t("common.all")],
              ...ORDER_STATUSES.map((s) => [s, t(`crm.orderStatus.${s}`)] as [string, string]),
            ]}
          />
          <SelectFilter
            label={t("crm.columns.paymentStatus")}
            value={filters.payment_status}
            onChange={(payment_status) => update({ payment_status })}
            options={[
              ["", t("common.all")],
              // The unified "unpaid" status also covers partly paid orders: the label says so.
              ...PAYMENT_STATUSES.map(
                (s) =>
                  [
                    s,
                    s === "unpaid"
                      ? t("crm.sales.paymentFilterUnpaid")
                      : t(`crm.paymentStatus.${s}`),
                  ] as [string, string],
              ),
            ]}
          />
          <SelectFilter
            label={t("crm.columns.financialClass")}
            value={filters.financial_class}
            onChange={(financial_class) => update({ financial_class })}
            options={[
              ["", t("common.all")],
              ...FINANCIAL_CLASSES.map(
                (c) => [c, t(`crm.financialClass.${c}`)] as [string, string],
              ),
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
          <SelectFilter
            label={t("crm.filters.saleDate")}
            value={filters.undated}
            onChange={(undated) => update({ undated })}
            options={[
              ["", t("common.all")],
              ["true", t("crm.filters.undatedOnly")],
            ]}
          />
          <SelectFilter
            label={t("crm.filters.sourceReview")}
            value={filters.source_review}
            onChange={(source_review) => update({ source_review })}
            options={[
              ["", t("common.all")],
              ["true", t("crm.filters.sourceReviewOnly")],
            ]}
          />
          <SelectFilter
            label={t("crm.sort.label")}
            value={filters.sort}
            onChange={(sort) => update({ sort })}
            options={[
              ["-sale_date", t("crm.sort.newest")],
              ["sale_date", t("crm.sort.oldest")],
              ["-amount", t("crm.sort.amountHigh")],
              ["amount", t("crm.sort.amountLow")],
            ]}
          />
        </Filters>
        <p className="ui-hint" data-testid="payment-status-hint">
          {t("crm.sales.paymentHint")}
        </p>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={Receipt}>{t("crm.empty.sales")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="sales-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.date")}</th>
                    <th>{t("crm.columns.reference")}</th>
                    <th>{t("crm.columns.source")}</th>
                    <th>{t("crm.columns.customer")}</th>
                    <th>{t("crm.columns.financialClass")}</th>
                    <th>{t("crm.columns.orderStatus")}</th>
                    <th>{t("crm.columns.paymentStatus")}</th>
                    <th>{t("crm.columns.paymentMethod")}</th>
                    <th className="text-end">{t("crm.columns.amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.sale_key}>
                      <td className="whitespace-nowrap">
                        <DateText value={row.sale_date} />
                      </td>
                      <td>
                        <RecordLink to={{ kind: "sale", key: row.sale_key }} testId="sale-open">
                          <Ltr>{row.source_reference || "—"}</Ltr>
                        </RecordLink>
                        {row.is_test && (
                          <span className="ms-2">
                            <TestBadge />
                          </span>
                        )}
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} source={row.source_system} />
                      </td>
                      <td>
                        {row.customer_id && canCustomers ? (
                          <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                            {row.customer_name || t("crm.customers.unnamed")}
                          </RecordLink>
                        ) : row.customer_id ? (
                          row.customer_name || t("crm.customers.unnamed")
                        ) : (
                          <span className="text-fg-muted">{t("crm.sales.noCustomer")}</span>
                        )}
                      </td>
                      <td>
                        <FinancialClassBadge
                          value={row.financial_class}
                          source={row.source_system}
                          recognised={row.is_historical_recognition}
                        />
                        {row.is_suspected_test && (
                          <span className="ms-1">
                            <TestBadge suspected />
                          </span>
                        )}
                        {row.removed_at_source && (
                          <span className="ms-1">
                            <RemovedFromWebsiteBadge />
                          </span>
                        )}
                        {row.source_review && (
                          <span className="ms-1">
                            <Badge tone="amber">{t("crm.sales.sourceReviewBadge")}</Badge>
                          </span>
                        )}
                      </td>
                      <td>
                        <SaleOrderStatusBadge sale={row} />
                      </td>
                      <td>
                        <span className="flex flex-wrap items-center gap-1">
                          <SalePaymentStatusBadge sale={row} />
                          <SaleVerification status={row.verification_status} />
                        </span>
                      </td>
                      <td>{method(row.payment_method)}</td>
                      <td className="text-end font-medium whitespace-nowrap">
                        <Money value={row.net_amount} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

export function SaleDetailPage() {
  const { saleKey = "" } = useParams();
  return <SaleDetailView saleKey={saleKey} />;
}

/** Order details: the sale page and the dashboard drawer (layout "drawer": one column). */
export function SaleDetailView({
  saleKey,
  layout = "page",
}: {
  saleKey: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const method = useMethodLabel();
  const can = useCan();
  const query = useQuery({ queryKey: ["crm", "sale", saleKey], queryFn: () => fetchSale(saleKey) });
  const data = query.data;
  const sale = data?.sale;
  // Orders created in the Engagement Center are managed on their order page (website-only
  // financial actions do not apply to them).
  const nativeOrderId =
    sale?.source_system === "engagement_center" ? orderIdFromSaleKey(sale.sale_key) : null;
  const page = layout === "page";
  const heading = sale
    ? t("crm.sales.order", { reference: sale.source_reference || "—" })
    : t("crm.sales.details");
  return (
    <div className="space-y-6">
      {page ? (
        <PageHeader
          title={heading}
          actions={<BackLink to="/crm/sales" label={t("crm.nav.sales")} />}
        />
      ) : (
        <h3 className="text-base font-semibold text-fg">{heading}</h3>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && sale && (
        <div className={page ? "grid items-start gap-5 xl:grid-cols-3" : "grid gap-5"}>
          <div className={page ? "min-w-0 space-y-5 xl:col-span-2" : "space-y-5"}>
            {nativeOrderId && <NativeSaleNotice orderId={nativeOrderId} />}
            {data.identity_review && <SaleReviewNotice review={data.identity_review} />}
            {sale.removed_at_source && (
              <Alert tone="warning">{t("crm.sales.removedAtSource")}</Alert>
            )}
            {sale.source_review && (
              <Alert tone="warning">
                {t(`crm.sales.sourceReview.${sale.source_review}`, {
                  defaultValue: t("crm.sales.sourceReviewBadge"),
                })}
              </Alert>
            )}
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={sale.channel_code} source={sale.source_system} />
                  <SaleOrderStatusBadge sale={sale} />
                  <SalePaymentStatusBadge sale={sale} />
                  {sale.is_test && <TestBadge />}
                </span>
              }
            >
              <dl className={FACTS_CLASS}>
                <Fact label={t("crm.columns.date")}>
                  {sale.sale_at ? (
                    formatDateTime(sale.sale_at, lang)
                  ) : (
                    <DateText value={sale.sale_date} />
                  )}
                </Fact>
                <Fact label={t("crm.columns.customer")}>
                  {sale.customer_id && can(PERM.customers) ? (
                    <RecordLink to={{ kind: "customer", id: sale.customer_id }}>
                      {sale.customer_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  ) : (
                    sale.customer_name || t("crm.sales.noCustomer")
                  )}
                </Fact>
                <Fact label={t("crm.columns.paymentMethod")}>{method(sale.payment_method)}</Fact>
                <Fact label={t("crm.sales.gross")}>
                  <Money value={sale.gross_amount} currency={sale.currency} />
                </Fact>
                <Fact label={t("crm.sales.discount")}>
                  <Money value={sale.discount_amount} currency={sale.currency} />
                </Fact>
                <Fact label={t("crm.sales.shipping")}>
                  <Money value={sale.shipping_amount} currency={sale.currency} />
                </Fact>
                {sale.cancellation_fee !== null && (
                  <Fact label={t("crm.sales.cancellationFee")}>
                    <Money value={sale.cancellation_fee} currency={sale.currency} />
                  </Fact>
                )}
                <Fact label={t("crm.sales.net")}>
                  <span className="text-base">
                    <Money value={sale.net_amount} currency={sale.currency} />
                  </span>
                </Fact>
                <Fact label={t("crm.columns.financialClass")}>
                  <FinancialClassBadge
                    value={sale.financial_class}
                    source={sale.source_system}
                    recognised={sale.is_historical_recognition}
                  />
                  {sale.is_suspected_test && (
                    <span className="ms-1">
                      <TestBadge suspected />
                    </span>
                  )}
                </Fact>
                {sale.financial_class === "confirmed" && (
                  <>
                    <Fact label={t("crm.sales.collected")}>
                      {sale.collected_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <span className="flex flex-wrap items-center gap-2">
                          <Money value={sale.collected_amount} currency={sale.currency} />
                          {sale.source_system !== NATIVE_SOURCE && (
                            <CollectionBasisBadge basis={sale.collection_basis} />
                          )}
                        </span>
                      )}
                    </Fact>
                    {sale.verified_collected_amount !== null && (
                      <Fact label={t("crm.payments.verifiedCollected")}>
                        <Money value={sale.verified_collected_amount} currency={sale.currency} />
                      </Fact>
                    )}
                    {sale.verification_status && (
                      <Fact label={t("crm.columns.verification")}>
                        <SaleVerification status={sale.verification_status} />
                      </Fact>
                    )}
                    <Fact label={t("crm.figures.receivables")}>
                      {sale.receivable_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <Money value={sale.receivable_amount} currency={sale.currency} />
                      )}
                    </Fact>
                  </>
                )}
                {/* A direct sale's own statuses are the badges above; website codes stay apart. */}
                {sale.source_system !== NATIVE_SOURCE &&
                  (sale.source_order_status || sale.source_payment_status) && (
                    <Fact label={t("crm.sales.channelStatus")}>
                      <span className="flex flex-wrap gap-x-3 gap-y-1">
                        {sale.source_order_status && (
                          <SourceStatusText code={sale.source_order_status} domain="order" />
                        )}
                        {sale.source_payment_status && (
                          <SourceStatusText code={sale.source_payment_status} domain="payment" />
                        )}
                      </span>
                    </Fact>
                  )}
                {sale.fulfilment_stage && (
                  <Fact label={t("crm.sales.fulfilment")}>{sale.fulfilment_stage}</Fact>
                )}
              </dl>
            </Card>

            {data.financial && !nativeOrderId && (
              <OrderFinancial saleKey={saleKey} financial={data.financial} methodLabel={method} />
            )}

            {data.history && (
              <HistoricalRecordCard
                saleKey={saleKey}
                history={data.history}
                currency={sale.currency}
              />
            )}

            <Card title={t("crm.sales.lines")}>
              {data.lines.length === 0 ? (
                <p className="ui-hint">{t("crm.sales.noLines")}</p>
              ) : (
                <div className="ui-table-wrap">
                  <table className="ui-table" data-testid="sale-lines">
                    <thead>
                      <tr>
                        <th>{t("crm.columns.product")}</th>
                        <th className="text-end">{t("crm.products.quantity")}</th>
                        <th className="text-end">{t("crm.sales.unitPrice")}</th>
                        <th className="text-end">{t("crm.sales.lineTotal")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.lines.map((line) => (
                        <tr key={line.line_key}>
                          <td>
                            <span className="flex items-center gap-3">
                              <ProductImage url={line.image_url} alt="" size="sm" />
                              {line.product_key ? (
                                <RecordLink to={{ kind: "product", key: line.product_key }}>
                                  {name(line.title_ar, line.title_en)}
                                </RecordLink>
                              ) : (
                                name(line.title_ar, line.title_en)
                              )}
                              {!line.counts_in_product_sales && (
                                <Badge tone="neutral">{t("crm.sales.lineRemoved")}</Badge>
                              )}
                            </span>
                          </td>
                          <td className="text-end tabular-nums">
                            <Num value={line.quantity ?? null} />
                          </td>
                          <td className="text-end whitespace-nowrap">
                            <Money value={line.unit_price} currency={sale.currency} />
                          </td>
                          <td className="text-end font-medium whitespace-nowrap">
                            <Money value={line.line_total} currency={sale.currency} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card title={t("crm.nav.payments")}>
              {data.payments.length === 0 ? (
                <p className="ui-hint">{t("crm.sales.noPayments")}</p>
              ) : (
                <ul className="space-y-2 text-sm">
                  {data.payments.map((payment) => (
                    <li key={payment.payment_key} className="flex flex-wrap items-center gap-3">
                      <RecordLink
                        to={{ kind: "payment", key: payment.payment_key }}
                        label={t("crm.payments.open")}
                      >
                        <DateText value={payment.occurred_at ?? payment.occurred_date} />
                      </RecordLink>
                      <span>
                        {t(`crm.paymentKind.${payment.kind}`, {
                          defaultValue: unrecognised(t, payment.kind),
                        })}
                      </span>
                      <Money value={payment.amount} currency={payment.currency} />
                      {payment.amount_basis === "order_total_due" && (
                        <span className="text-xs text-fg-muted">
                          {t("crm.payments.orderTotalDue")}
                        </span>
                      )}
                      <PaymentRecordStatus row={payment} />
                      <span className="text-fg-muted">{method(payment.method)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <div className="min-w-0 space-y-5">
            {data.contact && (
              <Card title={t("crm.sales.delivery")}>
                <dl className="space-y-3 text-sm">
                  {data.contact.contact_name && (
                    <Item label={t("crm.columns.customer")}>{data.contact.contact_name}</Item>
                  )}
                  {data.contact.contact_phone && (
                    <Item label={t("crm.columns.phone")}>
                      <Ltr>{data.contact.contact_phone}</Ltr>
                    </Item>
                  )}
                  {data.contact.contact_email && (
                    <Item label={t("crm.columns.email")}>
                      <Ltr>{data.contact.contact_email}</Ltr>
                    </Item>
                  )}
                  {(data.contact.city || data.contact.region || data.contact.address_line1) && (
                    <Item label={t("crm.sales.address")}>
                      {[
                        data.contact.address_line1,
                        data.contact.address_line2,
                        data.contact.city,
                        data.contact.region,
                      ]
                        .filter(Boolean)
                        .join("، ")}
                    </Item>
                  )}
                  {data.contact.customer_notes && (
                    <Item label={t("crm.sales.notes")}>{data.contact.customer_notes}</Item>
                  )}
                </dl>
              </Card>
            )}
            <Card title={t("crm.sales.history")}>
              {data.events.length === 0 ? (
                <p className="ui-hint">{t("crm.sales.noEvents")}</p>
              ) : (
                <ol className="space-y-2 text-sm" data-testid="sale-events">
                  {data.events.map((event, index) => (
                    <li key={`${event.occurred_at}-${index}`} className="flex flex-wrap gap-x-2">
                      <span className="text-fg-muted tabular-nums">
                        {event.occurred_at ? formatDateTime(event.occurred_at, lang) : "—"}
                      </span>
                      <span className="font-medium">
                        {t(`crm.saleEvent.${event.event_kind}`, {
                          defaultValue: unrecognised(t, event.event_kind),
                        })}
                      </span>
                      {event.value_after && (
                        <span className="text-fg-muted">
                          <Ltr>
                            {event.value_before ? `${event.value_before} → ` : ""}
                            {event.value_after}
                          </Ltr>
                        </span>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

/** Identity review behind a website order (shown to data reviewers; the backend omits it otherwise). */
function SaleReviewNotice({ review }: { review: NonNullable<SaleDetail["identity_review"]> }) {
  const { t } = useTranslation();
  const open = review.status === "open";
  return (
    <Alert tone={open ? "warning" : "info"}>
      <p className="font-medium">
        {t("crm.drill.reviewOnOrder", {
          reason: t(`crm.reviewReason.${review.reason}`, {
            defaultValue: unrecognised(t, review.reason),
          }),
          status: t(`crm.reviewStatus.${review.status}`, {
            defaultValue: unrecognised(t, review.status),
          }),
        })}
      </p>
      <p className="mt-1">
        {t(`crm.referenceType.${review.reference_type}`, { defaultValue: review.reference_type })}
        {open && <> · {t("crm.drill.reviewOnOrderHint")}</>}
      </p>
    </Alert>
  );
}

export function PaymentsPage() {
  const { t } = useTranslation();
  const sources = useSourceOptions();
  const method = useMethodLabel();
  const { filters, update, page, setPage, channel } = useListState({
    source: "all",
    kind: "",
    date_from: "",
    date_to: "",
  });
  const query = useQuery({
    queryKey: ["crm", "payments", channel, filters, page],
    queryFn: () => fetchPayments({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const summary = query.data?.summary;
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.payments")}
        description={t("crm.payments.subtitle")}
        actions={
          <ExportButtons
            path="/api/v1/crm/payments/export/"
            params={{ channel, ...filters }}
            testId="payments-export"
          />
        }
      />
      {summary && (
        <div className="space-y-4">
          <CollectionFigures figures={summary} />
          <FinancialNotes figures={summary} />
        </div>
      )}
      <Card>
        <Filters>
          <SelectFilter
            label={t("crm.columns.source")}
            value={filters.source}
            onChange={(source) => update({ source })}
            options={sources}
          />
          <SelectFilter
            label={t("crm.columns.type")}
            value={filters.kind}
            onChange={(kind) => update({ kind })}
            options={[
              ["", t("common.all")],
              ["payment", t("crm.paymentKind.payment")],
              ["refund", t("crm.paymentKind.refund")],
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
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={Wallet}>{t("crm.empty.payments")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="payments-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.date")}</th>
                    <th>{t("crm.columns.reference")}</th>
                    <th>{t("crm.columns.source")}</th>
                    <th>{t("crm.columns.type")}</th>
                    <th>{t("crm.columns.status")}</th>
                    <th>{t("crm.columns.verification")}</th>
                    <th>{t("crm.columns.paymentMethod")}</th>
                    <th className="text-end">{t("crm.columns.amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.payment_key}>
                      <td className="whitespace-nowrap">
                        <RecordLink
                          to={{ kind: "payment", key: row.payment_key }}
                          testId="payment-open"
                          label={t("crm.payments.open")}
                        >
                          <DateText value={row.occurred_at ?? row.occurred_date} />
                        </RecordLink>
                      </td>
                      <td>
                        <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                          <Ltr>{row.sale_reference || "—"}</Ltr>
                        </RecordLink>
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} source={row.source_system} />
                      </td>
                      <td>
                        {t(`crm.paymentKind.${row.kind}`, {
                          defaultValue: unrecognised(t, row.kind),
                        })}
                      </td>
                      <td>
                        <PaymentRecordStatus row={row} withBasis={false} />
                      </td>
                      <td>
                        {row.source_system !== NATIVE_SOURCE && row.verification ? (
                          <CollectionBasisBadge basis={row.verification} />
                        ) : (
                          <span className="text-fg-muted">—</span>
                        )}
                      </td>
                      <td>{method(row.method)}</td>
                      <td className="text-end font-medium whitespace-nowrap">
                        <Money value={row.amount} currency={row.currency} />
                        {row.amount_basis === "order_total_due" && (
                          <span className="block text-xs font-normal text-fg-muted">
                            {t("crm.payments.orderTotalDue")}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

/**
 * One payment record (record drawer): amount and evidence, its order and the order's other
 * payment records. Recorded and verified money are told apart exactly as in the payment lists;
 * an amount taken from the order total is the amount due, never money received.
 */
export function PaymentDetailView({ paymentKey }: { paymentKey: string }) {
  const { t } = useTranslation();
  const lang = useLang();
  const method = useMethodLabel();
  const can = useCan();
  const query = useQuery({
    queryKey: ["crm", "payment", paymentKey],
    queryFn: () => fetchPayment(paymentKey),
  });
  const data = query.data;
  const payment = data?.payment;
  const sale = data?.sale;
  const yesNo = (value: boolean | null | undefined) =>
    value === null || value === undefined ? "—" : value ? t("common.yes") : t("common.no");
  return (
    <div className="space-y-6" data-testid="payment-detail">
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {payment && (
        <>
          <h3 className="text-base font-semibold text-fg">
            {t(`crm.paymentKind.${payment.kind}`, { defaultValue: unrecognised(t, payment.kind) })}{" "}
            ·{" "}
            <Money
              value={
                payment.kind === "refund" && payment.amount !== null
                  ? -Math.abs(payment.amount)
                  : payment.amount
              }
              currency={payment.currency}
            />
          </h3>
          {payment.needs_verification && (
            <Alert tone="warning">{t("crm.payments.needsVerification")}</Alert>
          )}
          {payment.removed_at_source && (
            <Alert tone="warning">{t("crm.payments.removedAtSource")}</Alert>
          )}
          <Card
            title={
              <span className="flex flex-wrap items-center gap-2">
                <ChannelBadge code={payment.channel_code} source={payment.source_system} />
                <PaymentRecordStatus row={payment} />
                {payment.is_test && <TestBadge />}
              </span>
            }
          >
            <dl className="ui-dl">
              <Item label={t("crm.columns.date")}>
                {payment.occurred_at ? (
                  formatDateTime(payment.occurred_at, lang)
                ) : (
                  <DateText value={payment.occurred_date} />
                )}
              </Item>
              <Item label={t("crm.columns.amount")}>
                <Money value={payment.amount} currency={payment.currency} />
                {payment.amount_basis === "order_total_due" && (
                  <span className="block text-xs text-fg-muted">
                    {t("crm.payments.orderTotalDue")}
                  </span>
                )}
              </Item>
              <Item label={t("crm.columns.paymentMethod")}>{method(payment.method)}</Item>
              <Item label={t("crm.payments.evidence")}>
                {payment.verification
                  ? t(`crm.payments.evidenceText.${payment.verification}`, {
                      defaultValue: payment.verification,
                    })
                  : t("crm.payments.noEvidence")}
              </Item>
              {payment.kind === "refund" ? (
                <Item label={t("crm.payments.refundConfirmed")}>
                  {yesNo(payment.refund_confirmed)}
                </Item>
              ) : (
                <Item label={t("crm.payments.countedCollected")}>{yesNo(payment.collected)}</Item>
              )}
              {payment.source_status && payment.source_system !== NATIVE_SOURCE && (
                <Item label={t("crm.sales.channelStatus")}>
                  <SourceStatusText code={payment.source_status} domain="payment" />
                </Item>
              )}
              {payment.reference && (
                <Item label={t("crm.payments.transactionReference")}>
                  <Ltr>{payment.reference}</Ltr>
                </Item>
              )}
            </dl>
          </Card>
          {sale && (
            <Card title={t("crm.payments.order")}>
              <dl className="ui-dl" data-testid="payment-order">
                <Item label={t("crm.columns.reference")}>
                  <RecordLink to={{ kind: "sale", key: sale.sale_key }} testId="payment-order-link">
                    <Ltr>{sale.source_reference || "—"}</Ltr>
                  </RecordLink>
                </Item>
                <Item label={t("crm.columns.customer")}>
                  {sale.customer_id && can(PERM.customers) ? (
                    <RecordLink to={{ kind: "customer", id: sale.customer_id }}>
                      {sale.customer_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  ) : sale.customer_id ? (
                    sale.customer_name || t("crm.customers.unnamed")
                  ) : (
                    <span className="text-fg-muted">{t("crm.sales.noCustomer")}</span>
                  )}
                </Item>
                <Item label={t("crm.columns.status")}>
                  <span className="flex flex-wrap gap-1">
                    <FinancialClassBadge value={sale.financial_class} source={sale.source_system} />
                    {/* A direct sale's own statuses are on its order page: the unified ones
                        ("Completed", "Unpaid") would misdescribe it here. */}
                    {sale.source_system !== NATIVE_SOURCE && sale.order_status && (
                      <OrderStatusBadge status={sale.order_status} />
                    )}
                    {sale.source_system !== NATIVE_SOURCE && sale.payment_status && (
                      <PaymentStatusBadge status={sale.payment_status} />
                    )}
                    {sale.is_suspected_test && <TestBadge suspected />}
                  </span>
                </Item>
                <Item label={t("crm.sales.net")}>
                  <Money value={sale.net_amount} currency={sale.currency} />
                </Item>
                {sale.financial_class === "confirmed" && (
                  <>
                    <Item label={t("crm.figures.recordedCollected")}>
                      {sale.collected_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <Money value={sale.collected_amount} currency={sale.currency} />
                      )}
                    </Item>
                    <Item label={t("crm.payments.verifiedCollected")}>
                      {sale.verified_collected_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <Money value={sale.verified_collected_amount} currency={sale.currency} />
                      )}
                    </Item>
                    <Item label={t("crm.figures.receivables")}>
                      {sale.receivable_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <Money value={sale.receivable_amount} currency={sale.currency} />
                      )}
                    </Item>
                  </>
                )}
                {sale.financial_class === "returned" &&
                  (sale.collected_amount ?? 0) > 0 &&
                  !sale.has_refund_record && (
                    <Item label={t("crm.payments.refund")}>
                      <span className="text-walnut">{t("crm.payments.returnedNoRefund")}</span>
                    </Item>
                  )}
              </dl>
            </Card>
          )}
          <Card title={t("crm.payments.otherRecords")}>
            {data.related_payments.length === 0 ? (
              <p className="ui-hint">{t("crm.payments.noOtherRecords")}</p>
            ) : (
              <ul className="space-y-2 text-sm" data-testid="payment-related">
                {data.related_payments.map((row) => (
                  <li key={row.payment_key} className="flex flex-wrap items-center gap-3">
                    <RecordLink
                      to={{ kind: "payment", key: row.payment_key }}
                      label={t("crm.payments.open")}
                    >
                      <DateText value={row.occurred_at ?? row.occurred_date} />
                    </RecordLink>
                    <span>
                      {t(`crm.paymentKind.${row.kind}`, {
                        defaultValue: unrecognised(t, row.kind),
                      })}
                    </span>
                    <Money value={row.amount} currency={row.currency} />
                    <PaymentRecordStatus row={row} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

/** First and last day of a report period (`YYYY-MM-DD`, `YYYY-Www`, `YYYY-MM`, `YYYY`). */
export function periodBounds(period: string, group: string): { from: string; to: string } | null {
  const iso = (date: Date) => date.toISOString().slice(0, 10);
  const utc = (y: number, m: number, d: number) => new Date(Date.UTC(y, m, d));
  if (group === "day" && /^\d{4}-\d{2}-\d{2}$/.test(period)) return { from: period, to: period };
  if (group === "month" && /^\d{4}-\d{2}$/.test(period)) {
    const [y, m] = period.split("-").map(Number) as [number, number];
    return { from: iso(utc(y, m - 1, 1)), to: iso(utc(y, m, 0)) };
  }
  if (group === "year" && /^\d{4}$/.test(period)) {
    const y = Number(period);
    return { from: iso(utc(y, 0, 1)), to: iso(utc(y, 11, 31)) };
  }
  const week = /^(\d{4})-W(\d{2})$/.exec(period);
  if (group === "week" && week) {
    const y = Number(week[1]);
    const w = Number(week[2]);
    const jan4 = utc(y, 0, 4);
    const monday = utc(y, 0, 4 - ((jan4.getUTCDay() + 6) % 7) + (w - 1) * 7);
    const sunday = new Date(monday.getTime() + 6 * 86_400_000);
    return { from: iso(monday), to: iso(sunday) };
  }
  return null;
}

/** A report figure that opens its records in the drawer (sales access only). */
function ReportFigure({
  onOpen,
  label,
  children,
}: {
  onOpen: (() => void) | undefined;
  label: string;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  if (!onOpen) return <>{children}</>;
  return (
    <button
      type="button"
      className="text-start hover:text-walnut focus-visible:outline-2 focus-visible:outline-gold"
      aria-label={t("crm.drill.viewRecordsFor", { name: label })}
      onClick={onOpen}
    >
      {children}
    </button>
  );
}

const REPORT_GROUPS = ["day", "week", "month", "year"];

/** The global selector's value for an old report link's `source` (the same filter dimension). */
const LEGACY_REPORT_SOURCE: Record<string, string> = {
  channels: ALL_WEBSITES,
  historical: HISTORICAL_ONLY,
};

export function ReportsPage() {
  const { t } = useTranslation();
  const lang = useLang();
  const method = useMethodLabel();
  const { channel, channelName, setChannel } = useChannel();
  // Kept in the address: a reload, a shared link or "back" shows the same report. The data source
  // is the global selector; `channel` and the former `source` filter in the address (old links,
  // the former Shopify report) are applied to it once and then removed.
  const { values: url, update } = useUrlState(
    { group: "month", date_from: "", date_to: "", channel: "", source: "" },
    (v) => ({
      ...v,
      group: REPORT_GROUPS.includes(v.group) ? v.group : "month",
      date_from: dateOrEmpty(v.date_from),
      date_to: dateOrEmpty(v.date_to),
    }),
  );
  const addressScope = url.channel || LEGACY_REPORT_SOURCE[url.source] || "";
  const pendingScope = Boolean(url.channel || url.source);
  useEffect(() => {
    if (!pendingScope) return;
    if (addressScope) setChannel(addressScope);
    update({ channel: "", source: "" });
    // `update` changes on every render; the address values are the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingScope, addressScope, setChannel]);
  const filters = { group: url.group, date_from: url.date_from, date_to: url.date_to };
  const query = useQuery({
    queryKey: ["crm", "report", channel, filters],
    queryFn: () => fetchSalesReport({ channel, ...filters }),
    placeholderData: keepPreviousData,
    enabled: !pendingScope,
  });
  const data = query.data;
  const drill = useDrill();
  const can = useCan();
  const shopify = channel === SHOPIFY_CHANNEL && can(SHOPIFY_PERM.viewReports);
  const base: Query = {
    channel,
    date_from: filters.date_from,
    date_to: filters.date_to,
  };
  /** Opens the sales behind a report figure, with the report's channel, source and dates. */
  const open =
    (title: string, params: Query, amount: SalesDrillAmount = "net") =>
    () =>
      drill?.open({ kind: "sales", title, params: { ...base, ...params }, amount });
  const opener = (title: string, params: Query, amount: SalesDrillAmount = "net") =>
    can(PERM.sales) && drill ? open(title, params, amount) : undefined;
  /** The period's dates, kept inside the report's own date range. */
  const periodParams = (period: string): Query => {
    const bounds = periodBounds(period, filters.group);
    if (!bounds) return {};
    return {
      date_from:
        filters.date_from && filters.date_from > bounds.from ? filters.date_from : bounds.from,
      date_to: filters.date_to && filters.date_to < bounds.to ? filters.date_to : bounds.to,
    };
  };
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.reports")}
        description={t("crm.reports.subtitle")}
        actions={
          can(PERM.sales) && (
            <ExportButtons
              path="/api/v1/crm/reports/sales/export/"
              params={{ channel, ...filters }}
              testId="report-export"
            />
          )
        }
      />
      {can(PERM.sales) && <p className="ui-hint">{t("crm.reports.drillHint")}</p>}
      <Card>
        <Filters>
          <SelectFilter
            label={t("crm.reports.group")}
            value={filters.group}
            onChange={(group) => update({ group })}
            options={(["day", "week", "month", "year"] as const).map(
              (g) => [g, t(`crm.reports.by.${g}`)] as [string, string],
            )}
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
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {data && (
          <div className="space-y-6">
            <FinancialFigures figures={data.totals} />
            <ClassFigures figures={data.totals} />
            <FinancialNotes figures={data.totals} />
            {channel === SHOPIFY_CHANNEL && (
              <div
                className="rounded-card border border-line bg-surface p-4 text-sm text-fg-muted"
                data-testid="shopify-scope-notes"
              >
                <p className="mb-2 font-medium text-fg">{t("crm.reports.shopifyScope.title")}</p>
                <ul className="list-disc space-y-1 ps-5">
                  <li>{t("crm.reports.shopifyScope.confirmed")}</li>
                  <li>
                    {t("crm.reports.shopifyScope.collectedOnSales")}{" "}
                    <Money
                      value={data.totals.completed_collected_value}
                      currency={data.totals.collections_currency}
                    />
                  </li>
                  <li>{t("crm.reports.shopifyScope.grossCollections")}</li>
                  <li>{t("crm.reports.shopifyScope.receivables")}</li>
                  <li>{t("crm.reports.shopifyScope.verification")}</li>
                </ul>
              </div>
            )}
            {data.excluded_test_records > 0 && (
              <p className="ui-hint">
                {t("crm.reports.excludedTests", { count: data.excluded_test_records })}
              </p>
            )}
            {data.undated.records > 0 && (
              <p className="ui-hint" data-testid="report-undated">
                {t(
                  data.undated.excluded_by_date_range
                    ? "crm.reports.undatedExcluded"
                    : "crm.reports.undated",
                  { count: data.undated.records },
                )}
              </p>
            )}
            <ColumnChart
              label={t("crm.figures.confirmedSales")}
              items={data.series.map((row) => ({
                key: row.period,
                label: row.period,
                value: row.confirmed_sales_value ?? 0,
                title: `${row.period}: ${formatMoney(row.confirmed_sales_value, lang)}`,
              }))}
            />
          </div>
        )}
      </Card>
      {data && (
        <>
          <Card title={t("crm.reports.byPeriod")}>
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="report-series">
                <thead>
                  <tr>
                    <th>{t("crm.reports.period")}</th>
                    <th>{t("crm.figures.orders")}</th>
                    <th>{t("crm.figures.orderValue")}</th>
                    <th>{t("crm.figures.confirmedSales")}</th>
                    <th>{t("crm.figures.receivables")}</th>
                    <th>{t("crm.figures.paymentUnknown")}</th>
                    <th>{t("crm.figures.returns")}</th>
                    <th>{t("crm.figures.cancelled")}</th>
                  </tr>
                </thead>
                <tbody>
                  {[...data.series].reverse().map((row) => {
                    const scope = periodParams(row.period);
                    const cell = (
                      label: string,
                      params: Query,
                      content: ReactNode,
                      amount: SalesDrillAmount = "net",
                    ) => (
                      <ReportFigure
                        label={`${label} · ${row.period}`}
                        onOpen={opener(`${label} · ${row.period}`, { ...scope, ...params }, amount)}
                      >
                        {content}
                      </ReportFigure>
                    );
                    return (
                      <tr key={row.period}>
                        <td className="tabular-nums">{row.period}</td>
                        <td>
                          {cell(
                            t("crm.figures.orders"),
                            { orders_only: true },
                            <Num value={row.orders} />,
                          )}
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.orderValue"),
                            { orders_only: true },
                            <Money value={row.order_value} currency={row.currency} />,
                          )}
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.confirmedSales"),
                            { financial_classes: "confirmed" },
                            <Money value={row.confirmed_sales_value} currency={row.currency} />,
                          )}
                          <Incomplete reasons={row.incomplete.confirmed_sales_value} />
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.receivables"),
                            { receivable: "due_or_unverified" },
                            <Money value={row.receivables_value} currency={row.currency} />,
                            "receivable",
                          )}
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.paymentUnknown"),
                            { financial_classes: "payment_unknown" },
                            <Money value={row.payment_unknown_value} currency={row.currency} />,
                          )}
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.returns"),
                            { financial_classes: "returned" },
                            <Money value={row.returns_value} currency={row.currency} />,
                          )}
                        </td>
                        <td>
                          {cell(
                            t("crm.figures.cancelled"),
                            { financial_classes: "cancelled" },
                            <Money value={row.cancelled_value} currency={row.currency} />,
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="grid gap-6 xl:grid-cols-3">
            <Card title={t("crm.dashboard.bySource")}>
              <ul className="space-y-2 text-sm">
                {data.by_source.map((row) => {
                  const name =
                    row.source === "historical"
                      ? t("crm.source.historical")
                      : channelName(row.source);
                  const label = `${t("crm.figures.confirmedSales")} · ${name}`;
                  return (
                    <li key={row.source} className="flex justify-between gap-3">
                      <span>{name}</span>
                      <ReportFigure
                        label={label}
                        onOpen={opener(label, {
                          ...(row.source === "historical"
                            ? { source: "historical" }
                            : { channel: row.source }),
                          financial_classes: "confirmed",
                        })}
                      >
                        <Money value={row.confirmed_sales_value} currency={row.currency} />
                      </ReportFigure>
                    </li>
                  );
                })}
              </ul>
            </Card>
            <Card title={t("crm.reports.byStatus")}>
              <ul className="space-y-2 text-sm">
                {data.by_status.map((row) => (
                  <li
                    key={`${row.financial_class}-${row.order_status}-${row.payment_status}`}
                    className="flex flex-wrap items-center justify-between gap-2"
                  >
                    <span className="flex flex-wrap gap-1">
                      <FinancialClassBadge value={row.financial_class} />
                      <OrderStatusBadge status={row.order_status} />
                      <UnifiedPaymentStatusBadge status={row.payment_status} />
                    </span>
                    <ReportFigure
                      label={t("crm.reports.byStatus")}
                      onOpen={opener(t("crm.reports.byStatus"), {
                        financial_class: row.financial_class,
                        order_status: row.order_status,
                        payment_status: row.payment_status,
                      })}
                    >
                      <span className="text-fg-muted">
                        <Num value={row.orders} /> · <Money value={row.order_value} />
                      </span>
                    </ReportFigure>
                  </li>
                ))}
              </ul>
            </Card>
            <Card title={t("crm.reports.byMethod")}>
              <ul className="space-y-2 text-sm">
                {data.by_payment_method.map((row) => (
                  <li key={row.payment_method} className="flex justify-between gap-3">
                    <span>
                      {method(row.payment_method === "unknown" ? null : row.payment_method)}
                    </span>
                    <ReportFigure
                      label={`${t("crm.reports.byMethod")} · ${method(
                        row.payment_method === "unknown" ? null : row.payment_method,
                      )}`}
                      onOpen={opener(
                        `${t("crm.reports.byMethod")} · ${method(
                          row.payment_method === "unknown" ? null : row.payment_method,
                        )}`,
                        { orders_only: true, payment_method: row.payment_method },
                      )}
                    >
                      <span className="text-fg-muted">
                        <Num value={row.orders} /> · <Money value={row.order_value} />
                      </span>
                    </ReportFigure>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </>
      )}
      {shopify && (
        <section className="space-y-4" aria-labelledby="report-shopify-title">
          <div>
            <h2 id="report-shopify-title" className="ui-section-title">
              {t("crm.reports.shopifyTitle")}
            </h2>
            <p className="ui-hint">{t("shopify.report.hint")}</p>
          </div>
          <ShopifyReportSection dateFrom={filters.date_from} dateTo={filters.date_to} compact />
        </section>
      )}
    </div>
  );
}
