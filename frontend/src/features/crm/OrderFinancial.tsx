/**
 * Payment and collection section of an order (sale page and dashboard drawer).
 *
 * Every amount, eligibility and availability decision comes from the backend
 * (apps/business/financial_actions.py, API_CONTRACTS §6.3). The website stays authoritative for
 * its orders and payments: an action is sent to the website, never recorded here. While the
 * website connection is not in place an eligible action is shown as unavailable (no button), and
 * nothing is presented as done.
 *
 * Staff cash verification (D-A) is recorded in the CRM and shown in its own section
 * (CollectionVerification.tsx). A cash refund needs a verified collection (D-D): when it is the
 * only thing missing, the screen says so instead of hiding the action.
 *
 * Shopify orders (B049) are inbound only: nothing is ever sent to a Shopify store, and a closed
 * store keeps its records as imported. The website hand-off actions therefore never apply to them
 * and are not shown (2027-01-01); their cash-on-delivery money is verified in the staff
 * verification section, and a manual store payment is explained as having no approved
 * verification method.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, CircleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Badge, Button, Card, fieldErrors, useErrorMessage } from "../../components/ui";
import {
  type ActionState,
  FINANCIAL_ACTIONS,
  type FinancialActionName,
  type FinancialSummary,
  submitFinancialAction,
} from "./api";
import { CollectionVerificationSection, VerificationStatusBadge } from "./CollectionVerification";
import { Money, OrderStatusBadge, PaymentStatusBadge } from "./components";
import { unrecognised } from "../../lib/labels";

const BASIS_TONES: Record<string, "green" | "sky" | "amber"> = {
  gateway_verified: "green",
  staff_verified: "green",
  historical_ledger: "sky",
  historical_settlement: "sky",
  historical_acceptance: "sky",
  recorded_unverified: "amber",
};

export function CollectionBasisBadge({ basis }: { basis: string | null | undefined }) {
  const { t } = useTranslation();
  if (!basis) return null;
  const Icon = basis === "recorded_unverified" ? CircleAlert : BadgeCheck;
  return (
    <Badge tone={BASIS_TONES[basis] ?? "amber"}>
      <span className="inline-flex items-center gap-1" data-testid="collection-basis">
        <Icon aria-hidden className="size-3.5" />
        {t(`crm.collectionBasis.${basis}`, { defaultValue: basis })}
      </span>
    </Badge>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-line/60 py-2 last:border-0">
      <dt className="text-xs font-medium text-fg-muted">{label}</dt>
      <dd className="text-sm text-fg text-end">{children}</dd>
    </div>
  );
}

export function OrderFinancial({
  saleKey,
  financial,
  methodLabel,
  orderFactsShown = false,
}: {
  saleKey: string;
  financial: FinancialSummary;
  methodLabel: (method: string | null | undefined) => string;
  /** The order amount, statuses and payment method are already shown next to this card. */
  orderFactsShown?: boolean;
}) {
  const { t } = useTranslation();
  const currency = financial.currency;
  const [open, setOpen] = useState<FinancialActionName | null>(null);
  // Shopify orders are never changed from the CRM (inbound only): no website hand-off actions.
  const shopify = saleKey.startsWith("shopify:");
  const actions = shopify ? null : financial.actions;
  const eligible = actions ? FINANCIAL_ACTIONS.filter((name) => actions[name]?.eligible) : [];
  // D-D: a cash refund waits for a verified collection; say so rather than hide the reason.
  const refundWaits = actions?.confirm_manual_refund?.reason === "collection_not_verified";
  const verification = financial.collection_verification;
  // Presentation only (2027-01-01 cleanup): each fact is shown once. "Recorded only" is already
  // said by the verification status beside the verified amount, and a refund row appears only
  // when there is something to say about refunds.
  const basisShown =
    financial.collection_basis !== "recorded_unverified" || !financial.verification_status;
  const verified = financial.verified_collected_amount;
  const staffOnlyPart =
    (financial.staff_verified_amount ?? 0) > 0 &&
    (financial.staff_verified_amount ?? 0) !== (verified ?? 0);
  const partlyVerified = (verified ?? 0) > 0 && (financial.unverified_amount ?? 0) > 0;
  const refundShown = (financial.refunded_amount ?? 0) !== 0 || financial.refund_status !== "none";
  return (
    <Card title={t("crm.orderFinance.title")}>
      <div data-testid="order-financial">
        {financial.is_suspected_test && (
          <p className="mb-3 text-xs text-walnut">{t("crm.orderFinance.suspectedNote")}</p>
        )}
        <dl>
          {!orderFactsShown && (
            <>
              <Row label={t("crm.orderFinance.orderAmount")}>
                <Money value={financial.order_amount} currency={currency} />
              </Row>
              <Row label={t("crm.orderFinance.orderStatus")}>
                {financial.order_status ? (
                  <OrderStatusBadge status={financial.order_status} />
                ) : (
                  "—"
                )}
              </Row>
              <Row label={t("crm.columns.paymentMethod")}>
                {methodLabel(financial.payment_method)}
              </Row>
              <Row label={t("crm.orderFinance.paymentStatus")}>
                {financial.payment_status ? (
                  <PaymentStatusBadge status={financial.payment_status} />
                ) : (
                  "—"
                )}
              </Row>
            </>
          )}
          <Row label={t("crm.orderFinance.recordedPaid")}>
            <span className="flex flex-col items-end gap-1" data-testid="recorded-paid">
              {financial.recorded_paid_amount === null ? (
                <span className="text-gold">
                  {financial.paid_without_verified_amount
                    ? t("crm.orderFinance.paidWithoutAmount")
                    : t("crm.sales.notVerifiable")}
                </span>
              ) : (
                <Money value={financial.recorded_paid_amount} currency={currency} />
              )}
              {basisShown && <CollectionBasisBadge basis={financial.collection_basis} />}
            </span>
          </Row>
          {(verified !== null || financial.verification_status) && (
            <Row label={t("crm.orderFinance.verifiedCollected")}>
              <span className="flex flex-col items-end gap-1">
                <span className="inline-flex flex-wrap items-center justify-end gap-2">
                  {verified !== null && (
                    <span data-testid="verified-collected">
                      <Money value={verified} currency={currency} />
                    </span>
                  )}
                  <VerificationStatusBadge status={financial.verification_status} />
                </span>
                {staffOnlyPart && (
                  <span className="text-xs text-fg-muted" data-testid="staff-verified">
                    {t("crm.verification.byStaff")}{" "}
                    <Money value={financial.staff_verified_amount} currency={currency} />
                  </span>
                )}
                {partlyVerified && (
                  <span className="text-xs text-gold" data-testid="unverified-amount">
                    {t("crm.verification.unverified")}{" "}
                    <Money value={financial.unverified_amount} currency={currency} />
                  </span>
                )}
              </span>
            </Row>
          )}
          <Row label={t("crm.orderFinance.outstanding")}>
            <span data-testid="outstanding">
              {financial.outstanding_amount === null ? (
                "—"
              ) : (
                <Money value={financial.outstanding_amount} currency={currency} />
              )}
            </span>
          </Row>
          {refundShown && (
            <Row label={t("crm.orderFinance.refunded")}>
              <span className="flex flex-col items-end gap-1" data-testid="refund-status">
                <Money value={financial.refunded_amount} currency={currency} />
                <span
                  className={
                    financial.refund_status === "review_needed" ||
                    financial.refund_status === "amount_missing"
                      ? "text-xs text-gold"
                      : "text-xs text-fg-muted"
                  }
                >
                  {t(`crm.refundStatus.${financial.refund_status}`, {
                    defaultValue: unrecognised(t, financial.refund_status),
                  })}
                </span>
              </span>
            </Row>
          )}
        </dl>
        {financial.payments_to_verify > 0 && (
          <p className="mt-3 text-xs text-gold" data-testid="needs-verification">
            {t("crm.orderFinance.needsVerification")}
          </p>
        )}
        {(financial.verified_not_recorded_amount ?? 0) > 0 && (
          <p className="mt-3 text-xs text-gold" data-testid="verified-not-recorded">
            {t("crm.verification.notRecordedOnWebsite")}{" "}
            <Money value={financial.verified_not_recorded_amount} currency={currency} />
          </p>
        )}
        {shopify &&
          financial.payments_to_verify > 0 &&
          verification &&
          !verification.applies &&
          (financial.payment_method ?? "").trim().toLowerCase() === "manual" && (
            <p className="mt-3 text-xs text-fg-muted" data-testid="manual-not-verifiable">
              {t("crm.orderFinance.manualNotVerifiable")}
            </p>
          )}
        {verification && (
          <CollectionVerificationSection
            saleKey={saleKey}
            state={verification}
            currency={currency}
          />
        )}

        {actions && (
          <div className="mt-5 space-y-3 border-t border-line pt-4" data-testid="financial-actions">
            <p className="ui-label">{t("crm.orderFinance.actions")}</p>
            {eligible.length === 0 && !refundWaits && (
              <p className="ui-hint">{t("crm.orderFinance.noAction")}</p>
            )}
            {refundWaits && (
              <div className="space-y-1" data-testid="refund-needs-verification">
                <span className="text-sm font-medium text-fg">
                  {t("crm.financialAction.confirm_manual_refund")}
                </span>
                <p className="text-xs text-fg-muted">
                  {t("crm.financialAction.reason.collection_not_verified")}
                </p>
              </div>
            )}
            {eligible.map((name) => {
              const state = actions[name] as ActionState;
              return (
                <div key={name} className="space-y-2" data-testid={`action-${name}`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium text-fg">
                      {t(`crm.financialAction.${name}`)}
                    </span>
                    {state.available ? (
                      open !== name && (
                        <Button variant="secondary" onClick={() => setOpen(name)}>
                          {t(`crm.financialAction.${name}`)}
                        </Button>
                      )
                    ) : (
                      <span className="text-xs text-fg-muted" data-testid="action-unavailable">
                        {t(`crm.financialAction.unavailable.${state.unavailable_reason}`, {
                          defaultValue: t("crm.financialAction.unavailable.generic"),
                        })}
                      </span>
                    )}
                  </div>
                  {state.available && open === name && (
                    <ActionForm
                      saleKey={saleKey}
                      action={name}
                      state={state}
                      financial={financial}
                      methodLabel={methodLabel}
                      onClose={() => setOpen(null)}
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Card>
  );
}

function today(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `fa-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function ActionForm({
  saleKey,
  action,
  state,
  financial,
  methodLabel,
  onClose,
}: {
  saleKey: string;
  action: FinancialActionName;
  state: ActionState;
  financial: FinancialSummary;
  methodLabel: (method: string | null | undefined) => string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const refund = action === "confirm_manual_refund";
  const methods = refund ? financial.refund_methods : financial.collection_methods;
  const [key] = useState(newKey);
  const [confirming, setConfirming] = useState(false);
  const [draft, setDraft] = useState({
    amount: state.max_amount === null ? "" : state.max_amount.toFixed(2),
    occurred_on: today(),
    method: methods[0] ?? "",
    reference: "",
    note: "",
  });
  const submit = useMutation({
    mutationFn: () => submitFinancialAction(saleKey, action, { ...draft, idempotency_key: key }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["crm", "sale", saleKey] });
      await queryClient.invalidateQueries({ queryKey: ["crm", "dashboard"] });
      await queryClient.invalidateQueries({ queryKey: ["crm", "drill"] });
      await queryClient.invalidateQueries({ queryKey: ["crm", "sales"] });
      await queryClient.invalidateQueries({ queryKey: ["crm", "payments"] });
      await queryClient.invalidateQueries({ queryKey: ["work"] });
    },
  });
  const done = submit.isSuccess;
  useUnsavedChanges(
    !done && (confirming || draft.reference !== "" || draft.note !== "" || submit.isPending),
  );
  const errorFor = (name: string) =>
    fieldErrors(submit.error, name)?.map((code) =>
      t(`crm.financialAction.errors.${code}`, { defaultValue: code }),
    );
  if (done) {
    return (
      <Alert tone="success">
        <p data-testid="action-accepted">{t("crm.financialAction.accepted")}</p>
        <Button variant="secondary" className="mt-2" onClick={onClose}>
          {t("drawer.close")}
        </Button>
      </Alert>
    );
  }
  const amountLabel = refund
    ? t("crm.financialAction.refundAmount")
    : t("crm.financialAction.amountReceived");
  return (
    <form
      className="space-y-3 rounded-card border border-line p-3"
      data-testid="financial-action-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) setConfirming(true);
        else submit.mutate();
      }}
    >
      {!confirming ? (
        <>
          <p className="ui-hint">
            {refund
              ? t("crm.financialAction.refundableHint")
              : t("crm.financialAction.outstandingHint")}{" "}
            <Money value={state.max_amount} currency={financial.currency} />
          </p>
          <FormField label={amountLabel} errors={errorFor("amount")}>
            <input
              className="ui-input"
              inputMode="decimal"
              dir="ltr"
              required
              value={draft.amount}
              onChange={(event) => setDraft({ ...draft, amount: event.target.value })}
            />
          </FormField>
          <FormField
            label={
              refund ? t("crm.financialAction.refundDate") : t("crm.financialAction.collectionDate")
            }
            errors={errorFor("occurred_on")}
          >
            <input
              className="ui-input"
              type="date"
              required
              max={today()}
              value={draft.occurred_on}
              onChange={(event) => setDraft({ ...draft, occurred_on: event.target.value })}
            />
          </FormField>
          <FormField
            label={refund ? t("crm.financialAction.refundMethod") : t("crm.financialAction.method")}
            errors={errorFor("method")}
          >
            <select
              className="ui-select"
              value={draft.method}
              onChange={(event) => setDraft({ ...draft, method: event.target.value })}
            >
              {methods.map((method) => (
                <option key={method} value={method}>
                  {t(`crm.collectionMethod.${method}`, { defaultValue: methodLabel(method) })}
                </option>
              ))}
            </select>
          </FormField>
          <FormField
            label={
              refund
                ? t("crm.financialAction.reasonOrReference")
                : t("crm.financialAction.reference")
            }
            errors={errorFor("reference")}
          >
            <input
              className="ui-input"
              maxLength={200}
              value={draft.reference}
              onChange={(event) => setDraft({ ...draft, reference: event.target.value })}
            />
          </FormField>
          <FormField label={t("crm.financialAction.note")} errors={errorFor("note")}>
            <input
              className="ui-input"
              maxLength={500}
              value={draft.note}
              onChange={(event) => setDraft({ ...draft, note: event.target.value })}
            />
          </FormField>
          <p className="ui-hint">{t("crm.financialAction.employeeNote")}</p>
        </>
      ) : (
        <Alert tone="warning">
          <p data-testid="action-confirmation">
            {t(
              refund
                ? "crm.financialAction.confirmRefund"
                : "crm.financialAction.confirmCollection",
              {
                date: draft.occurred_on,
                method: t(`crm.collectionMethod.${draft.method}`, { defaultValue: draft.method }),
              },
            )}{" "}
            <Money value={Number(draft.amount)} currency={financial.currency} />
          </p>
        </Alert>
      )}
      {submit.isError && <Alert>{message(submit.error)}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={submit.isPending}>
          {confirming ? t("crm.financialAction.confirm") : t("crm.financialAction.review")}
        </Button>
        <Button
          variant="secondary"
          disabled={submit.isPending}
          onClick={() => (confirming ? setConfirming(false) : onClose())}
        >
          {confirming ? t("crm.financialAction.back") : t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function FormField({
  label,
  errors,
  children,
}: {
  label: string;
  errors?: string[];
  children: ReactNode;
}) {
  return (
    <label className="block space-y-1.5">
      <span className="ui-label">{label}</span>
      {children}
      {errors && errors.length > 0 && (
        <span className="block text-xs text-danger">{errors.join(" · ")}</span>
      )}
    </label>
  );
}

// --- sale and payment statuses (B044 D2: presentation only) -----------------------------------

/** Source system of orders created in the Engagement Center (direct sales). */
export const NATIVE_SOURCE = "engagement_center";

type StatusTone = "neutral" | "green" | "amber" | "red" | "sky";

const NATIVE_ORDER_TONES: Record<string, StatusTone> = {
  confirmed: "sky",
  preparing: "amber",
  ready_for_dispatch: "amber",
  shipped: "sky",
  delivery_failed: "red",
  delivery_postponed: "amber",
  delivered: "green",
  completed: "green",
  cancelled: "neutral",
};
const NATIVE_PAYMENT_TONES: Record<string, StatusTone> = {
  paid: "green",
  partially_paid: "amber",
  unpaid: "amber",
  refunded: "red",
};
const PAYMENT_RECORD_TONES: Record<string, StatusTone> = {
  recorded: "amber",
  verified: "green",
  voided: "neutral",
};

type SaleStatuses = {
  source_system?: string | null;
  order_status?: string | null;
  source_order_status?: string | null;
  payment_status?: string | null;
  source_payment_status?: string | null;
};

const isNative = (sale: { source_system?: string | null }) => sale.source_system === NATIVE_SOURCE;

/**
 * Order status of a sale. A direct sale shows its own order status (Delivered, Shipped, …): the
 * unified status groups delivered orders under "Completed" for the figures, which must not be
 * read as payment or closure. Website and historical sales keep the unified label.
 */
export function SaleOrderStatusBadge({ sale }: { sale: SaleStatuses }) {
  const { t } = useTranslation();
  const own = isNative(sale) ? sale.source_order_status : null;
  if (own) {
    return (
      <Badge tone={NATIVE_ORDER_TONES[own] ?? "neutral"}>
        <span data-testid="sale-order-status">
          {t(`orders.orderStatus.${own}`, { defaultValue: unrecognised(t, own) })}
        </span>
      </Badge>
    );
  }
  if (!sale.order_status) return null;
  return <OrderStatusBadge status={sale.order_status} />;
}

/**
 * Payment status of a sale: recorded money compared with the order total. A direct sale shows
 * "Partly paid" where the unified status (used by the figures and filters) says "Unpaid".
 * Verification is a separate fact (SaleVerification).
 */
export function SalePaymentStatusBadge({ sale }: { sale: SaleStatuses }) {
  const { t } = useTranslation();
  const own = isNative(sale) ? sale.source_payment_status : null;
  if (own) {
    return (
      <Badge tone={NATIVE_PAYMENT_TONES[own] ?? "neutral"}>
        <span data-testid="sale-payment-status">
          {t(`crm.nativePaymentStatus.${own}`, { defaultValue: unrecognised(t, own) })}
        </span>
      </Badge>
    );
  }
  if (!sale.payment_status) return null;
  return <PaymentStatusBadge status={sale.payment_status} />;
}

/** Whether the recorded money has been verified (shown apart from the payment status). */
export function SaleVerification({ status }: { status: string | null | undefined }) {
  if (!status) return null;
  return <VerificationStatusBadge status={status} />;
}

type PaymentStatuses = {
  source_system: string;
  kind: string;
  source_status?: string | null;
  payment_status: string;
  verification?: string | null;
};

/**
 * Status of one payment record. A payment recorded in the Engagement Center is "Recorded –
 * awaiting verification" until a second employee verifies it: never "Paid". Website and
 * historical records keep their payment status with the evidence behind the money.
 */
export function PaymentRecordStatus({
  row,
  withBasis = true,
}: {
  row: PaymentStatuses;
  /** False where the evidence has its own column. */
  withBasis?: boolean;
}) {
  const { t } = useTranslation();
  const status = row.source_status ?? "";
  if (isNative(row) && row.kind === "payment" && status) {
    return (
      <Badge tone={PAYMENT_RECORD_TONES[status] ?? "neutral"}>
        <span data-testid="payment-record-status">
          {t(`crm.paymentRecord.${status}`, { defaultValue: unrecognised(t, status) })}
        </span>
      </Badge>
    );
  }
  if (isNative(row) && row.kind === "refund" && status.startsWith("refund_")) {
    const refund = status.slice("refund_".length);
    return (
      <Badge tone={refund === "completed" ? "green" : refund === "cancelled" ? "neutral" : "amber"}>
        <span data-testid="payment-record-status">
          {t(`orders.refundStatus.${refund}`, { defaultValue: unrecognised(t, refund) })}
        </span>
      </Badge>
    );
  }
  if (!withBasis) return <PaymentStatusBadge status={row.payment_status} />;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <PaymentStatusBadge status={row.payment_status} />
      <CollectionBasisBadge basis={row.verification} />
    </span>
  );
}

/**
 * A unified payment status that groups records (reports): "unpaid" there also covers partly paid
 * orders, and the label says so.
 */
export function UnifiedPaymentStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  if (status !== "unpaid") return <PaymentStatusBadge status={status} />;
  return <Badge tone="amber">{t("crm.sales.paymentFilterUnpaid")}</Badge>;
}

/**
 * A status code as recorded by a website or the historical records: its business label when one
 * is known, otherwise the code itself under a muted "Website status" label (never a bare code).
 */
export function SourceStatusText({ code, domain }: { code: string; domain: "order" | "payment" }) {
  const { t, i18n } = useTranslation();
  const key = `crm.sourceStatus.${domain}.${code.trim().toLowerCase()}`;
  if (i18n.exists(key)) {
    return <span data-testid="source-status">{t(key)}</span>;
  }
  return (
    <span data-testid="source-status">
      <span className="text-fg-muted">{t("crm.sales.websiteStatus")}: </span>
      <bdi dir="ltr">{code}</bdi>
    </span>
  );
}
