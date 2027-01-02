/**
 * The agent's follow-up work: missed-call callbacks (shared, reserved by one agent at a time) and
 * their own lead follow-ups. Calls are placed in preview mode only: the agent reviews the record
 * and starts the call; the server takes the number from the record, never from the browser.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Phone, PhoneMissed } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { ORDER_PERM, useHasAny } from "../../features/orders/components";
import { Badge, Button, Card, EmptyState, ErrorAlert, Spinner } from "../../components/ui";
import {
  type Call,
  callbackAction,
  CALLBACKS_QUERY_KEY,
  completeFollowUp,
  FOLLOW_UPS_QUERY_KEY,
  listCallbacks,
  listFollowUps,
  newRequestKey,
  placeCall,
  scheduleFollowUp,
  WORK_PAGE_SIZE,
} from "../../features/calls/api";
import { Pagination } from "../../features/crm/components";
import { AssignedQuoteDetails } from "../crm/QuotesPages";
import {
  ButtonSpinner,
  PhoneNumber,
  SimulatedBadge,
  useLang,
} from "../../features/calls/components";
import {
  businessNowInput,
  formatDateTime,
  fromBusinessInput,
  toBusinessInput,
} from "../../lib/format";
import { RecordLink } from "../../features/crm/drill";

const QUEUE_POLL_MS = 15_000;

export function usePreviewDial(onPlaced: (call: Call) => unknown) {
  const queryClient = useQueryClient();
  const requestKey = useRef(newRequestKey());
  const inFlight = useRef(false);
  return useMutation({
    mutationFn: (target: { callback_id: string } | { follow_up_id: string }) => {
      inFlight.current = true;
      return placeCall(target, requestKey.current);
    },
    onSuccess: (call) => {
      requestKey.current = newRequestKey();
      void queryClient.invalidateQueries({ queryKey: CALLBACKS_QUERY_KEY });
      return onPlaced(call);
    },
    onSettled: () => {
      inFlight.current = false;
    },
  });
}

export function CallbacksPanel({
  canDial,
  onPlaced,
}: {
  canDial: boolean;
  onPlaced: (call: Call) => unknown;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const callbacks = useQuery({
    queryKey: [...CALLBACKS_QUERY_KEY, page],
    queryFn: () => listCallbacks(page),
    refetchInterval: QUEUE_POLL_MS,
    placeholderData: keepPreviousData,
  });
  const act = useMutation({
    mutationFn: ({
      id,
      action,
      resolved,
    }: {
      id: string;
      action: "reserve" | "release" | "close";
      resolved?: boolean;
    }) => callbackAction(id, action, resolved),
    onSettled: () => queryClient.invalidateQueries({ queryKey: CALLBACKS_QUERY_KEY }),
  });
  const dial = usePreviewDial(onPlaced);
  const rows = callbacks.data?.callbacks ?? [];
  // A page emptied by others (callbacks taken or closed) falls back to the previous page.
  const lastPage = Math.max(1, Math.ceil((callbacks.data?.count ?? 0) / WORK_PAGE_SIZE));
  if (callbacks.data && page > lastPage) setPage(lastPage);
  const busy = act.isPending || dial.isPending;

  return (
    <Card title={t("callbacks.title")}>
      {callbacks.isPending ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <EmptyState icon={PhoneMissed}>{t("callbacks.none")}</EmptyState>
      ) : (
        <ul className="space-y-3" data-testid="callbacks">
          {rows.map((row) => (
            <li key={row.id} className="rounded-control border border-line p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex flex-wrap items-center gap-2">
                  <PhoneNumber value={row.number} />
                  {row.simulated && <SimulatedBadge />}
                </span>
                {row.reserved_by_me && <Badge tone="sky">{t("callbacks.reservedByYou")}</Badge>}
              </div>
              <p className="ui-hint mt-1">
                {t("callbacks.summary", {
                  missed: row.missed_count,
                  attempts: row.attempt_count,
                  time: formatDateTime(row.created_at, lang),
                })}
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {!row.reserved_by_me ? (
                  <Button
                    variant="secondary"
                    disabled={busy}
                    onClick={() => act.mutate({ id: row.id, action: "reserve" })}
                  >
                    {t("callbacks.reserve")}
                  </Button>
                ) : (
                  <>
                    <Button
                      disabled={busy || !canDial}
                      aria-busy={dial.isPending}
                      onClick={() => dial.mutate({ callback_id: row.id })}
                    >
                      {dial.isPending ? (
                        <ButtonSpinner />
                      ) : (
                        <Phone aria-hidden className="size-4" />
                      )}
                      {t("callbacks.call")}
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy}
                      onClick={() => act.mutate({ id: row.id, action: "close", resolved: true })}
                    >
                      {t("callbacks.resolved")}
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy}
                      onClick={() => act.mutate({ id: row.id, action: "close", resolved: false })}
                    >
                      {t("callbacks.notNeeded")}
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy}
                      onClick={() => act.mutate({ id: row.id, action: "release" })}
                    >
                      {t("callbacks.release")}
                    </Button>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {callbacks.data && (
        <Pagination
          page={page}
          pageSize={WORK_PAGE_SIZE}
          count={callbacks.data.count}
          onPage={setPage}
        />
      )}
      <div className="mt-3 space-y-2">
        <ErrorAlert error={callbacks.error} />
        <ErrorAlert error={act.error} />
        <ErrorAlert error={dial.error} />
      </div>
    </Card>
  );
}

export function FollowUpsPanel({
  canDial,
  onPlaced,
  telephonyOn = true,
}: {
  canDial: boolean;
  onPlaced: (call: Call) => unknown;
  /** False when no telephone service is connected: the Call button is not offered (B044 D6). */
  telephonyOn?: boolean;
}) {
  const { t } = useTranslation();
  const canSell = useHasAny()([ORDER_PERM.manage]);
  const lang = useLang();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const followUps = useQuery({
    queryKey: [...FOLLOW_UPS_QUERY_KEY, "own", page],
    queryFn: () => listFollowUps(undefined, page),
    placeholderData: keepPreviousData,
    refetchInterval: QUEUE_POLL_MS,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: FOLLOW_UPS_QUERY_KEY });
  const done = useMutation({ mutationFn: completeFollowUp, onSettled: refresh });
  const reschedule = useMutation({
    // The input is Cairo time whatever the computer's time zone (business time, B010).
    mutationFn: ({ id, due }: { id: string; due: string }) =>
      scheduleFollowUp(id, fromBusinessInput(due) ?? ""),
    onSuccess: () => setEditing(null),
    onSettled: refresh,
  });
  const [editing, setEditing] = useState<{ id: string; due: string } | null>(null);
  const [openQuote, setOpenQuote] = useState<string | null>(null);
  const dial = usePreviewDial(onPlaced);
  const rows = followUps.data?.follow_ups ?? [];
  const lastPage = Math.max(1, Math.ceil((followUps.data?.count ?? 0) / WORK_PAGE_SIZE));
  if (followUps.data && page > lastPage) setPage(lastPage);
  const busy = done.isPending || reschedule.isPending || dial.isPending;

  return (
    <Card title={t("followUps.title")}>
      {followUps.isPending ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <EmptyState icon={CalendarClock}>{t("followUps.none")}</EmptyState>
      ) : (
        <ul className="space-y-3" data-testid="follow-ups">
          {rows.map((row) => (
            <li key={row.id} className="rounded-control border border-line p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                {row.customer_id ? (
                  <RecordLink
                    to={{ kind: "customer", id: row.customer_id }}
                    className="ui-link font-medium"
                    testId={`follow-up-customer-${row.id}`}
                  >
                    {row.contact_name || t("followUps.openCustomer")}
                  </RecordLink>
                ) : (
                  <span className="font-medium text-fg">{row.contact_name || "—"}</span>
                )}
                <span className="flex flex-wrap gap-2">
                  {row.quote_key && <Badge tone="sky">{t("followUps.quoteRequest")}</Badge>}
                  {row.overdue && <Badge tone="red">{t("followUps.overdue")}</Badge>}
                  {row.simulated && <SimulatedBadge />}
                </span>
              </div>
              {row.contact_number && <PhoneNumber value={row.contact_number} />}
              {row.interest_summary && <p className="mt-1 text-fg-muted">{row.interest_summary}</p>}
              {row.quote_key && (
                <>
                  <Button
                    variant="secondary"
                    className="mt-2"
                    aria-expanded={openQuote === row.id}
                    onClick={() => setOpenQuote(openQuote === row.id ? null : row.id)}
                  >
                    {openQuote === row.id ? t("followUps.hideRequest") : t("followUps.viewRequest")}
                  </Button>
                  {openQuote === row.id && <AssignedQuoteDetails quoteKey={row.quote_key} />}
                </>
              )}
              <p className="ui-hint mt-1">
                {row.follow_up_due_at
                  ? t("followUps.due", { time: formatDateTime(row.follow_up_due_at, lang) })
                  : t("followUps.noDate")}
              </p>
              {editing?.id === row.id ? (
                <form
                  className="mt-2 flex flex-wrap items-end gap-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (fromBusinessInput(editing.due)) reschedule.mutate(editing);
                  }}
                >
                  <label className="space-y-1">
                    <span className="ui-label">{t("followUps.newDate")}</span>
                    <input
                      type="datetime-local"
                      className="ui-input"
                      min={businessNowInput()}
                      value={editing.due}
                      onChange={(event) => setEditing({ id: row.id, due: event.target.value })}
                    />
                  </label>
                  <Button type="submit" disabled={busy || !fromBusinessInput(editing.due)}>
                    {t("followUps.save")}
                  </Button>
                  <Button variant="secondary" onClick={() => setEditing(null)}>
                    {t("common.cancel")}
                  </Button>
                </form>
              ) : (
                <div className="mt-2 flex flex-wrap gap-2">
                  {telephonyOn && (
                    <Button
                      disabled={busy || !canDial || !row.contact_number}
                      onClick={() => dial.mutate({ follow_up_id: row.id })}
                    >
                      <Phone aria-hidden className="size-4" />
                      {t("followUps.call")}
                    </Button>
                  )}
                  {canSell && row.customer_id && (
                    <Link
                      to={`/crm/workspace?customer=${row.customer_id}&opportunity=${row.id}`}
                      className={telephonyOn ? "ui-btn-secondary" : "ui-btn-primary"}
                      data-testid={`follow-up-workspace-${row.id}`}
                    >
                      {t("followUps.openWorkspace")}
                    </Link>
                  )}
                  <Button variant="secondary" disabled={busy} onClick={() => done.mutate(row.id)}>
                    {t("followUps.done")}
                  </Button>
                  <Button
                    variant="secondary"
                    disabled={busy}
                    onClick={() =>
                      setEditing({
                        id: row.id,
                        due: row.follow_up_due_at ? toBusinessInput(row.follow_up_due_at) : "",
                      })
                    }
                  >
                    {t("followUps.reschedule")}
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {followUps.data && (
        <Pagination
          page={page}
          pageSize={WORK_PAGE_SIZE}
          count={followUps.data.count}
          onPage={setPage}
        />
      )}
      <div className="mt-3 space-y-2">
        <ErrorAlert error={followUps.error} />
        <ErrorAlert error={done.error} />
        <ErrorAlert error={reschedule.error} />
        <ErrorAlert error={dial.error} />
      </div>
    </Card>
  );
}
