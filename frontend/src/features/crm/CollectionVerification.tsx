/**
 * Staff verification of cash-on-delivery collections (owner decision D-A; API_CONTRACTS §6.3a),
 * and of manual payments of a permanently closed Shopify store (SH-16, 2027-01-01): same record,
 * safeguards and corrections, with wording that never calls a manual payment cash on delivery.
 *
 * Recorded in the CRM only: the website's order and payment records never change. Every amount,
 * eligibility and limit comes from the backend (apps/business/collection_verification.py), which
 * validates again. Online payments never show this section: gateway evidence verifies them
 * automatically. Times are entered in Cairo time whatever the computer's own setting.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, History } from "lucide-react";
import { createContext, type ReactNode, useContext, useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { ApiError } from "../../lib/http";
import { Alert, Badge, Button, fieldErrors, useErrorMessage } from "../../components/ui";
import {
  businessNowInput,
  formatDateTime,
  fromBusinessInput,
  toBusinessInput,
} from "../../lib/format";
import { useLang } from "../calls/components";
import {
  type CollectionVerification,
  type CollectionVerificationInput,
  type CollectionVerificationState,
  correctCollectionVerification,
  fetchCollectionStaff,
  submitCollectionVerification,
} from "./api";
import { Money } from "./components";

const STATUS_TONES: Record<string, "green" | "amber" | "sky"> = {
  verified: "green",
  partially_verified: "sky",
  unverified: "amber",
};

export function VerificationStatusBadge({ status }: { status: string | null | undefined }) {
  const { t } = useTranslation();
  if (!status) return null;
  return (
    <Badge tone={STATUS_TONES[status] ?? "amber"}>
      <span data-testid="verification-status">
        {t(`crm.verificationStatus.${status}`, { defaultValue: status })}
      </span>
    </Badge>
  );
}

/** The verification basis reported by the backend (`cash_on_delivery` or
 * `closed_store_manual_payment`); it only selects the wording. */
const BasisContext = createContext<string | null>(null);
const MANUAL_BASIS = "closed_store_manual_payment";

function useVerificationText(own?: string | null) {
  const { t } = useTranslation();
  const inherited = useContext(BasisContext);
  const basis = own === undefined ? inherited : own;
  return (key: string, options?: Record<string, unknown>): string =>
    basis === MANUAL_BASIS
      ? t([`crm.verification.manual.${key}`, `crm.verification.${key}`], options ?? {})
      : t(`crm.verification.${key}`, options ?? {});
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : "00000000-0000-4000-8000-" + Date.now().toString(16).padStart(12, "0").slice(-12);
}

function invalidate(queryClient: ReturnType<typeof useQueryClient>, saleKey: string) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: ["crm", "sale", saleKey] }),
    queryClient.invalidateQueries({ queryKey: ["crm", "dashboard"] }),
    queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
    queryClient.invalidateQueries({ queryKey: ["crm", "sales"] }),
    queryClient.invalidateQueries({ queryKey: ["crm", "payments"] }),
    queryClient.invalidateQueries({ queryKey: ["crm", "payment"] }),
    // Figures shown elsewhere: the historical store dashboard and the work queues.
    queryClient.invalidateQueries({ queryKey: ["shopify"] }),
    queryClient.invalidateQueries({ queryKey: ["work"] }),
  ]);
}

export function CollectionVerificationSection({
  saleKey,
  state,
  currency,
}: {
  saleKey: string;
  state: CollectionVerificationState;
  currency: string | null | undefined;
}) {
  const { t } = useTranslation();
  const vt = useVerificationText(state.basis);
  const [mode, setMode] = useState<
    { kind: "new" } | { kind: "correct"; record: CollectionVerification } | null
  >(null);
  if (!state.applies && state.records.length === 0) return null;
  // Presentation (2027-01-01 cleanup): the explanation of what a confirmation records is shown
  // with the form that records it, not permanently under the status it would repeat.
  return (
    <BasisContext.Provider value={state.basis}>
      <div
        className="mt-5 space-y-3 border-t border-line pt-4"
        data-testid="collection-verification"
        data-basis={state.basis ?? undefined}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="ui-label">{vt("title")}</p>
          {state.can_verify && state.eligible && mode === null && (
            <Button variant="secondary" onClick={() => setMode({ kind: "new" })}>
              <BadgeCheck aria-hidden className="size-4" />
              {vt("confirm")}
            </Button>
          )}
        </div>
        {!state.can_verify && state.records.length === 0 && (
          <p className="ui-hint">{vt("explain")}</p>
        )}
        {state.can_verify && !state.eligible && state.reason && (
          <p className="text-xs text-fg-muted" data-testid="verification-unavailable">
            {t(`crm.verification.reason.${state.reason}`, {
              defaultValue: t("crm.financialAction.unavailable.generic"),
            })}
          </p>
        )}
        {mode?.kind === "new" && state.max_amount !== null && (
          <VerificationForm
            saleKey={saleKey}
            currency={currency}
            maxAmount={state.max_amount}
            expected={state.expected_verified_amount}
            onClose={() => setMode(null)}
          />
        )}
        {state.records.length > 0 && (
          <ol className="space-y-2" data-testid="verification-history" aria-label={vt("history")}>
            {state.records.map((record) => (
              <li key={record.id}>
                <RecordItem
                  record={record}
                  currency={currency}
                  canCorrect={
                    state.can_verify && state.available && !record.voided && mode === null
                  }
                  onCorrect={() => setMode({ kind: "correct", record })}
                />
                {mode?.kind === "correct" && mode.record.id === record.id && (
                  <CorrectionForm
                    saleKey={saleKey}
                    record={record}
                    currency={currency}
                    maxAmount={(state.max_amount ?? 0) + (record.amount ?? 0)}
                    onClose={() => setMode(null)}
                  />
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
    </BasisContext.Provider>
  );
}

function RecordItem({
  record,
  currency,
  canCorrect,
  onCorrect,
}: {
  record: CollectionVerification;
  currency: string | null | undefined;
  canCorrect: boolean;
  onCorrect: () => void;
}) {
  const vt = useVerificationText();
  const lang = useLang();
  const collector = record.collected_by?.full_name ?? record.collector_name ?? "—";
  return (
    <div
      className={`rounded-card border border-line p-3 text-sm ${record.voided ? "opacity-70" : ""}`}
      data-testid="verification-record"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`font-medium text-fg ${record.voided ? "line-through" : ""}`}>
          <Money value={record.amount} currency={record.currency ?? currency} />
        </span>
        {record.voided ? (
          <Badge tone="amber">{vt("voided")}</Badge>
        ) : (
          canCorrect && (
            <Button variant="secondary" onClick={onCorrect}>
              <History aria-hidden className="size-4" />
              {vt("correct")}
            </Button>
          )
        )}
      </div>
      <dl className="mt-2 grid gap-x-4 gap-y-1 text-xs text-fg-muted sm:grid-cols-2">
        <Field label={vt("collectedAt")}>{formatDateTime(record.collected_at, lang)}</Field>
        <Field label={vt("collectedBy")}>{collector}</Field>
        <Field label={vt("reference")}>
          <span dir="auto">{record.reference}</span>
        </Field>
        <Field label={vt("recordedBy")}>
          {record.recorded_by?.full_name ?? "—"} · {formatDateTime(record.recorded_at, lang)}
        </Field>
        {record.note && (
          <Field label={vt("note")}>
            <span dir="auto">{record.note}</span>
          </Field>
        )}
        {record.voided && (
          <Field label={vt("voidReason")}>
            <span dir="auto">{record.void_reason}</span>
            {record.voided_by && ` · ${record.voided_by.full_name}`}
            {record.voided_at && ` · ${formatDateTime(record.voided_at, lang)}`}
          </Field>
        )}
      </dl>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="inline">{label}: </dt>
      <dd className="inline text-fg">{children}</dd>
    </div>
  );
}

interface Draft {
  amount: string;
  collected_at: string;
  collector: string; // employee id, or "" for a named collection agent
  collector_name: string;
  reference: string;
  note: string;
}

function emptyDraft(amount: number | null): Draft {
  return {
    amount: amount === null ? "" : amount.toFixed(2),
    collected_at: businessNowInput(),
    collector: "",
    collector_name: "",
    reference: "",
    note: "",
  };
}

function toInput(draft: Draft, requestKey: string): CollectionVerificationInput {
  return {
    request_key: requestKey,
    amount: draft.amount.trim(),
    collected_at: fromBusinessInput(draft.collected_at) ?? draft.collected_at,
    collected_by_id: draft.collector || null,
    collector_name: draft.collector ? "" : draft.collector_name.trim(),
    reference: draft.reference.trim(),
    note: draft.note.trim(),
  };
}

/** Field-level rejections are shown next to the fields, so the form leaves the review step. */
function hasFieldErrors(error: unknown) {
  return error instanceof ApiError && Object.keys(error.fields).some((key) => key !== "sale");
}

function useErrorsFor(error: unknown, prefix = "") {
  const { t } = useTranslation();
  return (name: string) =>
    fieldErrors(error, prefix + name)?.map((code) =>
      t(`crm.verification.errors.${code}`, {
        defaultValue: t(`crm.financialAction.errors.${code}`, { defaultValue: code }),
      }),
    );
}

function DraftFields({
  draft,
  setDraft,
  errorFor,
  maxAmount,
  currency,
}: {
  draft: Draft;
  setDraft: (draft: Draft) => void;
  errorFor: (name: string) => string[] | undefined;
  maxAmount: number;
  currency: string | null | undefined;
}) {
  const vt = useVerificationText();
  const staff = useQuery({ queryKey: ["crm", "collection-staff"], queryFn: fetchCollectionStaff });
  return (
    <>
      <p className="ui-hint">
        {vt("maxHint")} <Money value={maxAmount} currency={currency} />
      </p>
      <FormField label={vt("amount")} errors={errorFor("amount")}>
        <input
          className="ui-input"
          inputMode="decimal"
          dir="ltr"
          required
          value={draft.amount}
          onChange={(event) => setDraft({ ...draft, amount: event.target.value })}
        />
      </FormField>
      <FormField label={vt("collectedAtCairo")} errors={errorFor("collected_at")}>
        <input
          className="ui-input"
          type="datetime-local"
          required
          max={businessNowInput()}
          value={draft.collected_at}
          onChange={(event) => setDraft({ ...draft, collected_at: event.target.value })}
        />
      </FormField>
      <FormField label={vt("collectedBy")} errors={errorFor("collected_by_id")}>
        <select
          className="ui-select"
          value={draft.collector}
          onChange={(event) => setDraft({ ...draft, collector: event.target.value })}
        >
          <option value="">{vt("collectionAgent")}</option>
          {(staff.data?.employees ?? []).map((person) => (
            <option key={person.id} value={person.id}>
              {person.full_name}
            </option>
          ))}
        </select>
      </FormField>
      {draft.collector === "" && (
        <FormField label={vt("collectorName")} errors={errorFor("collector_name")}>
          <input
            className="ui-input"
            maxLength={200}
            required
            value={draft.collector_name}
            onChange={(event) => setDraft({ ...draft, collector_name: event.target.value })}
          />
        </FormField>
      )}
      <FormField label={vt("reference")} errors={errorFor("reference")}>
        <input
          className="ui-input"
          maxLength={200}
          required
          value={draft.reference}
          onChange={(event) => setDraft({ ...draft, reference: event.target.value })}
        />
      </FormField>
      <FormField label={vt("noteOptional")} errors={errorFor("note")}>
        <input
          className="ui-input"
          maxLength={500}
          value={draft.note}
          onChange={(event) => setDraft({ ...draft, note: event.target.value })}
        />
      </FormField>
    </>
  );
}

function VerificationForm({
  saleKey,
  currency,
  maxAmount,
  expected,
  onClose,
}: {
  saleKey: string;
  currency: string | null | undefined;
  maxAmount: number;
  expected: number | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const vt = useVerificationText();
  const lang = useLang();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const [key] = useState(newKey);
  const [confirming, setConfirming] = useState(false);
  const [draft, setDraft] = useState(() => emptyDraft(maxAmount));
  const submit = useMutation({
    mutationFn: () =>
      submitCollectionVerification(saleKey, {
        ...toInput(draft, key),
        expected_verified_amount: expected === null ? null : expected.toFixed(2),
      }),
    onSuccess: () => invalidate(queryClient, saleKey),
    onError: (error) => {
      if (hasFieldErrors(error)) setConfirming(false);
    },
  });
  const errorFor = useErrorsFor(submit.error);
  useUnsavedChanges(
    !submit.isSuccess && (confirming || draft.reference !== "" || submit.isPending),
  );
  if (submit.isSuccess) {
    return (
      <Alert tone="success">
        <p data-testid="verification-saved">{vt("saved")}</p>
        <Button variant="secondary" className="mt-2" onClick={onClose}>
          {t("drawer.close")}
        </Button>
      </Alert>
    );
  }
  const instant = fromBusinessInput(draft.collected_at);
  return (
    <form
      className="space-y-3 rounded-card border border-line p-3"
      data-testid="verification-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) setConfirming(true);
        else submit.mutate();
      }}
    >
      {!confirming ? (
        <>
          <p className="ui-hint" data-testid="verification-explain">
            {vt("explain")}
          </p>
          <DraftFields
            draft={draft}
            setDraft={setDraft}
            errorFor={errorFor}
            maxAmount={maxAmount}
            currency={currency}
          />
        </>
      ) : (
        <Alert tone="warning">
          <p data-testid="verification-confirmation">
            {vt("confirmText", {
              date: instant ? formatDateTime(instant, lang) : draft.collected_at,
              reference: draft.reference.trim(),
            })}{" "}
            <Money value={Number(draft.amount)} currency={currency} />
          </p>
          <p className="mt-1 text-xs">{vt("websiteUnchanged")}</p>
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

function CorrectionForm({
  saleKey,
  record,
  currency,
  maxAmount,
  onClose,
}: {
  saleKey: string;
  record: CollectionVerification;
  currency: string | null | undefined;
  maxAmount: number;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const vt = useVerificationText();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const [key] = useState(newKey);
  const [reason, setReason] = useState("");
  const [replace, setReplace] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [draft, setDraft] = useState<Draft>(() => ({
    amount: record.amount === null ? "" : record.amount.toFixed(2),
    collected_at: toBusinessInput(record.collected_at),
    collector: record.collected_by?.id ?? "",
    collector_name: record.collector_name ?? "",
    reference: record.reference,
    note: record.note ?? "",
  }));
  const submit = useMutation({
    mutationFn: () =>
      correctCollectionVerification(saleKey, record.id, {
        reason: reason.trim(),
        replacement: replace ? toInput(draft, key) : null,
      }),
    onSuccess: () => invalidate(queryClient, saleKey),
    onError: (error) => {
      if (hasFieldErrors(error)) setConfirming(false);
    },
  });
  const errorFor = useErrorsFor(submit.error, "replacement.");
  const reasonErrors = useErrorsFor(submit.error)("reason");
  useUnsavedChanges(!submit.isSuccess && (reason !== "" || confirming || submit.isPending));
  if (submit.isSuccess) {
    return (
      <div className="mt-2">
        <Alert tone="success">
          <p data-testid="verification-corrected">{vt("corrected")}</p>
          <Button variant="secondary" className="mt-2" onClick={onClose}>
            {t("drawer.close")}
          </Button>
        </Alert>
      </div>
    );
  }
  return (
    <form
      className="mt-2 space-y-3 rounded-card border border-line p-3"
      data-testid="verification-correction-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirming) setConfirming(true);
        else submit.mutate();
      }}
    >
      {!confirming ? (
        <>
          <FormField label={vt("correctionReason")} errors={reasonErrors}>
            <input
              className="ui-input"
              maxLength={500}
              required
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </FormField>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={replace}
              onChange={(event) => setReplace(event.target.checked)}
            />
            {vt("replaceWithCorrected")}
          </label>
          {replace && (
            <DraftFields
              draft={draft}
              setDraft={setDraft}
              errorFor={errorFor}
              maxAmount={maxAmount}
              currency={currency}
            />
          )}
        </>
      ) : (
        <Alert tone="warning">
          <p data-testid="verification-correction-confirmation">
            {replace ? vt("confirmReplace") : vt("confirmVoid")}{" "}
            {replace && <Money value={Number(draft.amount)} currency={currency} />}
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
