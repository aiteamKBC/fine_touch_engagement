import { CircleAlert, CircleCheck, LoaderCircle, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { AppLanguage } from "../../i18n";
import { formatDateTime, formatMoney, formatNumber } from "../../lib/format";
import { type SyncChannel, type SyncReport, useSyncReport } from "./api";

/**
 * Channel synchronisation and data quality monitoring (System status, MFA-verified Super Admins).
 * A channel is shown as healthy only when the backend proved every condition; every other state
 * is shown with each issue found. Unavailable measures are labelled as such, never as zero.
 */

function StatusBadge({ status }: { status: SyncChannel["status"] }) {
  const { t } = useTranslation();
  const ok = status === "healthy";
  const Icon = ok ? CircleCheck : CircleAlert;
  return (
    <span
      data-testid="sync-status"
      className={`inline-flex items-center gap-1.5 rounded-(--radius-control) border px-2 py-0.5 text-sm font-medium ${
        ok ? "border-olive/30 bg-olive-bg text-olive" : "border-gold bg-gold-soft/40 text-walnut"
      }`}
    >
      <Icon aria-hidden className="size-4" />
      {t(`sync.status.${status}`)}
    </span>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-fg-muted">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </>
  );
}

function useFormat() {
  const { t, i18n } = useTranslation();
  const language = i18n.language as AppLanguage;
  const unavailable = t("sync.unavailable");
  return {
    t,
    language,
    unavailable,
    when: (value: string | null | undefined) =>
      value ? formatDateTime(value, language) : t("sync.never"),
    num: (value: number | null | undefined) =>
      value === null || value === undefined ? unavailable : formatNumber(value, language),
    ms: (value: number | null | undefined) =>
      value === null || value === undefined
        ? unavailable
        : t("sync.seconds", { value: formatNumber(Math.round(value / 100) / 10, language) }),
    money: (value: number) => formatMoney(value, language),
    age: (seconds: number | null) => {
      if (seconds === null) return t("sync.never");
      if (seconds < 120) return t("sync.ageSeconds", { value: formatNumber(seconds, language) });
      if (seconds < 7200)
        return t("sync.ageMinutes", { value: formatNumber(Math.round(seconds / 60), language) });
      return t("sync.ageHours", { value: formatNumber(Math.round(seconds / 3600), language) });
    },
  };
}

function CountList({ items, prefix }: { items: [string, number][]; prefix: string }) {
  const { t, num } = useFormat();
  if (items.length === 0) return <span>{t("sync.none")}</span>;
  return (
    <ul className="space-y-0.5">
      {items.map(([key, value]) => (
        <li key={key}>
          {t(`${prefix}.${key}`, { defaultValue: key })}: {num(value)}
        </li>
      ))}
    </ul>
  );
}

function ChannelCard({ channel }: { channel: SyncChannel }) {
  const { t, language, when, num, ms, money, age, unavailable } = useFormat();
  const name = language === "ar" ? channel.name_ar : channel.name_en;
  const fin = channel.financial;
  const issues = channel.issues.filter((issue) => issue !== channel.status);

  return (
    <section
      aria-labelledby={`sync-${channel.code}`}
      className="ui-card space-y-4"
      data-testid={`sync-channel-${channel.code}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id={`sync-${channel.code}`} className="ui-section-title">
          {name}
        </h3>
        <StatusBadge status={channel.status} />
      </div>
      {issues.length > 0 && (
        <p className="text-sm text-fg-muted">
          {t("sync.alsoFound")}: {issues.map((issue) => t(`sync.status.${issue}`)).join(" · ")}
        </p>
      )}

      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr_auto_1fr]">
        <Fact label={t("sync.fact.state")}>{t(`sync.state.${channel.state}`)}</Fact>
        <Fact label={t("sync.fact.capture")}>
          {channel.capture_status ? t(`sync.capture.${channel.capture_status}`) : unavailable}
        </Fact>
        <Fact label={t("sync.fact.lastSuccess")}>{when(channel.last_success_at)}</Fact>
        <Fact label={t("sync.fact.freshness")}>{age(channel.freshness_seconds)}</Fact>
        <Fact label={t("sync.fact.lastReconciled")}>{when(channel.last_reconciled_at)}</Fact>
        <Fact label={t("sync.fact.lastChange")}>{when(channel.last_event_at)}</Fact>
        <Fact label={t("sync.fact.latency")}>
          {channel.latency.events === 0
            ? t("sync.noMeasurements")
            : `${ms(channel.latency.p50_ms)} / ${ms(channel.latency.p95_ms)} / ${ms(channel.latency.max_ms)}`}
        </Fact>
        <Fact label={t("sync.fact.failures")}>
          {channel.consecutive_failures === undefined || channel.consecutive_failures === null
            ? unavailable
            : num(channel.consecutive_failures)}
          {channel.last_error_code ? ` (${channel.last_error_code})` : ""}
        </Fact>
        {channel.state === "paused" && (
          <Fact label={t("sync.fact.pausedReason")}>{channel.paused_reason}</Fact>
        )}
        <Fact label={t("sync.fact.events")}>
          <CountList items={Object.entries(channel.events)} prefix="sync.event" />
        </Fact>
        <Fact label={t("sync.fact.conflicts")}>
          {channel.conflicts.open === 0 ? (
            t("sync.none")
          ) : (
            <CountList
              items={channel.conflicts.by_rule.map((r) => [r.rule, r.n])}
              prefix="sync.rule"
            />
          )}
        </Fact>
        <Fact label={t("sync.fact.reviews")}>{num(channel.identity_reviews_open)}</Fact>
        <Fact label={t("sync.fact.outbound")}>
          <CountList items={channel.outbound.map((o) => [o.status, o.n])} prefix="sync.outbound" />
        </Fact>
        <Fact label={t("sync.fact.valueHistory")}>{num(channel.value_history_changes_30d)}</Fact>
        {channel.quotes && (
          <Fact label={t("sync.fact.quotes")}>
            {t("sync.quotes", {
              total: num(channel.quotes.quote_requests),
              pending: num(channel.quotes.without_opportunity),
            })}
          </Fact>
        )}
      </dl>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="ui-section-title py-2 text-start">{t("sync.tables")}</caption>
          <thead>
            <tr className="text-fg-muted">
              <th className="py-1 text-start font-medium">{t("sync.col.table")}</th>
              <th className="py-1 text-end font-medium">{t("sync.col.source")}</th>
              <th className="py-1 text-end font-medium">{t("sync.col.mirror")}</th>
              <th className="py-1 text-start font-medium">{t("sync.col.result")}</th>
            </tr>
          </thead>
          <tbody>
            {channel.tables.map((table) => (
              <tr key={table.table} className="border-t border-line">
                <td className="py-1 font-mono" dir="ltr">
                  {table.table}
                </td>
                <td className="py-1 text-end tabular-nums">{num(table.rows_source)}</td>
                <td className="py-1 text-end tabular-nums">{num(table.rows_mirror)}</td>
                <td className="py-1">{t(`sync.reconcile.${table.status}`)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div>
        <h4 className="ui-section-title">{t("sync.discrepancies")}</h4>
        {channel.discrepancies === null ? (
          <p className="text-sm text-fg-muted">{unavailable}</p>
        ) : channel.discrepancies.summary.length === 0 ? (
          <p className="text-sm">{t("sync.noDiscrepancies")}</p>
        ) : (
          <ul className="text-sm">
            {channel.discrepancies.summary.map((d) => (
              <li key={`${d.table}-${d.kind}-${d.cause}`}>
                <span className="font-mono" dir="ltr">
                  {d.table}
                </span>{" "}
                — {t(`sync.kind.${d.kind}`)} ({t(`sync.cause.${d.cause}`)}): {num(d.n)}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h4 className="ui-section-title">{t("sync.financial")}</h4>
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
          <Fact label={t("sync.fin.orders")}>{num(fin.orders)}</Fact>
          <Fact label={t("sync.fin.suspectedTest")}>
            {num(fin.suspected_test_orders)} ({money(fin.suspected_test_value)})
          </Fact>
          <Fact label={t("sync.fin.confirmedNotPaid")}>
            {num(fin.confirmed_not_paid)} ({money(fin.confirmed_not_paid_value)})
          </Fact>
          <Fact label={t("sync.fin.withoutCustomer")}>{num(fin.without_customer)}</Fact>
          <Fact label={t("sync.fin.unmappedStatus")}>{num(fin.unmapped_status)}</Fact>
          <Fact label={t("sync.fin.missingAmount")}>{num(fin.missing_amount)}</Fact>
          <Fact label={t("sync.fin.missingCurrency")}>{num(fin.missing_currency)}</Fact>
          {fin.returned_without_refund_record !== undefined && (
            <Fact label={t("sync.fin.returnedWithoutRefund")}>
              {num(fin.returned_without_refund_record)}
            </Fact>
          )}
          {fin.refund_amount_unknown !== undefined && (
            <Fact label={t("sync.fin.refundAmountUnknown")}>{num(fin.refund_amount_unknown)}</Fact>
          )}
          {fin.payments_derived_from_order_total > 0 && (
            <Fact label={t("sync.fin.derivedPayments")}>
              {num(fin.payments_derived_from_order_total)}
            </Fact>
          )}
        </dl>
      </div>
    </section>
  );
}

function Historical({ report }: { report: SyncReport }) {
  const { t, num, money } = useFormat();
  const h = report.historical;
  return (
    <section aria-labelledby="sync-historical" className="ui-card">
      <h3 id="sync-historical" className="ui-section-title">
        {t("sync.historical")}
      </h3>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
        <Fact label={t("sync.hist.sales")}>{num(h.sales)}</Fact>
        <Fact label={t("sync.hist.confirmedInReports")}>
          {num(h.confirmed_in_reports)} ({money(h.confirmed_in_reports_value)})
        </Fact>
        <Fact label={t("sync.hist.confirmedByImportRule")}>
          {num(h.confirmed_by_import_rule)} ({money(h.confirmed_by_import_rule_value)})
        </Fact>
        <Fact label={t("sync.hist.withoutAmount")}>{num(h.without_amount)}</Fact>
        <Fact label={t("sync.hist.paymentUnknown")}>{num(h.payment_status_unknown)}</Fact>
        <Fact label={t("sync.hist.missingCurrency")}>{num(h.missing_currency)}</Fact>
        <Fact label={t("sync.hist.negative")}>{num(h.negative_amount)}</Fact>
      </dl>
      {h.confirmed_in_reports !== h.confirmed_by_import_rule && (
        <p className="mt-3 text-sm text-walnut" role="note">
          {t("sync.hist.decisionNeeded")}
        </p>
      )}
    </section>
  );
}

export function SyncMonitor() {
  const { t, when } = useFormat();
  const { data, isPending, isError, refetch, isFetching } = useSyncReport();

  return (
    <section aria-labelledby="sync-title" className="space-y-4">
      <div className="ui-card flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 id="sync-title" className="ui-section-title">
            {t("sync.title")}
          </h2>
          {data && (
            <p className="text-sm text-fg-muted">
              {t("sync.generated", { time: when(data.generated_at) })}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="ui-btn-secondary"
        >
          <RefreshCw aria-hidden className={`size-4 ${isFetching ? "animate-spin" : ""}`} />
          {t("health.retry")}
        </button>
      </div>

      {isPending && (
        <p className="flex items-center gap-2 text-fg-muted" role="status">
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
          {t("health.checking")}
        </p>
      )}
      {isError && (
        <p className="ui-card text-walnut" role="alert">
          {t("sync.unreachable")}
        </p>
      )}
      {data && !data.schema_ready && (
        <p className="ui-card text-sm text-walnut" role="note" data-testid="sync-schema-pending">
          {t("sync.schemaPending")}
        </p>
      )}
      {data?.channels.map((channel) => (
        <ChannelCard key={channel.code} channel={channel} />
      ))}
      {data && <Historical report={data} />}
      {data && (
        <section aria-labelledby="sync-audit" className="ui-card">
          <h3 id="sync-audit" className="ui-section-title">
            {t("sync.audit")}
          </h3>
          {data.audit.length === 0 ? (
            <p className="mt-2 text-sm">{t("sync.none")}</p>
          ) : (
            <ul className="mt-2 space-y-1 text-sm">
              {data.audit.map((event) => (
                <li key={`${event.occurred_at}-${event.action}-${event.channel}`}>
                  {when(event.occurred_at)} —{" "}
                  {t(`sync.action.${event.action.replace("channel_sync.", "")}`, {
                    defaultValue: event.action,
                  })}{" "}
                  ({event.channel})
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </section>
  );
}
