/**
 * Schedule a follow-up from the customer profile, without a call (Calls and follow-ups tab).
 *
 * For employees who handle calls. The follow-up is the agent's own: it appears in their follow-up
 * list and preview dialling like one captured during a call. The server takes the number to call
 * from the customer record, refuses a time in the past and allows one open follow-up per agent
 * and customer (an existing one is shown here and rescheduled from the follow-up list). The time
 * is entered in Cairo time whatever the computer's time-zone setting.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Badge, Button, ErrorAlert, fieldErrors, Spinner } from "../../components/ui";
import {
  createFollowUp,
  customerFollowUpsKey,
  FOLLOW_UPS_QUERY_KEY,
  listFollowUps,
  PROFILE_FOLLOW_UP_KINDS,
  type ProfileFollowUpKind,
} from "../../features/calls/api";
import { useLang } from "../../features/calls/components";
import { businessNowInput, formatDateTime, fromBusinessInput } from "../../lib/format";

const EMPTY = { due: "", kind: "enquiry" as ProfileFollowUpKind, note: "" };
const NOTE_MAX_LENGTH = 500;

export function CustomerFollowUp({
  customerId,
  active,
  hasPhone,
}: {
  customerId: string;
  /** Archived or merged customers cannot be followed up. */
  active: boolean;
  hasPhone: boolean;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  const own = useQuery({
    queryKey: customerFollowUpsKey(customerId),
    queryFn: () => listFollowUps(customerId),
  });
  const create = useMutation({
    mutationFn: () =>
      createFollowUp({
        customer_id: customerId,
        due_at: fromBusinessInput(form.due) ?? "",
        kind: form.kind,
        interest_summary: form.note.trim(),
      }),
    onSuccess: () => setForm(EMPTY),
    onSettled: () =>
      Promise.all([
        // The agent's follow-up list (workspace) and this customer's list share the prefix.
        queryClient.invalidateQueries({ queryKey: FOLLOW_UPS_QUERY_KEY }),
        // Opportunities and activity shown elsewhere on the profile.
        queryClient.invalidateQueries({ queryKey: ["crm", "customer", customerId] }),
      ]),
  });
  // Inside a drawer, a started but unsaved follow-up is protected from accidental closing.
  useUnsavedChanges(form.due !== "" || form.note.trim() !== "" || create.isPending);

  const set = (patch: Partial<typeof EMPTY>) => setForm((current) => ({ ...current, ...patch }));
  const dueValid = fromBusinessInput(form.due) !== null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!dueValid || create.isPending) return;
    create.mutate();
  };
  const rows = own.data?.follow_ups ?? [];
  const dueErrors = fieldErrors(create.error, "due_at");

  return (
    <section data-testid="customer-follow-up">
      <h4 className="mb-3 text-sm font-semibold text-fg">{t("crm.followUp.title")}</h4>
      {own.isPending ? (
        <Spinner />
      ) : own.isError ? (
        <ErrorAlert error={own.error} />
      ) : rows.length > 0 ? (
        <div className="space-y-3" data-testid="customer-follow-up-existing">
          <ul className="space-y-2">
            {rows.map((row) => (
              <li key={row.id} className="rounded-control border border-line p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <CalendarClock aria-hidden className="size-4 text-walnut" />
                  <span className="font-medium text-fg">
                    {row.follow_up_due_at
                      ? t("followUps.due", { time: formatDateTime(row.follow_up_due_at, lang) })
                      : t("followUps.noDate")}
                  </span>
                  {row.overdue && <Badge tone="red">{t("followUps.overdue")}</Badge>}
                  <span className="text-fg-muted">
                    {t(`crm.opportunityKind.${row.kind}`, { defaultValue: row.kind })}
                  </span>
                </div>
                {row.interest_summary && (
                  <p className="mt-1 text-fg-muted">{row.interest_summary}</p>
                )}
              </li>
            ))}
          </ul>
          <p className="ui-hint">{t("crm.followUp.existing")}</p>
          <Link className="ui-link text-sm" to="/agent">
            {t("crm.followUp.openList")}
          </Link>
        </div>
      ) : !active ? (
        <p className="ui-hint">{t("crm.followUp.inactive")}</p>
      ) : (
        <form className="grid max-w-2xl gap-4 sm:grid-cols-2" onSubmit={submit} noValidate>
          <p className="ui-hint sm:col-span-2">{t("crm.followUp.intro")}</p>
          <label className="space-y-1.5">
            <span className="ui-label">{t("crm.followUp.due")}</span>
            <input
              type="datetime-local"
              className="ui-input w-full"
              required
              min={businessNowInput()}
              value={form.due}
              aria-invalid={dueErrors ? true : undefined}
              data-testid="customer-follow-up-due"
              onChange={(event) => set({ due: event.target.value })}
            />
            {dueErrors?.map((code) => (
              <span key={code} className="ui-error block">
                {t(`errors.${code}`, { defaultValue: code })}
              </span>
            ))}
          </label>
          <label className="space-y-1.5">
            <span className="ui-label">{t("crm.followUp.kind")}</span>
            <select
              className="ui-select w-full"
              value={form.kind}
              data-testid="customer-follow-up-kind"
              onChange={(event) => set({ kind: event.target.value as ProfileFollowUpKind })}
            >
              {PROFILE_FOLLOW_UP_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {t(`crm.opportunityKind.${kind}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1.5 sm:col-span-2">
            <span className="ui-label">{t("crm.followUp.note")}</span>
            <textarea
              className="ui-input w-full"
              rows={2}
              maxLength={NOTE_MAX_LENGTH}
              value={form.note}
              data-testid="customer-follow-up-note"
              onChange={(event) => set({ note: event.target.value })}
            />
          </label>
          {!hasPhone && (
            <div className="sm:col-span-2">
              <Alert tone="warning">{t("crm.followUp.noPhone")}</Alert>
            </div>
          )}
          {create.isError && !dueErrors && (
            <div className="sm:col-span-2">
              <ErrorAlert error={create.error} />
            </div>
          )}
          <div className="sm:col-span-2">
            <Button type="submit" disabled={!dueValid || create.isPending}>
              {create.isPending ? t("common.working") : t("crm.followUp.submit")}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
