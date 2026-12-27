/**
 * Orders created by employees (direct sales): list, new order, order page with its status
 * workflow, payments with verification, refunds, history and linked service cases. Allowed
 * actions come from the server (`allowed_transitions`, `actions`, permission flags); the screen
 * never decides a transition or computes a balance itself.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, ShoppingCart } from "lucide-react";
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
import { AccessError } from "../../features/crm/access";
import {
  Filters,
  Item,
  Money,
  Pagination,
  SearchBox,
  SelectFilter,
} from "../../features/crm/components";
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
  ActionError,
  CodeBadge,
  CustomerName,
  History,
  LinesTable,
  PersonName,
  SelectField,
  TextArea,
  TimeText,
  TotalsBox,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { DateText } from "../../features/crm/components";
import { businessNowInput, fromBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import { DocumentForm } from "./DocumentForm";
import { ReassignControl } from "./SalesDeskShared";

const PAGE_SIZE = 25;
/** Statuses whose change needs a reason (same list as the server). */
const REASON_REQUIRED = ["cancelled", "delivery_failed", "delivery_postponed"];

export function OrdersPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  const { values, update } = useUrlState({ status: "", mine: "", awaiting: "", q: "", page: "1" });
  const page = pageFrom(values.page);
  const query = useQuery({
    queryKey: ["orders", "orders", values],
    queryFn: () =>
      fetchOrders({
        status: values.status,
        mine: values.mine === "1",
        awaiting_fulfilment: values.awaiting === "1",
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
            options={[
              ["", t("common.all")],
              ...options("orderStatus", vocabulary.data?.order_statuses ?? []),
            ]}
          />
          <SelectFilter
            label={t("orders.list.fulfilment")}
            value={values.awaiting}
            onChange={(awaiting) => update({ awaiting, page: "1" })}
            options={[
              ["", t("common.all")],
              ["1", t("orders.list.awaitingFulfilment")],
            ]}
          />
          {perms.view_all && (
            <SelectFilter
              label={t("orders.list.responsible")}
              value={values.mine}
              onChange={(mine) => update({ mine, page: "1" })}
              options={[
                ["", t("orders.list.everyone")],
                ["1", t("orders.list.mine")],
              ]}
            />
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
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.list.date")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.list.responsible")}</th>
                    <th>{t("orders.totals.total")}</th>
                    <th>{t("orders.financial.balance_due")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <Link
                          to={`/crm/orders/${row.id}`}
                          className="ui-link"
                          data-testid="order-open"
                        >
                          <bdi dir="ltr">{row.number}</bdi>
                        </Link>
                      </td>
                      <td>
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <CustomerName customer={row.customer} />
                      </td>
                      <td>
                        <CodeBadge group="orderStatus" code={row.status} />
                      </td>
                      <td>
                        <PersonName person={row.responsible} />
                      </td>
                      <td>
                        <Money value={row.total} currency={row.currency} />
                      </td>
                      <td>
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
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "order", orderId],
    queryFn: () => fetchOrder(orderId),
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          query.data
            ? t("orders.orders.title", { number: query.data.number })
            : t("orders.orders.details")
        }
        actions={<BackLink to="/crm/orders" label={t("orders.nav.orders")} />}
      />
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && <OrderView order={query.data} />}
    </div>
  );
}

function useOrderUpdate(orderId: string) {
  const queryClient = useQueryClient();
  return async (detail: OrderDetail) => {
    queryClient.setQueryData(["orders", "order", orderId], detail);
    await queryClient.invalidateQueries({ queryKey: ["orders", "orders"] });
  };
}

function OrderView({ order }: { order: OrderDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const perms = useDeskPermissions();
  const [editing, setEditing] = useState(false);
  const queryClient = useQueryClient();
  const apply = useOrderUpdate(order.id);
  const [confirm, dialog] = useConfirm();
  const status = useMutation({
    mutationFn: (input: { status: string; reason: string }) =>
      changeOrderStatus(order.id, { ...input, expected_version: order.version }),
    onSuccess: apply,
  });
  const askStatus = (next: string) => {
    const needsReason = REASON_REQUIRED.includes(next);
    void confirm({
      title: t("orders.orders.changeStatusTo", { status: label("orderStatus", next) }),
      message: next === "cancelled" ? t("orders.orders.cancelWarning") : undefined,
      confirmLabel: label("orderStatus", next),
      tone: next === "cancelled" ? "danger" : "primary",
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
    <div className="grid gap-6 xl:grid-cols-3" data-testid="order-detail">
      <div className="space-y-6 xl:col-span-2">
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
          <dl className="ui-dl">
            <Item label={t("orders.list.customer")}>
              <CustomerName customer={order.customer} />
            </Item>
            <Item label={t("orders.form.salesChannel")}>
              {label("salesChannel", order.sales_channel)}
            </Item>
            <Item label={t("orders.form.responsible")}>
              <PersonName person={order.responsible} />
            </Item>
            <Item label={t("orders.common.createdBy")}>
              <PersonName person={order.created_by} />
            </Item>
            <Item label={t("orders.list.date")}>
              <TimeText value={order.created_at} />
            </Item>
            <Item label={t("orders.form.scheduledDelivery")}>
              <DateText value={order.scheduled_delivery_date} />
            </Item>
            <Item label={t("orders.form.deliveryAddress")}>
              <span className="whitespace-pre-wrap">{order.delivery_address || "—"}</span>
            </Item>
            {order.delivered_at && (
              <Item label={t("orders.orders.deliveredAt")}>
                <TimeText value={order.delivered_at} />
              </Item>
            )}
            {order.quotation && (
              <Item label={t("orders.orders.fromQuotation")}>
                <Link to={`/crm/quotations/${order.quotation.id}`} className="ui-link">
                  <bdi dir="ltr">{order.quotation.number}</bdi>
                </Link>
              </Item>
            )}
            {order.reservation && (
              <Item label={t("orders.orders.fromReservation")}>
                <Link to={`/crm/reservations/${order.reservation.id}`} className="ui-link">
                  <bdi dir="ltr">{order.reservation.number}</bdi>
                </Link>
              </Item>
            )}
            {order.cancel_reason && (
              <Item label={t("orders.orders.cancelReason")}>{order.cancel_reason}</Item>
            )}
            {order.notes && (
              <Item label={t("orders.form.notes")}>
                <span className="whitespace-pre-wrap">{order.notes}</span>
              </Item>
            )}
          </dl>
          {actionsVisible && (
            <div
              className="mt-5 flex flex-wrap gap-2 border-t border-line pt-4"
              data-testid="order-transitions"
            >
              {order.allowed_transitions.map((next) => (
                <Button
                  key={next}
                  variant={next === "cancelled" ? "danger" : "secondary"}
                  disabled={status.isPending}
                  onClick={() => askStatus(next)}
                  data-testid={`order-status-${next}`}
                >
                  {t("orders.orders.moveTo", { status: label("orderStatus", next) })}
                </Button>
              ))}
            </div>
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

        <Card title={t("orders.history.title")}>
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
        </Card>
      </div>
      <div className="space-y-6">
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
                  <Link to={`/crm/cases/${item.id}`} className="ui-link">
                    <bdi dir="ltr">{item.number}</bdi>
                  </Link>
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
  return (
    <Card title={t("orders.financial.title")}>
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
          className="mb-5 space-y-4 rounded-card border border-line p-4"
          onSubmit={(event) => {
            event.preventDefault();
            record.mutate();
          }}
          data-testid="payment-form"
        >
          <PaymentFields draft={draft} onChange={setDraft} idPrefix="payment" />
          <ActionError error={record.error} />
          <div className="flex gap-2">
            <Button
              type="submit"
              disabled={record.isPending || !draft.amount}
              data-testid="payment-save"
            >
              {record.isPending ? t("common.working") : t("orders.payments.save")}
            </Button>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
          </div>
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
                    {order.actions.verify_payments && payment.state === "recorded" && (
                      <span className="flex flex-wrap gap-2">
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
                        <Button
                          variant="secondary"
                          onClick={() => setVoiding(payment)}
                          data-testid="payment-void"
                        >
                          {t("orders.payments.void")}
                        </Button>
                      </span>
                    )}
                    {order.actions.verify_payments && payment.state === "verified" && (
                      <Button
                        variant="secondary"
                        onClick={() => setVoiding(payment)}
                        data-testid="payment-void"
                      >
                        {t("orders.payments.void")}
                      </Button>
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
  const submit = useMutation({
    mutationFn: () =>
      voidPayment(payment.id, {
        reason: reason.trim(),
        replacement: replace ? toPaymentInput(draft, requestKey) : null,
      }),
    onSuccess: onDone,
  });
  return (
    <div className="mt-5 space-y-4 rounded-card border border-line p-4" data-testid="void-form">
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
      <div className="flex gap-2">
        <Button
          variant="danger"
          disabled={submit.isPending || !reason.trim()}
          onClick={() => submit.mutate()}
          data-testid="void-save"
        >
          {t("orders.payments.void")}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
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
          className="mb-5 space-y-4 rounded-card border border-line p-4"
          data-testid="refund-form"
        >
          <div className="grid gap-4 sm:grid-cols-2">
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
          <div className="flex gap-2">
            <Button
              disabled={create.isPending || !amount || !reason.trim()}
              onClick={() => create.mutate()}
            >
              {t("orders.refunds.submit")}
            </Button>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
          </div>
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
    <Link
      to={`/crm/orders/${orderId}`}
      className="ui-btn-secondary"
      data-testid="open-native-order"
    >
      {children ?? t("orders.orders.open")}
    </Link>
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
