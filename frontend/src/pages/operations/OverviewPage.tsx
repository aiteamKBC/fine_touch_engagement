/**
 * Operations overview (Super Admin, calls.view_operations): live agent availability, today's
 * call figures, calls in progress and recent activity. Every figure comes from the API; there are
 * no placeholder metrics. Monitoring is read-only: no listening in, whispering or barging.
 */
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Activity,
  CircleDot,
  Clock,
  Coffee,
  Headset,
  PhoneCall,
  PhoneIncoming,
  PhoneMissed,
  PhoneOutgoing,
  Users,
  CircleCheck,
  Ban,
  PhoneOff,
} from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import {
  Alert,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { useSession } from "../../features/auth/api";
import {
  type Call,
  elapsedSeconds,
  fetchOverview,
  formatDuration,
  newRequestKey,
  type Overview,
  OVERVIEW_QUERY_KEY,
  simulateCallEvent,
  simulateIncomingCall,
} from "../../features/calls/api";
import { useCallUpdates, withCallInOverview } from "../../features/calls/cache";
import {
  ButtonSpinner,
  CallStatusBadge,
  CallTable,
  Direction,
  PhoneNumber,
  PresenceBadge,
  SimulatedBadge,
  SimulationNotice,
  SlowRequestNotice,
  Stat,
  useLang,
  useNow,
} from "../../features/calls/components";
import { formatDateTime, formatNumber } from "../../lib/format";

export const OVERVIEW_POLL_MS = 10_000;

type OverviewUpdates = ReturnType<typeof useCallUpdates<Overview>>;
const RUN_SIMULATION = "calls.run_simulation";

export function OverviewPage() {
  const { t } = useTranslation();
  const lang = useLang();
  const user = useSession().data?.user;
  const overview = useQuery({
    queryKey: OVERVIEW_QUERY_KEY,
    queryFn: fetchOverview,
    refetchInterval: OVERVIEW_POLL_MS,
  });
  const offset = overview.data?.clock_offset_ms ?? 0;
  // Simulation requests answer with the call: show it at once; the figures follow on refresh.
  const updates = useCallUpdates<Overview>(OVERVIEW_QUERY_KEY, withCallInOverview);

  if (overview.isPending) return <Spinner />;
  if (!overview.data) return <ErrorAlert error={overview.error} />;
  const data = overview.data;
  const n = (value: number) => formatNumber(value, lang);
  const canSimulate = data.simulation && Boolean(user?.permissions.includes(RUN_SIMULATION));

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("nav.operations")}
        description={t("operations.subtitle")}
        actions={
          <span className="text-xs text-fg-muted" aria-live="polite">
            {t("operations.updated", { time: formatDateTime(data.server_time, lang) })}
          </span>
        }
      />
      {data.simulation && <SimulationNotice />}
      <ErrorAlert error={overview.error} />

      <section aria-labelledby="agents-title" className="space-y-3">
        <h2 id="agents-title" className="ui-section-title">
          {t("operations.agentsTitle")}
        </h2>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          <Stat
            label={t("operations.agentCounts.total")}
            value={n(data.agents.total)}
            icon={Users}
            testId="agents-total"
          />
          <Stat
            label={t("operations.agentCounts.available")}
            value={n(data.agents.available)}
            icon={CircleCheck}
            testId="agents-available"
          />
          <Stat
            label={t("operations.agentCounts.busy")}
            value={n(data.agents.busy)}
            icon={CircleDot}
            testId="agents-busy"
          />
          <Stat
            label={t("operations.agentCounts.on_call")}
            value={n(data.agents.on_call)}
            icon={Headset}
            testId="agents-on-call"
          />
          <Stat
            label={t("operations.agentCounts.on_break")}
            value={n(data.agents.on_break)}
            icon={Coffee}
            testId="agents-on-break"
          />
          <Stat
            label={t("operations.agentCounts.offline")}
            value={n(data.agents.offline)}
            icon={Ban}
            testId="agents-offline"
          />
        </div>
      </section>

      <section aria-labelledby="calls-title" className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="calls-title" className="ui-section-title">
            {t("operations.callsTitle")}
          </h2>
          <p className="text-xs text-fg-muted">
            {t("operations.callsToday", { time: formatDateTime(data.day_start, lang) })}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          <Stat
            label={t("operations.callCounts.incoming")}
            value={n(data.calls.incoming)}
            icon={PhoneIncoming}
            testId="calls-incoming"
          />
          <Stat
            label={t("operations.callCounts.outgoing")}
            value={n(data.calls.outgoing)}
            icon={PhoneOutgoing}
            testId="calls-outgoing"
          />
          <Stat
            label={t("operations.callCounts.active")}
            value={n(data.calls.active)}
            icon={Activity}
            testId="calls-active"
          />
          <Stat
            label={t("operations.callCounts.completed")}
            value={n(data.calls.completed)}
            icon={PhoneCall}
            testId="calls-completed"
          />
          <Stat
            label={t("operations.callCounts.missed")}
            value={n(data.calls.missed)}
            icon={PhoneMissed}
            testId="calls-missed"
          />
          <Stat
            label={t("operations.callCounts.average")}
            value={
              data.calls.average_talk_seconds === null
                ? "—"
                : formatDuration(data.calls.average_talk_seconds)
            }
            icon={Clock}
            testId="calls-average"
          />
        </div>
      </section>

      <AgentMonitor data={data} offset={offset} />

      <div className="grid grid-cols-1 gap-6 2xl:grid-cols-[minmax(0,1fr)_26rem]">
        <LiveCalls data={data} offset={offset} canSimulate={canSimulate} updates={updates} />
        {canSimulate && <SimulateIncoming data={data} updates={updates} />}
      </div>

      <Card
        title={t("operations.recentTitle")}
        actions={
          <Link to="/operations/calls" className="ui-link text-sm">
            {t("workspace.viewAll")}
          </Link>
        }
      >
        <CallTable
          calls={data.recent_calls}
          showAgent
          detailPath={(call) => `/operations/calls/${call.id}`}
          empty={t("operations.noRecent")}
        />
      </Card>
    </div>
  );
}

function AgentMonitor({ data, offset }: { data: Overview; offset: number }) {
  const { t } = useTranslation();
  const lang = useLang();
  const now = useNow();
  return (
    <Card title={t("operations.monitorTitle")}>
      {data.agent_rows.length === 0 ? (
        <EmptyState icon={Users}>{t("operations.noAgents")}</EmptyState>
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table">
            <thead>
              <tr>
                <th>{t("operations.columns.agent")}</th>
                <th>{t("operations.columns.availability")}</th>
                <th>{t("operations.columns.since")}</th>
                <th>{t("operations.columns.currentCall")}</th>
                <th>{t("operations.columns.callsToday")}</th>
                <th>{t("operations.columns.lastCall")}</th>
              </tr>
            </thead>
            <tbody>
              {data.agent_rows.map((row) => (
                <tr key={row.id}>
                  <td className="font-medium text-fg">{row.full_name}</td>
                  <td>
                    <span className="flex flex-wrap items-center gap-2">
                      <PresenceBadge state={row.state} />
                      {row.connection_lost && (
                        <span className="text-xs text-danger">
                          {t("operations.connectionLost")}
                        </span>
                      )}
                    </span>
                  </td>
                  <td className="text-fg-muted tabular-nums">
                    {row.state_since
                      ? formatDuration(elapsedSeconds(row.state_since, now, offset))
                      : "—"}
                  </td>
                  <td>
                    {row.current_call ? (
                      <span className="flex flex-wrap items-center gap-2">
                        <Direction direction={row.current_call.direction} />
                        <PhoneNumber value={row.current_call.remote_number} />
                        <CallStatusBadge status={row.current_call.status} />
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="tabular-nums">{formatNumber(row.calls_today, lang)}</td>
                  <td className="whitespace-nowrap text-fg-muted">
                    {row.last_call_at ? formatDateTime(row.last_call_at, lang) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function LiveCalls({
  data,
  offset,
  canSimulate,
  updates,
}: {
  data: Overview;
  offset: number;
  canSimulate: boolean;
  updates: OverviewUpdates;
}) {
  const { t } = useTranslation();
  const now = useNow();
  // Set before the request starts, so a second click in the same instant is ignored too.
  const inFlight = useRef(false);
  const hangUp = useMutation({
    mutationFn: (call: Call) =>
      simulateCallEvent(call.id, call.status === "ringing" ? "abandoned" : "hangup"),
    onSuccess: updates.applied,
    onError: updates.failed,
    onSettled: () => {
      inFlight.current = false;
    },
  });
  const hangUpOnce = (call: Call) => {
    if (inFlight.current) return;
    inFlight.current = true;
    hangUp.mutate(call);
  };
  return (
    <Card title={t("operations.liveTitle")}>
      <SlowRequestNotice active={hangUp.isPending} />
      <ErrorAlert error={hangUp.error} />
      {data.live_calls.length === 0 ? (
        <EmptyState icon={PhoneCall}>{t("operations.noLive")}</EmptyState>
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table">
            <thead>
              <tr>
                <th>{t("history.columns.agent")}</th>
                <th>{t("history.columns.direction")}</th>
                <th>{t("history.columns.number")}</th>
                <th>{t("history.columns.status")}</th>
                <th>{t("calls.totalTime")}</th>
                {canSimulate && (
                  <th>
                    <span className="sr-only">{t("operations.simTitle")}</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {data.live_calls.map((call) => (
                <tr key={call.id}>
                  <td className="font-medium text-fg">{call.agent?.full_name ?? "—"}</td>
                  <td>
                    <Direction direction={call.direction} />
                  </td>
                  <td>
                    <span className="flex flex-wrap items-center gap-2">
                      <PhoneNumber value={call.remote_number} />
                      {call.simulated && <SimulatedBadge />}
                    </span>
                  </td>
                  <td>
                    <CallStatusBadge status={call.status} />
                  </td>
                  <td className="tabular-nums">
                    {formatDuration(elapsedSeconds(call.started_at, now, offset))}
                  </td>
                  {canSimulate && (
                    <td className="text-end">
                      {call.simulated &&
                        (call.status === "in_progress" || call.direction === "inbound") && (
                          <Button
                            variant="secondary"
                            disabled={hangUp.isPending}
                            aria-busy={hangUp.isPending && hangUp.variables.id === call.id}
                            onClick={() => hangUpOnce(call)}
                          >
                            {hangUp.isPending && hangUp.variables.id === call.id ? (
                              <ButtonSpinner />
                            ) : (
                              <PhoneOff aria-hidden className="size-4" />
                            )}
                            {call.direction === "inbound"
                              ? t("operations.callerHangsUp")
                              : t("operations.customerHangsUp")}
                          </Button>
                        )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function SimulateIncoming({ data, updates }: { data: Overview; updates: OverviewUpdates }) {
  const { t } = useTranslation();
  const available = data.agent_rows.filter((row) => row.state === "available");
  const [agentId, setAgentId] = useState("");
  const [number, setNumber] = useState("");
  const [started, setStarted] = useState<string | null>(null);
  const requestKey = useRef(newRequestKey());
  // Set before the request starts, so a second click in the same instant is ignored too.
  const inFlight = useRef(false);
  const start = useMutation({
    mutationFn: () => simulateIncomingCall(agentId, number.trim(), requestKey.current),
    onSuccess: (call) => {
      requestKey.current = newRequestKey();
      setStarted(call.agent?.full_name ?? "");
      setNumber("");
      setAgentId("");
      return updates.applied(call);
    },
    onError: updates.failed,
    onSettled: () => {
      inFlight.current = false;
    },
  });
  const pending = start.isPending;
  const edit = (apply: () => void) => {
    // The form is locked while a request runs: editing would start a new attempt.
    if (pending) return;
    requestKey.current = newRequestKey();
    setStarted(null);
    start.reset();
    apply();
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (pending || inFlight.current || !agentId || !number.trim()) return;
    inFlight.current = true;
    start.mutate();
  };

  return (
    <Card title={t("operations.simTitle")}>
      <p className="ui-hint mb-4">{t("operations.simHelp")}</p>
      {started !== null && (
        <div className="mb-4">
          <Alert tone="success">{t("operations.simStarted", { name: started })}</Alert>
        </div>
      )}
      {available.length === 0 ? (
        <EmptyState icon={Headset}>{t("operations.simNoAgents")}</EmptyState>
      ) : (
        <form onSubmit={submit} className="max-w-xl space-y-4">
          <label className="block space-y-1.5">
            <span className="ui-label">{t("operations.simAgent")}</span>
            <select
              value={agentId}
              onChange={(event) => edit(() => setAgentId(event.target.value))}
              className="ui-select w-full"
              required
            >
              <option value="">{t("operations.simChoose")}</option>
              {available.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.full_name}
                </option>
              ))}
            </select>
          </label>
          <div className="space-y-1.5">
            <label htmlFor="sim-number" className="ui-label">
              {t("operations.simNumber")}
            </label>
            <input
              id="sim-number"
              type="tel"
              dir="ltr"
              inputMode="tel"
              autoComplete="off"
              maxLength={32}
              value={number}
              required
              onChange={(event) => edit(() => setNumber(event.target.value))}
              className="ui-input"
            />
            <p className="ui-hint">{t("workspace.numberHint")}</p>
          </div>
          <ErrorAlert error={start.error} />
          <Button
            type="submit"
            disabled={pending || !agentId || !number.trim()}
            aria-busy={pending}
          >
            {pending ? <ButtonSpinner /> : <PhoneIncoming aria-hidden className="size-4" />}
            {pending ? t("common.working") : t("operations.simSubmit")}
          </Button>
          <SlowRequestNotice active={pending} />
        </form>
      )}
    </Card>
  );
}
