/**
 * Transfer of an employee's open work to another employee (absence, departure, suspension):
 * open opportunities with their follow-ups, open quotations and reservations, orders awaiting
 * fulfilment and unresolved service cases. Supervisors only; everything selected moves in one
 * step, and conflicting follow-ups that cannot move are reported.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import {
  fetchOpenWork,
  type OpenWork,
  type TransferResult,
  transferWork,
  useStaff,
  WORK_KINDS,
  type WorkKind,
} from "../../features/orders/api";
import {
  ActionError,
  ORDER_PERM,
  StaffSelect,
  TextArea,
  useHasAny,
  useLabel,
} from "../../features/orders/components";

function Counts({ work }: { work: OpenWork }) {
  const { t } = useTranslation();
  const label = useLabel();
  return (
    <dl
      className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3 xl:grid-cols-6"
      data-testid="open-work"
    >
      {WORK_KINDS.map((kind) => (
        <div key={kind} className="rounded-control border border-line px-3 py-2">
          <dt className="text-xs leading-snug text-fg-muted">{label("workKind", kind)}</dt>
          <dd className="text-lg font-semibold tabular-nums" data-testid={`open-work-${kind}`}>
            {work[kind]}
          </dd>
        </div>
      ))}
      <div className="rounded-control border border-line px-3 py-2">
        <dt className="text-xs leading-snug text-fg-muted">{t("orders.handover.followUps")}</dt>
        <dd className="text-lg font-semibold tabular-nums">
          {work.follow_ups}
          {work.overdue_follow_ups > 0 && (
            <span className="ms-1 text-xs text-danger">
              {t("orders.handover.overdue", { count: work.overdue_follow_ups })}
            </span>
          )}
        </dd>
      </div>
    </dl>
  );
}

function Results({ result }: { result: TransferResult }) {
  const { t } = useTranslation();
  const label = useLabel();
  return (
    <Alert tone="success">
      <p>{t("orders.handover.done")}</p>
      <ul className="mt-1 text-xs" data-testid="transfer-result">
        {Object.entries(result).map(([kind, outcome]) => (
          <li key={kind}>
            {label("workKind", kind)}: {t("orders.handover.moved", { count: outcome.moved })}
            {outcome.skipped.length > 0 &&
              ` · ${t("orders.handover.skipped", { count: outcome.skipped.length })}`}
          </li>
        ))}
      </ul>
    </Alert>
  );
}

/** Open work of one employee with the transfer form (user page and supervision page). */
export function WorkHandoverPanel({ userId }: { userId: string }) {
  const { t } = useTranslation();
  const label = useLabel();
  const staff = useStaff();
  const queryClient = useQueryClient();
  const work = useQuery({
    queryKey: ["orders", "open-work", userId],
    queryFn: () => fetchOpenWork(userId),
  });
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState("");
  const [kinds, setKinds] = useState<WorkKind[]>([...WORK_KINDS]);
  const [reason, setReason] = useState("");
  const [result, setResult] = useState<TransferResult | null>(null);
  const transfer = useMutation({
    mutationFn: () =>
      transferWork({ from_user_id: userId, to_user_id: target, kinds, reason: reason.trim() }),
    onSuccess: async (answer) => {
      queryClient.setQueryData(["orders", "open-work", userId], answer.open_work);
      setResult(answer.result);
      setOpen(false);
      setReason("");
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
    },
  });
  const people = new Map<string, { id: string; full_name: string }>();
  for (const person of [...(staff.data?.sales ?? []), ...(staff.data?.cases ?? [])]) {
    if (person.id !== userId) people.set(person.id, person);
  }
  const data = work.data;
  const total = data ? WORK_KINDS.reduce((sum, kind) => sum + data[kind], 0) : 0;
  return (
    <div className="space-y-3" data-testid="work-handover">
      <AccessError error={work.error} />
      {work.isPending && <Spinner />}
      {data && <Counts work={data} />}
      {result && <Results result={result} />}
      {data && total === 0 && !open && <p className="ui-hint">{t("orders.handover.nothing")}</p>}
      {data && total > 0 && !open && (
        <Button
          variant="secondary"
          onClick={() => {
            setResult(null);
            setOpen(true);
          }}
          data-testid="transfer-open"
        >
          {t("orders.handover.transfer")}
        </Button>
      )}
      {open && (
        <div
          className="space-y-3 rounded-card border border-line bg-surface-2/30 p-3 sm:p-4"
          data-testid="transfer-form"
        >
          <StaffSelect
            label={t("orders.handover.to")}
            people={[...people.values()].sort((a, b) => a.full_name.localeCompare(b.full_name))}
            value={target}
            onChange={setTarget}
            empty={t("orders.handover.choose")}
            testId="transfer-target"
          />
          <fieldset className="space-y-2">
            <legend className="ui-label">{t("orders.handover.kinds")}</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-2">
              {WORK_KINDS.map((kind) => (
                <label key={kind} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={kinds.includes(kind)}
                    onChange={(event) =>
                      setKinds((current) =>
                        event.target.checked
                          ? [...current, kind]
                          : current.filter((k) => k !== kind),
                      )
                    }
                  />
                  {label("workKind", kind)}
                </label>
              ))}
            </div>
          </fieldset>
          <TextArea
            label={t("orders.handover.reason")}
            value={reason}
            onChange={setReason}
            maxLength={500}
            rows={2}
            required
            testId="transfer-reason"
          />
          <ActionError error={transfer.error} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => setOpen(false)}>
              {t("common.cancel")}
            </Button>
            <Button
              disabled={!target || kinds.length === 0 || !reason.trim() || transfer.isPending}
              onClick={() => transfer.mutate()}
              data-testid="transfer-save"
            >
              {t("orders.handover.submit")}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Card on the user page, for supervisors only. */
export function WorkHandoverCard({ userId }: { userId: string }) {
  const { t } = useTranslation();
  const hasAny = useHasAny();
  if (!hasAny([ORDER_PERM.supervise])) return null;
  return (
    <Card title={t("orders.handover.title")}>
      <p className="ui-hint mb-3">{t("orders.handover.hint")}</p>
      <WorkHandoverPanel userId={userId} />
    </Card>
  );
}

/** Supervision page: choose an employee, then see and transfer their open work. */
export function WorkHandoverSupervision({
  initialEmployee = "",
}: { initialEmployee?: string } = {}) {
  const { t } = useTranslation();
  const hasAny = useHasAny();
  const allowed = hasAny([ORDER_PERM.supervise]);
  const staff = useStaff(allowed);
  const [employee, setEmployee] = useState(initialEmployee);
  if (!allowed) return null;
  const people = new Map<string, { id: string; full_name: string }>();
  for (const person of [...(staff.data?.sales ?? []), ...(staff.data?.cases ?? [])])
    people.set(person.id, person);
  return (
    <Card title={t("orders.handover.title")}>
      <p className="ui-hint mb-3">{t("orders.handover.hint")}</p>
      <div className="max-w-md">
        <StaffSelect
          label={t("orders.handover.from")}
          people={[...people.values()].sort((a, b) => a.full_name.localeCompare(b.full_name))}
          value={employee}
          onChange={setEmployee}
          empty={t("orders.handover.choose")}
          testId="handover-employee"
        />
      </div>
      {employee && (
        <div className="mt-3">
          <WorkHandoverPanel key={employee} userId={employee} />
        </div>
      )}
    </Card>
  );
}
