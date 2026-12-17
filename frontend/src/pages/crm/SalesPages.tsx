/** Unified sales history (channels and historical records), sale details, payments and reports. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Receipt, Wallet } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { Alert, Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import {
  fetchPayments,
  fetchSale,
  fetchSales,
  fetchSalesReport,
  type Figures,
  type SaleDetail,
} from "../../features/crm/api";
import { AccessError } from "../../features/crm/access";
import { CollectionBasisBadge, OrderFinancial } from "../../features/crm/OrderFinancial";
import { RecordLink } from "../../features/crm/drill";
import { useLang } from "../../features/calls/components";
import { useChannel } from "../../features/crm/channel";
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
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    source: "all",
    order_status: "",
    payment_status: "",
    financial_class: "",
    date_from: "",
    date_to: "",
    sort: "-sale_date",
  });
  const query = useQuery({
    queryKey: ["crm", "sales", channel, filters, page],
    queryFn: () => fetchSales({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.nav.sales")} description={t("crm.sales.subtitle")} />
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
              ...PAYMENT_STATUSES.map((s) => [s, t(`crm.paymentStatus.${s}`)] as [string, string]),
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
                    <th>{t("crm.columns.amount")}</th>
                    <th>{t("crm.columns.financialClass")}</th>
                    <th>{t("crm.columns.orderStatus")}</th>
                    <th>{t("crm.columns.paymentStatus")}</th>
                    <th>{t("crm.columns.paymentMethod")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.sale_key}>
                      <td>
                        <DateText value={row.sale_date} />
                      </td>
                      <td>
                        <Link
                          to={`/crm/sales/${encodeURIComponent(row.sale_key)}`}
                          className="ui-link"
                        >
                          <Ltr>{row.source_reference || "—"}</Ltr>
                        </Link>
                        {row.is_test && (
                          <span className="ms-2">
                            <TestBadge />
                          </span>
                        )}
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} />
                      </td>
                      <td>
                        {row.customer_id ? (
                          <Link to={`/crm/customers/${row.customer_id}`} className="ui-link">
                            {row.customer_name || t("crm.customers.unnamed")}
                          </Link>
                        ) : (
                          <span className="text-fg-muted">{t("crm.sales.noCustomer")}</span>
                        )}
                      </td>
                      <td>
                        <Money value={row.net_amount} currency={row.currency} />
                      </td>
                      <td>
                        <FinancialClassBadge value={row.financial_class} />
                        {row.is_suspected_test && (
                          <span className="ms-1">
                            <TestBadge suspected />
                          </span>
                        )}
                      </td>
                      <td>
                        <OrderStatusBadge status={row.order_status} />
                      </td>
                      <td>
                        <PaymentStatusBadge status={row.payment_status} />
                      </td>
                      <td>{method(row.payment_method)}</td>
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
        <div className={page ? "grid gap-6 xl:grid-cols-3" : "grid gap-6"}>
          <div className={page ? "space-y-6 xl:col-span-2" : "space-y-6"}>
            {data.identity_review && <SaleReviewNotice review={data.identity_review} />}
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={sale.channel_code} />
                  <OrderStatusBadge status={sale.order_status} />
                  <PaymentStatusBadge status={sale.payment_status} />
                  {sale.is_test && <TestBadge />}
                </span>
              }
            >
              <dl className="ui-dl">
                <Item label={t("crm.columns.date")}>
                  {sale.sale_at ? (
                    formatDateTime(sale.sale_at, lang)
                  ) : (
                    <DateText value={sale.sale_date} />
                  )}
                </Item>
                <Item label={t("crm.columns.customer")}>
                  {sale.customer_id && can(PERM.customers) ? (
                    <RecordLink to={{ kind: "customer", id: sale.customer_id }}>
                      {sale.customer_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  ) : (
                    sale.customer_name || t("crm.sales.noCustomer")
                  )}
                </Item>
                <Item label={t("crm.columns.paymentMethod")}>{method(sale.payment_method)}</Item>
                <Item label={t("crm.sales.gross")}>
                  <Money value={sale.gross_amount} currency={sale.currency} />
                </Item>
                <Item label={t("crm.sales.discount")}>
                  <Money value={sale.discount_amount} currency={sale.currency} />
                </Item>
                <Item label={t("crm.sales.shipping")}>
                  <Money value={sale.shipping_amount} currency={sale.currency} />
                </Item>
                {sale.cancellation_fee !== null && (
                  <Item label={t("crm.sales.cancellationFee")}>
                    <Money value={sale.cancellation_fee} currency={sale.currency} />
                  </Item>
                )}
                <Item label={t("crm.sales.net")}>
                  <span className="text-base">
                    <Money value={sale.net_amount} currency={sale.currency} />
                  </span>
                </Item>
                <Item label={t("crm.columns.financialClass")}>
                  <FinancialClassBadge value={sale.financial_class} />
                  {sale.is_suspected_test && (
                    <span className="ms-1">
                      <TestBadge suspected />
                    </span>
                  )}
                </Item>
                {sale.financial_class === "confirmed" && (
                  <>
                    <Item label={t("crm.sales.collected")}>
                      {sale.collected_amount === null ? (
                        t("crm.sales.notVerifiable")
                      ) : (
                        <Money value={sale.collected_amount} currency={sale.currency} />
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
                {(sale.source_order_status || sale.source_payment_status) && (
                  <Item label={t("crm.sales.channelStatus")}>
                    <Ltr>
                      {[sale.source_order_status, sale.source_payment_status]
                        .filter(Boolean)
                        .join(" · ")}
                    </Ltr>
                  </Item>
                )}
                {sale.fulfilment_stage && (
                  <Item label={t("crm.sales.fulfilment")}>{sale.fulfilment_stage}</Item>
                )}
              </dl>
            </Card>

            {data.financial && (
              <OrderFinancial saleKey={saleKey} financial={data.financial} methodLabel={method} />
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
                        <th>{t("crm.products.quantity")}</th>
                        <th>{t("crm.sales.unitPrice")}</th>
                        <th>{t("crm.sales.lineTotal")}</th>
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
                            </span>
                          </td>
                          <td>
                            <Num value={line.quantity ?? null} />
                          </td>
                          <td>
                            <Money value={line.unit_price} currency={sale.currency} />
                          </td>
                          <td>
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
                      <DateText value={payment.occurred_at ?? payment.occurred_date} />
                      <span>
                        {t(`crm.paymentKind.${payment.kind}`, { defaultValue: payment.kind })}
                      </span>
                      <Money value={payment.amount} currency={payment.currency} />
                      {payment.amount_basis === "order_total_due" && (
                        <span className="text-xs text-fg-muted">
                          {t("crm.payments.orderTotalDue")}
                        </span>
                      )}
                      <PaymentStatusBadge status={payment.payment_status} />
                      <span className="text-fg-muted">{method(payment.method)}</span>
                      <CollectionBasisBadge basis={payment.verification} />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          <div className="space-y-6">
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
                        {t(`crm.saleEvent.${event.event_kind}`, { defaultValue: event.event_kind })}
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
          reason: t(`crm.reviewReason.${review.reason}`, { defaultValue: review.reason }),
          status: t(`crm.reviewStatus.${review.status}`, { defaultValue: review.status }),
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
      <PageHeader title={t("crm.nav.payments")} description={t("crm.payments.subtitle")} />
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
                    <th>{t("crm.columns.amount")}</th>
                    <th>{t("crm.columns.status")}</th>
                    <th>{t("crm.columns.paymentMethod")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.payment_key}>
                      <td>
                        <DateText value={row.occurred_at ?? row.occurred_date} />
                      </td>
                      <td>
                        <Link
                          to={`/crm/sales/${encodeURIComponent(row.sale_key)}`}
                          className="ui-link"
                        >
                          <Ltr>{row.sale_reference || "—"}</Ltr>
                        </Link>
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} />
                      </td>
                      <td>{t(`crm.paymentKind.${row.kind}`, { defaultValue: row.kind })}</td>
                      <td>
                        <Money value={row.amount} currency={row.currency} />
                        {row.amount_basis === "order_total_due" && (
                          <span className="block text-xs text-fg-muted">
                            {t("crm.payments.orderTotalDue")}
                          </span>
                        )}
                      </td>
                      <td>
                        <PaymentStatusBadge status={row.payment_status} />
                      </td>
                      <td>{method(row.method)}</td>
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

export function ReportsPage() {
  const { t } = useTranslation();
  const lang = useLang();
  const sources = useSourceOptions();
  const method = useMethodLabel();
  const { channel, channelName } = useChannel();
  const [filters, setFilters] = useState({
    source: "all",
    group: "month",
    date_from: "",
    date_to: "",
  });
  const update = (patch: Partial<typeof filters>) =>
    setFilters((current) => ({ ...current, ...patch }));
  const query = useQuery({
    queryKey: ["crm", "report", channel, filters],
    queryFn: () => fetchSalesReport({ channel, ...filters }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.nav.reports")} description={t("crm.reports.subtitle")} />
      <Card>
        <Filters>
          <SelectFilter
            label={t("crm.columns.source")}
            value={filters.source}
            onChange={(source) => update({ source })}
            options={sources}
          />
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
            {data.excluded_test_records > 0 && (
              <p className="ui-hint">
                {t("crm.reports.excludedTests", { count: data.excluded_test_records })}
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
                  {[...data.series].reverse().map((row) => (
                    <tr key={row.period}>
                      <td className="tabular-nums">{row.period}</td>
                      <td>
                        <Num value={row.orders} />
                      </td>
                      <td>
                        <Money value={row.order_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.confirmed_sales_value} currency={row.currency} />
                        <Incomplete reasons={row.incomplete.confirmed_sales_value} />
                      </td>
                      <td>
                        <Money value={row.receivables_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.payment_unknown_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.returns_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.cancelled_value} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="grid gap-6 xl:grid-cols-3">
            <Card title={t("crm.dashboard.bySource")}>
              <ul className="space-y-2 text-sm">
                {data.by_source.map((row) => (
                  <li key={row.source} className="flex justify-between gap-3">
                    <span>
                      {row.source === "historical"
                        ? t("crm.source.historical")
                        : channelName(row.source)}
                    </span>
                    <Money value={row.confirmed_sales_value} currency={row.currency} />
                  </li>
                ))}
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
                      <PaymentStatusBadge status={row.payment_status} />
                    </span>
                    <span className="text-fg-muted">
                      <Num value={row.orders} /> · <Money value={row.order_value} />
                    </span>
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
                    <span className="text-fg-muted">
                      <Num value={row.orders} /> · <Money value={row.order_value} />
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
