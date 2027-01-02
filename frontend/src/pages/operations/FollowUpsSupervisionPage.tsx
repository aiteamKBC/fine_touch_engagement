/**
 * Follow-ups and callbacks (Super Admin, `calls.view_operations`; G-2).
 *
 * Every employee's open follow-ups, most urgent first, with counts by state (overdue, due later
 * today, upcoming; Cairo calendar day), filtered by employee. A follow-up can be moved to another
 * employee who handles calls, given a new time, or cancelled with a reason. Open and reserved
 * callbacks can be returned to the open list or cancelled with a reason. The server checks every
 * action (permissions, stale changes, one open follow-up per employee and customer) and records
 * it in the audit trail. Filters and pages are kept in the address, so a refresh or a shared link
 * shows the same list.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, PhoneMissed } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { PhoneNumber, SimulatedBadge, useLang } from "../../features/calls/components";
import { Pagination } from "../../features/crm/components";
import {
  cancelTeamCallback,
  cancelTeamFollowUp,
  FOLLOW_UP_STATES,
  type FollowUpState,
  listOperationsAgents,
  listTeamCallbacks,
  listTeamFollowUps,
  reassignFollowUp,
  releaseTeamCallback,
  rescheduleTeamFollowUp,
  SUPERVISION_QUERY_KEY,
  type TeamCallback,
  type TeamFollowUp,
} from "../../features/operations/api";
import type { AppLanguage } from "../../i18n";
import {
  businessNowInput,
  formatDateTime,
  fromBusinessInput,
  toBusinessInput,
} from "../../lib/format";
import { WorkHandoverSupervision } from "../crm/WorkHandover";
import { RecordLink } from "../../features/crm/drill";

const PAGE_SIZE = 25;
const CALLBACK_STATES = ["active", "open", "reserved"] as const;
const REASON_MAX_LENGTH = 500;

function useParam<T extends string>(name: string, allowed: readonly T[], fallback: T) {
  const [params] = useSearchParams();
  const value = params.get(name) as T | null;
  return value && allowed.includes(value) ? value : fallback;
}

function usePageParam(name: string) {
  const [params] = useSearchParams();
  const value = Number(params.get(name) ?? "1");
  return Number.isInteger(value) && value > 0 ? value : 1;
}

export function FollowUpsSupervisionPage() {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      <PageHeader title={t("supervision.title")} description={t("supervision.subtitle")} />
      <TeamFollowUps />
      <TeamCallbacks />
      <WorkHandoverSupervision />
    </div>
  );
}

// --- follow-ups ----------------------------------------------------------------------------------
type Action = { id: string; mode: "reassign" | "schedule" | "cancel" } | null;

export function TeamFollowUps() {
  const { t } = useTranslation();
  const lang = useLang();
  const [params, setParams] = useSearchParams();
  const state = useParam<FollowUpState>("state", FOLLOW_UP_STATES, "all");
  const owner = params.get("owner") ?? "";
  const page = usePageParam("page");
  const [action, setAction] = useState<Action>(null);
  const update = (patch: Record<string, string | null>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (value === null || value === "") next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  const agents = useQuery({
    queryKey: [...SUPERVISION_QUERY_KEY, "agents"],
    queryFn: listOperationsAgents,
  });
  const list = useQuery({
    queryKey: [...SUPERVISION_QUERY_KEY, "follow-ups", { owner, state, page }],
    queryFn: () => listTeamFollowUps({ owner, state, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = list.data;
  const agentList = agents.data?.agents ?? [];

  return (
    <Card title={t("supervision.followUps")}>
      <div className="space-y-4">
        <div
          className="grid gap-3 sm:grid-cols-4"
          role="group"
          aria-label={t("supervision.stateLabel")}
          data-testid="supervision-counts"
        >
          {FOLLOW_UP_STATES.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={state === name}
              onClick={() => {
                setAction(null);
                update({ state: name === "all" ? null : name, page: null });
              }}
              className={`rounded-control border p-3 text-start text-sm ${
                state === name ? "border-walnut bg-surface-2" : "border-line"
              }`}
              data-testid={`supervision-state-${name}`}
            >
              <span className="block text-fg-muted">{t(`supervision.state.${name}`)}</span>
              <span
                className={`block text-xl font-semibold tabular-nums ${
                  name === "overdue" && (data?.counts.overdue ?? 0) > 0 ? "text-danger" : "text-fg"
                }`}
              >
                {data ? data.counts[name] : "—"}
              </span>
            </button>
          ))}
        </div>
        <label className="block max-w-xs space-y-1.5">
          <span className="ui-label">{t("supervision.employee")}</span>
          <select
            className="ui-select w-full"
            value={owner}
            data-testid="supervision-owner"
            onChange={(event) => {
              setAction(null);
              update({ owner: event.target.value || null, page: null });
            }}
          >
            <option value="">{t("supervision.allEmployees")}</option>
            {agentList.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agent.full_name}
              </option>
            ))}
          </select>
        </label>
        <ErrorAlert error={list.error ?? agents.error} />
        {list.isPending ? (
          <Spinner />
        ) : data && data.results.length === 0 ? (
          <EmptyState icon={CalendarClock}>{t("supervision.noFollowUps")}</EmptyState>
        ) : data ? (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="supervision-follow-ups">
              <thead>
                <tr>
                  <th>{t("supervision.columns.customer")}</th>
                  <th>{t("supervision.columns.employee")}</th>
                  <th>{t("supervision.columns.due")}</th>
                  <th>{t("supervision.columns.reason")}</th>
                  <th>
                    <span className="sr-only">{t("supervision.columns.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((row) => (
                  <FollowUpRow
                    key={row.id}
                    row={row}
                    lang={lang}
                    agents={agentList}
                    action={action?.id === row.id ? action.mode : null}
                    onAction={(mode) => setAction(mode ? { id: row.id, mode } : null)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {data && (
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={data.count}
            onPage={(next) => {
              setAction(null);
              update({ page: next === 1 ? null : String(next) });
            }}
          />
        )}
      </div>
    </Card>
  );
}

function FollowUpRow({
  row,
  lang,
  agents,
  action,
  onAction,
}: {
  row: TeamFollowUp;
  lang: AppLanguage;
  agents: { id: string; full_name: string }[];
  action: "reassign" | "schedule" | "cancel" | null;
  onAction: (mode: "reassign" | "schedule" | "cancel" | null) => void;
}) {
  const { t } = useTranslation();
  const name = row.contact_name || t("crm.customers.unnamed");
  return (
    <>
      <tr data-testid="supervision-follow-up-row">
        <td>
          <div className="flex flex-wrap items-center gap-2">
            {row.customer_id ? (
              <RecordLink to={{ kind: "customer", id: row.customer_id }}>{name}</RecordLink>
            ) : (
              <span>{name}</span>
            )}
            {row.simulated && <SimulatedBadge />}
          </div>
          {row.contact_number && <PhoneNumber value={row.contact_number} />}
        </td>
        <td>{row.owner?.full_name ?? "—"}</td>
        <td>
          <div className="flex flex-wrap items-center gap-2">
            <span className="tabular-nums">
              {row.follow_up_due_at ? formatDateTime(row.follow_up_due_at, lang) : "—"}
            </span>
            {row.overdue && <Badge tone="red">{t("followUps.overdue")}</Badge>}
          </div>
        </td>
        <td>
          {t(`crm.opportunityKind.${row.kind}`, { defaultValue: row.kind })}
          {row.interest_summary && (
            <p className="ui-hint max-w-xs truncate" title={row.interest_summary}>
              {row.interest_summary}
            </p>
          )}
        </td>
        <td>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={() => onAction("reassign")}>
              {t("supervision.reassign")}
            </Button>
            <Button variant="secondary" onClick={() => onAction("schedule")}>
              {t("followUps.reschedule")}
            </Button>
            <Button variant="secondary" onClick={() => onAction("cancel")}>
              {t("supervision.cancelFollowUp")}
            </Button>
          </div>
        </td>
      </tr>
      {action && (
        <tr>
          <td colSpan={5}>
            <FollowUpActionForm
              row={row}
              mode={action}
              agents={agents}
              onClose={() => onAction(null)}
            />
          </td>
        </tr>
      )}
    </>
  );
}

function FollowUpActionForm({
  row,
  mode,
  agents,
  onClose,
}: {
  row: TeamFollowUp;
  mode: "reassign" | "schedule" | "cancel";
  agents: { id: string; full_name: string }[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [ownerId, setOwnerId] = useState("");
  const [due, setDue] = useState(row.follow_up_due_at ? toBusinessInput(row.follow_up_due_at) : "");
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => {
      if (mode === "reassign")
        return reassignFollowUp(row.id, {
          owner_id: ownerId,
          expected_owner_id: row.owner?.id ?? "",
          reason: reason.trim(),
        });
      if (mode === "schedule") return rescheduleTeamFollowUp(row.id, fromBusinessInput(due) ?? "");
      return cancelTeamFollowUp(row.id, reason.trim());
    },
    onSuccess: onClose,
    // Success, or a refusal because the follow-up changed: show the current list either way.
    onSettled: () => queryClient.invalidateQueries({ queryKey: SUPERVISION_QUERY_KEY }),
  });
  const ready =
    mode === "reassign"
      ? ownerId !== ""
      : mode === "schedule"
        ? fromBusinessInput(due) !== null
        : reason.trim() !== "";
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready && !save.isPending) save.mutate();
  };
  const others = agents.filter((agent) => agent.id !== row.owner?.id);
  return (
    <form
      className="flex flex-wrap items-end gap-3 py-2"
      onSubmit={submit}
      noValidate
      data-testid={`supervision-${mode}-form`}
    >
      {mode === "reassign" && (
        <label className="space-y-1.5">
          <span className="ui-label">{t("supervision.newEmployee")}</span>
          <select
            className="ui-select"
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
        </label>
      )}
      {mode === "schedule" && (
        <label className="space-y-1.5">
          <span className="ui-label">{t("crm.followUp.due")}</span>
          <input
            type="datetime-local"
            className="ui-input"
            min={businessNowInput()}
            value={due}
            onChange={(event) => setDue(event.target.value)}
          />
        </label>
      )}
      {mode !== "schedule" && (
        <label className="min-w-64 flex-1 space-y-1.5">
          <span className="ui-label">
            {mode === "cancel" ? t("supervision.reasonRequired") : t("supervision.reasonOptional")}
          </span>
          <input
            className="ui-input w-full"
            maxLength={REASON_MAX_LENGTH}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
      )}
      <Button type="submit" disabled={!ready || save.isPending}>
        {save.isPending
          ? t("common.working")
          : mode === "cancel"
            ? t("supervision.confirmCancel")
            : t("followUps.save")}
      </Button>
      <Button variant="secondary" disabled={save.isPending} onClick={onClose}>
        {t("common.cancel")}
      </Button>
      {save.isError && (
        <div className="w-full">
          <ErrorAlert error={save.error} />
        </div>
      )}
    </form>
  );
}

// --- callbacks -----------------------------------------------------------------------------------
export function TeamCallbacks() {
  const { t } = useTranslation();
  const lang = useLang();
  const [, setParams] = useSearchParams();
  const state = useParam("callbacks", CALLBACK_STATES, "active");
  const page = usePageParam("callbacksPage");
  const [cancelling, setCancelling] = useState<string | null>(null);
  const update = (patch: Record<string, string | null>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (value === null) next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  const list = useQuery({
    queryKey: [...SUPERVISION_QUERY_KEY, "callbacks", { state, page }],
    queryFn: () => listTeamCallbacks({ state, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const data = list.data;
  return (
    <Card title={t("supervision.callbacks")}>
      <div className="space-y-4">
        <label className="block max-w-xs space-y-1.5">
          <span className="ui-label">{t("supervision.callbackState")}</span>
          <select
            className="ui-select w-full"
            value={state}
            data-testid="supervision-callback-state"
            onChange={(event) =>
              update({
                callbacks: event.target.value === "active" ? null : event.target.value,
                callbacksPage: null,
              })
            }
          >
            {CALLBACK_STATES.map((name) => (
              <option key={name} value={name}>
                {t(`supervision.callbackStates.${name}`)}
                {name !== "active" && data ? ` (${data.counts[name]})` : ""}
              </option>
            ))}
          </select>
        </label>
        <ErrorAlert error={list.error} />
        {list.isPending ? (
          <Spinner />
        ) : data && data.results.length === 0 ? (
          <EmptyState icon={PhoneMissed}>{t("callbacks.none")}</EmptyState>
        ) : data ? (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="supervision-callbacks">
              <thead>
                <tr>
                  <th>{t("supervision.columns.number")}</th>
                  <th>{t("supervision.columns.status")}</th>
                  <th>{t("supervision.columns.since")}</th>
                  <th>
                    <span className="sr-only">{t("supervision.columns.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((row) => (
                  <CallbackRow
                    key={row.id}
                    row={row}
                    lang={lang}
                    cancelling={cancelling === row.id}
                    onCancel={(open) => setCancelling(open ? row.id : null)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {data && (
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={data.count}
            onPage={(next) => update({ callbacksPage: next === 1 ? null : String(next) })}
          />
        )}
      </div>
    </Card>
  );
}

function CallbackRow({
  row,
  lang,
  cancelling,
  onCancel,
}: {
  row: TeamCallback;
  lang: AppLanguage;
  cancelling: boolean;
  onCancel: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const refresh = () => queryClient.invalidateQueries({ queryKey: SUPERVISION_QUERY_KEY });
  const release = useMutation({
    mutationFn: () => releaseTeamCallback(row.id),
    onSettled: refresh,
  });
  const cancel = useMutation({
    mutationFn: () => cancelTeamCallback(row.id, reason.trim()),
    onSuccess: () => onCancel(false),
    onSettled: refresh,
  });
  const busy = release.isPending || cancel.isPending;
  return (
    <>
      <tr data-testid="supervision-callback-row">
        <td>
          <div className="flex flex-wrap items-center gap-2">
            <PhoneNumber value={row.number} />
            {row.simulated && <SimulatedBadge />}
          </div>
          <p className="ui-hint">
            {t("supervision.callbackCounts", {
              missed: row.missed_count,
              attempts: row.attempt_count,
            })}
          </p>
        </td>
        <td>
          {row.status === "reserved" ? (
            <span>
              {t("supervision.reservedBy", { name: row.reserved_by?.full_name ?? "—" })}
              {row.reserved_until && (
                <span className="ui-hint block">
                  {t("supervision.reservedUntil", {
                    time: formatDateTime(row.reserved_until, lang),
                  })}
                </span>
              )}
            </span>
          ) : (
            t("supervision.callbackStates.open")
          )}
        </td>
        <td className="tabular-nums">{formatDateTime(row.created_at, lang)}</td>
        <td>
          <div className="flex flex-wrap justify-end gap-2">
            {row.status === "reserved" && (
              <Button variant="secondary" disabled={busy} onClick={() => release.mutate()}>
                {t("supervision.release")}
              </Button>
            )}
            <Button variant="secondary" disabled={busy} onClick={() => onCancel(!cancelling)}>
              {t("supervision.cancelCallback")}
            </Button>
          </div>
        </td>
      </tr>
      {(cancelling || release.isError) && (
        <tr>
          <td colSpan={4}>
            {release.isError && <ErrorAlert error={release.error} />}
            {cancelling && (
              <form
                className="flex flex-wrap items-end gap-3 py-2"
                noValidate
                data-testid="supervision-callback-cancel-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (reason.trim() && !busy) cancel.mutate();
                }}
              >
                <label className="min-w-64 flex-1 space-y-1.5">
                  <span className="ui-label">{t("supervision.reasonRequired")}</span>
                  <input
                    className="ui-input w-full"
                    maxLength={REASON_MAX_LENGTH}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                  />
                </label>
                <Button type="submit" disabled={!reason.trim() || busy}>
                  {cancel.isPending ? t("common.working") : t("supervision.confirmCancel")}
                </Button>
                <Button variant="secondary" disabled={busy} onClick={() => onCancel(false)}>
                  {t("common.cancel")}
                </Button>
                {cancel.isError && (
                  <div className="w-full">
                    <ErrorAlert error={cancel.error} />
                  </div>
                )}
              </form>
            )}
          </td>
        </tr>
      )}
    </>
  );
}
