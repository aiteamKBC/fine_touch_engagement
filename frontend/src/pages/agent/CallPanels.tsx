/**
 * Panels around the agent's current call: in-call keypad (tones), transfer to a colleague,
 * caller identification and the call's event timeline. The server validates every request; the
 * panels only offer what the current state allows.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightLeft, UserRound } from "lucide-react";
import { type KeyboardEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Badge, Button, ErrorAlert, Spinner } from "../../components/ui";
import {
  type ActiveCall,
  finishTransfer,
  getOwnCall,
  identifyCaller,
  listTransferTargets,
  sendDtmf,
  startTransfer,
  type TransferMode,
  WORKSPACE_QUERY_KEY,
} from "../../features/calls/api";
import { ButtonSpinner, CallTimeline, PresenceBadge } from "../../features/calls/components";
import { PERM } from "../../features/crm/components";
import { RecordLink } from "../../features/crm/drill";
import { ORDER_PERM, useHasAny } from "../../features/orders/components";
import { unrecognised } from "../../lib/labels";

const TONE_KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"] as const;

/** In-call keypad: each key sends one tone; keys typed while the keypad has focus do the same. */
export function Keypad({ call }: { call: ActiveCall }) {
  const { t } = useTranslation();
  const [sent, setSent] = useState("");
  // Tones go one at a time, in order; a burst of presses is queued, never reordered.
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const tone = useMutation({
    mutationFn: (digit: string) => {
      const next = queue.current.then(() => sendDtmf(call.id, digit));
      queue.current = next.catch(() => undefined);
      return next;
    },
    onSuccess: (_data, digit) => setSent((value) => (value + digit).slice(-24)),
  });
  const allowed = call.status === "in_progress" && !call.on_hold && call.leg !== "consult";
  const press = (digit: string) => allowed && tone.mutate(digit);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if ((TONE_KEYS as readonly string[]).includes(event.key)) {
      event.preventDefault();
      press(event.key);
    }
  };

  return (
    <div data-keypad className="space-y-2" onKeyDown={onKeyDown}>
      <p className="ui-label">{t("keypad.title")}</p>
      <output
        dir="ltr"
        aria-live="polite"
        className="block min-h-6 rounded-control bg-surface-2/60 px-3 py-1 text-center font-medium tabular-nums tracking-widest"
      >
        {sent || " "}
      </output>
      <div dir="ltr" className="grid grid-cols-3 gap-2">
        {TONE_KEYS.map((key) => (
          <button
            key={key}
            type="button"
            disabled={!allowed}
            onClick={() => press(key)}
            className="ui-btn-secondary text-base tabular-nums"
            aria-label={t("keypad.key", { key })}
          >
            {key}
          </button>
        ))}
      </div>
      {!allowed && <p className="ui-hint">{t("keypad.unavailable")}</p>}
      <ErrorAlert error={tone.error} />
    </div>
  );
}

export function TransferPanel({ call }: { call: ActiveCall }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const targets = useQuery({
    queryKey: ["calls", "transfer-targets"],
    queryFn: listTransferTargets,
    refetchInterval: 5000,
  });
  const [target, setTarget] = useState("");
  const [mode, setMode] = useState<TransferMode>("attended");
  const inFlight = useRef(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: WORKSPACE_QUERY_KEY });
  const start = useMutation({
    mutationFn: () => startTransfer(call.id, target, mode),
    onSettled: () => {
      inFlight.current = false;
      void refresh();
    },
  });
  const step = useMutation({
    mutationFn: (name: "complete" | "cancel") => finishTransfer(call.id, name),
    onSettled: () => {
      inFlight.current = false;
      void refresh();
    },
  });
  const once = (run: () => void) => {
    if (inFlight.current) return;
    inFlight.current = true;
    run();
  };

  const transfer = call.transfer;
  if (transfer) {
    const ready = transfer.leg === "consult" && transfer.status === "in_progress";
    return (
      <div className="space-y-3" data-testid="transfer-in-progress">
        <Alert tone="info">
          {t(`transfer.progress.${transfer.leg}`, {
            name: transfer.target?.full_name ?? "—",
            status: t(`calls.status.${transfer.status}`),
          })}
        </Alert>
        {transfer.leg === "consult" && (
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={!ready || step.isPending}
              onClick={() => once(() => step.mutate("complete"))}
            >
              {step.isPending && step.variables === "complete" && <ButtonSpinner />}
              {t("transfer.complete")}
            </Button>
            <Button
              variant="secondary"
              disabled={step.isPending}
              onClick={() => once(() => step.mutate("cancel"))}
            >
              {t("transfer.cancel")}
            </Button>
          </div>
        )}
        {!ready && transfer.leg === "consult" && (
          <p className="ui-hint">{t("transfer.waitForAnswer")}</p>
        )}
        <ErrorAlert error={step.error} />
      </div>
    );
  }

  const allowed = call.status === "in_progress" && call.leg !== "consult";
  const rows = targets.data?.targets ?? [];
  return (
    <div className="space-y-3">
      <p className="ui-label">{t("transfer.title")}</p>
      {targets.isPending ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <p className="ui-hint">{t("transfer.noColleagues")}</p>
      ) : (
        <fieldset className="space-y-2">
          <legend className="sr-only">{t("transfer.target")}</legend>
          {rows.map((row) => (
            <label
              key={row.id}
              className={`flex items-center justify-between gap-2 rounded-control border px-3 py-2 text-sm ${
                row.available ? "border-line-strong" : "border-line opacity-70"
              }`}
            >
              <span className="flex items-center gap-2">
                <input
                  type="radio"
                  name="transfer-target"
                  value={row.id}
                  disabled={!row.available || !allowed}
                  checked={target === row.id}
                  onChange={() => setTarget(row.id)}
                />
                <UserRound aria-hidden className="size-4 text-walnut" />
                {row.full_name}
              </span>
              <PresenceBadge state={row.state} />
            </label>
          ))}
        </fieldset>
      )}
      <div
        role="radiogroup"
        aria-label={t("transfer.mode")}
        className="flex flex-wrap gap-4 text-sm"
      >
        {(["attended", "blind"] as const).map((value) => (
          <label key={value} className="flex items-center gap-2">
            <input
              type="radio"
              name="transfer-mode"
              checked={mode === value}
              onChange={() => setMode(value)}
            />
            <span>
              {t(`transfer.modes.${value}`)}
              <span className="ui-hint block">{t(`transfer.modeHelp.${value}`)}</span>
            </span>
          </label>
        ))}
      </div>
      <Button
        variant="secondary"
        disabled={!allowed || !target || start.isPending}
        aria-busy={start.isPending}
        onClick={() => once(() => start.mutate())}
      >
        {start.isPending ? <ButtonSpinner /> : <ArrowRightLeft aria-hidden className="size-4" />}
        {t("transfer.start")}
      </Button>
      <ErrorAlert error={start.error} />
      <ErrorAlert error={targets.error} />
    </div>
  );
}

export function CallerPanel({ callId }: { callId: string }) {
  const { t } = useTranslation();
  const has = useHasAny();
  const caller = useQuery({
    queryKey: ["calls", "caller", callId],
    queryFn: () => identifyCaller(callId),
    staleTime: 60_000,
  });
  if (caller.isPending) return <Spinner />;
  if (!caller.data) return <ErrorAlert error={caller.error} />;
  const { state, customer } = caller.data;
  return (
    <div className="space-y-1 text-sm" data-testid="caller-panel">
      <p className="ui-label">{t("caller.title")}</p>
      {customer ? (
        <>
          <p className="text-base font-semibold text-fg">{customer.display_name || "—"}</p>
          <p className="flex flex-wrap gap-2">
            <Badge tone="sky">
              {t(`caller.stage.${customer.lifecycle_stage}`, {
                defaultValue: unrecognised(t, customer.lifecycle_stage),
              })}
            </Badge>
            {customer.preferred_language && (
              <Badge>{t(`outcome.languages.${customer.preferred_language}`)}</Badge>
            )}
          </p>
          <p className="ui-hint">{t("caller.matchNote")}</p>
          {customer.customer_id && (
            // Only a reliably identified, active customer is linked (B044 D4). The profile opens
            // in the side panel and the sales workspace in a new tab, so the live call stays here.
            <p className="flex flex-wrap gap-2 pt-1">
              {has([PERM.customers]) && (
                <RecordLink
                  to={{ kind: "customer", id: customer.customer_id }}
                  className="ui-btn-secondary"
                  testId="caller-open-customer"
                >
                  {t("caller.openCustomer")}
                </RecordLink>
              )}
              {has([ORDER_PERM.manage]) && (
                <a
                  href={`/crm/workspace?customer=${encodeURIComponent(customer.customer_id)}&channel=phone&direction=inbound`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="ui-btn-secondary"
                  data-testid="caller-open-workspace"
                >
                  {t("caller.openWorkspace")}
                </a>
              )}
            </p>
          )}
        </>
      ) : (
        <p className="text-fg-muted">{t(`caller.state.${state}`)}</p>
      )}
    </div>
  );
}

export function LiveTimeline({ callId, version }: { callId: string; version: string }) {
  const { t } = useTranslation();
  // `version` changes whenever the workspace reports a change to this call: reload then.
  const detail = useQuery({
    queryKey: ["calls", "detail", "own", callId, version],
    queryFn: () => getOwnCall(callId),
  });
  if (detail.isPending) return <Spinner />;
  if (!detail.data) return <ErrorAlert error={detail.error} />;
  return (
    <div className="space-y-2">
      <p className="ui-label">{t("history.timeline")}</p>
      <CallTimeline events={detail.data.events} />
    </div>
  );
}
