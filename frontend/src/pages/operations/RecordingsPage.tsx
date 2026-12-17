/**
 * Recording management: every recording with its call, newest first. Playback and download are
 * permission-checked and audited by the server; transcripts and summaries appear only for users
 * who may play recordings. While recording is switched off the page says so and lists nothing.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { RecordLink } from "../../features/crm/drill";

import { Alert, Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { RecordingItem } from "../../features/operations/CallReviewPanels";
import { listRecordings, type RecordingFilters } from "../../features/operations/api";
import { formatDateTime } from "../../lib/format";

export function RecordingsPage() {
  const { t } = useTranslation();
  const lang = useLang();
  const [filters, setFilters] = useState<RecordingFilters>({ status: "", include_test: false });
  const queryKey = ["recordings", "list", filters] as const;
  const recordings = useQuery({
    queryKey,
    queryFn: () => listRecordings(filters),
    placeholderData: keepPreviousData,
  });
  const data = recordings.data;

  return (
    <div className="space-y-6">
      <PageHeader title={t("recordings.pageTitle")} description={t("recordings.pageSubtitle")} />
      <Card>
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => event.preventDefault()}
        >
          <label className="space-y-1.5">
            <span className="ui-label">{t("history.from")}</span>
            <input
              type="date"
              className="ui-input"
              value={filters.date_from ?? ""}
              onChange={(event) => setFilters({ ...filters, date_from: event.target.value })}
            />
          </label>
          <label className="space-y-1.5">
            <span className="ui-label">{t("history.to")}</span>
            <input
              type="date"
              className="ui-input"
              value={filters.date_to ?? ""}
              onChange={(event) => setFilters({ ...filters, date_to: event.target.value })}
            />
          </label>
          <label className="space-y-1.5">
            <span className="ui-label">{t("recordings.statusLabel")}</span>
            <select
              className="ui-select"
              value={filters.status ?? ""}
              onChange={(event) =>
                setFilters({ ...filters, status: event.target.value as RecordingFilters["status"] })
              }
            >
              <option value="">{t("recordings.allStatuses")}</option>
              {(["available", "pending", "failed"] as const).map((status) => (
                <option key={status} value={status}>
                  {t(`recordings.status.${status}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={Boolean(filters.include_test)}
              onChange={(event) => setFilters({ ...filters, include_test: event.target.checked })}
            />
            {t("performance.includeTest")}
          </label>
        </form>
      </Card>
      <ErrorAlert error={recordings.error} />
      {recordings.isPending ? (
        <Spinner />
      ) : data ? (
        <div className="space-y-3">
          {data.capture.policy === "off" && (
            <Alert tone="info">
              <span data-testid="recording-off">{t("recordings.captureOff")}</span>
            </Alert>
          )}
          {!data.capture.transcription && (
            <p className="ui-hint">{t("recordings.processingOff")}</p>
          )}
          {data.recordings.length === 0 ? (
            <EmptyState>{t("recordings.noneFound")}</EmptyState>
          ) : (
            <ul className="space-y-3">
              {data.recordings.map((recording) => (
                <li key={recording.id} className="space-y-1">
                  <p className="text-sm">
                    <RecordLink
                      className="font-medium text-walnut underline-offset-2 hover:underline"
                      to={{ kind: "call", id: recording.call.id, scope: "all" }}
                    >
                      {t(`calls.direction.${recording.call.direction}`)} ·{" "}
                      {formatDateTime(recording.call.started_at, lang)}
                    </RecordLink>
                    {recording.call.agent && (
                      <span className="text-fg-muted"> · {recording.call.agent}</span>
                    )}
                  </p>
                  <ul>
                    <RecordingItem
                      recording={recording}
                      processing={data.capture}
                      invalidateKey={["recordings", "list"]}
                    />
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}
