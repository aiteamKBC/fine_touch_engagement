/**
 * Quality assurance: answered calls of the last 30 days awaiting evaluation, and the evaluations
 * already made. Scoring happens on the call's detail page. While the scorecard is awaiting the
 * owner's approval, evaluations can be drafted but not submitted, and the page says so; with no
 * calls to evaluate and no evaluations yet, it shows one notice instead of empty lists.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { RecordLink } from "../../features/crm/drill";

import {
  Alert,
  Badge,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { formatDuration } from "../../features/calls/api";
import { useLang } from "../../features/calls/components";
import {
  type QaCall,
  fetchEvaluationList,
  fetchEvaluationQueue,
  fetchScorecard,
  LIST_PAGE_SIZE,
} from "../../features/operations/api";
import { Pagination } from "../../features/crm/components";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { formatDateTime } from "../../lib/format";

function talkSeconds(call: QaCall): number | null {
  if (!call.answered_at || !call.ended_at) return null;
  return Math.max(
    0,
    Math.round((new Date(call.ended_at).getTime() - new Date(call.answered_at).getTime()) / 1000),
  );
}

export function QualityPage() {
  const { t } = useTranslation();
  const lang = useLang();
  // Kept in the address: a reload, a shared link or "back" shows the same lists and pages.
  const { values, update } = useUrlState(
    { include_test: "", status: "", queue_page: "1", page: "1" },
    (v) => ({ ...v, status: ["draft", "submitted"].includes(v.status) ? v.status : "" }),
  );
  const includeTest = values.include_test === "1";
  const status = values.status as "" | "draft" | "submitted";
  const queuePage = pageFrom(values.queue_page);
  const page = pageFrom(values.page);
  const setIncludeTest = (value: boolean) =>
    update({ include_test: value ? "1" : "", queue_page: "1", page: "1" });
  const setStatus = (value: typeof status) => update({ status: value, page: "1" });
  const scorecard = useQuery({ queryKey: ["quality", "scorecard"], queryFn: fetchScorecard });
  const queue = useQuery({
    queryKey: ["quality", "queue", includeTest, queuePage],
    queryFn: () => fetchEvaluationQueue(includeTest, queuePage),
    placeholderData: keepPreviousData,
  });
  const evaluations = useQuery({
    queryKey: ["quality", "evaluations", status, includeTest, page],
    queryFn: () => fetchEvaluationList({ status, include_test: includeTest, page }),
    placeholderData: keepPreviousData,
  });
  const pending = Boolean(scorecard.data && !scorecard.data.approved);
  const unfiltered = !includeTest && !status && queuePage === 1 && page === 1;
  // Scorecard awaiting approval and nothing to show yet: one notice instead of two empty lists.
  const nothingYet =
    pending &&
    unfiltered &&
    queue.data?.calls.length === 0 &&
    evaluations.data?.evaluations.length === 0;

  return (
    <div className="space-y-4">
      <PageHeader title={t("quality.pageTitle")} description={t("quality.pageSubtitle")} />
      {pending && (
        <Alert tone="info">
          <span data-testid="scorecard-pending">{t("quality.pendingApproval")}</span>
          {nothingYet && (
            <span className="mt-1 block" data-testid="quality-nothing-yet">
              {t("quality.nothingYet")}
            </span>
          )}
        </Alert>
      )}
      {scorecard.data && (
        <Card title={t("quality.scorecardTitle", { version: scorecard.data.version })}>
          <ul className="grid gap-1 text-sm sm:grid-cols-2">
            {scorecard.data.criteria.map((criterion) => (
              <li key={criterion.key}>
                {t(`quality.criteria.${criterion.key}`)}{" "}
                <span className="ui-hint">
                  {t("quality.criterionRule", {
                    max: criterion.max_score,
                    weight: criterion.weight,
                  })}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {!nothingYet && (
        <>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={includeTest}
              onChange={(event) => setIncludeTest(event.target.checked)}
            />
            {t("performance.includeTest")}
          </label>

          <Card title={t("quality.queueTitle")}>
            <ErrorAlert error={queue.error} />
            {queue.isPending ? (
              <Spinner />
            ) : (queue.data?.calls.length ?? 0) === 0 ? (
              <EmptyState>{t("quality.queueEmpty")}</EmptyState>
            ) : (
              <ul className="divide-y divide-line text-sm" data-testid="qa-queue">
                {queue.data?.calls.map((call) => {
                  const talk = talkSeconds(call);
                  return (
                    <li key={call.id} className="flex flex-wrap items-center gap-2 py-2">
                      <RecordLink
                        className="font-medium text-walnut underline-offset-2 hover:underline"
                        to={{ kind: "call", id: call.id, scope: "all" }}
                        testId="qa-call-open"
                      >
                        {formatDateTime(call.started_at, lang)}
                      </RecordLink>
                      <span>{call.agent?.full_name ?? "—"}</span>
                      <span className="text-fg-muted">
                        {t(`calls.direction.${call.direction}`)}
                        {talk !== null && ` · ${formatDuration(talk)}`}
                      </span>
                      {call.my_draft && <Badge tone="amber">{t("quality.draft")}</Badge>}
                      {call.simulated && <Badge tone="neutral">{t("calls.simulated")}</Badge>}
                    </li>
                  );
                })}
              </ul>
            )}
            {queue.data && (
              <Pagination
                page={queuePage}
                pageSize={LIST_PAGE_SIZE}
                count={queue.data.count}
                onPage={(next) => update({ queue_page: String(next) })}
              />
            )}
          </Card>

          <Card title={t("quality.evaluationsTitle")}>
            <label className="mb-3 block space-y-1.5">
              <span className="ui-label">{t("quality.statusLabel")}</span>
              <select
                className="ui-select"
                value={status}
                onChange={(event) => setStatus(event.target.value as typeof status)}
              >
                <option value="">{t("quality.allStatuses")}</option>
                <option value="draft">{t("quality.draft")}</option>
                <option value="submitted">{t("quality.submitted")}</option>
              </select>
            </label>
            <ErrorAlert error={evaluations.error} />
            {evaluations.isPending ? (
              <Spinner />
            ) : (evaluations.data?.evaluations.length ?? 0) === 0 ? (
              <EmptyState>{t("quality.none")}</EmptyState>
            ) : (
              <div className="overflow-x-auto">
                <table className="ui-table">
                  <thead>
                    <tr>
                      <th>{t("quality.callColumn")}</th>
                      <th>{t("quality.agentColumn")}</th>
                      <th>{t("quality.evaluatorColumn")}</th>
                      <th>{t("quality.statusLabel")}</th>
                      <th>{t("quality.scoreColumn")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evaluations.data?.evaluations.map((evaluation) => (
                      <tr key={evaluation.id}>
                        <td>
                          <RecordLink
                            className="text-walnut underline-offset-2 hover:underline"
                            to={{ kind: "call", id: evaluation.call.id, scope: "all" }}
                          >
                            {formatDateTime(evaluation.call.started_at, lang)}
                          </RecordLink>
                        </td>
                        <td>{evaluation.call.agent?.full_name ?? "—"}</td>
                        <td>{evaluation.evaluator?.full_name ?? "—"}</td>
                        <td>
                          <Badge tone={evaluation.status === "submitted" ? "green" : "amber"}>
                            {t(`quality.${evaluation.status}`)}
                          </Badge>
                        </td>
                        <td className="tabular-nums">
                          {evaluation.score_percent === null
                            ? "—"
                            : `${evaluation.score_percent.toFixed(1)}%`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {evaluations.data && (
              <Pagination
                page={page}
                pageSize={LIST_PAGE_SIZE}
                count={evaluations.data.count}
                onPage={(next) => update({ page: String(next) })}
              />
            )}
          </Card>
        </>
      )}
    </div>
  );
}
