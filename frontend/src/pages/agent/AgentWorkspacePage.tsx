/**
 * Agent workspace: availability, dial pad, the current call and recent calls.
 * The workspace request doubles as the availability heartbeat, so it keeps polling while the tab
 * is in the background. Every rule (who may call, which action is valid now) is enforced by the
 * backend; the buttons only reflect the state it reports.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Delete,
  Headset,
  Mic,
  MicOff,
  Pause,
  Phone,
  PhoneCall,
  PhoneIncoming,
  PhoneOff,
  Play,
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
  type AgentAction,
  allowedActions,
  allowedRemoteEvents,
  type Call,
  elapsedSeconds,
  fetchWorkspace,
  formatDuration,
  MANUAL_STATES,
  type ManualState,
  newRequestKey,
  placeCall,
  type RemoteEvent,
  runCallAction,
  setAvailability,
  simulateOwnCallEvent,
  WORKSPACE_QUERY_KEY,
  type Workspace,
} from "../../features/calls/api";
import { useCallUpdates, withCallInWorkspace } from "../../features/calls/cache";
import {
  ButtonSpinner,
  CallTable,
  Direction,
  PhoneNumber,
  PresenceBadge,
  SimulatedBadge,
  SimulationNotice,
  SlowRequestNotice,
  useLang,
  useNow,
} from "../../features/calls/components";
import { formatDateTime } from "../../lib/format";
import { UnexpectedResponseError } from "../../lib/http";
import { AgentWorkspacePage as AgentWelcome } from "../AccountPages";

export const WORKSPACE_POLL_MS = 4000;

type CallUpdates = ReturnType<typeof useCallUpdates<Workspace>>;
const HANDLE_CALLS = "calls.handle_calls";

export function AgentWorkspacePage() {
  const user = useSession().data?.user;
  if (!user?.permissions.includes(HANDLE_CALLS)) return <AgentWelcome />;
  return <Workspace />;
}

function Workspace() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const workspace = useQuery({
    queryKey: WORKSPACE_QUERY_KEY,
    queryFn: fetchWorkspace,
    refetchInterval: WORKSPACE_POLL_MS,
    refetchIntervalInBackground: true,
  });
  const offset = workspace.data?.clock_offset_ms ?? 0;

  // A call that ended since the last refresh (by the customer, or by an action): adjust state
  // while rendering when the current call changes (no effect needed).
  const [ended, setEnded] = useState<Call | null>(null);
  const [lastCallId, setLastCallId] = useState<string | null>(null);
  const currentId = workspace.data?.active_call?.id ?? null;
  if (workspace.data && currentId !== lastCallId) {
    setLastCallId(currentId);
    setEnded(
      lastCallId && !currentId
        ? (workspace.data.recent_calls.find((call) => call.id === lastCallId) ?? null)
        : null,
    );
  }

  const refresh = () => queryClient.invalidateQueries({ queryKey: WORKSPACE_QUERY_KEY });
  // Call requests answer with the call itself: show it at once, then refresh in the background.
  const updates = useCallUpdates<Workspace>(WORKSPACE_QUERY_KEY, withCallInWorkspace);

  if (workspace.isPending) return <Spinner />;
  if (!workspace.data) return <ErrorAlert error={workspace.error} />;
  const data = workspace.data;

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("nav.agent")}
        description={t("workspace.subtitle")}
        actions={<PresenceBadge state={data.presence.state} />}
      />
      {data.simulation && <SimulationNotice />}
      {workspace.isError &&
        (workspace.error instanceof UnexpectedResponseError ? (
          <ErrorAlert error={workspace.error} />
        ) : (
          <Alert tone="warning">{t("workspace.connectionProblem")}</Alert>
        ))}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-6">
          <CurrentCall
            data={data}
            offset={offset}
            ended={ended}
            simulation={data.simulation}
            updates={updates}
          />
          <Card
            title={t("workspace.recent")}
            actions={
              <Link to="/agent/calls" className="ui-link text-sm">
                {t("workspace.viewAll")}
              </Link>
            }
          >
            <CallTable
              calls={data.recent_calls}
              showAgent={false}
              detailPath={(call) => `/agent/calls/${call.id}`}
              empty={t("workspace.noRecent")}
            />
          </Card>
        </div>
        <div className="space-y-6">
          <Availability data={data} onChanged={refresh} />
          <Dialer data={data} updates={updates} />
        </div>
      </div>
    </div>
  );
}

function Availability({ data, onChanged }: { data: Workspace; onChanged: () => unknown }) {
  const { t } = useTranslation();
  const lang = useLang();
  const change = useMutation({ mutationFn: setAvailability, onSettled: onChanged });
  const onCall = data.presence.state === "on_call";
  const current = data.presence.state;

  return (
    <Card title={t("workspace.availability")}>
      <div
        role="radiogroup"
        aria-label={t("workspace.availability")}
        className="grid grid-cols-2 gap-2"
      >
        {MANUAL_STATES.map((state: ManualState) => {
          const selected = current === state;
          return (
            <button
              key={state}
              type="button"
              role="radio"
              aria-checked={selected}
              disabled={onCall || change.isPending}
              onClick={() => !selected && change.mutate(state)}
              className={`rounded-control border px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-walnut disabled:cursor-not-allowed disabled:opacity-60 ${
                selected
                  ? "border-walnut bg-walnut text-on-primary shadow-control"
                  : "border-line-strong bg-surface text-fg hover:bg-surface-2/60"
              }`}
            >
              {t(`presence.states.${state}`)}
            </button>
          );
        })}
      </div>
      <p className="ui-hint mt-3">
        {onCall ? t("workspace.availabilityLocked") : t("workspace.availabilityHelp")}
      </p>
      {data.presence.since && (
        <p className="ui-hint mt-1">
          {t("workspace.since", { time: formatDateTime(data.presence.since, lang) })}
        </p>
      )}
      <div className="mt-3">
        <ErrorAlert error={change.error} />
      </div>
    </Card>
  );
}

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "+", "0"] as const;

function Dialer({ data, updates }: { data: Workspace; updates: CallUpdates }) {
  const { t } = useTranslation();
  const [number, setNumber] = useState("");
  // One idempotency key per attempt: a double click or retry cannot place two calls.
  const requestKey = useRef(newRequestKey());
  // Set before the request starts, so a second click in the same instant is ignored too.
  const inFlight = useRef(false);
  const call = useMutation({
    mutationFn: (value: string) => placeCall(value, requestKey.current),
    onSuccess: (placed) => {
      requestKey.current = newRequestKey();
      setNumber("");
      return updates.applied(placed);
    },
    onError: updates.failed,
    onSettled: () => {
      inFlight.current = false;
    },
  });
  const edit = (value: string) => {
    requestKey.current = newRequestKey();
    call.reset();
    setNumber(value);
  };

  const ready = data.presence.state === "available" || data.presence.state === "busy";
  const busy = data.active_call !== null;
  const reason = busy ? t("workspace.inCall") : ready ? null : t("workspace.notReady");
  const pending = call.isPending;
  // The number cannot change while a call is being placed: editing would start a new attempt.
  const locked = Boolean(reason) || pending;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (locked || inFlight.current || !number.trim()) return;
    inFlight.current = true;
    call.mutate(number.trim());
  };

  return (
    <Card title={t("workspace.dialer")}>
      <form onSubmit={submit} className="space-y-4">
        <div className="space-y-1.5">
          <label htmlFor="dial-number" className="ui-label">
            {t("workspace.number")}
          </label>
          <input
            id="dial-number"
            name="number"
            type="tel"
            dir="ltr"
            inputMode="tel"
            autoComplete="off"
            maxLength={32}
            value={number}
            disabled={locked}
            onChange={(event) => edit(event.target.value)}
            className="ui-input text-center text-lg tracking-wide"
            aria-describedby="dial-hint"
          />
          <p id="dial-hint" className="ui-hint">
            {reason ?? t("workspace.numberHint")}
          </p>
        </div>
        <div dir="ltr" className="grid grid-cols-3 gap-2">
          {KEYS.map((key) => (
            <button
              key={key}
              type="button"
              disabled={locked}
              onClick={() => edit(number + key)}
              className="ui-btn-secondary text-base tabular-nums"
            >
              {key}
            </button>
          ))}
          <button
            type="button"
            disabled={locked || !number}
            onClick={() => edit(number.slice(0, -1))}
            className="ui-btn-secondary"
            aria-label={t("workspace.backspace")}
          >
            <Delete aria-hidden className="size-4" />
          </button>
        </div>
        <ErrorAlert error={call.error} />
        <Button
          type="submit"
          className="w-full"
          disabled={locked || !number.trim()}
          aria-busy={pending}
        >
          {pending ? <ButtonSpinner /> : <Phone aria-hidden className="size-4" />}
          {pending ? t("workspace.placing") : t("workspace.call")}
        </Button>
        <SlowRequestNotice active={pending} />
      </form>
    </Card>
  );
}

const ACTION_ICONS = {
  answer: PhoneCall,
  decline: PhoneOff,
  hold: Pause,
  resume: Play,
  mute: MicOff,
  unmute: Mic,
  hangup: PhoneOff,
} as const;

function CurrentCall({
  data,
  offset,
  ended,
  simulation,
  updates,
}: {
  data: Workspace;
  offset: number;
  ended: Call | null;
  simulation: boolean;
  updates: CallUpdates;
}) {
  const { t } = useTranslation();
  const now = useNow();
  const call = data.active_call;
  // One call request at a time; set before the request starts so a double click is ignored.
  const inFlight = useRef(false);
  const release = () => {
    inFlight.current = false;
  };
  const action = useMutation({
    mutationFn: ({ id, name }: { id: string; name: AgentAction }) => runCallAction(id, name),
    onSuccess: updates.applied,
    onError: updates.failed,
    onSettled: release,
  });
  const remote = useMutation({
    mutationFn: ({ id, event }: { id: string; event: RemoteEvent }) =>
      simulateOwnCallEvent(id, event),
    onSuccess: updates.applied,
    onError: updates.failed,
    onSettled: release,
  });
  const pending = action.isPending || remote.isPending;
  const once = (run: () => void) => {
    if (inFlight.current) return;
    inFlight.current = true;
    run();
  };

  if (!call) {
    return (
      <Card title={t("workspace.current")}>
        {ended && (
          <div className="mb-4">
            <Alert tone="info">
              {t("workspace.callEnded", { status: t(`calls.status.${ended.status}`) })}
            </Alert>
          </div>
        )}
        <EmptyState icon={Headset}>
          <span className="block font-medium text-fg">{t("workspace.noCall")}</span>
          <span className="mt-1 block">{t("workspace.noCallHelp")}</span>
        </EmptyState>
      </Card>
    );
  }

  const incoming = call.direction === "inbound" && call.status === "ringing";
  const connected = call.status === "in_progress";
  const timerFrom = call.answered_at ?? call.started_at;
  const heading = incoming
    ? t("workspace.incoming")
    : connected
      ? t("workspace.connected")
      : t("workspace.calling");
  const actions = allowedActions(call);
  const remoteEvents = simulation && call.simulated ? allowedRemoteEvents(call) : [];

  return (
    <Card title={t("workspace.current")}>
      <div
        data-testid="current-call"
        className={`rounded-card border p-5 ${
          incoming ? "border-gold bg-gold-soft/25" : "border-line bg-surface-2/40"
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <p className="flex items-center gap-2 text-sm font-semibold text-walnut">
              {incoming && <PhoneIncoming aria-hidden className="size-4 animate-pulse" />}
              {heading}
            </p>
            <p className="text-2xl">
              <PhoneNumber value={call.remote_number} />
            </p>
            <p className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
              <Direction direction={call.direction} />
              {call.simulated && <SimulatedBadge />}
              {call.on_hold && (
                <span className="font-medium text-walnut">· {t("workspace.onHold")}</span>
              )}
              {call.muted && (
                <span className="font-medium text-walnut">· {t("workspace.muted")}</span>
              )}
            </p>
          </div>
          <p
            className="text-3xl font-semibold text-fg tabular-nums"
            aria-label={connected ? t("calls.talkTime") : t("calls.totalTime")}
            data-testid="call-timer"
          >
            {formatDuration(elapsedSeconds(timerFrom, now, offset))}
          </p>
        </div>

        <div className="mt-5 flex flex-wrap gap-2">
          {actions.map((name) => {
            const Icon = ACTION_ICONS[name];
            const danger = name === "hangup" || name === "decline";
            const running = action.isPending && action.variables.name === name;
            return (
              <Button
                key={name}
                variant={name === "answer" ? "primary" : danger ? "danger" : "secondary"}
                disabled={pending}
                aria-busy={running}
                onClick={() => once(() => action.mutate({ id: call.id, name }))}
              >
                {running ? <ButtonSpinner /> : <Icon aria-hidden className="size-4" />}
                {t(`workspace.actions.${name}`)}
              </Button>
            );
          })}
        </div>
      </div>

      {remoteEvents.length > 0 && (
        <div className="mt-4 rounded-card border border-dashed border-gold/70 p-4">
          <p className="mb-3 text-xs font-semibold text-walnut">{t("workspace.simulateTitle")}</p>
          <div className="flex flex-wrap gap-2">
            {remoteEvents.map((event) => {
              const running = remote.isPending && remote.variables.event === event;
              return (
                <Button
                  key={event}
                  variant="secondary"
                  disabled={pending}
                  aria-busy={running}
                  onClick={() => once(() => remote.mutate({ id: call.id, event }))}
                >
                  {running && <ButtonSpinner />}
                  {t(`workspace.simulate.${event}`)}
                </Button>
              );
            })}
          </div>
        </div>
      )}
      <div className="mt-3 space-y-2">
        <SlowRequestNotice active={pending} />
        <ErrorAlert error={action.error} />
        <ErrorAlert error={remote.error} />
      </div>
    </Card>
  );
}
