/**
 * Operations review of one call: the recorded outcome, its recordings (restricted, audited
 * playback and download, transcripts and summaries) and quality evaluations. Each panel shows
 * only what the server returns; capture, storage and processing states are shown as they are
 * configured, never assumed.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Badge, Button, Card, ErrorAlert, Spinner } from "../../components/ui";
import { PERM, useCan } from "../crm/components";
import { RecordLink } from "../crm/drill";
import { useSession } from "../auth/api";
import { formatDuration, type OperationsCallDetail } from "../calls/api";
import { ButtonSpinner, useLang } from "../calls/components";
import { formatDateTime } from "../../lib/format";
import {
  type ConversationSummary,
  type Evaluation,
  type ProcessingJob,
  type Recording,
  type Segment,
  fetchScorecard,
  listCallRecordings,
  listEvaluations,
  recordingAudioUrl,
  recordingDownloadUrl,
  requestProcessing,
  saveEvaluation,
  summaryOf,
  transcriptOf,
} from "./api";
import { unrecognised } from "../../lib/labels";

export const PLAY_RECORDINGS = "recordings.play_recording";
const MANAGE_PROCESSING = "recordings.manage_processing";
const EVALUATE_CALLS = "quality.evaluate_calls";
const PROCESSING_LANGUAGES = ["ar-EG", "en", "auto"] as const;
type ProcessingLanguage = (typeof PROCESSING_LANGUAGES)[number];

export function CallReviewPanels({ call }: { call: OperationsCallDetail }) {
  return (
    <>
      <OutcomeSummary call={call} />
      <RecordingsPanel callId={call.id} />
      <QualityPanel call={call} />
    </>
  );
}

function OutcomeSummary({ call }: { call: OperationsCallDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const can = useCan();
  const outcome = call.outcome;
  return (
    <Card title={t("outcome.title")}>
      {outcome ? (
        <dl className="ui-dl">
          <div>
            <dt>{t("outcome.choose")}</dt>
            <dd>{t(`outcome.options.${outcome.outcome}`)}</dd>
          </div>
          <div>
            <dt>{t("outcome.recordedAt")}</dt>
            <dd>{formatDateTime(outcome.recorded_at, lang)}</dd>
          </div>
          {outcome.registration && (
            <div>
              <dt>{t("outcome.registrationLabel")}</dt>
              <dd>{t(`outcome.registration.${outcome.registration}`)}</dd>
            </div>
          )}
          {outcome.note && (
            <div>
              <dt>{t("outcome.note")}</dt>
              <dd className="whitespace-pre-wrap">{outcome.note}</dd>
            </div>
          )}
          {outcome.customer_id && can(PERM.customers) && (
            <div>
              <dt>{t("crm.columns.customer")}</dt>
              <dd>
                <RecordLink
                  to={{ kind: "customer", id: outcome.customer_id }}
                  testId="call-customer"
                >
                  {t("outcome.openCustomer")}
                </RecordLink>
              </dd>
            </div>
          )}
          {outcome.opportunity_id && can(PERM.quotes) && (
            <div>
              <dt>{t("outcome.opportunity")}</dt>
              <dd>
                <RecordLink
                  to={{ kind: "opportunity", id: outcome.opportunity_id }}
                  testId="call-opportunity"
                >
                  {t("outcome.openOpportunity")}
                </RecordLink>
              </dd>
            </div>
          )}
        </dl>
      ) : (
        <p className="ui-hint">{t("outcome.none")}</p>
      )}
    </Card>
  );
}

function RecordingsPanel({ callId }: { callId: string }) {
  const { t } = useTranslation();
  const recordings = useQuery({
    queryKey: ["calls", "recordings", callId],
    queryFn: () => listCallRecordings(callId),
  });

  return (
    <Card title={t("recordings.title")}>
      {recordings.isPending ? (
        <Spinner />
      ) : !recordings.data ? (
        <ErrorAlert error={recordings.error} />
      ) : (
        <div className="space-y-3">
          {recordings.data.capture.policy === "off" && (
            <Alert tone="info">{t("recordings.captureOff")}</Alert>
          )}
          {recordings.data.recordings.length === 0 ? (
            <p className="ui-hint">{t("recordings.none")}</p>
          ) : (
            <ul className="space-y-3">
              {recordings.data.recordings.map((recording) => (
                <RecordingItem
                  key={recording.id}
                  recording={recording}
                  processing={recordings.data.capture}
                  invalidateKey={["calls", "recordings", callId]}
                />
              ))}
            </ul>
          )}
          {!recordings.data.capture.transcription && (
            <p className="ui-hint">{t("recordings.processingOff")}</p>
          )}
        </div>
      )}
    </Card>
  );
}

/** One recording: status, restricted playback and download, processing and its results. */
export function RecordingItem({
  recording,
  processing,
  invalidateKey,
}: {
  recording: Recording;
  processing: { transcription: boolean; summary: boolean };
  invalidateKey: readonly unknown[];
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const permissions = useSession().data?.user?.permissions ?? [];
  const canPlay = permissions.includes(PLAY_RECORDINGS);
  const canProcess = permissions.includes(MANAGE_PROCESSING);
  const [playing, setPlaying] = useState(false);
  const [language, setLanguage] = useState<ProcessingLanguage>("ar-EG");
  const process = useMutation({
    mutationFn: (kind: "transcription" | "summary") =>
      requestProcessing(recording.id, kind, language),
    onSettled: () => queryClient.invalidateQueries({ queryKey: invalidateKey }),
  });
  const available = recording.status === "available";
  const latest = (kind: ProcessingJob["kind"]) =>
    recording.jobs.filter((job) => job.kind === kind && job.status === "succeeded").at(-1);
  const transcript = latest("transcription");
  const summary = latest("summary");

  return (
    <li className="rounded-control border border-line p-3 text-sm" data-testid="recording">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={available ? "green" : "amber"}>
          {t(`recordings.status.${recording.status}`)}
        </Badge>
        {recording.simulated && <Badge tone="neutral">{t("calls.simulated")}</Badge>}
        <span className="text-fg-muted">{formatDateTime(recording.announced_at, lang)}</span>
        {recording.duration_seconds !== null && (
          <span className="text-fg-muted tabular-nums">
            {formatDuration(recording.duration_seconds)}
          </span>
        )}
      </div>
      {recording.status === "failed" && recording.error_code && (
        <p className="ui-hint mt-1">{t("recordings.failedHelp")}</p>
      )}
      {available && canPlay && (
        <div className="mt-2 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            {playing ? (
              <audio
                controls
                autoPlay
                preload="none"
                src={recordingAudioUrl(recording.id)}
                className="w-full"
              />
            ) : (
              <Button variant="secondary" onClick={() => setPlaying(true)}>
                {t("recordings.play")}
              </Button>
            )}
            <a className="ui-btn-secondary" href={recordingDownloadUrl(recording.id)} download>
              {t("recordings.download")}
            </a>
          </div>
          <p className="ui-hint">{t("recordings.audited")}</p>
        </div>
      )}
      {recording.jobs.length > 0 && (
        <ul className="ui-hint mt-2">
          {recording.jobs.map((job) => (
            <li key={job.id}>
              {t(`recordings.jobs.${job.kind}`)} ({t(`recordings.languages.${job.language}`)}
              ):{" "}
              {t(`recordings.jobStatus.${job.status}`, {
                defaultValue: unrecognised(t, job.status),
              })}
            </li>
          ))}
        </ul>
      )}
      {/* Switched-off processing is not offered (no disabled buttons advertising it). */}
      {available && canProcess && (processing.transcription || processing.summary) && (
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <label className="space-y-1">
            <span className="ui-label">{t("recordings.language")}</span>
            <select
              className="ui-select"
              value={language}
              onChange={(event) => setLanguage(event.target.value as ProcessingLanguage)}
            >
              {PROCESSING_LANGUAGES.map((code) => (
                <option key={code} value={code}>
                  {t(`recordings.languages.${code}`)}
                </option>
              ))}
            </select>
          </label>
          {(["transcription", "summary"] as const)
            .filter((kind) => processing[kind])
            .map((kind) => (
              <Button
                key={kind}
                variant="secondary"
                disabled={process.isPending || (kind === "summary" && transcript === undefined)}
                onClick={() => process.mutate(kind)}
              >
                {process.isPending && process.variables === kind && <ButtonSpinner />}
                {t(`recordings.request.${kind}`)}
              </Button>
            ))}
        </div>
      )}
      <ErrorAlert error={process.error} />
      {transcript && <TranscriptView segments={transcriptOf(transcript)} />}
      {summary && <SummaryView summary={summaryOf(summary)} />}
    </li>
  );
}

export function TranscriptView({ segments }: { segments: Segment[] | null }) {
  const { t } = useTranslation();
  if (segments === null) return <p className="ui-hint mt-2">{t("recordings.resultInvalid")}</p>;
  return (
    <details className="mt-3" data-testid="transcript">
      <summary className="ui-label cursor-pointer">{t("recordings.transcript")}</summary>
      {segments.length === 0 ? (
        <p className="ui-hint mt-1">{t("recordings.transcriptEmpty")}</p>
      ) : (
        <ol className="mt-2 max-h-80 space-y-1.5 overflow-y-auto">
          {segments.map((segment, index) => (
            <li key={index} className="flex gap-2">
              <span className="w-12 shrink-0 text-fg-muted tabular-nums" dir="ltr">
                {formatDuration(Math.floor(segment.start))}
              </span>
              <span className="w-20 shrink-0 font-medium">
                {t(`recordings.speakers.${segment.speaker || "unknown"}`)}
              </span>
              <span dir="auto" className="whitespace-pre-wrap">
                {segment.text}
              </span>
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}

export function SummaryView({ summary }: { summary: ConversationSummary | null }) {
  const { t } = useTranslation();
  if (summary === null) return <p className="ui-hint mt-2">{t("recordings.resultInvalid")}</p>;
  const list = (key: string, items: string[]) =>
    items.length > 0 && (
      <div>
        <dt>{t(`recordings.analysis.${key}`)}</dt>
        <dd>
          <ul className="list-disc ps-5">
            {items.map((item, index) => (
              <li key={index} dir="auto">
                {item}
              </li>
            ))}
          </ul>
        </dd>
      </div>
    );
  return (
    <div className="mt-3 space-y-2" data-testid="summary">
      <p className="ui-label">{t("recordings.summaryTitle")}</p>
      <p dir="auto" className="whitespace-pre-wrap">
        {summary.summary}
      </p>
      <dl className="ui-dl">
        {summary.customer_intent && (
          <div>
            <dt>{t("recordings.analysis.customer_intent")}</dt>
            <dd dir="auto">{summary.customer_intent}</dd>
          </div>
        )}
        {summary.sentiment && (
          <div>
            <dt>{t("recordings.analysis.sentiment")}</dt>
            <dd>{t(`recordings.sentiments.${summary.sentiment}`)}</dd>
          </div>
        )}
        {list("key_points", summary.key_points)}
        {list("follow_up_actions", summary.follow_up_actions)}
        {list("topics", summary.topics)}
      </dl>
      <p className="ui-hint">{t("recordings.aiNotice")}</p>
    </div>
  );
}

function QualityPanel({ call }: { call: OperationsCallDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const queryClient = useQueryClient();
  const user = useSession().data?.user;
  const canEvaluate = Boolean(user?.permissions.includes(EVALUATE_CALLS));
  const scorecard = useQuery({ queryKey: ["quality", "scorecard"], queryFn: fetchScorecard });
  const evaluations = useQuery({
    queryKey: ["calls", "evaluations", call.id],
    queryFn: () => listEvaluations(call.id),
  });
  const mine = evaluations.data?.evaluations.find((e) => e.evaluator?.id === user?.id);
  const evaluable =
    canEvaluate &&
    call.answered_at !== null &&
    call.ended_at !== null &&
    call.agent?.id !== user?.id;

  return (
    <Card title={t("quality.title")}>
      {evaluations.isPending || scorecard.isPending ? (
        <Spinner />
      ) : (
        <div className="space-y-4">
          <ErrorAlert error={evaluations.error ?? scorecard.error} />
          {scorecard.data && !scorecard.data.approved && (
            <Alert tone="info">
              <span data-testid="scorecard-pending">{t("quality.pendingApproval")}</span>
            </Alert>
          )}
          {(evaluations.data?.evaluations ?? [])
            .filter((e) => e.status === "submitted")
            .map((evaluation) => (
              <SubmittedEvaluation key={evaluation.id} evaluation={evaluation} lang={lang} />
            ))}
          {evaluable && scorecard.data && mine?.status !== "submitted" && (
            <EvaluationForm
              key={mine?.id ?? "new"}
              callId={call.id}
              criteria={scorecard.data.criteria}
              approved={scorecard.data.approved}
              draft={mine}
              onSaved={() =>
                queryClient.invalidateQueries({ queryKey: ["calls", "evaluations", call.id] })
              }
            />
          )}
          {!evaluable && (evaluations.data?.evaluations.length ?? 0) === 0 && (
            <p className="ui-hint">{t("quality.none")}</p>
          )}
        </div>
      )}
    </Card>
  );
}

export function SubmittedEvaluation({
  evaluation,
  lang,
}: {
  evaluation: Evaluation;
  lang: "ar" | "en";
}) {
  const { t } = useTranslation();
  return (
    <div className="rounded-control border border-line p-3 text-sm">
      <p className="font-medium text-fg">
        {t("quality.score", {
          score: evaluation.score_percent === null ? "—" : evaluation.score_percent.toFixed(1),
        })}
      </p>
      <p className="ui-hint">
        {evaluation.evaluator?.full_name ?? "—"} ·{" "}
        {evaluation.submitted_at ? formatDateTime(evaluation.submitted_at, lang) : ""}
      </p>
      <ul className="ui-hint mt-1">
        {Object.entries(evaluation.scores).map(([key, value]) => (
          <li key={key}>
            {t(`quality.criteria.${key}`)}: {value}
          </li>
        ))}
      </ul>
      {evaluation.comment && <p className="mt-1 whitespace-pre-wrap">{evaluation.comment}</p>}
    </div>
  );
}

function EvaluationForm({
  callId,
  criteria,
  approved,
  draft,
  onSaved,
}: {
  callId: string;
  criteria: { key: string; max_score: number; weight: number }[];
  approved: boolean;
  draft?: Evaluation;
  onSaved: () => unknown;
}) {
  const { t } = useTranslation();
  const [scores, setScores] = useState<Record<string, number>>(draft?.scores ?? {});
  const [comment, setComment] = useState(draft?.comment ?? "");
  const save = useMutation({
    mutationFn: (submit: boolean) => saveEvaluation(callId, { scores, comment, submit }),
    onSuccess: onSaved,
  });
  const complete = criteria.every((c) => typeof scores[c.key] === "number");
  // Unsaved scores or comment: closing the drawer asks before discarding them.
  useUnsavedChanges(
    !save.isSuccess &&
      (JSON.stringify(scores) !== JSON.stringify(draft?.scores ?? {}) ||
        comment !== (draft?.comment ?? "")),
  );

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (approved && !save.isPending) save.mutate(true);
      }}
    >
      <p className="ui-label">{t("quality.evaluate")}</p>
      {criteria.map((criterion) => (
        <label
          key={criterion.key}
          className="flex flex-wrap items-center justify-between gap-2 text-sm"
        >
          <span>
            {t(`quality.criteria.${criterion.key}`)}
            <span className="ui-hint ms-2">
              {t("quality.weight", { weight: criterion.weight })}
            </span>
          </span>
          <select
            className="ui-select"
            value={scores[criterion.key] ?? ""}
            onChange={(event) => {
              const value = event.target.value;
              save.reset();
              setScores((current) => {
                const next = { ...current };
                if (value === "") delete next[criterion.key];
                else next[criterion.key] = Number(value);
                return next;
              });
            }}
          >
            <option value="">—</option>
            {Array.from({ length: criterion.max_score + 1 }, (_, n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      ))}
      <label className="block space-y-1.5">
        <span className="ui-label">{t("quality.comment")}</span>
        <textarea
          className="ui-input min-h-20 w-full"
          maxLength={2000}
          value={comment}
          onChange={(event) => {
            save.reset();
            setComment(event.target.value);
          }}
        />
      </label>
      <ErrorAlert error={save.error} />
      {save.isSuccess && save.variables === false && (
        <p className="ui-hint" role="status">
          {t("quality.draftSaved")}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={save.isPending} onClick={() => save.mutate(false)}>
          {save.isPending && save.variables === false && <ButtonSpinner />}
          {t("quality.saveDraft")}
        </Button>
        <Button type="submit" disabled={save.isPending || !complete || !approved}>
          {save.isPending && save.variables === true && <ButtonSpinner />}
          {t("quality.submit")}
        </Button>
      </div>
      <p className="ui-hint">
        {approved ? t("quality.submitHelp") : t("quality.submitPendingApproval")}
      </p>
    </form>
  );
}
