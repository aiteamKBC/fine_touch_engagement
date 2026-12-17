/**
 * Preview dialling and the agent's own quality evaluations.
 *
 * Preview dialling: the server chooses the next record (a callback this agent holds, the oldest
 * open callback, then the most overdue follow-up) and shows it with the number's recent calls.
 * The agent decides: call now, or skip. Nothing is dialled until the agent presses Call, and the
 * server takes the number from the record, never from the browser.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Card, EmptyState, ErrorAlert, Spinner } from "../../components/ui";
import {
  type Call,
  callbackAction,
  CALLBACKS_QUERY_KEY,
  type Preview,
  previewNext,
} from "../../features/calls/api";
import {
  ButtonSpinner,
  PhoneNumber,
  SimulatedBadge,
  useLang,
} from "../../features/calls/components";
import { SubmittedEvaluation } from "../../features/operations/CallReviewPanels";
import { listOwnEvaluations } from "../../features/operations/api";
import { formatDateTime } from "../../lib/format";
import { usePreviewDial } from "./WorkQueues";

interface Skipped {
  callbacks: string[];
  follow_ups: string[];
}

export function PreviewDialer({
  canDial,
  onPlaced,
}: {
  canDial: boolean;
  onPlaced: (call: Call) => unknown;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const [skipped, setSkipped] = useState<Skipped>({ callbacks: [], follow_ups: [] });
  const [preview, setPreview] = useState<Preview | null>(null);
  const refreshCallbacks = () => queryClient.invalidateQueries({ queryKey: CALLBACKS_QUERY_KEY });

  const next = useMutation({
    mutationFn: (skip: Skipped) => previewNext(skip),
    onSuccess: setPreview,
    onSettled: refreshCallbacks,
  });
  const skip = useMutation({
    mutationFn: async (current: Preview) => {
      const updated: Skipped = {
        callbacks: [...skipped.callbacks],
        follow_ups: [...skipped.follow_ups],
      };
      if (current.callback) {
        updated.callbacks.push(current.callback.id);
        // Skipping hands the callback back to colleagues before the next one is chosen.
        await callbackAction(current.callback.id, "release");
      }
      if (current.follow_up) updated.follow_ups.push(current.follow_up.id);
      setSkipped(updated);
      return previewNext(updated);
    },
    onSuccess: setPreview,
    onSettled: refreshCallbacks,
  });
  const dial = usePreviewDial((call) => {
    setPreview(null);
    return onPlaced(call);
  });
  const busy = next.isPending || skip.isPending || dial.isPending;
  const target = preview?.callback
    ? { callback_id: preview.callback.id }
    : preview?.follow_up
      ? { follow_up_id: preview.follow_up.id }
      : null;

  return (
    <Card title={t("preview.title")}>
      <div className="space-y-3 text-sm" data-testid="preview-dialer">
        <p className="ui-hint">{t("preview.help")}</p>
        {!preview || target === null ? (
          <>
            {preview && <p data-testid="preview-empty">{t("preview.empty")}</p>}
            <Button variant="secondary" disabled={busy} onClick={() => next.mutate(skipped)}>
              {next.isPending && <ButtonSpinner />}
              {t("preview.next")}
            </Button>
          </>
        ) : (
          <div
            className="space-y-2 rounded-control border border-line p-3"
            data-testid="preview-card"
          >
            <p className="ui-label">
              {preview.callback ? t("preview.kindCallback") : t("preview.kindFollowUp")}
            </p>
            {preview.callback && (
              <>
                <span className="flex flex-wrap items-center gap-2">
                  <PhoneNumber value={preview.callback.number} />
                  {preview.callback.simulated && <SimulatedBadge />}
                </span>
                <p className="ui-hint">
                  {t("callbacks.summary", {
                    missed: preview.callback.missed_count,
                    attempts: preview.callback.attempt_count,
                    time: formatDateTime(preview.callback.created_at, lang),
                  })}
                </p>
              </>
            )}
            {preview.follow_up && (
              <>
                <p className="font-medium" dir="auto">
                  {preview.follow_up.contact_name || "—"}
                </p>
                <span className="flex flex-wrap items-center gap-2">
                  <PhoneNumber value={preview.follow_up.contact_number} />
                  {preview.follow_up.simulated && <SimulatedBadge />}
                </span>
                {preview.follow_up.interest_summary && (
                  <p dir="auto">{preview.follow_up.interest_summary}</p>
                )}
                {preview.follow_up.follow_up_due_at && (
                  <p className="ui-hint">
                    {t("followUps.due", {
                      time: formatDateTime(preview.follow_up.follow_up_due_at, lang),
                    })}
                  </p>
                )}
              </>
            )}
            <div>
              <p className="ui-label mt-2">{t("preview.history")}</p>
              {preview.history.length === 0 ? (
                <p className="ui-hint">{t("preview.noHistory")}</p>
              ) : (
                <ul className="ui-hint" data-testid="preview-history">
                  {preview.history.map((call) => (
                    <li key={call.id}>
                      {formatDateTime(call.started_at, lang)} ·{" "}
                      {t(`calls.direction.${call.direction}`)} · {t(`calls.status.${call.status}`)}
                      {call.agent ? ` · ${call.agent}` : ""}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="flex flex-wrap gap-2 pt-1">
              <Button
                disabled={busy || !canDial}
                aria-busy={dial.isPending}
                onClick={() => dial.mutate(target)}
              >
                {dial.isPending ? <ButtonSpinner /> : <Phone aria-hidden className="size-4" />}
                {t("preview.call")}
              </Button>
              <Button variant="secondary" disabled={busy} onClick={() => skip.mutate(preview)}>
                {skip.isPending && <ButtonSpinner />}
                {t("preview.skip")}
              </Button>
            </div>
          </div>
        )}
        <ErrorAlert error={next.error ?? skip.error ?? dial.error} />
      </div>
    </Card>
  );
}

/** The agent's own submitted quality evaluations (read-only). */
export function MyEvaluationsPanel() {
  const { t } = useTranslation();
  const lang = useLang();
  const evaluations = useQuery({ queryKey: ["quality", "own"], queryFn: listOwnEvaluations });
  const rows = evaluations.data?.evaluations ?? [];
  return (
    <Card title={t("quality.myTitle")}>
      <ErrorAlert error={evaluations.error} />
      {evaluations.isPending ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <EmptyState>{t("quality.myNone")}</EmptyState>
      ) : (
        <div className="space-y-3">
          {rows.map((evaluation) => (
            <SubmittedEvaluation key={evaluation.id} evaluation={evaluation} lang={lang} />
          ))}
        </div>
      )}
    </Card>
  );
}
