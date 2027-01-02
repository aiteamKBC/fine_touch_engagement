/**
 * Call outcome (disposition) and after-call work.
 *
 * Keyboard shortcuts (shown on the options):
 * - after the call:          6 = Interested / Save as Lead, 4 = Close without saving
 * - during a connected call: Alt+6 and Alt+4 (plain digits stay free for the keypad)
 * A shortcut only selects the outcome and moves focus to the next step; saving always needs an
 * explicit Enter or click. Shortcuts are ignored while typing in any field, in the dial pad or
 * in the in-call keypad, so they never interfere with typing, keypad tones or navigation.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { ORDER_PERM, useHasAny } from "../../features/orders/components";
import { Alert, Button, Card, ErrorAlert, fieldErrors, Spinner } from "../../components/ui";
import {
  CALLBACKS_QUERY_KEY,
  finishWrapUp,
  FOLLOW_UPS_QUERY_KEY,
  formatDuration,
  getOutcome,
  type Outcome,
  type OutcomeInput,
  OUTCOMES,
  recordOutcome,
  SAVES_CALLER,
  WORKSPACE_QUERY_KEY,
  type Workspace,
} from "../../features/calls/api";
import { ButtonSpinner, useLang, useNow } from "../../features/calls/components";
import { businessNowInput, formatDateTime, fromBusinessInput } from "../../lib/format";
import { RecordLink } from "../../features/crm/drill";

export const SHORTCUTS: Partial<Record<Outcome, string>> = {
  interested: "6",
  closed_without_saving: "4",
};

/** Whether a key press belongs to typing or to a keypad, never to an outcome shortcut. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.closest("[data-dialpad], [data-keypad]")) return true;
  const tag = target.tagName;
  return (
    target.isContentEditable ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    (tag === "INPUT" &&
      !["checkbox", "radio", "button", "submit"].includes((target as HTMLInputElement).type))
  );
}

/** The outcome a key press selects, or null. `duringCall` requires Alt. */
export function shortcutOutcome(
  event: Pick<KeyboardEvent, "key" | "code" | "altKey" | "ctrlKey" | "metaKey" | "shiftKey">,
  duringCall: boolean,
): Outcome | null {
  if (event.ctrlKey || event.metaKey || event.shiftKey) return null;
  if (event.altKey !== duringCall) return null;
  // `code` keeps Alt+digit working on layouts where Alt changes the character.
  const digit = /^(Digit|Numpad)([0-9])$/.exec(event.code)?.[2] ?? event.key;
  const match = Object.entries(SHORTCUTS).find(([, key]) => key === digit);
  return (match?.[0] as Outcome | undefined) ?? null;
}

const LANGUAGE_CHOICES = ["", "ar", "en"] as const;

export function OutcomePanel({
  callId,
  duringCall,
  onRecorded,
}: {
  callId: string;
  duringCall: boolean;
  onRecorded?: () => void;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const existing = useQuery({
    queryKey: ["calls", "outcome", callId],
    queryFn: () => getOutcome(callId),
  });
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [fullName, setFullName] = useState("");
  const [language, setLanguage] = useState<(typeof LANGUAGE_CHOICES)[number]>("");
  const [interest, setInterest] = useState("");
  const [followUp, setFollowUp] = useState("");
  const [note, setNote] = useState("");
  const nameField = useRef<HTMLInputElement>(null);
  const saveButton = useRef<HTMLButtonElement>(null);
  const inFlight = useRef(false);

  const save = useMutation({
    mutationFn: (input: OutcomeInput) => recordOutcome(callId, input),
    onSuccess: (data) => {
      queryClient.setQueryData(["calls", "outcome", callId], data);
      void queryClient.invalidateQueries({ queryKey: WORKSPACE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FOLLOW_UPS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: CALLBACKS_QUERY_KEY });
      onRecorded?.();
    },
    onSettled: () => {
      inFlight.current = false;
    },
  });
  const recorded = existing.data?.outcome ?? null;
  const canSell = useHasAny()([ORDER_PERM.manage]);

  const choose = (value: Outcome) => {
    setOutcome(value);
    save.reset();
  };

  useEffect(() => {
    if (recorded) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat || isTypingTarget(event.target)) return;
      const value = shortcutOutcome(event, duringCall);
      if (!value) return;
      event.preventDefault();
      setOutcome(value);
      save.reset();
      // Next step: details for a lead, confirmation otherwise.
      window.setTimeout(() => {
        if (SAVES_CALLER.includes(value)) nameField.current?.focus();
        else saveButton.current?.focus();
      });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [duringCall, recorded, save]);

  if (existing.isPending) return <Spinner />;
  if (recorded) {
    return (
      <div data-testid="outcome-recorded" className="flex items-start gap-3">
        <CheckCircle2 aria-hidden className="mt-0.5 size-5 text-success" />
        <div className="text-sm">
          <p className="font-medium text-fg">
            {t("outcome.recorded", { outcome: t(`outcome.options.${recorded.outcome}`) })}
          </p>
          <p className="ui-hint">{formatDateTime(recorded.recorded_at, lang)}</p>
          {recorded.registration && (
            <p className="ui-hint">{t(`outcome.registration.${recorded.registration}`)}</p>
          )}
          {recorded.customer_id && (
            // Carry the identified customer forward: no second search (B044 D4).
            <p className="mt-2 flex flex-wrap gap-2">
              {canSell && (
                <Link
                  to={`/crm/workspace?customer=${recorded.customer_id}${
                    recorded.opportunity_id ? `&opportunity=${recorded.opportunity_id}` : ""
                  }&channel=phone`}
                  className="ui-btn-primary"
                  data-testid="outcome-open-workspace"
                >
                  {t("outcome.continueInWorkspace")}
                </Link>
              )}
              <RecordLink
                to={{ kind: "customer", id: recorded.customer_id }}
                className="ui-btn-secondary"
                testId="outcome-open-customer"
              >
                {t("outcome.openCustomer")}
              </RecordLink>
            </p>
          )}
        </div>
      </div>
    );
  }

  const saves = outcome !== null && SAVES_CALLER.includes(outcome);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!outcome || inFlight.current || save.isPending) return;
    inFlight.current = true;
    const input: OutcomeInput = { outcome, note: note.trim() };
    if (saves) {
      input.full_name = fullName.trim();
      input.preferred_language = language;
      input.interest_summary = interest.trim();
      // Cairo time whatever the computer's time zone (business time, B010).
      input.follow_up_due_at = fromBusinessInput(followUp);
    }
    save.mutate(input);
  };
  const errors = (name: string) => fieldErrors(save.error, name);
  const modifier = duringCall ? "Alt+" : "";

  return (
    <form onSubmit={submit} className="space-y-4" data-testid="outcome-form">
      <fieldset>
        <legend className="ui-label mb-2">{t("outcome.choose")}</legend>
        <div role="radiogroup" className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {OUTCOMES.map((value) => {
            const key = SHORTCUTS[value];
            const selected = outcome === value;
            return (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={selected}
                aria-keyshortcuts={key ? `${modifier}${key}` : undefined}
                onClick={() => choose(value)}
                className={`flex items-center justify-between gap-2 rounded-control border px-3 py-2.5 text-start text-sm font-medium transition-colors focus-visible:outline-walnut ${
                  selected
                    ? "border-walnut bg-walnut text-on-primary shadow-control"
                    : "border-line-strong bg-surface text-fg hover:bg-surface-2/60"
                }`}
              >
                <span>{t(`outcome.options.${value}`)}</span>
                {key && (
                  <kbd
                    dir="ltr"
                    className={`rounded border px-1.5 text-xs ${
                      selected ? "border-on-primary/50" : "border-line-strong text-fg-muted"
                    }`}
                  >
                    {modifier}
                    {key}
                  </kbd>
                )}
              </button>
            );
          })}
        </div>
        <p className="ui-hint mt-2">
          {duringCall ? t("outcome.shortcutsDuringCall") : t("outcome.shortcuts")}
        </p>
      </fieldset>

      {saves && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block space-y-1.5">
            <span className="ui-label">{t("outcome.fullName")}</span>
            <input
              ref={nameField}
              className="ui-input w-full"
              maxLength={200}
              value={fullName}
              autoComplete="off"
              onChange={(event) => setFullName(event.target.value)}
            />
            {errors("full_name")?.map((m) => (
              <span key={m} className="ui-error block">
                {m}
              </span>
            ))}
          </label>
          <label className="block space-y-1.5">
            <span className="ui-label">{t("outcome.language")}</span>
            <select
              className="ui-select w-full"
              value={language}
              onChange={(event) =>
                setLanguage(event.target.value as (typeof LANGUAGE_CHOICES)[number])
              }
            >
              {LANGUAGE_CHOICES.map((value) => (
                <option key={value} value={value}>
                  {t(`outcome.languages.${value || "none"}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1.5 sm:col-span-2">
            <span className="ui-label">{t("outcome.interest")}</span>
            <input
              className="ui-input w-full"
              maxLength={500}
              value={interest}
              onChange={(event) => setInterest(event.target.value)}
            />
          </label>
          <label className="block space-y-1.5 sm:col-span-2">
            <span className="ui-label">{t("outcome.followUpDue")}</span>
            <input
              type="datetime-local"
              className="ui-input w-full"
              min={businessNowInput()}
              value={followUp}
              onChange={(event) => setFollowUp(event.target.value)}
            />
            {errors("follow_up_due_at")?.map((m) => (
              <span key={m} className="ui-error block">
                {t(`errors.${m}`, { defaultValue: m })}
              </span>
            ))}
          </label>
        </div>
      )}

      <label className="block space-y-1.5">
        <span className="ui-label">{t("outcome.note")}</span>
        <textarea
          className="ui-input min-h-20 w-full"
          maxLength={2000}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      {outcome === "closed_without_saving" && <p className="ui-hint">{t("outcome.closeHelp")}</p>}
      <ErrorAlert error={save.error} />
      <Button
        ref={saveButton}
        type="submit"
        className="w-full"
        disabled={!outcome || save.isPending}
        aria-busy={save.isPending}
      >
        {save.isPending && <ButtonSpinner />}
        {t("outcome.save")}
      </Button>
    </form>
  );
}

/** After-call work: countdown and "Ready". */
export function WrapUpBar({ data }: { data: Workspace }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const now = useNow();
  const ready = useMutation({
    mutationFn: finishWrapUp,
    onSettled: () => queryClient.invalidateQueries({ queryKey: WORKSPACE_QUERY_KEY }),
  });
  const until = data.presence.wrap_up_until;
  if (data.presence.state !== "wrap_up" || !until) return null;
  // Seconds left on the server's clock (offset = server minus browser).
  const serverNow = now + (data.clock_offset_ms ?? 0);
  const remaining = Math.max(0, Math.ceil((new Date(until).getTime() - serverNow) / 1000));
  return (
    <Alert tone="info">
      <div data-testid="wrap-up" className="flex flex-wrap items-center justify-between gap-3">
        <span className="flex items-center gap-2">
          <Clock aria-hidden className="size-4" />
          {t("wrapUp.active", { time: formatDuration(remaining) })}
        </span>
        <Button
          variant="secondary"
          disabled={ready.isPending}
          aria-busy={ready.isPending}
          onClick={() => ready.mutate()}
        >
          {ready.isPending && <ButtonSpinner />}
          {t("wrapUp.ready")}
        </Button>
      </div>
      <ErrorAlert error={ready.error} />
    </Alert>
  );
}

export function OutcomeCard({
  callId,
  duringCall,
  onDismiss,
}: {
  callId: string;
  duringCall: boolean;
  onDismiss?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Card
      title={t("outcome.title")}
      actions={
        onDismiss ? (
          <button type="button" className="ui-link text-sm" onClick={onDismiss}>
            {t("outcome.hide")}
          </button>
        ) : undefined
      }
    >
      <OutcomePanel callId={callId} duringCall={duringCall} />
    </Card>
  );
}
