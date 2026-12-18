/**
 * Historical record section of a sale (sale page and record drawer): the values as imported, the
 * correction history and, for authorised staff, the correction form.
 *
 * Every rule is enforced by the backend (apps/sales_history/corrections.py, API_CONTRACTS §6.4):
 * the form only sends the fields the employee changed, with the value they saw for each, so a
 * concurrent or repeated correction is refused instead of overwriting another one. An empty
 * amount or date means "unknown", which is kept distinct from a confirmed zero.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { History, PencilLine } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Button, Card, fieldErrors, useErrorMessage } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { useLang } from "../calls/components";
import {
  CORRECTABLE_FIELDS,
  type CorrectableField,
  type HistoricalCorrectionInput,
  type HistoricalRecord,
  submitHistoricalCorrection,
} from "./api";
import { Ltr } from "./components";
import { unrecognised } from "../../lib/labels";

const MONEY_FIELDS: readonly CorrectableField[] = [
  "total_amount",
  "deduction_amount",
  "net_amount",
];
const LONG_FIELDS: readonly CorrectableField[] = ["collection_details", "items_description"];
const MAX_LENGTH: Partial<Record<CorrectableField, number>> = {
  invoice_number: 50,
  currency: 3,
  collection_details: 200,
  items_description: 2000,
};

type Draft = Record<CorrectableField, string>;

const draftFrom = (values: HistoricalRecord["values"]): Draft =>
  Object.fromEntries(CORRECTABLE_FIELDS.map((field) => [field, values[field] ?? ""])) as Draft;

/** What the employee typed, as the API value: blank amounts and dates are unknown (null). */
function apiValue(field: CorrectableField, raw: string): string | null {
  const value = raw.trim();
  if (MONEY_FIELDS.includes(field) || field === "sale_date") return value === "" ? null : value;
  return field === "currency" ? value.toUpperCase() : value;
}

/** The correction request for a draft, or null when nothing differs from the stored values. */
export function buildCorrection(
  values: HistoricalRecord["values"],
  draft: Draft,
  reason: string,
  evidence: string,
): HistoricalCorrectionInput | null {
  const changes: HistoricalCorrectionInput["changes"] = {};
  const expected: HistoricalCorrectionInput["expected"] = {};
  for (const field of CORRECTABLE_FIELDS) {
    const stored = values[field] ?? null;
    const next = apiValue(field, draft[field]);
    const same = MONEY_FIELDS.includes(field)
      ? stored !== null && next !== null
        ? Number(stored) === Number(next)
        : stored === next
      : (stored ?? "") === (next ?? "");
    if (!same) {
      changes[field] = next;
      expected[field] = stored;
    }
  }
  if (Object.keys(changes).length === 0) return null;
  return { changes, expected, reason: reason.trim(), evidence_reference: evidence.trim() };
}

export function HistoricalRecordCard({
  saleKey,
  history,
  currency,
}: {
  saleKey: string;
  history: HistoricalRecord;
  currency?: string | null;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const [editing, setEditing] = useState(false);
  const label = useFieldLabel();
  const display = useDisplayValue();
  const corrected = Object.keys(history.original_values);
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          <History aria-hidden className="size-4" />
          {t("crm.correction.title")}
        </span>
      }
    >
      <div className="space-y-4" data-testid="historical-record">
        {corrected.length > 0 ? (
          <div>
            <p className="ui-label mb-2">{t("crm.correction.asImported")}</p>
            <dl className="ui-dl" data-testid="original-values">
              {corrected.map((field) => (
                <div key={field}>
                  <dt>{label(field)}</dt>
                  <dd>{display(field, history.original_values[field] ?? null, currency)}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : (
          <p className="ui-hint">{t("crm.correction.notCorrected")}</p>
        )}

        {history.corrections.length > 0 && (
          <div>
            <p className="ui-label mb-2">{t("crm.correction.history")}</p>
            <ol className="space-y-3 text-sm" data-testid="correction-history">
              {history.corrections.map((entry) => (
                <li key={entry.id} className="rounded-card border border-line p-3">
                  <p className="font-medium">{label(entry.field)}</p>
                  <p>
                    {display(entry.field, entry.previous_value, currency)}
                    <span aria-hidden> → </span>
                    <span className="sr-only">{t("crm.correction.changedTo")}</span>
                    {display(entry.field, entry.new_value, currency)}
                  </p>
                  <p className="text-fg-muted">
                    {t("crm.correction.reason")}: {entry.reason}
                    {entry.evidence_reference && (
                      <>
                        {" · "}
                        {t("crm.correction.evidence")}: {entry.evidence_reference}
                      </>
                    )}
                  </p>
                  <p className="text-xs text-fg-muted">
                    {entry.actor_name || t("crm.correction.unknownEmployee")}
                    {entry.created_at && <> · {formatDateTime(entry.created_at, lang)}</>}
                  </p>
                </li>
              ))}
            </ol>
          </div>
        )}

        {history.can_correct &&
          (editing ? (
            <CorrectionForm saleKey={saleKey} history={history} onClose={() => setEditing(false)} />
          ) : (
            <Button
              variant="secondary"
              onClick={() => setEditing(true)}
              data-testid="correction-open"
            >
              <PencilLine aria-hidden className="size-4" />
              {t("crm.correction.open")}
            </Button>
          ))}
      </div>
    </Card>
  );
}

function useFieldLabel() {
  const { t } = useTranslation();
  return (field: string) => t(`crm.correction.fields.${field}`, { defaultValue: field });
}

/** A stored value for display: blank is "unknown", never shown as zero. */
function useDisplayValue() {
  const { t } = useTranslation();
  return (field: string, value: string | null, currency?: string | null): ReactNode => {
    if (value === null || value === "") return <em>{t("crm.correction.unknown")}</em>;
    if (field === "payment_status")
      return t(`crm.correction.status.${value}`, { defaultValue: unrecognised(t, value) });
    if (field === "payment_method_code")
      return t(`crm.correction.method.${value}`, { defaultValue: unrecognised(t, value) });
    if ((MONEY_FIELDS as readonly string[]).includes(field))
      return (
        <Ltr>
          {value}
          {currency ? ` ${currency}` : ""}
        </Ltr>
      );
    if ((LONG_FIELDS as readonly string[]).includes(field))
      return <span className="whitespace-pre-line">{value}</span>;
    return <Ltr>{value}</Ltr>;
  };
}

function CorrectionForm({
  saleKey,
  history,
  onClose,
}: {
  saleKey: string;
  history: HistoricalRecord;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const label = useFieldLabel();
  const display = useDisplayValue();
  const [draft, setDraft] = useState<Draft>(() => draftFrom(history.values));
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const [confirming, setConfirming] = useState(false);
  const request = buildCorrection(history.values, draft, reason, evidence);
  const submit = useMutation({
    mutationFn: (input: HistoricalCorrectionInput) => submitHistoricalCorrection(saleKey, input),
    onSuccess: async () => {
      // The sale is corrected in place: every figure and list that reads it is refreshed.
      await queryClient.invalidateQueries({ queryKey: ["crm"] });
    },
  });
  const done = submit.isSuccess;
  useUnsavedChanges(!done && (request !== null || reason !== "" || evidence !== ""));
  const errorFor = (name: string) =>
    fieldErrors(submit.error, name)?.map((code) =>
      t(`crm.correction.errors.${code}`, { defaultValue: t("errors.validation_error") }),
    );
  if (done) {
    return (
      <Alert tone="success">
        <p data-testid="correction-saved">{t("crm.correction.saved")}</p>
        <Button variant="secondary" className="mt-2" onClick={onClose}>
          {t("drawer.close")}
        </Button>
      </Alert>
    );
  }
  const set = (field: CorrectableField) => (value: string) => {
    setDraft({ ...draft, [field]: value });
    setConfirming(false);
  };
  return (
    <form
      className="space-y-3 rounded-card border border-line p-3"
      data-testid="correction-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (!request || !request.reason) return;
        if (!confirming) setConfirming(true);
        else submit.mutate(request);
      }}
    >
      <p className="ui-hint">{t("crm.correction.formHint")}</p>
      {CORRECTABLE_FIELDS.map((field) => {
        const id = `correction-${field}`;
        const value = draft[field];
        const onChange = set(field);
        let input: ReactNode;
        if (field === "payment_status" || field === "payment_method_code") {
          const options = history.options[field];
          input = (
            <select
              id={id}
              className="ui-select"
              value={value}
              onChange={(event) => onChange(event.target.value)}
            >
              {options.map((option) => (
                <option key={option || "none"} value={option}>
                  {option
                    ? t(
                        field === "payment_status"
                          ? `crm.correction.status.${option}`
                          : `crm.correction.method.${option}`,
                        { defaultValue: option },
                      )
                    : t("crm.correction.method.none")}
                </option>
              ))}
            </select>
          );
        } else if (LONG_FIELDS.includes(field)) {
          input = (
            <textarea
              id={id}
              className="ui-input min-h-20"
              maxLength={MAX_LENGTH[field]}
              value={value}
              onChange={(event) => onChange(event.target.value)}
            />
          );
        } else {
          input = (
            <input
              id={id}
              className="ui-input"
              type={field === "sale_date" ? "date" : "text"}
              inputMode={MONEY_FIELDS.includes(field) ? "decimal" : undefined}
              dir={field === "invoice_number" || MONEY_FIELDS.includes(field) ? "ltr" : undefined}
              maxLength={MAX_LENGTH[field]}
              value={value}
              onChange={(event) => onChange(event.target.value)}
            />
          );
        }
        return (
          <FormRow key={field} id={id} label={label(field)} errors={errorFor(field)}>
            {input}
          </FormRow>
        );
      })}
      <p className="ui-hint">{t("crm.correction.unknownHint")}</p>
      <FormRow
        id="correction-reason"
        label={t("crm.correction.reasonRequired")}
        errors={errorFor("reason")}
      >
        <textarea
          id="correction-reason"
          className="ui-input min-h-16"
          required
          maxLength={500}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </FormRow>
      <FormRow
        id="correction-evidence"
        label={t("crm.correction.evidenceOptional")}
        errors={errorFor("evidence_reference")}
      >
        <input
          id="correction-evidence"
          className="ui-input"
          maxLength={200}
          value={evidence}
          onChange={(event) => setEvidence(event.target.value)}
        />
      </FormRow>

      {confirming && request && (
        <Alert tone="warning">
          <p className="font-medium">{t("crm.correction.confirmTitle")}</p>
          <ul className="mt-1 list-disc ps-5" data-testid="correction-summary">
            {Object.entries(request.changes).map(([field, next]) => (
              <li key={field}>
                {label(field)}:{" "}
                {display(field, request.expected[field as CorrectableField] ?? null)}
                <span aria-hidden> → </span>
                <span className="sr-only">{t("crm.correction.changedTo")}</span>
                {display(field, next ?? null)}
              </li>
            ))}
          </ul>
        </Alert>
      )}
      {!request && <p className="ui-hint">{t("crm.correction.noChanges")}</p>}
      {submit.isError && <Alert>{message(submit.error)}</Alert>}
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          disabled={submit.isPending || !request || !reason.trim()}
          data-testid="correction-submit"
        >
          {confirming ? t("crm.correction.confirm") : t("crm.correction.review")}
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

function FormRow({
  id,
  label,
  errors,
  children,
}: {
  id: string;
  label: string;
  errors?: string[];
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="ui-label">
        {label}
      </label>
      {children}
      {errors && errors.length > 0 && (
        <ul className="text-xs text-danger">
          {errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
