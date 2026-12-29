/**
 * Assignment of a website quotation request to an employee (owner decision D-C; API_CONTRACTS
 * §6.5a). Supervisors (quotation access + operations supervision) choose the employee and the
 * follow-up time; the request then appears in that employee's follow-up list. Reassignment
 * carries the owner the screen showed, so a request moved meanwhile is refused, not overwritten.
 * Quotation prices and the website's status stay with the website. Times are Cairo time.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserRoundCheck } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Badge, Button, Card, ErrorAlert, fieldErrors } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { assignQuote, type QuoteAssignmentState } from "../../features/crm/api";
import { listOperationsAgents } from "../../features/operations/api";
import { FormActions } from "../../features/orders/components";
import { businessNowInput, formatDateTime, fromBusinessInput } from "../../lib/format";

const REASON_MAX_LENGTH = 500;

function defaultDue(): string {
  return businessNowInput(new Date(Date.now() + 60 * 60 * 1000));
}

export function QuoteAssignmentCard({
  quoteKey,
  assignment,
  canAssign,
}: {
  quoteKey: string;
  assignment: QuoteAssignmentState | null;
  canAssign: boolean;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const [editing, setEditing] = useState(false);
  return (
    <Card title={t("crm.quoteAssignment.title")}>
      <div className="space-y-3 text-sm" data-testid="quote-assignment">
        {assignment ? (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
            <div className="min-w-0">
              <dt className="text-xs font-medium text-fg-muted">
                {t("crm.quoteAssignment.assignedTo")}
              </dt>
              <dd className="font-medium text-fg" data-testid="quote-owner">
                {assignment.owner.full_name}
              </dd>
            </div>
            <div className="min-w-0">
              <dt className="text-xs font-medium text-fg-muted">
                {t("crm.quoteAssignment.followUp")}
              </dt>
              <dd>
                {assignment.follow_up_done_at ? (
                  <Badge tone="green">{t("crm.quoteAssignment.followUpDone")}</Badge>
                ) : assignment.follow_up_due_at ? (
                  formatDateTime(assignment.follow_up_due_at, lang)
                ) : (
                  <span className="text-fg-muted">{t("crm.quoteAssignment.noFollowUp")}</span>
                )}
              </dd>
            </div>
          </dl>
        ) : (
          <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>
        )}
        {canAssign && !editing && (!assignment || assignment.status === "open") && (
          <Button variant="secondary" onClick={() => setEditing(true)}>
            <UserRoundCheck aria-hidden className="size-4" />
            {assignment ? t("crm.quoteAssignment.reassign") : t("crm.quoteAssignment.assign")}
          </Button>
        )}
        {canAssign && editing && (
          <AssignForm
            quoteKey={quoteKey}
            assignment={assignment}
            onClose={() => setEditing(false)}
          />
        )}
      </div>
    </Card>
  );
}

function AssignForm({
  quoteKey,
  assignment,
  onClose,
}: {
  quoteKey: string;
  assignment: QuoteAssignmentState | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const agents = useQuery({ queryKey: ["operations", "agents"], queryFn: listOperationsAgents });
  const [ownerId, setOwnerId] = useState("");
  const [due, setDue] = useState(defaultDue);
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () =>
      assignQuote(quoteKey, {
        owner_id: ownerId,
        due_at: fromBusinessInput(due) ?? due,
        expected_owner_id: assignment?.owner.id ?? null,
        reason: reason.trim(),
      }),
    onSuccess: onClose,
    // Success, or a refusal because someone else changed it: show the current state either way.
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["crm", "quote", quoteKey] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "quotes"] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
      ]),
  });
  useUnsavedChanges(ownerId !== "" || reason !== "" || save.isPending);
  const ready = ownerId !== "" && fromBusinessInput(due) !== null;
  const others = (agents.data?.agents ?? []).filter((agent) => agent.id !== assignment?.owner.id);
  const errorFor = (name: string) =>
    fieldErrors(save.error, name)?.map((code) =>
      t(`crm.quoteAssignment.errors.${code}`, { defaultValue: code }),
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready && !save.isPending) save.mutate();
  };
  return (
    <form
      className="space-y-3 rounded-card border border-line bg-surface-2/40 p-3"
      onSubmit={submit}
      noValidate
      data-testid="quote-assign-form"
    >
      <label className="block space-y-1.5">
        <span className="ui-label">{t("crm.quoteAssignment.employee")}</span>
        <select
          className="ui-select w-full"
          value={ownerId}
          onChange={(event) => setOwnerId(event.target.value)}
        >
          <option value="">{t("supervision.chooseEmployee")}</option>
          {others.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.full_name}
            </option>
          ))}
        </select>
        {errorFor("owner_id")?.map((message) => (
          <span key={message} className="block text-xs text-danger">
            {message}
          </span>
        ))}
      </label>
      <label className="block space-y-1.5">
        <span className="ui-label">{t("crm.quoteAssignment.due")}</span>
        <input
          type="datetime-local"
          className="ui-input"
          min={businessNowInput()}
          value={due}
          onChange={(event) => setDue(event.target.value)}
        />
        {errorFor("due_at")?.map((message) => (
          <span key={message} className="block text-xs text-danger">
            {message}
          </span>
        ))}
      </label>
      {assignment && (
        <label className="block space-y-1.5">
          <span className="ui-label">{t("supervision.reasonOptional")}</span>
          <input
            className="ui-input w-full"
            maxLength={REASON_MAX_LENGTH}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
      )}
      <p className="ui-hint">{t("crm.quoteAssignment.hint")}</p>
      {save.isError && <ErrorAlert error={save.error} />}
      {save.isSuccess && <Alert tone="success">{t("crm.quoteAssignment.saved")}</Alert>}
      <FormActions>
        <Button variant="secondary" disabled={save.isPending} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!ready || save.isPending}>
          {save.isPending
            ? t("common.working")
            : assignment
              ? t("crm.quoteAssignment.confirmReassign")
              : t("crm.quoteAssignment.confirmAssign")}
        </Button>
      </FormActions>
    </form>
  );
}
