/**
 * Payments to verify (B044 / T032): the financial work queue.
 *
 * - Direct sales payments: native payments recorded by an employee and not yet verified. A
 *   verifier confirms each one individually (no bulk verification); nobody is offered to verify
 *   a payment they recorded (the server's `can_verify`; segregation of duties is also enforced
 *   by the service and the database).
 * - Online store payments: money recorded by a website or a Shopify store (including the
 *   historical data of a closed store) as received without verification evidence. Cash on
 *   delivery is verified from the order (the existing cash-collection verification, D-A); online
 *   payments are verified only by the payment gateway; a store's manual payments have no approved
 *   verification method (shown as such, never verified here). A source filter narrows the list to
 *   one store (2027-01-01).
 * - Refunds: native refunds requested or handed over for payment, processed on the order.
 *
 * Amounts are shown in their own currency; totals are per currency, never added together.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { useHistoryStores } from "../../features/shopify/history";
import { fetchPayments } from "../../features/crm/api";
import { DateText, Money, Pagination } from "../../features/crm/components";
import { SearchableSelect } from "../../components/SearchableSelect";
import { ALL_WEBSITES, useChannel } from "../../features/crm/channel";
import { RecordLink } from "../../features/crm/drill";
import { verifyPayment } from "../../features/orders/api";
import { PersonName, useLabel } from "../../features/orders/components";
import {
  fetchPaymentQueue,
  fetchRefundQueue,
  type QueuePayment,
  type QueueRefund,
} from "../../features/work/api";
import { pageFrom, useUrlState } from "../../lib/urlState";

const PAGE_SIZE = 25;
type Tab = "payments" | "website" | "refunds";

export function PaymentsToVerifyPage() {
  const { t } = useTranslation();
  const session = useSession();
  const perms = session.data?.user?.permissions ?? [];
  const canVerify = perms.includes("orders.verify_payments");
  const canRefunds =
    perms.includes("orders.manage_refunds") || perms.includes("orders.record_payments");
  const canWebsite = perms.includes("business.view_sales");
  const available: Tab[] = [
    "payments",
    ...(canWebsite ? (["website"] as const) : []),
    ...(canRefunds ? (["refunds"] as const) : []),
  ];
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && available.includes(raw) ? raw : "payments";
  const select = (next: Tab) =>
    setParams(next === "payments" ? {} : { tab: next }, { replace: true });
  return (
    <div className="space-y-4" data-testid="payments-to-verify">
      <PageHeader
        title={canVerify ? t("financeQueue.title") : t("financeQueue.titleOwn")}
        description={canVerify ? t("financeQueue.subtitle") : t("financeQueue.subtitleOwn")}
      />
      {available.length > 1 && (
        <div
          role="tablist"
          aria-label={t("financeQueue.title")}
          className="flex gap-1 overflow-x-auto border-b border-line"
        >
          {available.map((key) => (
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
              data-testid={`finance-tab-${key}`}
            >
              {t(`financeQueue.tabs.${key}`)}
            </button>
          ))}
        </div>
      )}
      {tab === "payments" && <NativePayments canVerify={canVerify} />}
      {tab === "website" && (
        <WebsitePayments closedStores={perms.includes("shopify.view_reports")} />
      )}
      {tab === "refunds" && <Refunds />}
    </div>
  );
}

function CurrencyTotals({
  totals,
  noun,
}: {
  totals: { currency: string; amount: number | null; payments?: number; refunds?: number }[];
  noun: "payments" | "refunds";
}) {
  const { t } = useTranslation();
  if (totals.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="queue-totals">
      {totals.map((row) => (
        <li key={row.currency}>
          <span className="text-fg-muted">
            {t(`financeQueue.totals.${noun}`, { count: row[noun] ?? 0 })}
          </span>{" "}
          <span className="font-semibold">
            <Money value={row.amount} currency={row.currency} />
          </span>
        </li>
      ))}
    </ul>
  );
}

function NativePayments({ canVerify }: { canVerify: boolean }) {
  const { t } = useTranslation();
  const label = useLabel();
  const { values, update } = useUrlState({
    tab: "",
    q: "",
    method: "",
    recorded_by: "",
    date_from: "",
    date_to: "",
    page: "1",
  });
  const page = pageFrom(values.page);
  const queryKey = ["work", "payment-queue", values] as const;
  const query = useQuery({
    queryKey,
    queryFn: () =>
      fetchPaymentQueue({
        q: values.q,
        method: values.method,
        recorded_by: values.recorded_by,
        date_from: values.date_from,
        date_to: values.date_to,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("financeQueue.search")}</span>
          <input
            type="search"
            className="ui-input sm:w-64"
            value={values.q}
            placeholder={t("financeQueue.searchHint")}
            onChange={(event) => update({ q: event.target.value, page: "1" })}
            data-testid="queue-search"
          />
        </label>
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("financeQueue.method")}</span>
          <select
            className="ui-select"
            value={values.method}
            onChange={(event) => update({ method: event.target.value, page: "1" })}
          >
            <option value="">{t("financeQueue.allMethods")}</option>
            {["cash", "card", "bank_transfer", "mobile_wallet", "instapay", "cheque", "other"].map(
              (method) => (
                <option key={method} value={method}>
                  {label("paymentMethod", method)}
                </option>
              ),
            )}
          </select>
        </label>
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("history.from")}</span>
          <input
            type="date"
            className="ui-input"
            value={values.date_from}
            onChange={(event) => update({ date_from: event.target.value, page: "1" })}
          />
        </label>
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("history.to")}</span>
          <input
            type="date"
            className="ui-input"
            value={values.date_to}
            onChange={(event) => update({ date_to: event.target.value, page: "1" })}
          />
        </label>
        {values.recorded_by && (
          <Button
            variant="secondary"
            onClick={() => update({ recorded_by: "", page: "1" })}
            data-testid="clear-recorded-by"
          >
            {t("financeQueue.clearEmployee")}
          </Button>
        )}
      </div>
      <p className="ui-hint mb-2.5">
        {canVerify ? t("financeQueue.verifyHint") : t("financeQueue.ownHint")}
      </p>
      <ErrorAlert error={query.error} />
      {query.isPending ? (
        <Spinner />
      ) : !data || data.items.length === 0 ? (
        <EmptyState>{t("financeQueue.emptyPayments")}</EmptyState>
      ) : (
        <div className="space-y-3">
          <CurrencyTotals totals={data.totals_by_currency} noun="payments" />
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="payment-queue">
              <thead>
                <tr>
                  <th>{t("financeQueue.col.received")}</th>
                  <th className="text-end">{t("financeQueue.col.amount")}</th>
                  <th>{t("financeQueue.col.method")}</th>
                  <th>{t("financeQueue.col.recordedBy")}</th>
                  <th>{t("financeQueue.col.customer")}</th>
                  <th>{t("financeQueue.col.order")}</th>
                  <th className="text-end">{t("financeQueue.col.action")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((payment) => (
                  <PaymentLine key={payment.id} payment={payment} queryKey={queryKey} />
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={data.page}
            pageSize={data.page_size}
            count={data.count}
            onPage={(next) => update({ page: String(next) })}
          />
        </div>
      )}
    </Card>
  );
}

function PaymentLine({
  payment,
  queryKey,
}: {
  payment: QueuePayment;
  queryKey: readonly unknown[];
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const verify = useMutation({
    mutationFn: (note: string) => verifyPayment(payment.id, note),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKey.slice(0, 2) });
      await queryClient.invalidateQueries({ queryKey: ["work", "mine"] });
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
    },
  });
  const onVerify = async () => {
    const answer = await confirm({
      title: t("financeQueue.verifyTitle"),
      message: (
        <span className="space-y-2">
          <span className="block">
            {t("financeQueue.verifyMessage", {
              order: payment.order.number,
              customer: payment.customer.display_name ?? t("crm.customers.unnamed"),
            })}
          </span>
          <span className="block font-semibold">
            <Money value={payment.amount} currency={payment.currency} /> ·{" "}
            {label("paymentMethod", payment.method)}
          </span>
        </span>
      ),
      confirmLabel: t("financeQueue.verify"),
      reason: { label: t("financeQueue.verifyNote"), required: false, maxLength: 500 },
    });
    if (answer.confirmed) verify.mutate(answer.reason);
  };
  return (
    <tr data-testid={`queue-payment-${payment.id}`}>
      <td>
        <DateText value={payment.received_at} />
      </td>
      <td className="text-end font-semibold">
        <Money value={payment.amount} currency={payment.currency} />
      </td>
      <td className="whitespace-nowrap">
        {label("paymentMethod", payment.method)}
        {payment.reference && (
          <span className="block text-xs text-fg-muted" dir="ltr">
            {payment.reference}
          </span>
        )}
      </td>
      <td className="whitespace-nowrap">
        <PersonName person={payment.recorded_by} />
      </td>
      <td>
        {payment.customer.id ? (
          <RecordLink to={{ kind: "customer", id: payment.customer.id }}>
            {payment.customer.display_name ?? t("crm.customers.unnamed")}
          </RecordLink>
        ) : (
          "—"
        )}
      </td>
      <td>
        <RecordLink
          to={{ kind: "order", id: payment.order.id }}
          className="ui-link whitespace-nowrap"
        >
          {payment.order.number}
        </RecordLink>
      </td>
      <td className="text-end">
        {payment.can_verify ? (
          <Button
            onClick={() => void onVerify()}
            disabled={verify.isPending}
            data-testid={`verify-${payment.id}`}
          >
            <BadgeCheck aria-hidden className="size-4" />
            {t("financeQueue.verify")}
          </Button>
        ) : payment.recorded_by_me ? (
          <Badge tone="amber">{t("financeQueue.recordedByYou")}</Badge>
        ) : (
          <Badge tone="amber">{t("financeQueue.awaiting")}</Badge>
        )}
        <ErrorAlert error={verify.error} />
        {dialog}
      </td>
    </tr>
  );
}

/** How a store payment is verified, from its source payment method (compared lower-case). */
function storeMethod(method: string | null | undefined): "cod" | "manual" | "other" {
  const code = (method ?? "").trim().toLowerCase();
  return code === "cod" ? "cod" : code === "manual" ? "manual" : "other";
}

/** The store reference of a Shopify sale key (`shopify:<store>:<order>`), otherwise null. */
function shopifyStoreRef(saleKey: string): string | null {
  const [source, ref] = saleKey.split(":");
  return source === "shopify" && ref ? ref : null;
}

function WebsitePayments({ closedStores }: { closedStores: boolean }) {
  const { t } = useTranslation();
  // SH-16: manual payments of a closed (former) Shopify store can be verified on the order; the
  // backend decides and validates again. Without the list they read as not verifiable.
  const history = useHistoryStores(closedStores);
  const closed = new Set(
    (history.data?.stores ?? []).filter((s) => s.status === "closed").map((s) => s.ref),
  );
  const { channels, channelName } = useChannel();
  const { values, update } = useUrlState({ tab: "", source: "", page: "1" });
  const page = pageFrom(values.page);
  // One online store (a channel code) or all of them; anything else falls back to all.
  const source = channels.some((c) => c.code === values.source) ? values.source : ALL_WEBSITES;
  const query = useQuery({
    queryKey: ["crm", "payments", "to-verify", source, page],
    queryFn: () =>
      fetchPayments({ channel: source, basis: "to_verify", page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  return (
    <Card>
      <Alert tone="info">{t("financeQueue.websiteHint")}</Alert>
      <div className="mt-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <SearchableSelect
          label={t("crm.channel.label")}
          value={source}
          options={[ALL_WEBSITES, ...channels.map((c) => c.code)].map((code) => ({
            value: code,
            label: channelName(code),
          }))}
          onChange={(next) => update({ source: next === ALL_WEBSITES ? "" : next, page: "1" })}
          searchLabel={t("crm.channel.search")}
          noResults={t("crm.channel.noResults")}
          testId="queue-source"
        />
      </div>
      <div className="mt-3">
        <ErrorAlert error={query.error} />
        {query.isPending ? (
          <Spinner />
        ) : !data || data.results.length === 0 ? (
          <EmptyState>{t("financeQueue.emptyWebsite")}</EmptyState>
        ) : (
          <div className="space-y-3">
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="website-queue">
                <thead>
                  <tr>
                    <th>{t("financeQueue.col.received")}</th>
                    <th className="text-end">{t("financeQueue.col.amount")}</th>
                    <th>{t("financeQueue.col.method")}</th>
                    <th>{t("financeQueue.col.order")}</th>
                    <th>{t("financeQueue.col.howVerified")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.results.map((row) => {
                    const method = storeMethod(row.method);
                    return (
                      <tr key={row.payment_key}>
                        <td>
                          <DateText value={row.occurred_at} />
                        </td>
                        <td className="text-end font-semibold">
                          {row.amount_basis === "order_total_due" ? (
                            <span className="font-normal text-fg-muted">
                              {t("financeQueue.noAmount")}
                            </span>
                          ) : (
                            <Money value={row.amount} currency={row.currency} />
                          )}
                        </td>
                        <td className="whitespace-nowrap">
                          {method === "cod"
                            ? t("financeQueue.cashOnDelivery")
                            : method === "manual"
                              ? t("financeQueue.manualPayment")
                              : (row.method ?? t("financeQueue.methodUnknown"))}
                        </td>
                        <td>
                          <RecordLink to={{ kind: "sale", key: row.sale_key }}>
                            {row.sale_reference ?? t("financeQueue.openOrder")}
                          </RecordLink>
                        </td>
                        <td className="text-sm">
                          {method === "cod"
                            ? t("financeQueue.verifyCash")
                            : method === "manual"
                              ? closed.has(shopifyStoreRef(row.sale_key) ?? "")
                                ? t("financeQueue.verifyManual")
                                : t("financeQueue.manualNotVerifiable")
                              : t("financeQueue.gatewayOnly")}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              pageSize={PAGE_SIZE}
              count={data.count}
              onPage={(next) => update({ page: String(next) })}
            />
          </div>
        )}
      </div>
    </Card>
  );
}

function Refunds() {
  const { t } = useTranslation();
  const label = useLabel();
  const { values, update } = useUrlState({ tab: "", q: "", status: "", page: "1" });
  const page = pageFrom(values.page);
  const query = useQuery({
    queryKey: ["work", "refund-queue", values],
    queryFn: () =>
      fetchRefundQueue({ q: values.q, status: values.status, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("financeQueue.search")}</span>
          <input
            type="search"
            className="ui-input sm:w-64"
            value={values.q}
            placeholder={t("financeQueue.searchHint")}
            onChange={(event) => update({ q: event.target.value, page: "1" })}
          />
        </label>
        <label className="space-y-1 max-sm:w-full">
          <span className="ui-label">{t("financeQueue.refundStatus")}</span>
          <select
            className="ui-select"
            value={values.status}
            onChange={(event) => update({ status: event.target.value, page: "1" })}
          >
            <option value="">{t("financeQueue.allOpenRefunds")}</option>
            <option value="requested">{label("refundStatus", "requested")}</option>
            <option value="initiated">{label("refundStatus", "initiated")}</option>
          </select>
        </label>
      </div>
      <p className="ui-hint mb-2.5">{t("financeQueue.refundHint")}</p>
      <ErrorAlert error={query.error} />
      {query.isPending ? (
        <Spinner />
      ) : !data || data.items.length === 0 ? (
        <EmptyState>{t("financeQueue.emptyRefunds")}</EmptyState>
      ) : (
        <div className="space-y-3">
          <CurrencyTotals totals={data.totals_by_currency} noun="refunds" />
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="refund-queue">
              <thead>
                <tr>
                  <th>{t("financeQueue.col.requested")}</th>
                  <th className="text-end">{t("financeQueue.col.amount")}</th>
                  <th>{t("financeQueue.col.status")}</th>
                  <th>{t("financeQueue.col.requestedBy")}</th>
                  <th>{t("financeQueue.col.customer")}</th>
                  <th>{t("financeQueue.col.order")}</th>
                  <th className="text-end">{t("financeQueue.col.action")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((refund: QueueRefund) => (
                  <tr key={refund.id}>
                    <td>
                      <DateText value={refund.requested_at} />
                    </td>
                    <td className="text-end font-semibold">
                      <Money value={refund.amount} currency={refund.currency} />
                    </td>
                    <td>
                      <Badge tone={refund.status === "initiated" ? "sky" : "amber"}>
                        {label("refundStatus", refund.status)}
                      </Badge>
                    </td>
                    <td className="whitespace-nowrap">
                      <PersonName person={refund.requested_by} />
                    </td>
                    <td>{refund.customer.display_name ?? t("crm.customers.unnamed")}</td>
                    <td className="whitespace-nowrap">{refund.order.number}</td>
                    <td className="text-end">
                      <RecordLink
                        to={{ kind: "order", id: refund.order.id }}
                        className="ui-link whitespace-nowrap"
                      >
                        {t("financeQueue.processOnOrder")}
                      </RecordLink>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={data.page}
            pageSize={data.page_size}
            count={data.count}
            onPage={(next) => update({ page: String(next) })}
          />
        </div>
      )}
    </Card>
  );
}
