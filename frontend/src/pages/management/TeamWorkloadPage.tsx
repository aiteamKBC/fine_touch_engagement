/**
 * Team workload (B044): one management workspace for supervision. Tabs:
 * - Workload: open work per employee (follow-ups, quotations, reservations, orders, cases,
 *   payments awaiting verification), each count opening the matching list;
 * - Follow-ups and callbacks: the existing follow-up and callback supervision (G-2);
 * - Handover: the existing work transfer (B041 §11).
 * Read-only counts; every change goes through the existing, audited services.
 */
import { useQuery } from "@tanstack/react-query";
import { type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { fetchTeamWorkload, type WorkloadRow } from "../../features/work/api";
import { TeamCallbacks, TeamFollowUps } from "../operations/FollowUpsSupervisionPage";
import { WorkHandoverSupervision } from "../crm/WorkHandover";

const TABS = ["workload", "follow-ups", "handover"] as const;
type Tab = (typeof TABS)[number];

export function TeamWorkloadPage() {
  const { t } = useTranslation();
  const perms = useSession().data?.user?.permissions ?? [];
  // Each tab keeps the permission of the screen it replaces: workload and handover need work
  // supervision, follow-up supervision needs the operations view (as before).
  const available = TABS.filter((key) =>
    key === "follow-ups"
      ? perms.includes("calls.view_operations")
      : perms.includes("orders.supervise_work"),
  );
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && available.includes(raw) ? raw : (available[0] ?? "workload");
  const employee = params.get("employee") ?? "";
  const select = (next: Tab) =>
    setParams(
      (current) => {
        const out = new URLSearchParams();
        if (next !== "workload") out.set("tab", next);
        // Keep only the parameters of the tab being opened.
        if (next === tab) for (const [k, v] of current) if (k !== "tab") out.set(k, v);
        return out;
      },
      { replace: true },
    );
  return (
    <div className="space-y-4" data-testid="team-workload">
      <PageHeader title={t("team.title")} description={t("team.subtitle")} />
      <div
        role="tablist"
        aria-label={t("team.title")}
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
            data-testid={`team-tab-${key}`}
          >
            {t(`team.tabs.${key}`)}
          </button>
        ))}
      </div>
      {tab === "workload" && available.includes("workload") && <Workload />}
      {tab === "follow-ups" && (
        <div className="space-y-4">
          <TeamFollowUps />
          <TeamCallbacks />
        </div>
      )}
      {tab === "handover" && <WorkHandoverSupervision key={employee} initialEmployee={employee} />}
    </div>
  );
}

function CountLink({ value, to, tone }: { value: number; to: string; tone?: "red" }) {
  if (value === 0) return <span className="text-fg-muted tabular-nums">0</span>;
  return (
    <Link
      to={to}
      className={`ui-link tabular-nums ${tone === "red" ? "font-semibold text-danger" : ""}`}
    >
      {value}
    </Link>
  );
}

function Workload() {
  const { t } = useTranslation();
  const query = useQuery({ queryKey: ["work", "team"], queryFn: fetchTeamWorkload });
  if (query.isPending) return <Spinner />;
  if (query.error) return <ErrorAlert error={query.error} />;
  const rows = query.data.employees;
  // The conversations column appears once the server reports conversations (inbox set up).
  const unassigned = query.data.conversations_unassigned;
  const showConversations =
    unassigned !== null || rows.some((row) => row.conversations_open !== null);
  if (rows.length === 0) return <EmptyState>{t("team.empty")}</EmptyState>;
  return (
    <Card>
      <p className="ui-hint mb-2.5">{t("team.workloadHint")}</p>
      {unassigned !== null && (
        <p className="mb-2.5 text-sm" data-testid="workload-conversations-unassigned">
          {t("team.conversationsUnassigned")}:{" "}
          <CountLink value={unassigned} to="/inbox?view=unassigned" tone="red" />
        </p>
      )}
      <div className="ui-table-wrap">
        <table className="ui-table" data-testid="workload-table">
          <thead>
            <tr>
              <th>{t("team.col.employee")}</th>
              <th>{t("team.col.followUps")}</th>
              <th>{t("team.col.opportunities")}</th>
              <th>{t("team.col.quotations")}</th>
              <th>{t("team.col.reservations")}</th>
              <th>{t("team.col.orders")}</th>
              <th>{t("team.col.cases")}</th>
              <th>{t("team.col.payments")}</th>
              {showConversations && <th>{t("team.col.conversations")}</th>}
              <th>
                <span className="sr-only">{t("team.col.actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <WorkloadLine key={row.employee.id} row={row} showConversations={showConversations} />
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Pair({ main, extra }: { main: ReactNode; extra?: ReactNode }) {
  return (
    <span className="flex flex-col gap-0.5">
      {main}
      {extra && <span className="text-xs text-fg-muted">{extra}</span>}
    </span>
  );
}

function WorkloadLine({
  row,
  showConversations,
}: {
  row: WorkloadRow;
  showConversations: boolean;
}) {
  const { t } = useTranslation();
  const id = row.employee.id;
  const owner = `responsible_id=${id}`;
  // Employees with overdue work stand out (the counts themselves are unchanged).
  const overdue =
    row.follow_ups_overdue + row.quotations_past + row.delivery_overdue + row.cases_overdue > 0;
  return (
    <tr data-testid={`workload-${id}`} className={overdue ? "bg-danger/[0.03]" : undefined}>
      <td className="font-medium">
        <span className="flex items-center gap-2">
          {overdue && <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-danger" />}
          {row.employee.full_name}
        </span>
      </td>
      <td>
        <Pair
          main={
            <CountLink value={row.follow_ups} to={`/management/team?tab=follow-ups&owner=${id}`} />
          }
          extra={
            row.follow_ups_overdue > 0 ? (
              <span className="text-danger">
                {t("team.overdue", { count: row.follow_ups_overdue })}
              </span>
            ) : row.follow_ups_today > 0 ? (
              t("team.today", { count: row.follow_ups_today })
            ) : undefined
          }
        />
      </td>
      <td className="tabular-nums">{row.opportunities}</td>
      <td>
        <Pair
          main={
            <CountLink
              value={row.quotations}
              to={`/crm/quotations?status=draft,sent,accepted&${owner}`}
            />
          }
          extra={
            row.quotations_past > 0 ? (
              <Link to={`/crm/quotations?validity=past&${owner}`} className="text-danger">
                {t("team.pastValidity", { count: row.quotations_past })}
              </Link>
            ) : undefined
          }
        />
      </td>
      <td>
        <CountLink
          value={row.reservations}
          to={`/crm/reservations?status=inquiry,requested,confirmed&${owner}`}
        />
      </td>
      <td>
        <Pair
          main={<CountLink value={row.orders} to={`/crm/orders?awaiting=1&${owner}`} />}
          extra={
            row.delivery_overdue > 0 ? (
              <Link to={`/crm/orders?delivery=overdue&${owner}`} className="text-danger">
                {t("team.deliveryOverdue", { count: row.delivery_overdue })}
              </Link>
            ) : undefined
          }
        />
      </td>
      <td>
        <Pair
          main={
            <CountLink
              value={row.cases}
              to={`/crm/cases?status=open,in_progress,waiting_customer&${owner}`}
            />
          }
          extra={
            row.cases_overdue > 0 ? (
              <span className="text-danger">{t("team.overdue", { count: row.cases_overdue })}</span>
            ) : undefined
          }
        />
      </td>
      <td>
        <CountLink
          value={row.payments_awaiting_verification}
          to={`/finance/verify?tab=payments&recorded_by=${id}`}
        />
      </td>
      {showConversations && (
        <td className="tabular-nums" data-testid={`workload-conversations-${id}`}>
          {row.conversations_open ?? 0}
        </td>
      )}
      <td className="text-end">
        {row.open_items > 0 && (
          <Link
            to={`/management/team?tab=handover&employee=${id}`}
            className="ui-link text-sm whitespace-nowrap"
            data-testid={`handover-${id}`}
          >
            {t("team.handOver")}
          </Link>
        )}
      </td>
    </tr>
  );
}
