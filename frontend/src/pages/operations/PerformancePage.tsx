/**
 * Agent performance and queue figures for a date range, computed by the server from recorded
 * calls, outcomes and submitted quality evaluations. Test calls are excluded unless the viewer
 * chooses to include them, and the page says so.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BarChart3, Clock, PhoneIncoming, PhoneMissed, Timer } from "lucide-react";
import { dateOrEmpty, useUrlState } from "../../lib/urlState";
import { useTranslation } from "react-i18next";

import { Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { formatDuration } from "../../features/calls/api";
import { Stat, useLang } from "../../features/calls/components";
import { useDrill } from "../../features/crm/drill";
import { fetchAnalytics } from "../../features/operations/api";
import { BUSINESS_TIME_ZONE, formatNumber } from "../../lib/format";

function today(): string {
  // Business days follow Cairo time, like the server's figures.
  return new Intl.DateTimeFormat("en-CA", { timeZone: BUSINESS_TIME_ZONE }).format(new Date());
}

const seconds = (value: number | null) => (value === null ? "—" : formatDuration(value));

export function PerformancePage() {
  const { t } = useTranslation();
  const lang = useLang();
  // Kept in the address: a reload, a shared link or "back" shows the same period.
  const { values, update } = useUrlState({ from: today(), to: today(), include_test: "" }, (v) => ({
    ...v,
    from: dateOrEmpty(v.from) || today(),
    to: dateOrEmpty(v.to) || today(),
  }));
  const range = { from: values.from, to: values.to, includeTest: values.include_test === "1" };
  const setRange = (next: typeof range) =>
    update({ from: next.from, to: next.to, include_test: next.includeTest ? "1" : "" });
  const analytics = useQuery({
    queryKey: ["calls", "analytics", range],
    queryFn: () => fetchAnalytics(range.from, range.to, range.includeTest),
    placeholderData: keepPreviousData,
  });
  const n = (value: number) => formatNumber(value, lang);
  const data = analytics.data;
  const drill = useDrill();

  return (
    <div className="space-y-4">
      <PageHeader title={t("performance.title")} description={t("performance.subtitle")} />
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
              value={range.from}
              max={range.to}
              onChange={(event) => setRange({ ...range, from: event.target.value })}
            />
          </label>
          <label className="space-y-1.5">
            <span className="ui-label">{t("history.to")}</span>
            <input
              type="date"
              className="ui-input"
              value={range.to}
              min={range.from}
              onChange={(event) => setRange({ ...range, to: event.target.value })}
            />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={range.includeTest}
              onChange={(event) => setRange({ ...range, includeTest: event.target.checked })}
            />
            {t("performance.includeTest")}
          </label>
        </form>
        <p className="ui-hint mt-3">
          {range.includeTest ? t("performance.testIncluded") : t("performance.testExcluded")}
        </p>
      </Card>
      <ErrorAlert error={analytics.error} />
      {analytics.isPending ? (
        <Spinner />
      ) : data ? (
        <>
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
            <Stat
              label={t("performance.arrived")}
              value={n(data.queue.arrived)}
              icon={PhoneIncoming}
            />
            <Stat
              label={t("performance.answered")}
              value={n(data.queue.answered)}
              icon={PhoneIncoming}
            />
            <Stat
              label={t("performance.lost")}
              value={n(
                data.queue.abandoned + data.queue.queue_timeout + data.queue.capacity_exceeded,
              )}
              icon={PhoneMissed}
            />
            <Stat
              label={t("performance.averageWait")}
              value={seconds(data.queue.average_wait_seconds)}
              icon={Clock}
            />
            <Stat
              label={t("performance.longestWait")}
              value={seconds(data.queue.longest_wait_seconds)}
              icon={Timer}
            />
            <Stat
              label={t("performance.serviceLevel", { seconds: data.queue.service_level_seconds })}
              value={
                data.queue.service_level_percent === null
                  ? "—"
                  : `${formatNumber(data.queue.service_level_percent, lang)}%`
              }
              icon={BarChart3}
            />
          </section>
          <p className="ui-hint">
            {t("performance.callbacks", {
              created: n(data.callbacks.created),
              completed: n(data.callbacks.completed),
              open: n(data.callbacks.open_now),
            })}
          </p>
          {data.queue.transfers_abandoned > 0 && (
            <p className="ui-hint" data-testid="transfers-abandoned">
              {t("performance.transfersAbandoned", { count: data.queue.transfers_abandoned })}
            </p>
          )}
          <Card title={t("performance.agents")}>
            {data.agents.length === 0 ? (
              <EmptyState icon={BarChart3}>{t("performance.noAgents")}</EmptyState>
            ) : (
              <div className="ui-table-wrap">
                <table className="ui-table" data-testid="performance-table">
                  <thead>
                    <tr>
                      <th>{t("operations.columns.agent")}</th>
                      <th>{t("performance.offered")}</th>
                      <th>{t("performance.handled")}</th>
                      <th>{t("performance.missedOffers")}</th>
                      <th>{t("performance.offersAbandoned")}</th>
                      <th>{t("performance.outbound")}</th>
                      <th>{t("performance.averageTalk")}</th>
                      <th>{t("performance.averageHandle")}</th>
                      <th>{t("performance.leads")}</th>
                      <th>{t("performance.quality")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.agents.map((row) => (
                      <tr key={row.agent.id}>
                        <td className="font-medium text-fg">
                          {drill ? (
                            <button
                              type="button"
                              className="ui-link text-start"
                              data-testid="performance-agent"
                              aria-label={t("performance.viewCalls", { name: row.agent.full_name })}
                              onClick={() =>
                                drill.open({
                                  kind: "calls",
                                  title: t("performance.callsTitle", {
                                    name: row.agent.full_name,
                                  }),
                                  params: {
                                    agent: row.agent.id,
                                    date_from: range.from,
                                    date_to: range.to,
                                    include_test: range.includeTest,
                                  },
                                })
                              }
                            >
                              {row.agent.full_name}
                            </button>
                          ) : (
                            row.agent.full_name
                          )}
                        </td>
                        <td className="tabular-nums">{n(row.offered)}</td>
                        <td className="tabular-nums">
                          {n(row.handled)}
                          {row.handled_in_progress > 0 && (
                            <span className="block text-xs text-fg-muted">
                              {t("performance.inProgress", { count: row.handled_in_progress })}
                            </span>
                          )}
                        </td>
                        <td className="tabular-nums">{n(row.missed_offers)}</td>
                        <td className="tabular-nums">{n(row.offers_abandoned)}</td>
                        <td className="tabular-nums">
                          {n(row.outbound_connected)} / {n(row.outbound_placed)}
                        </td>
                        <td className="tabular-nums">{seconds(row.average_talk_seconds)}</td>
                        <td className="tabular-nums">{seconds(row.average_handle_seconds)}</td>
                        <td className="tabular-nums">{n(row.leads_saved)}</td>
                        <td className="tabular-nums">
                          {row.quality_average === null
                            ? "—"
                            : `${formatNumber(row.quality_average, lang)}% (${n(row.quality_evaluations)})`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="ui-hint mt-3">{t("performance.note")}</p>
          </Card>
        </>
      ) : null}
    </div>
  );
}
