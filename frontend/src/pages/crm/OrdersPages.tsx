/**
 * Orders created by employees (direct sales): list, new order, order page with its status
 * workflow, payments with verification, refunds, history and linked service cases. Allowed
 * actions come from the server (`allowed_transitions`, `actions`, permission flags); the screen
 * never decides a transition or computes a balance itself.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, ShoppingCart, SlidersHorizontal } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  Field,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { Filters, Money, Pagination, SearchBox, SelectFilter } from "../../features/crm/components";
import {
  changeOrderStatus,
  fetchOrder,
  fetchOrders,
  newRequestKey,
  type OrderDetail,
  type OrderPayment,
  type OrderRefund,
  type PaymentInput,
  recordPayment,
  requestRefund,
  transitionRefund,
  verifyPayment,
  voidPayment,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionBar,
  ActionError,
  CodeBadge,
  CollapsibleCard,
  CustomerName,
  Fact,
  FACTS_CLASS,
  FormActions,
  History,
  LinesTable,
  PersonName,
  SelectField,
  sortActions,
  TextArea,
  TimeText,
  TotalsBox,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { DateText } from "../../features/crm/components";
import { useLang } from "../../features/calls/components";
import { businessNowInput, formatMoney, fromBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import {
  ResponsibleFilter,
  useCanFilterPeople,
  withCurrentStatus,
} from "../../features/orders/listFilters";
import { DocumentForm } from "./DocumentForm";
import { ReassignControl, RecordFrame } from "./SalesDeskShared";
import { RecordLink, useInDrawer } from "../../features/crm/drill";

const PAGE_SIZE = 25;
/** Statuses whose change needs a reason (same list as the server). */
const REASON_REQUIRED = ["cancelled", "delivery_failed", "delivery_postponed"];
/** Transitions whose consequences the confirmation explains (B044). */
const EXPLAINED = ["delivered", "completed", "cancelled", "delivery_failed", "delivery_postponed"];
const DANGER = ["cancelled", "delivery_failed"];

const PAYMENT_FILTERS = ["unpaid", "partly_paid", "paid", "awaiting_verification"];
const DELIVERY_FILTERS = ["overdue", "today", "exceptions"];

type OrderFilters = {
  status: string;
  mine: string;
  responsible_id: string;
  awaiting: string;
  payment: string;
  delivery: string;
  sort: string;
  q: string;
  page: string;
};

/** An edited link never sends an unknown filter value. */
function sanitizeOrderFilters(values: OrderFilters): OrderFilters {
  return {
    ...values,
    payment: PAYMENT_FILTERS.includes(values.payment) ? values.payment : "",
    delivery: DELIVERY_FILTERS.includes(values.delivery) ? values.delivery : "",
    sort: values.sort === "delivery" ? "delivery" : "",
  };
}

export function OrdersPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  const { values, update } = useUrlState<OrderFilters>(
    {
      status: "",
      mine: "",
      responsible_id: "",
      awaiting: "",
      payment: "",
      delivery: "",
      sort: "",
      q: "",
      page: "1",
    },
    sanitizeOrderFilters,
  );
  const page = pageFrom(values.page);
  // Progressive disclosure: the less used filters stay folded unless one of them is in use.
  const canFilterPeople = useCanFilterPeople();
  const responsible = canFilterPeople ? values.responsible_id : "";
  const secondaryActive = Boolean(
    values.awaiting || values.delivery || values.sort || values.mine || responsible,
  );
  const [moreOpen, setMoreOpen] = useState(false);
  const showMore = moreOpen || secondaryActive;
  const query = useQuery({
    queryKey: ["orders", "orders", values, responsible],
    queryFn: () =>
      fetchOrders({
        status: values.status,
        mine: values.mine === "1",
        responsible_id: responsible,
        awaiting_fulfilment: values.awaiting === "1",
        payment_state: values.payment,
        delivery: values.delivery,
        sort: values.sort,
        q: values.q,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.nav.orders")}
        description={t("orders.orders.subtitle")}
        actions={
          perms.manage_orders && (
            <Link to="/crm/orders/new" className="ui-btn-primary" data-testid="new-order">
              <Plus aria-hidden className="size-4" />
              {t("orders.orders.new")}
            </Link>
          )
        }
      />
      <Card>
        <Filters>
          <SearchBox
            label={t("orders.list.search")}
            value={values.q}
            onChange={(q) => update({ q, page: "1" })}
          />
          <SelectFilter
            label={t("orders.list.status")}
            value={values.status}
            onChange={(status) => update({ status, page: "1" })}
            options={withCurrentStatus(
              values.status,
              [
                ["", t("common.all")],
                ...options("orderStatus", vocabulary.data?.order_statuses ?? []),
              ],
              t("orders.list.selectedStatuses"),
            )}
          />
          <SelectFilter
            label={t("orders.list.payment")}
            value={values.payment}
            onChange={(payment) => update({ payment, page: "1" })}
            options={[["", t("common.all")], ...options("orderPayment", PAYMENT_FILTERS)]}
          />
          {!secondaryActive && (
            <Button
              variant="secondary"
              aria-expanded={showMore}
              onClick={() => setMoreOpen((open) => !open)}
              data-testid="orders-more-filters"
            >
              <SlidersHorizontal aria-hidden className="size-4" />
              {showMore ? t("orders.common.fewerFilters") : t("orders.common.moreFilters")}
            </Button>
          )}
          {showMore && (
            <>
              <SelectFilter
                label={t("orders.list.fulfilment")}
                value={values.awaiting}
                onChange={(awaiting) => update({ awaiting, page: "1" })}
                options={[
                  ["", t("common.all")],
                  ["1", t("orders.list.awaitingFulfilment")],
                ]}
              />
              <SelectFilter
                label={t("orders.list.delivery")}
                value={values.delivery}
                onChange={(delivery) => update({ delivery, page: "1" })}
                options={[
                  ["", t("common.all")],
                  ["overdue", t("orders.list.deliveryOverdue")],
                  ["today", t("orders.list.deliveryToday")],
                  ["exceptions", t("orders.list.deliveryExceptions")],
                ]}
              />
              <SelectFilter
                label={t("orders.list.sort")}
                value={values.sort}
                onChange={(sort) => update({ sort, page: "1" })}
                options={[
                  ["", t("orders.list.sortNewest")],
                  ["delivery", t("orders.list.sortDelivery")],
                ]}
              />
              <ResponsibleFilter
                value={values.responsible_id}
                onChange={(responsible_id) => update({ responsible_id, page: "1" })}
                mine={perms.view_all ? values.mine : undefined}
                onMineChange={(mine, responsible_id) => update({ mine, responsible_id, page: "1" })}
              />
            </>
          )}
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.items.length === 0 ? (
            <EmptyState icon={ShoppingCart}>{t("orders.orders.empty")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="orders-table">
                <thead>
                  <tr>
                    <th>{t("orders.list.date")}</th>
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.list.payment")}</th>
                    <th>{t("orders.list.scheduledDelivery")}</th>
                    <th>{t("orders.list.deliveryAddress")}</th>
                    <th>{t("orders.list.responsible")}</th>
                    <th className="text-end">{t("orders.totals.total")}</th>
                    <th className="text-end">{t("orders.financial.balance_due")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => (
                    <tr key={row.id}>
                      <td className="whitespace-nowrap">
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <RecordLink to={{ kind: "order", id: row.id }} testId="order-open">
                          <bdi dir="ltr">{row.number}</bdi>
                        </RecordLink>
                      </td>
                      <td>
                        <CustomerName customer={row.customer} drill />
                      </td>
                      <td>
                        <CodeBadge group="orderStatus" code={row.status} />
                      </td>
                      <td data-testid="order-payment-state">
                        {row.payment_state ? (
                          <CodeBadge group="orderPayment" code={row.payment_state} />
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <DateText value={row.scheduled_delivery_date} />
                      </td>
                      <td className="max-w-56 truncate" title={row.delivery_address ?? undefined}>
                        {row.delivery_address || "—"}
                      </td>
                      <td>
                        <PersonName person={row.responsible} />
                      </td>
                      <td className="text-end whitespace-nowrap">
                        <Money value={row.total} currency={row.currency} />
                      </td>
                      <td className="text-end font-medium whitespace-nowrap">
                        <Money value={row.balance_due} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={query.data.count}
            onPage={(next) => update({ page: String(next) })}
          />
        )}
      </Card>
    </div>
  );
}

export function OrderCreatePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.orders.new")}
        description={t("orders.orders.newSubtitle")}
        actions={<BackLink to="/crm/orders" label={t("orders.nav.orders")} />}
      />
      <DocumentForm
        kind="order"
        prefill={{ customerId: params.get("customer"), opportunityId: params.get("opportunity") }}
        onSaved={(id) => void navigate(`/crm/orders/${id}`, { replace: true })}
      />
    </div>
  );
}

export function OrderDetailPage() {
  const { orderId = "" } = useParams();
  return <OrderDetailView orderId={orderId} />;
}

/** An order with every allowed action: its own page, or the record drawer (`layout="drawer"`). */
export function OrderDetailView({
  orderId,
  layout = "page",
}: {
  orderId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "order", orderId],
    queryFn: () => fetchOrder(orderId),
  });
  const title = query.data
    ? t("orders.orders.title", { number: query.data.number })
    : t("orders.orders.details");
  return (
    <RecordFrame
      layout={layout}
      title={title}
      back={{ to: "/crm/orders", label: t("orders.nav.orders") }}
      query={query}
    >
      {query.data && <OrderView order={query.data} />}
    </RecordFrame>
  );
}

function useOrderUpdate(orderId: string) {
  const queryClient = useQueryClient();
  return async (detail: OrderDetail) => {
    queryClient.setQueryData(["orders", "order", orderId], detail);
    await queryClient.invalidateQueries({ queryKey: ["orders", "orders"] });
    await queryClient.invalidateQueries({ queryKey: ["work"] });
  };
}

function OrderView({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const inDrawer = useInDrawer();
  const label = useLabel();
  const perms = useDeskPermissions();
  const [editing, setEditing] = useState(false);
  const queryClient = useQueryClient();
  const apply = useOrderUpdate(order.id);
  const [confirm, dialog] = useConfirm();
  /** The action that moves the order to a status ("Mark as shipped", never "Shipped"). */
  const actionLabel = (next: string) =>
    t(`orders.orders.action.${next}`, {
      defaultValue: t("orders.orders.changeStatusTo", { status: label("orderStatus", next) }),
    });
  const status = useMutation({
    mutationFn: (input: { status: string; reason: string }) =>
      changeOrderStatus(order.id, { ...input, expected_version: order.version }),
    onSuccess: apply,
  });
  const askStatus = (next: string) => {
    const needsReason = REASON_REQUIRED.includes(next);
    void confirm({
      title: actionLabel(next),
      message: EXPLAINED.includes(next) ? t(`orders.orders.confirmAction.${next}`) : undefined,
      confirmLabel: actionLabel(next),
      tone: DANGER.includes(next) ? "danger" : "primary",
      reason: needsReason ? { label: t("orders.common.reason"), required: true } : undefined,
    }).then((answer) => {
      if (answer.confirmed) status.mutate({ status: next, reason: answer.reason });
    });
  };
  if (editing) {
    return (
      <DocumentForm
        kind="order"
        existing={order}
        onSaved={() => {
          setEditing(false);
          void queryClient.invalidateQueries({ queryKey: ["orders", "order", order.id] });
        }}
        onCancel={() => setEditing(false)}
      />
    );
  }
  const actionsVisible = perms.manage_orders && order.allowed_transitions.length > 0;
  return (
    <div
      className={inDrawer ? "space-y-5" : "grid items-start gap-5 xl:grid-cols-3"}
      data-testid="order-detail"
    >
      <div className={inDrawer ? "space-y-5" : "min-w-0 space-y-5 xl:col-span-2"}>
        <Card
          title={
            <span className="flex flex-wrap items-center gap-2">
              <CodeBadge group="orderStatus" code={order.status} />
              <Badge tone="sky">{t("orders.common.directSale")}</Badge>
            </span>
          }
          actions={
            perms.manage_orders && order.editable ? (
              <Button variant="secondary" onClick={() => setEditing(true)} data-testid="order-edit">
                <Pencil aria-hidden className="size-4" />
                {t("orders.common.edit")}
              </Button>
            ) : undefined
          }
        >
          <dl className={FACTS_CLASS}>
            <Fact label={t("orders.list.customer")}>
              <CustomerName customer={order.customer} />
            </Fact>
            <Fact label={t("orders.list.date")}>
              <TimeText value={order.created_at} />
            </Fact>
            <Fact label={t("orders.form.scheduledDelivery")}>
              <DateText value={order.scheduled_delivery_date} />
            </Fact>
            {order.delivered_at && (
              <Fact label={t("orders.orders.deliveredAt")}>
                <TimeText value={order.delivered_at} />
              </Fact>
            )}
            <Fact label={t("orders.form.salesChannel")}>
              {label("salesChannel", order.sales_channel)}
            </Fact>
            <Fact label={t("orders.form.responsible")}>
              <PersonName person={order.responsible} />
            </Fact>
            <Fact label={t("orders.common.createdBy")}>
              <PersonName person={order.created_by} />
            </Fact>
            {order.quotation && (
              <Fact label={t("orders.orders.fromQuotation")}>
                <RecordLink to={{ kind: "quotation", id: order.quotation.id }}>
                  <bdi dir="ltr">{order.quotation.number}</bdi>
                </RecordLink>
              </Fact>
            )}
            {order.reservation && (
              <Fact label={t("orders.orders.fromReservation")}>
                <RecordLink to={{ kind: "reservation", id: order.reservation.id }}>
                  <bdi dir="ltr">{order.reservation.number}</bdi>
                </RecordLink>
              </Fact>
            )}
            <Fact label={t("orders.form.deliveryAddress")} wide>
              <span className="whitespace-pre-wrap">{order.delivery_address || "—"}</span>
            </Fact>
            {order.cancel_reason && (
              <Fact label={t("orders.orders.cancelReason")} wide>
                {order.cancel_reason}
              </Fact>
            )}
            {order.notes && (
              <Fact label={t("orders.form.notes")} wide>
                <span className="whitespace-pre-wrap">{order.notes}</span>
              </Fact>
            )}
          </dl>
          {actionsVisible && (
            <ActionBar testId="order-transitions">
              {sortActions(order.allowed_transitions, DANGER).map((next, index) => (
                <Button
                  key={next}
                  variant={DANGER.includes(next) ? "danger" : index === 0 ? "primary" : "secondary"}
                  disabled={status.isPending}
                  onClick={() => askStatus(next)}
                  data-testid={`order-status-${next}`}
                >
                  {actionLabel(next)}
                </Button>
              ))}
            </ActionBar>
          )}
          <div className="mt-3">
            <ActionError error={status.error} />
          </div>
        </Card>

        <Card title={t("orders.lines.title")}>
          <LinesTable lines={order.lines} currency={order.currency} />
          <div className="mt-4">
            <TotalsBox
              currency={order.currency}
              totals={{
                subtotal: order.subtotal,
                discount: order.discount_total,
                delivery: order.delivery_charge,
                total: order.total,
              }}
            />
          </div>
        </Card>

        <PaymentsCard order={order} />
        <RefundsCard order={order} />

        <CollapsibleCard title={t("orders.history.title")} count={order.events.length}>
          <History
            entries={order.events.map((event) => ({
              id: event.id,
              at: event.occurred_at,
              actor: event.actor,
              label:
                event.kind === "status" && event.to_status
                  ? t("orders.orderEvent.statusTo", {
                      status: label("orderStatus", event.to_status),
                    })
                  : label("orderEvent", event.kind),
              detail: event.reason,
            }))}
          />
        </CollapsibleCard>
      </div>
      <div className="min-w-0 space-y-5">
        <FinancialPanel order={order} />
        {order.actions.reassign && order.allowed_transitions.length > 0 && (
          <ReassignControl
            kind="orders"
            id={order.id}
            version={order.version}
            current={order.responsible}
            onDone={() =>
              void queryClient.invalidateQueries({ queryKey: ["orders", "order", order.id] })
            }
          />
        )}
        <Card
          title={t("orders.cases.linked")}
          actions={
            perms.manage_cases ? (
              <Link
                to={`/crm/cases/new?customer=${order.customer.id}&order=${order.id}`}
                className="ui-btn-secondary"
                data-testid="order-new-case"
              >
                <Plus aria-hidden className="size-4" />
                {t("orders.cases.new")}
              </Link>
            ) : undefined
          }
        >
          {order.cases.length === 0 ? (
            <p className="ui-hint">{t("orders.cases.noneLinked")}</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {order.cases.map((item) => (
                <li key={item.id} className="flex flex-wrap items-center gap-2">
                  <RecordLink to={{ kind: "case", id: item.id }}>
                    <bdi dir="ltr">{item.number}</bdi>
                  </RecordLink>
                  <span>{item.subject}</span>
                  <CodeBadge group="caseStatus" code={item.status} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {dialog}
    </div>
  );
}

const FINANCIAL_KEYS = [
  "total",
  "paid",
  "verified",
  "unverified",
  "balance_due",
  "refunds_completed",
  "refunds_pending",
  "refund_due",
] as const;

function FinancialPanel({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const awaiting = order.awaiting_verification ?? 0;
  return (
    <Card title={t("orders.financial.title")}>
      {/* Payment state from the recorded money, kept apart from the fulfilment status. */}
      <div className="mb-4 space-y-2" data-testid="order-payment-summary">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-fg-muted">{t("orders.orders.paymentState")}</span>
          {order.payment_state ? (
            <CodeBadge group="orderPayment" code={order.payment_state} />
          ) : (
            "—"
          )}
        </p>
        {awaiting > 0 && (
          <p data-testid="order-awaiting-verification">
            <Badge tone="amber">
              {t("orders.orders.awaitingVerification", {
                amount: formatMoney(awaiting, lang, order.currency),
              })}
            </Badge>
          </p>
        )}
      </div>
      <dl className="space-y-2 text-sm" data-testid="order-financial">
        {FINANCIAL_KEYS.filter((key) => key in order.financial).map((key) => (
          <div key={key} className="flex justify-between gap-3">
            <dt className="text-fg-muted">{t(`orders.financial.${key}`)}</dt>
            <dd className={key === "balance_due" || key === "refund_due" ? "font-semibold" : ""}>
              <Money value={order.financial[key] ?? null} currency={order.currency} />
            </dd>
          </div>
        ))}
      </dl>
      <p className="ui-hint mt-3">{t("orders.financial.note")}</p>
    </Card>
  );
}

// --- payments --------------------------------------------------------------------------------
interface PaymentDraft {
  amount: string;
  method: string;
  received: string;
  reference: string;
  note: string;
}
const emptyPayment = (): PaymentDraft => ({
  amount: "",
  method: "cash",
  received: businessNowInput(),
  reference: "",
  note: "",
});
function toPaymentInput(draft: PaymentDraft, requestKey: string): PaymentInput {
  return {
    request_key: requestKey,
    amount: draft.amount.trim(),
    method: draft.method,
    received_at: fromBusinessInput(draft.received),
    reference: draft.reference.trim(),
    note: draft.note.trim(),
  };
}

function PaymentFields({
  draft,
  onChange,
  idPrefix,
}: {
  draft: PaymentDraft;
  onChange: (draft: PaymentDraft) => void;
  idPrefix: string;
}) {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const options = useOptions();
  const set = (patch: Partial<PaymentDraft>) => onChange({ ...draft, ...patch });
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field
        id={`${idPrefix}-amount`}
        label={t("orders.payments.amount")}
        type="number"
        min={0}
        step="0.01"
        dir="ltr"
        value={draft.amount}
        onChange={(event) => set({ amount: event.target.value })}
        data-testid={`${idPrefix}-amount`}
      />
      <SelectField
        label={t("orders.payments.method")}
        value={draft.method}
        onChange={(method) => set({ method })}
        options={options("paymentMethod", vocabulary.data?.payment_methods ?? ["cash"])}
      />
      <Field
        id={`${idPrefix}-received`}
        label={t("orders.payments.receivedAt")}
        type="datetime-local"
        value={draft.received}
        max={businessNowInput()}
        onChange={(event) => set({ received: event.target.value })}
      />
      <Field
        id={`${idPrefix}-reference`}
        label={t("orders.payments.reference")}
        value={draft.reference}
        maxLength={200}
        onChange={(event) => set({ reference: event.target.value })}
      />
      <div className="sm:col-span-2">
        <TextArea
          label={t("orders.payments.note")}
          value={draft.note}
          onChange={(note) => set({ note })}
          maxLength={500}
          rows={2}
        />
      </div>
    </div>
  );
}

function PaymentsCard({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const perms = useDeskPermissions();
  const apply = useOrderUpdate(order.id);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<PaymentDraft>(emptyPayment);
  const [requestKey, setRequestKey] = useState(newRequestKey);
  const [voiding, setVoiding] = useState<OrderPayment | null>(null);
  const [confirm, dialog] = useConfirm();
  const record = useMutation({
    mutationFn: () => recordPayment(order.id, toPaymentInput(draft, requestKey)),
    onSuccess: async (detail) => {
      await apply(detail);
      setOpen(false);
      setDraft(emptyPayment());
      setRequestKey(newRequestKey());
    },
  });
  const verify = useMutation({
    mutationFn: (input: { id: string; note: string }) => verifyPayment(input.id, input.note),
    onSuccess: apply,
  });
  const mayVerify = order.actions.verify_payments || perms.verify_payments;
  return (
    <Card
      title={t("orders.payments.title")}
      actions={
        order.actions.record_payment && !open ? (
          <Button
            variant="secondary"
            onClick={() => setOpen(true)}
            data-testid="payment-record-open"
          >
            <Plus aria-hidden className="size-4" />
            {t("orders.payments.record")}
          </Button>
        ) : undefined
      }
    >
      {open && (
        <form
          className="mb-4 space-y-3 rounded-card border border-line bg-surface-2/40 p-4"
          onSubmit={(event) => {
            event.preventDefault();
            record.mutate();
          }}
          data-testid="payment-form"
        >
          <PaymentFields draft={draft} onChange={setDraft} idPrefix="payment" />
          <ActionError error={record.error} />
          <FormActions>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              type="submit"
              disabled={record.isPending || !draft.amount}
              data-testid="payment-save"
            >
              {record.isPending ? t("common.working") : t("orders.payments.save")}
            </Button>
          </FormActions>
        </form>
      )}
      <ActionError error={verify.error} />
      {order.payments.length === 0 ? (
        <p className="ui-hint">{t("orders.payments.empty")}</p>
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="order-payments">
            <thead>
              <tr>
                <th>{t("orders.payments.receivedAt")}</th>
                <th>{t("orders.payments.amount")}</th>
                <th>{t("orders.payments.method")}</th>
                <th>{t("orders.payments.state")}</th>
                <th>{t("orders.payments.recordedBy")}</th>
                <th>
                  <span className="sr-only">{t("orders.common.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {order.payments.map((payment) => (
                <tr key={payment.id} data-testid="payment-row">
                  <td>
                    <TimeText value={payment.received_at} />
                    {payment.reference && (
                      <p className="text-xs text-fg-muted">
                        <bdi dir="ltr">{payment.reference}</bdi>
                      </p>
                    )}
                  </td>
                  <td>
                    <Money value={payment.amount} currency={payment.currency} />
                  </td>
                  <td>{label("paymentMethod", payment.method)}</td>
                  <td>
                    <CodeBadge group="paymentState" code={payment.state} />
                    {payment.verified_by && (
                      <p className="text-xs text-fg-muted">
                        {t("orders.payments.verifiedBy", { name: payment.verified_by.full_name })}
                      </p>
                    )}
                    {payment.void_reason && (
                      <p className="text-xs text-fg-muted">{payment.void_reason}</p>
                    )}
                  </td>
                  <td>
                    <PersonName person={payment.recorded_by} />
                  </td>
                  <td>
                    {/* The server answers whether this employee may verify or void this record
                        (nobody verifies a payment they recorded). */}
                    {(payment.can_verify || payment.can_void) && (
                      <span className="flex flex-wrap gap-2">
                        {payment.can_verify && (
                          <Button
                            variant="secondary"
                            disabled={verify.isPending}
                            data-testid="payment-verify"
                            onClick={() =>
                              void confirm({
                                title: t("orders.payments.verify"),
                                message: t("orders.payments.verifyMessage"),
                                confirmLabel: t("orders.payments.verify"),
                                reason: { label: t("orders.payments.verifyNote") },
                              }).then((answer) => {
                                if (answer.confirmed)
                                  verify.mutate({ id: payment.id, note: answer.reason });
                              })
                            }
                          >
                            {t("orders.payments.verify")}
                          </Button>
                        )}
                        {payment.can_void && (
                          <Button
                            variant="secondary"
                            onClick={() => setVoiding(payment)}
                            data-testid="payment-void"
                          >
                            {t("orders.payments.void")}
                          </Button>
                        )}
                      </span>
                    )}
                    {mayVerify && payment.state === "recorded" && payment.recorded_by_me && (
                      <p className="mt-1 text-xs text-fg-muted" data-testid="payment-own-note">
                        {t("orders.payments.ownPayment")}
                      </p>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {voiding && (
        <VoidPaymentForm
          payment={voiding}
          onDone={async (detail) => {
            await apply(detail);
            setVoiding(null);
          }}
          onCancel={() => setVoiding(null)}
        />
      )}
      {dialog}
    </Card>
  );
}

function VoidPaymentForm({
  payment,
  onDone,
  onCancel,
}: {
  payment: OrderPayment;
  onDone: (detail: OrderDetail) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [replace, setReplace] = useState(false);
  const [draft, setDraft] = useState<PaymentDraft>(() => ({
    ...emptyPayment(),
    amount: payment.amount === null ? "" : String(payment.amount),
    method: payment.method,
  }));
  const [requestKey] = useState(newRequestKey);
  const [confirm, dialog] = useConfirm();
  const submit = useMutation({
    mutationFn: () =>
      voidPayment(payment.id, {
        reason: reason.trim(),
        replacement: replace ? toPaymentInput(draft, requestKey) : null,
      }),
    onSuccess: onDone,
  });
  return (
    <div
      className="mt-4 space-y-3 rounded-card border border-danger/25 p-4"
      data-testid="void-form"
    >
      <p className="font-medium">{t("orders.payments.voidTitle")}</p>
      <p className="ui-hint">{t("orders.payments.voidNote")}</p>
      <TextArea
        label={t("orders.common.reason")}
        value={reason}
        onChange={setReason}
        maxLength={500}
        rows={2}
        required
        testId="void-reason"
      />
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={replace}
          onChange={(event) => setReplace(event.target.checked)}
        />
        {t("orders.payments.replaceWithCorrected")}
      </label>
      {replace && <PaymentFields draft={draft} onChange={setDraft} idPrefix="replacement" />}
      <ActionError error={submit.error} />
      <FormActions>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button
          variant="danger"
          disabled={submit.isPending || !reason.trim()}
          onClick={() =>
            void confirm({
              title: t("orders.payments.voidTitle"),
              message: t("orders.payments.voidConfirm"),
              confirmLabel: t("orders.payments.void"),
              tone: "danger",
            }).then((answer) => {
              if (answer.confirmed) submit.mutate();
            })
          }
          data-testid="void-save"
        >
          {t("orders.payments.void")}
        </Button>
      </FormActions>
      {dialog}
    </div>
  );
}

// --- refunds ---------------------------------------------------------------------------------
function RefundsCard({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const vocabulary = useVocabulary();
  const options = useOptions();
  const apply = useOrderUpdate(order.id);
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState("cash");
  const [reason, setReason] = useState("");
  const [requestKey, setRequestKey] = useState(newRequestKey);
  const [confirm, dialog] = useConfirm();
  const create = useMutation({
    mutationFn: () =>
      requestRefund(order.id, {
        request_key: requestKey,
        amount: amount.trim(),
        method,
        reason: reason.trim(),
      }),
    onSuccess: async (detail) => {
      await apply(detail);
      setOpen(false);
      setAmount("");
      setReason("");
      setRequestKey(newRequestKey());
    },
  });
  const move = useMutation({
    mutationFn: (input: { refund: OrderRefund; status: string; reason: string }) =>
      transitionRefund(input.refund.id, {
        status: input.status,
        ...(input.status === "cancelled" ? { reason: input.reason } : { reference: input.reason }),
      }),
    onSuccess: apply,
  });
  const ask = (refund: OrderRefund, status: string) =>
    void confirm({
      title: label("refundStatus", status),
      confirmLabel: label("refundStatus", status),
      tone: status === "cancelled" ? "danger" : "primary",
      reason:
        status === "cancelled"
          ? { label: t("orders.common.reason"), required: true }
          : { label: t("orders.refunds.reference"), maxLength: 200 },
    }).then((answer) => {
      if (answer.confirmed) move.mutate({ refund, status, reason: answer.reason });
    });
  const showCard = order.refunds.length > 0 || order.actions.request_refund;
  if (!showCard) return null;
  const refundable = order.financial.refundable ?? null;
  return (
    <Card
      title={t("orders.refunds.title")}
      actions={
        order.actions.request_refund && !open && (refundable === null || refundable > 0) ? (
          <Button
            variant="secondary"
            onClick={() => setOpen(true)}
            data-testid="refund-request-open"
          >
            {t("orders.refunds.request")}
          </Button>
        ) : undefined
      }
    >
      {open && (
        <div
          className="mb-4 space-y-3 rounded-card border border-line bg-surface-2/40 p-4"
          data-testid="refund-form"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              label={t("orders.payments.amount")}
              type="number"
              min={0}
              step="0.01"
              dir="ltr"
              value={amount}
              hint={
                refundable !== null
                  ? t("orders.refunds.refundableHint", { amount: refundable.toFixed(2) })
                  : undefined
              }
              onChange={(event) => setAmount(event.target.value)}
            />
            <SelectField
              label={t("orders.payments.method")}
              value={method}
              onChange={setMethod}
              options={options("paymentMethod", vocabulary.data?.payment_methods ?? ["cash"])}
            />
          </div>
          <TextArea
            label={t("orders.common.reason")}
            value={reason}
            onChange={setReason}
            maxLength={500}
            rows={2}
            required
          />
          <ActionError error={create.error} />
          <FormActions>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              disabled={create.isPending || !amount || !reason.trim()}
              onClick={() => create.mutate()}
            >
              {t("orders.refunds.submit")}
            </Button>
          </FormActions>
        </div>
      )}
      <ActionError error={move.error} />
      {order.refunds.length === 0 ? (
        <p className="ui-hint">{t("orders.refunds.empty")}</p>
      ) : (
        <ul className="space-y-3 text-sm" data-testid="order-refunds">
          {order.refunds.map((refund) => (
            <li key={refund.id} className="space-y-1 rounded-card border border-line p-3">
              <p className="flex flex-wrap items-center gap-2">
                <Money value={refund.amount} currency={refund.currency} />
                <span>{label("paymentMethod", refund.method)}</span>
                <CodeBadge group="refundStatus" code={refund.status} />
                <span className="text-fg-muted">
                  <TimeText value={refund.requested_at} /> ·{" "}
                  <PersonName person={refund.requested_by} />
                </span>
              </p>
              <p className="text-fg-muted">{refund.reason}</p>
              {refund.reference && (
                <p className="text-xs text-fg-muted">
                  {t("orders.refunds.reference")}: <bdi dir="ltr">{refund.reference}</bdi>
                </p>
              )}
              {refund.cancel_reason && (
                <p className="text-xs text-fg-muted">{refund.cancel_reason}</p>
              )}
              {order.actions.manage_refunds && refund.allowed_transitions.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {refund.allowed_transitions.map((next) => (
                    <Button
                      key={next}
                      variant={next === "cancelled" ? "danger" : "secondary"}
                      disabled={move.isPending}
                      onClick={() => ask(refund, next)}
                      data-testid={`refund-${next}`}
                    >
                      {t(`orders.refunds.action.${next}`)}
                    </Button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {dialog}
    </Card>
  );
}

/** Link to a native order from a sale (record drawer and sale page). */
export function OpenOrderLink({ orderId, children }: { orderId: string; children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <RecordLink
      to={{ kind: "order", id: orderId }}
      className="ui-btn-secondary"
      testId="open-native-order"
    >
      {children ?? t("orders.orders.open")}
    </RecordLink>
  );
}

export function NativeSaleNotice({ orderId }: { orderId: string }) {
  const { t } = useTranslation();
  return (
    <Alert tone="info">
      <span className="flex flex-wrap items-center justify-between gap-3">
        <span>{t("orders.orders.nativeSaleNote")}</span>
        <OpenOrderLink orderId={orderId} />
      </span>
    </Alert>
  );
}
