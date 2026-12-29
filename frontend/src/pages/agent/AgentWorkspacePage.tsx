/**
 * Agent workspace: availability, audio devices, dial pad, the current call (controls, keypad,
 * transfer, caller, timeline), the call outcome with after-call work, callbacks, follow-ups and
 * recent calls.
 *
 * The workspace request doubles as the availability heartbeat, so it keeps polling while the tab
 * is in the background; live updates (when the server offers them) only make changes appear
 * sooner. Every rule (who may call, which action is valid now) is enforced by the backend; the
 * buttons only reflect the state it reports.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRightLeft,
  Delete,
  Grid3x3,
  Headset,
  Mic,
  MicOff,
  Pause,
  Phone,
  PhoneCall,
  PhoneIncoming,
  PhoneOff,
  Play,
  Radio,
  Wifi,
  WifiOff,
} from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ORDER_PERM, useHasAny } from "../../features/orders/components";
import { Link, useLocation } from "react-router";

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
  type ActiveCall,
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
import { type LiveStatus, useLiveUpdates } from "../../features/calls/live";
import { AudioSetup } from "../../features/media/AudioSetup";
import { playRingAlert } from "../../features/media/devices";
import { providerMediaSession } from "../../features/media/session";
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
import { CallerPanel, Keypad, LiveTimeline, TransferPanel } from "./CallPanels";
import { OutcomeCard, WrapUpBar } from "./OutcomePanel";
import { MyEvaluationsPanel, PreviewDialer } from "./PreviewPanels";
import { CallbacksPanel, FollowUpsPanel } from "./WorkQueues";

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
  const live = useLiveUpdates();
  const hasAny = useHasAny();
  const canOrder = hasAny([ORDER_PERM.manage]);
  const canCase = hasAny([ORDER_PERM.manageCases]);
  // The last ended call whose outcome the agent may still record (until hidden or replaced).
  const [dismissed, setDismissed] = useState<string | null>(null);
  // Links from "My work" open a panel directly (#follow-ups, #callbacks).
  const location = useLocation();
  const loaded = Boolean(workspace.data);
  useEffect(() => {
    if (loaded && location.hash)
      document.getElementById(location.hash.slice(1))?.scrollIntoView?.({ block: "start" });
  }, [loaded, location.hash]);

  if (workspace.isPending) return <Spinner />;
  if (!workspace.data) return <ErrorAlert error={workspace.error} />;
  const data = workspace.data;
  const active = data.active_call;
  const classifiable =
    active && active.status === "in_progress" && active.leg !== "consult" ? active : null;
  const afterCallId =
    data.presence.state === "wrap_up" ? data.presence.wrap_up_call_id : (ended?.id ?? null);
  const outcomeCallId = classifiable?.id ?? (active ? null : afterCallId);
  const showOutcome =
    outcomeCallId !== null && outcomeCallId !== dismissed && ended?.leg !== "consult";
  const canDial =
    data.telephony.available &&
    !active &&
    (data.presence.state === "available" || data.presence.state === "busy");

  // No telephone service connected (B044 D6): the call controls, availability, audio, preview
  // dialling and callbacks cannot be used, so they are not shown. Follow-ups and call history
  // stay; the call screens return as soon as a service is connected.
  if (!data.telephony.configured && !active) {
    return (
      <div className="space-y-5">
        <PageHeader
          title={t("workspace.titleNoCalls")}
          description={t("workspace.subtitleNoCalls")}
          actions={
            <>
              {canOrder && (
                <Link
                  to="/crm/workspace"
                  className="ui-btn-primary"
                  data-testid="agent-new-conversation"
                >
                  {t("workspace.newConversation")}
                </Link>
              )}
              {canCase && (
                <Link to="/crm/cases/new" className="ui-btn-secondary" data-testid="agent-new-case">
                  {t("orders.cases.new")}
                </Link>
              )}
            </>
          }
        />
        <Alert tone="info">
          <span data-testid="telephony-not-configured">{t("telephony.notConfiguredWork")}</span>
        </Alert>
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div id="follow-ups" className="min-w-0">
            <FollowUpsPanel canDial={false} onPlaced={updates.applied} telephonyOn={false} />
          </div>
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
              scope="own"
              empty={t("workspace.noRecent")}
            />
          </Card>
        </div>
        <MyEvaluationsPanel />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("nav.agent")}
        description={t("workspace.subtitle")}
        actions={
          <>
            {canOrder && (
              <Link
                to="/crm/workspace"
                className="ui-btn-secondary"
                data-testid="agent-new-conversation"
              >
                {t("workspace.newConversation")}
              </Link>
            )}
            {canCase && (
              <Link to="/crm/cases/new" className="ui-btn-secondary" data-testid="agent-new-case">
                {t("orders.cases.new")}
              </Link>
            )}
            <PresenceBadge state={data.presence.state} />
          </>
        }
      />
      <ConnectionIndicators data={data} live={live} />
      {data.simulation && <SimulationNotice />}
      {!data.telephony.configured && (
        <Alert tone="warning">
          <span data-testid="telephony-not-configured">{t("telephony.notConfigured")}</span>
        </Alert>
      )}
      {data.telephony.configured && !data.telephony.available && (
        <Alert tone="error">
          <span data-testid="telephony-unavailable">{t("telephony.unavailable")}</span>
        </Alert>
      )}
      {data.presence.device_status !== "ready" && data.presence.state !== "offline" && (
        <Alert tone="info">{t("audio.preShiftReminder")}</Alert>
      )}
      <WrapUpBar data={data} />
      <IncomingAlert call={active} />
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
          {showOutcome && outcomeCallId && (
            <OutcomeCard
              key={outcomeCallId}
              callId={outcomeCallId}
              duringCall={classifiable !== null}
              onDismiss={
                classifiable || data.presence.state === "wrap_up"
                  ? undefined
                  : () => setDismissed(outcomeCallId)
              }
            />
          )}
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
              scope="own"
              empty={t("workspace.noRecent")}
            />
          </Card>
        </div>
        <div className="space-y-6">
          <Availability data={data} onChanged={refresh} />
          <AudioSetup serverStatus={data.presence.device_status} />
          <Dialer data={data} updates={updates} />
          <PreviewDialer canDial={canDial} onPlaced={updates.applied} />
          <div id="callbacks">
            <CallbacksPanel canDial={canDial} onPlaced={updates.applied} />
          </div>
          <div id="follow-ups">
            <FollowUpsPanel canDial={canDial} onPlaced={updates.applied} />
          </div>
          <MyEvaluationsPanel />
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
  const wrapUp = current === "wrap_up";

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
        {onCall
          ? t("workspace.availabilityLocked")
          : wrapUp
            ? t("workspace.availabilityWrapUp")
            : t("workspace.availabilityHelp")}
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
  const reason = !data.telephony.configured
    ? t("telephony.dialUnavailable")
    : !data.telephony.available
      ? t("telephony.dialUnreachable")
      : busy
        ? t("workspace.inCall")
        : data.presence.state === "wrap_up"
          ? t("workspace.inWrapUp")
          : ready
            ? null
            : t("workspace.notReady");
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
      <form onSubmit={submit} className="space-y-4" data-dialpad>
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
        <p className="ui-hint">{t("workspace.previewDialling")}</p>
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
  const [tool, setTool] = useState<"keypad" | "transfer" | null>(null);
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

  const presented = call.direction === "inbound" || call.leg !== "customer";
  const incoming = presented && call.status === "ringing";
  const connected = call.status === "in_progress";
  const timerFrom = call.answered_at ?? call.started_at;
  const heading = incoming
    ? call.leg === "customer"
      ? t("workspace.incoming")
      : t(`workspace.incomingLeg.${call.leg}`, { name: call.transferred_from?.full_name ?? "—" })
    : connected
      ? call.leg === "consult"
        ? t("workspace.consulting", { name: call.transferred_from?.full_name ?? "—" })
        : t("workspace.connected")
      : t("workspace.calling");
  const media = providerMediaSession();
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

        {!media.available && connected && !call.simulated && (
          <p className="ui-hint mt-3" data-testid="media-not-connected">
            {t("telephony.mediaNotConnected")}
          </p>
        )}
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
          {connected && call.leg !== "consult" && (
            <>
              <Button
                variant="secondary"
                aria-pressed={tool === "keypad"}
                onClick={() => setTool(tool === "keypad" ? null : "keypad")}
              >
                <Grid3x3 aria-hidden className="size-4" />
                {t("keypad.toggle")}
              </Button>
              <Button
                variant="secondary"
                aria-pressed={tool === "transfer" || call.transfer !== null}
                onClick={() => setTool(tool === "transfer" ? null : "transfer")}
              >
                <ArrowRightLeft aria-hidden className="size-4" />
                {t("transfer.toggle")}
              </Button>
            </>
          )}
        </div>
        {connected && (tool === "keypad" || tool === "transfer" || call.transfer) && (
          <div className="mt-5 border-t border-line pt-4">
            {tool === "keypad" && !call.transfer ? (
              <Keypad call={call} />
            ) : (
              <TransferPanel call={call} />
            )}
          </div>
        )}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
        {call.leg !== "consult" && <CallerPanel callId={call.id} />}
        <LiveTimeline callId={call.id} version={callVersion(call)} />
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

/** Changes whenever the workspace reports a change to the call (status, controls, transfer). */
function callVersion(call: ActiveCall): string {
  return [
    call.status,
    call.on_hold,
    call.muted,
    call.transfer?.status ?? "",
    call.ended_at ?? "",
  ].join("|");
}

function ConnectionIndicators({ data, live }: { data: Workspace; live: LiveStatus }) {
  const { t } = useTranslation();
  const telephony = data.telephony.test_mode
    ? "test"
    : !data.telephony.configured
      ? "not_configured"
      : !data.telephony.available
        ? "unavailable"
        : data.telephony.state === "healthy"
          ? "connected"
          : "configured";
  const media = providerMediaSession().available ? "available" : "not_connected";
  return (
    <ul
      aria-label={t("telephony.indicators")}
      className="flex flex-wrap gap-2 text-xs"
      data-testid="connection-indicators"
    >
      <li className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1">
        <Radio aria-hidden className="size-3.5 text-walnut" />
        {t(`telephony.state.${telephony}`)}
      </li>
      <li className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1">
        <Headset aria-hidden className="size-3.5 text-walnut" />
        {t(`telephony.media.${media}`)}
      </li>
      <li className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1">
        {live === "live" ? (
          <Wifi aria-hidden className="size-3.5 text-walnut" />
        ) : (
          <WifiOff aria-hidden className="size-3.5 text-fg-muted" />
        )}
        {t(`telephony.live.${live}`)}
      </li>
    </ul>
  );
}

const RING_INTERVAL_MS = 3000;

/** Sound and tab-title alert while a call rings at this agent. */
function IncomingAlert({ call }: { call: ActiveCall | null }) {
  const { t } = useTranslation();
  const ringing =
    call !== null &&
    call.status === "ringing" &&
    (call.direction === "inbound" || call.leg !== "customer");
  const label = t("workspace.incoming");
  useEffect(() => {
    if (!ringing) return;
    const original = document.title;
    document.title = `${label} · ${original}`;
    playRingAlert();
    const timer = window.setInterval(playRingAlert, RING_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
      document.title = original;
    };
  }, [ringing, label]);
  return null;
}
