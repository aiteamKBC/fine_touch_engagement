/**
 * Presentational building blocks shared by the agent workspace, the operations overview and
 * call history. No business rules here: states, transitions and permissions come from the API.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  FlaskConical,
  History,
  LoaderCircle,
  type LucideIcon,
  PhoneIncoming,
  PhoneOutgoing,
} from "lucide-react";
import { type ComponentProps, type ReactNode, useEffect, useState } from "react";
import { dateOrEmpty, useUrlState } from "../../lib/urlState";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { type AppLanguage, isAppLanguage } from "../../i18n";
import { formatDateTime } from "../../lib/format";
import {
  type Call,
  type CallDetail,
  type CallEvent,
  type CallFilters,
  type CallPage,
  type CallStatus,
  formatDuration,
  type PresenceState,
} from "./api";
import { RecordLink } from "../crm/drill";

type Tone = NonNullable<ComponentProps<typeof Badge>["tone"]>;

export function useLang(): AppLanguage {
  const { i18n } = useTranslation();
  return isAppLanguage(i18n.language) ? i18n.language : "ar";
}

/** A clock that re-renders every `intervalMs` (for live call timers). */
/** How long a request may run before the screen says it is taking longer than usual. */
export const SLOW_REQUEST_MS = 4000;

/** True once `active` has lasted `afterMs`; false again as soon as it ends. */
export function useTakingLong(active: boolean, afterMs = SLOW_REQUEST_MS): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) return;
    const id = window.setTimeout(() => setSlow(true), afterMs);
    return () => {
      window.clearTimeout(id);
      setSlow(false);
    };
  }, [active, afterMs]);
  return active && slow;
}

/** Inline busy indicator for a button whose request is in progress. */
export function ButtonSpinner() {
  return <LoaderCircle aria-hidden className="size-4 animate-spin" />;
}

/** Shown under a pending request once it runs longer than usual. */
export function SlowRequestNotice({ active }: { active: boolean }) {
  const { t } = useTranslation();
  const slow = useTakingLong(active);
  if (!slow) return null;
  return (
    <p role="status" className="ui-hint" data-testid="slow-request">
      {t("common.slow")}
    </p>
  );
}

export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

const PRESENCE_TONES: Record<PresenceState, Tone> = {
  available: "green",
  busy: "amber",
  on_call: "sky",
  wrap_up: "sky",
  break: "amber",
  offline: "neutral",
};

export function PresenceBadge({ state }: { state: PresenceState }) {
  const { t } = useTranslation();
  return <Badge tone={PRESENCE_TONES[state]}>{t(`presence.states.${state}`)}</Badge>;
}

const STATUS_TONES: Record<CallStatus, Tone> = {
  queued: "amber",
  ringing: "amber",
  in_progress: "sky",
  completed: "green",
  missed: "red",
  declined: "red",
  no_answer: "neutral",
  cancelled: "neutral",
  failed: "red",
};

export function CallStatusBadge({ status }: { status: CallStatus }) {
  const { t } = useTranslation();
  return <Badge tone={STATUS_TONES[status]}>{t(`calls.status.${status}`)}</Badge>;
}

export function Direction({ direction }: { direction: Call["direction"] }) {
  const { t } = useTranslation();
  const Icon = direction === "inbound" ? PhoneIncoming : PhoneOutgoing;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <Icon aria-hidden className="size-4 text-walnut/80" />
      {t(`calls.direction.${direction}`)}
    </span>
  );
}

/** Phone numbers are always shown left-to-right, also in Arabic. */
export function PhoneNumber({ value }: { value: string }) {
  return (
    <bdi dir="ltr" className="font-medium whitespace-nowrap tabular-nums">
      {value}
    </bdi>
  );
}

export function SimulatedBadge() {
  const { t } = useTranslation();
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-gold/60 px-2 py-0.5 text-[0.6875rem] font-medium whitespace-nowrap text-walnut">
      <FlaskConical aria-hidden className="size-3" />
      {t("calls.simulated")}
    </span>
  );
}

export function SimulationNotice() {
  const { t } = useTranslation();
  return (
    <Alert tone="warning">
      <span data-testid="simulation-notice">{t("calls.simulationNotice")}</span>
    </Alert>
  );
}

export function Stat({
  label,
  value,
  icon: Icon,
  testId,
}: {
  label: string;
  value: ReactNode;
  icon?: LucideIcon;
  testId?: string;
}) {
  return (
    <div
      className="rounded-card border border-line bg-surface p-4 shadow-card"
      data-testid={testId}
    >
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-fg-muted">{label}</p>
        {Icon && <Icon aria-hidden className="size-4 text-gold" />}
      </div>
      <p className="mt-2 text-2xl font-semibold text-fg tabular-nums">{value}</p>
    </div>
  );
}

/** Duration cell: talk time for answered calls, otherwise a dash. */
export function TalkTime({ call }: { call: Call }) {
  return (
    <span className="tabular-nums">
      {call.talk_seconds === null ? "—" : formatDuration(call.talk_seconds)}
    </span>
  );
}

export function CallTable({
  calls,
  showAgent,
  scope,
  empty,
}: {
  calls: Call[];
  showAgent: boolean;
  /** Opens a call's details in the drawer: own calls (agent) or any call (operations). */
  scope?: "own" | "all";
  empty: ReactNode;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  if (calls.length === 0) return <EmptyState icon={History}>{empty}</EmptyState>;
  return (
    <div className="ui-table-wrap">
      <table className="ui-table">
        <thead>
          <tr>
            <th>{t("history.columns.time")}</th>
            <th>{t("history.columns.direction")}</th>
            <th>{t("history.columns.number")}</th>
            {showAgent && <th>{t("history.columns.agent")}</th>}
            <th>{t("history.columns.status")}</th>
            <th>{t("calls.talkTime")}</th>
            {scope && (
              <th>
                <span className="sr-only">{t("history.open")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {calls.map((call) => (
            <tr key={call.id}>
              <td className="whitespace-nowrap text-fg-muted">
                {formatDateTime(call.started_at, lang)}
              </td>
              <td>
                <Direction direction={call.direction} />
              </td>
              <td>
                <span className="flex flex-wrap items-center gap-2">
                  <PhoneNumber value={call.remote_number} />
                  {call.simulated && <SimulatedBadge />}
                </span>
              </td>
              {showAgent && <td>{call.agent?.full_name ?? "—"}</td>}
              <td>
                <CallStatusBadge status={call.status} />
              </td>
              <td>
                <TalkTime call={call} />
              </td>
              {scope && (
                <td className="text-end">
                  <RecordLink
                    to={{ kind: "call", id: call.id, scope }}
                    className="ui-link whitespace-nowrap"
                    testId="call-open"
                  >
                    {t("history.open")}
                  </RecordLink>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const STATUS_FILTERS = ["", "missed", "completed", "no_answer", "cancelled", "failed"] as const;

/** Searchable, filterable, paginated call history; `scope` picks own or all calls. */
export function CallHistoryView({
  title,
  description,
  queryKey,
  load,
  showAgent,
  scope,
}: {
  title: string;
  description: string;
  queryKey: string;
  load: (filters: CallFilters, cursor: string | null) => Promise<CallPage>;
  showAgent: boolean;
  scope: "own" | "all";
}) {
  const { t } = useTranslation();
  // Kept in the address (filters and the page cursor): reload, share and "back" keep the list.
  const { values, update: write } = useUrlState(
    { direction: "", status: "", search: "", date_from: "", date_to: "", cursor: "" },
    (v) => ({ ...v, date_from: dateOrEmpty(v.date_from), date_to: dateOrEmpty(v.date_to) }),
  );
  const filters = {
    direction: values.direction,
    status: values.status,
    search: values.search,
    date_from: values.date_from,
    date_to: values.date_to,
  } as Required<Omit<CallFilters, "agent" | "include_test">>;
  const cursor = values.cursor || null;
  const setCursor = (next: string | null) => write({ cursor: next ?? "" });
  const calls = useQuery({
    queryKey: ["calls", queryKey, filters, cursor],
    queryFn: () => load(filters, cursor),
    placeholderData: keepPreviousData,
  });
  const update = (patch: Partial<CallFilters>) =>
    write({ ...(patch as Record<string, string>), cursor: "" });
  const filtered = Object.values(filters).some(Boolean);

  return (
    <div className="space-y-6">
      <PageHeader title={title} description={description} />
      <Card>
        <form
          role="search"
          className="mb-5 flex flex-wrap items-end gap-3"
          onSubmit={(event) => event.preventDefault()}
        >
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("history.search")}</span>
            <input
              type="search"
              inputMode="tel"
              dir="ltr"
              value={filters.search}
              maxLength={32}
              onChange={(event) => update({ search: event.target.value })}
              className="ui-input"
            />
          </label>
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("history.direction")}</span>
            <select
              value={filters.direction}
              onChange={(event) =>
                update({ direction: event.target.value as CallFilters["direction"] })
              }
              className="ui-select"
            >
              <option value="">{t("common.all")}</option>
              <option value="inbound">{t("calls.direction.inbound")}</option>
              <option value="outbound">{t("calls.direction.outbound")}</option>
            </select>
          </label>
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("history.status")}</span>
            <select
              value={filters.status}
              onChange={(event) => update({ status: event.target.value as CallFilters["status"] })}
              className="ui-select"
            >
              {STATUS_FILTERS.map((value) => (
                <option key={value} value={value}>
                  {value === ""
                    ? t("common.all")
                    : value === "missed"
                      ? t("history.missedGroup")
                      : t(`calls.status.${value}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("history.from")}</span>
            <input
              type="date"
              value={filters.date_from}
              onChange={(event) => update({ date_from: event.target.value })}
              className="ui-input"
            />
          </label>
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("history.to")}</span>
            <input
              type="date"
              value={filters.date_to}
              onChange={(event) => update({ date_to: event.target.value })}
              className="ui-input"
            />
          </label>
          {filtered && (
            <Button
              variant="secondary"
              onClick={() =>
                update({ direction: "", status: "", search: "", date_from: "", date_to: "" })
              }
            >
              {t("history.reset")}
            </Button>
          )}
        </form>
        <ErrorAlert error={calls.error} />
        {calls.isPending ? (
          <Spinner />
        ) : (
          <CallTable
            calls={calls.data?.results ?? []}
            showAgent={showAgent}
            scope={scope}
            empty={filtered ? t("history.empty") : t("history.none")}
          />
        )}
        <p className="ui-hint mt-4">{t("calls.durationsNote")}</p>
        <div className="mt-4 flex justify-end gap-2">
          <Button
            variant="secondary"
            disabled={!calls.data?.previous}
            onClick={() => setCursor(calls.data?.previous ?? null)}
          >
            {t("common.previous")}
          </Button>
          <Button
            variant="secondary"
            disabled={!calls.data?.next}
            onClick={() => setCursor(calls.data?.next ?? null)}
          >
            {t("common.next")}
          </Button>
        </div>
      </Card>
    </div>
  );
}

/** One call with its timeline: the call page, or the record drawer (layout "drawer"). */
export function CallDetailView<T extends CallDetail>({
  queryKey,
  load,
  backTo,
  extra,
  layout = "page",
}: {
  queryKey: string;
  load: () => Promise<T>;
  backTo?: string;
  /** Further panels for this call (operations staff: outcome, recordings, quality). */
  extra?: (call: T) => ReactNode;
  layout?: "page" | "drawer";
}) {
  const { t, i18n } = useTranslation();
  const lang = useLang();
  const call = useQuery({ queryKey: ["calls", "detail", queryKey], queryFn: load });
  const Back = i18n.dir() === "rtl" ? ArrowRight : ArrowLeft;
  const time = (value: string | null) => (value ? formatDateTime(value, lang) : "—");

  return (
    <div className="space-y-6" data-testid="call-detail">
      {layout === "page" && (
        <PageHeader
          title={t("history.details")}
          actions={
            backTo && (
              <Link to={backTo} className="ui-btn-secondary">
                <Back aria-hidden className="size-4" />
                {t("history.back")}
              </Link>
            )
          }
        />
      )}
      <ErrorAlert error={call.error} />
      {call.isPending && <Spinner />}
      {call.data && (
        <>
          <Card
            title={
              <span className="flex flex-wrap items-center gap-3">
                <PhoneNumber value={call.data.remote_number} />
                <CallStatusBadge status={call.data.status} />
                {call.data.simulated && <SimulatedBadge />}
              </span>
            }
          >
            <dl className="ui-dl">
              <Item label={t("history.columns.direction")}>
                <Direction direction={call.data.direction} />
              </Item>
              <Item label={t("history.columns.agent")}>{call.data.agent?.full_name ?? "—"}</Item>
              <Item label={t("history.initiatedBy")}>
                {call.data.initiated_by?.full_name ?? "—"}
              </Item>
              <Item label={t("history.startedAt")}>{time(call.data.started_at)}</Item>
              <Item label={t("history.answeredAt")}>{time(call.data.answered_at)}</Item>
              <Item label={t("history.endedAt")}>{time(call.data.ended_at)}</Item>
              <Item label={t("history.endReason")}>
                {call.data.end_reason ? t(`calls.endReason.${call.data.end_reason}`) : "—"}
              </Item>
              <Item label={t("calls.talkTime")}>
                <TalkTime call={call.data} />
              </Item>
              <Item label={t("calls.totalTime")}>
                <span className="tabular-nums">{formatDuration(call.data.total_seconds)}</span>
              </Item>
              {call.data.leg !== "customer" && (
                <Item label={t("calls.legLabel")}>{t(`calls.leg.${call.data.leg}`)}</Item>
              )}
            </dl>
            <p className="ui-hint mt-4">{t("calls.durationsNote")}</p>
          </Card>
          <Card title={t("history.timeline")}>
            <CallTimeline events={call.data.events} />
          </Card>
          {extra?.(call.data)}
        </>
      )}
    </div>
  );
}

/** A call's events in order. Shows safe details only (counts, modes): never digits or numbers. */
export function CallTimeline({ events }: { events: CallEvent[] }) {
  const { t } = useTranslation();
  const lang = useLang();
  if (events.length === 0) return <p className="ui-hint">{t("history.noEvents")}</p>;
  return (
    <ol className="space-y-3" data-testid="call-timeline">
      {events.map((event) => {
        const digits = event.details.digit_count;
        const mode = event.details.mode;
        return (
          <li key={event.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="text-fg-muted tabular-nums">
              {formatDateTime(event.occurred_at, lang)}
            </span>
            <span className="font-medium text-fg">
              {t(`calls.events.${event.event_type}`, { defaultValue: event.event_type })}
            </span>
            {typeof digits === "number" && (
              <span className="text-fg-muted">· {t("calls.digitCount", { count: digits })}</span>
            )}
            {(mode === "blind" || mode === "attended") && (
              <span className="text-fg-muted">· {t(`transfer.modes.${mode}`)}</span>
            )}
            <span className="text-fg-muted">
              · {event.actor?.full_name ?? t(`calls.source.${event.source}`)}
            </span>
            {!event.applied && <Badge>{t("calls.notApplied")}</Badge>}
          </li>
        );
      })}
    </ol>
  );
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
