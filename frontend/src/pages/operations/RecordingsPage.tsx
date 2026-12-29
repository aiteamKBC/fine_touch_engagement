/**
 * Recording management: every recording with its call, newest first. Playback and download are
 * permission-checked and audited by the server; transcripts and summaries appear only for users
 * who may play recordings. While recording is switched off and nothing was ever recorded, the page
 * shows one notice and no filters; recordings kept from earlier stay listed under the notice.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { RecordLink } from "../../features/crm/drill";

import { Alert, Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { RecordingItem } from "../../features/operations/CallReviewPanels";
import {
  LIST_PAGE_SIZE,
  listRecordings,
  type RecordingFilters,
} from "../../features/operations/api";
import { Pagination } from "../../features/crm/components";
import { dateOrEmpty, pageFrom, useUrlState } from "../../lib/urlState";
import { formatDateTime } from "../../lib/format";

export function RecordingsPage() {
  const { t } = useTranslation();
  const lang = useLang();
  // Kept in the address: a reload, a shared link or "back" shows the same list and page.
  const { values, update } = useUrlState(
    { status: "", include_test: "", date_from: "", date_to: "", page: "1" },
    (v) => ({
      ...v,
      status: ["available", "pending", "failed"].includes(v.status) ? v.status : "",
      date_from: dateOrEmpty(v.date_from),
      date_to: dateOrEmpty(v.date_to),
    }),
  );
  const page = pageFrom(values.page);
  const filters: RecordingFilters = {
    status: values.status as RecordingFilters["status"],
    include_test: values.include_test === "1",
    date_from: values.date_from,
    date_to: values.date_to,
    page,
    page_size: LIST_PAGE_SIZE,
  };
  const setFilters = (next: RecordingFilters) =>
    update({
      status: next.status ?? "",
      include_test: next.include_test ? "1" : "",
      date_from: next.date_from ?? "",
      date_to: next.date_to ?? "",
      page: "1",
    });
  const queryKey = ["recordings", "list", filters] as const;
  const recordings = useQuery({
    queryKey,
    queryFn: () => listRecordings(filters),
    placeholderData: keepPreviousData,
  });
  const data = recordings.data;
  const filtered = Boolean(
    values.status || values.include_test || values.date_from || values.date_to,
  );
  const off = data?.capture.policy === "off";
  // Recording switched off and nothing recorded: one notice, no filters or empty list.
  const offAndEmpty = Boolean(data && off && data.count === 0 && !filtered && page === 1);

  return (
    <div className="space-y-4">
      <PageHeader title={t("recordings.pageTitle")} description={t("recordings.pageSubtitle")} />
      {offAndEmpty && (
        <Alert tone="info">
          <span data-testid="recording-off">{t("recordings.offNotice")}</span>
        </Alert>
      )}
      {data && !offAndEmpty && (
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
                  setFilters({
                    ...filters,
                    status: event.target.value as RecordingFilters["status"],
                  })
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
      )}
      <ErrorAlert error={recordings.error} />
      {recordings.isPending ? (
        <Spinner />
      ) : data && !offAndEmpty ? (
        <div className="space-y-3">
          {off && (
            <Alert tone="info">
              <span data-testid="recording-off">{t("recordings.offNotice")}</span>
            </Alert>
          )}
          {!data.capture.transcription && (
            <p className="ui-hint">{t("recordings.processingOff")}</p>
          )}
          {data.recordings.length === 0 ? (
            // Switched off: the notice above explains the empty list.
            off ? null : (
              <EmptyState>{t("recordings.noneFound")}</EmptyState>
            )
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
          <Pagination
            page={page}
            pageSize={LIST_PAGE_SIZE}
            count={data.count}
            onPage={(next) => update({ page: String(next) })}
          />
        </div>
      ) : null}
    </div>
  );
}
