/**
 * Social channels dashboard (supervisors who see all conversations): message volumes per
 * channel, first response times against the response target, conversations awaiting a reply or
 * without a responsible employee now, and each employee's performance for a date range.
 * Employees see their own figures on My work.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Clock, Inbox, Target, UserX } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Card, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { DateFilter, Filters, MetricCard, Num, SelectFilter } from "../../features/crm/components";
import {
  CHANNELS,
  fetchEmployeeStats,
  fetchOverview,
  MESSAGING_KEY,
  useMessagingVocabulary,
} from "../../features/messaging/api";
import {
  MessagingChannelBadge,
  Percent,
  useDuration,
  useMessagingLabel,
} from "../../features/messaging/components";
import { dateOrEmpty, useUrlState } from "../../lib/urlState";
import { daysAgo } from "./MarketingPage";

export function SocialDashboardPage() {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const duration = useDuration();
  const vocabulary = useMessagingVocabulary();
  const [defaults] = useState(() => ({ from: daysAgo(30), to: daysAgo(0), channel: "" }));
  const { values, update } = useUrlState(defaults, (raw) => ({
    from: dateOrEmpty(raw.from),
    to: dateOrEmpty(raw.to),
    channel: (CHANNELS as readonly string[]).includes(raw.channel) ? raw.channel : "",
  }));
  const range = { from: values.from || undefined, to: values.to || undefined };
  const overview = useQuery({
    queryKey: [...MESSAGING_KEY, "overview", values],
    queryFn: () => fetchOverview({ ...range, channel: values.channel || undefined }),
    placeholderData: keepPreviousData,
  });
  const employees = useQuery({
    queryKey: [...MESSAGING_KEY, "employees", values.from, values.to],
    queryFn: () => fetchEmployeeStats(range),
    placeholderData: keepPreviousData,
  });
  const channels = overview.data?.channels ?? [];
  const totals = overview.data?.totals ?? null;
  const awaiting =
    overview.data?.awaiting_reply_now ?? channels.reduce((sum, row) => sum + row.awaiting_reply, 0);
  const unassigned =
    overview.data?.unassigned_now ?? channels.reduce((sum, row) => sum + row.unassigned, 0);
  const target =
    overview.data?.first_response_target_minutes ??
    vocabulary.data?.first_response_target_minutes ??
    15;
  return (
    <div className="space-y-4" data-testid="social-dashboard">
      <PageHeader
        title={t("messaging.dashboard.title")}
        description={t("messaging.dashboard.subtitle", { minutes: target })}
      />
      <Filters>
        <DateFilter
          label={t("messaging.dateFrom")}
          value={values.from}
          onChange={(from) => update({ from })}
        />
        <DateFilter
          label={t("messaging.dateTo")}
          value={values.to}
          onChange={(to) => update({ to })}
        />
        <SelectFilter
          label={t("messaging.columns.channel")}
          value={values.channel}
          onChange={(channel) => update({ channel })}
          options={[
            ["", t("common.all")],
            ...CHANNELS.map((code): [string, string] => [code, label("channel", code)]),
          ]}
        />
      </Filters>
      <ErrorAlert error={overview.error} />
      {overview.isPending && <Spinner />}
      {overview.data && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Link to="/inbox?view=all&awaiting=1" className="block">
            <MetricCard
              label={t("messaging.dashboard.awaitingNow")}
              value={<Num value={awaiting} />}
              icon={Inbox}
              testId="dashboard-awaiting"
            />
          </Link>
          <Link to="/inbox?view=unassigned" className="block">
            <MetricCard
              label={t("messaging.dashboard.unassignedNow")}
              value={<Num value={unassigned} />}
              icon={UserX}
              testId="dashboard-unassigned"
            />
          </Link>
          <MetricCard
            label={t("messaging.dashboard.avgFirstResponse")}
            value={duration(totals?.avg_first_response_seconds)}
            detail={t("messaging.dashboard.median", {
              value: duration(totals?.median_first_response_seconds),
            })}
            icon={Clock}
          />
          <MetricCard
            label={t("messaging.dashboard.withinTarget")}
            value={<Percent value={totals?.within_target_pct} />}
            icon={Target}
          />
        </div>
      )}
      <Card title={t("messaging.dashboard.channelsTitle")}>
        {overview.data && channels.length === 0 ? (
          <EmptyState>{t("messaging.dashboard.empty")}</EmptyState>
        ) : (
          channels.length > 0 && (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="dashboard-channels">
                <thead>
                  <tr>
                    <th>{t("messaging.columns.channel")}</th>
                    <th>{t("messaging.dashboard.inbound")}</th>
                    <th>{t("messaging.dashboard.outbound")}</th>
                    <th>{t("messaging.dashboard.opened")}</th>
                    <th>{t("messaging.dashboard.closed")}</th>
                    <th>{t("messaging.dashboard.avgFirstResponse")}</th>
                    <th>{t("messaging.dashboard.withinTarget")}</th>
                    <th>{t("messaging.dashboard.awaitingNow")}</th>
                  </tr>
                </thead>
                <tbody>
                  {channels.map((row) => (
                    <tr key={row.channel}>
                      <td>
                        <MessagingChannelBadge channel={row.channel} />
                      </td>
                      <td>
                        <Num value={row.inbound} />
                      </td>
                      <td>
                        <Num value={row.outbound} />
                      </td>
                      <td>
                        <Num value={row.opened} />
                      </td>
                      <td>
                        <Num value={row.closed} />
                      </td>
                      <td className="tabular-nums">{duration(row.avg_first_response_seconds)}</td>
                      <td>
                        <Percent value={row.within_target_pct} />
                      </td>
                      <td>
                        <Num value={row.awaiting_reply} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}
      </Card>
      <Card title={t("messaging.dashboard.employeesTitle")}>
        <ErrorAlert error={employees.error} />
        {employees.isPending && <Spinner />}
        {employees.data && employees.data.length === 0 && (
          <EmptyState>{t("messaging.dashboard.noEmployees")}</EmptyState>
        )}
        {employees.data && employees.data.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="dashboard-employees">
              <thead>
                <tr>
                  <th>{t("messaging.columns.employee")}</th>
                  <th>{t("messaging.dashboard.assigned")}</th>
                  <th>{t("messaging.dashboard.replied")}</th>
                  <th>{t("messaging.dashboard.messagesSent")}</th>
                  <th>{t("messaging.dashboard.avgFirstResponse")}</th>
                  <th>{t("messaging.dashboard.withinTarget")}</th>
                  <th>{t("messaging.dashboard.closed")}</th>
                  <th>{t("messaging.dashboard.leads")}</th>
                  <th>{t("messaging.dashboard.orders")}</th>
                </tr>
              </thead>
              <tbody>
                {employees.data.map((row, index) => (
                  <tr key={row.employee?.id ?? index}>
                    <td className="font-medium">{row.employee?.name || "—"}</td>
                    <td>
                      <Num value={row.assigned} />
                    </td>
                    <td>
                      <Num value={row.replied_conversations} />
                    </td>
                    <td>
                      <Num value={row.messages_sent} />
                    </td>
                    <td className="tabular-nums">{duration(row.avg_first_response_seconds)}</td>
                    <td>
                      <Percent value={row.within_target_pct} />
                    </td>
                    <td>
                      <Num value={row.closed} />
                    </td>
                    <td>
                      <Num value={row.leads} />
                    </td>
                    <td>
                      <Num value={row.orders_linked} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
