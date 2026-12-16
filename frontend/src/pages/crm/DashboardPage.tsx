/** Business dashboard: sales, payments, customers and work waiting for review (view_reports). */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { PackageSearch, ShoppingBag, UserRoundCheck, Users } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Card, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { fetchDashboard } from "../../features/crm/api";
import { Stat, useLang } from "../../features/calls/components";
import { useChannel } from "../../features/crm/channel";
import {
  BarList,
  ColumnChart,
  DateFilter,
  Filters,
  Money,
  Num,
  useBilingual,
} from "../../features/crm/components";
import { FinancialFigures, FinancialNotes, Incomplete } from "../../features/crm/finance";
import { formatDateTime, formatMoney } from "../../lib/format";
import { useSession } from "../../features/auth/api";

export function DashboardPage() {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const { channel, channelName } = useChannel();
  const [range, setRange] = useState({ date_from: "", date_to: "" });
  const user = useSession().data?.user;
  const can = (permission: string) => Boolean(user?.permissions.includes(permission));
  const query = useQuery({
    queryKey: ["crm", "dashboard", channel, range],
    queryFn: () => fetchDashboard({ channel, ...range }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;

  // One column per month, all sources together (the table below splits them).
  const months = new Map<string, number>();
  for (const row of data?.monthly ?? []) {
    months.set(row.month, (months.get(row.month) ?? 0) + (row.confirmed_sales_value ?? 0));
  }
  const monthly = [...months.entries()].map(([month, value]) => ({
    key: month,
    label: month,
    value,
    title: `${month}: ${formatMoney(value, lang)}`,
  }));

  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.dashboard.title")} description={t("crm.dashboard.subtitle")} />
      <Filters>
        <DateFilter
          label={t("crm.filters.from")}
          value={range.date_from}
          onChange={(date_from) => setRange((r) => ({ ...r, date_from }))}
        />
        <DateFilter
          label={t("crm.filters.to")}
          value={range.date_to}
          onChange={(date_to) => setRange((r) => ({ ...r, date_to }))}
        />
      </Filters>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <>
          <FinancialFigures figures={data.totals} />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" data-testid="dashboard-figures">
            <Stat
              label={t("crm.figures.orders")}
              value={<Num value={data.totals.orders} />}
              icon={ShoppingBag}
            />
            <Stat
              label={t("crm.figures.customers")}
              value={<Num value={data.customers.total} />}
              icon={Users}
            />
            <Stat
              label={t("crm.figures.repeatBuyers")}
              value={
                <span>
                  <Num value={data.customers.repeat_buyers} />{" "}
                  <span className="text-sm font-normal text-fg-muted">
                    / <Num value={data.customers.buyers} />
                  </span>
                </span>
              }
              icon={UserRoundCheck}
            />
          </div>
          <FinancialNotes figures={data.totals} />
          <p className="ui-hint">{t("crm.figures.note")}</p>

          <div className="grid gap-6 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <Card title={t("crm.dashboard.monthly")}>
                {monthly.length ? (
                  <ColumnChart items={monthly} label={t("crm.dashboard.monthly")} />
                ) : (
                  <p className="ui-hint">{t("crm.empty.sales")}</p>
                )}
              </Card>
            </div>
            <Card title={t("crm.dashboard.work")}>
              <ul className="space-y-3 text-sm">
                {can("business.view_quotes") && (
                  <WorkItem
                    to="/crm/quotes"
                    label={t("crm.nav.quotes")}
                    value={data.work.quote_requests}
                  />
                )}
                {can("business.review_data") && (
                  <>
                    <WorkItem
                      to="/crm/review/identities"
                      label={t("crm.review.identities")}
                      value={data.work.identity_reviews}
                    />
                    <WorkItem
                      to="/crm/review/products"
                      label={t("crm.review.products")}
                      value={data.work.product_suggestions}
                    />
                  </>
                )}
              </ul>
            </Card>
          </div>

          <Card title={t("crm.dashboard.bySource")}>
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.source")}</th>
                    <th>{t("crm.figures.orders")}</th>
                    <th>{t("crm.figures.orderValue")}</th>
                    <th>{t("crm.figures.confirmedSales")}</th>
                    <th>{t("crm.figures.receivables")}</th>
                    <th>{t("crm.figures.notConfirmed")}</th>
                    <th>{t("crm.figures.returns")}</th>
                    <th>{t("crm.figures.cancelled")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_source.map((row) => (
                    <tr key={row.source}>
                      <td className="font-medium">
                        {row.source === "historical"
                          ? t("crm.source.historical")
                          : channelName(row.source)}
                      </td>
                      <td>
                        <Num value={row.orders} />
                      </td>
                      <td>
                        <Money value={row.order_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.confirmed_sales_value} currency={row.currency} />
                        <Incomplete reasons={row.incomplete.confirmed_sales_value} />
                      </td>
                      <td>
                        <Money value={row.receivables_value} currency={row.currency} />
                        <Incomplete reasons={row.incomplete.receivables_value} />
                      </td>
                      <td>
                        <Money
                          value={
                            (row.payment_unknown_value ?? 0) +
                            (row.not_paid_value ?? 0) +
                            (row.unclassified_value ?? 0)
                          }
                          currency={row.currency}
                        />{" "}
                        <span className="text-fg-muted">
                          (<Num value={row.payment_unknown + row.not_paid + row.unclassified} />)
                        </span>
                      </td>
                      <td>
                        <Money value={row.returns_value} currency={row.currency} />
                      </td>
                      <td>
                        <Money value={row.cancelled_value} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title={t("crm.dashboard.topProducts")}>
              {data.top_products.length ? (
                <BarList
                  items={data.top_products.map((row) => ({
                    key: row.product_ref,
                    label: row.product_key ? (
                      <Link
                        className="ui-link"
                        to={`/crm/products/${encodeURIComponent(row.product_key)}`}
                      >
                        {name(row.title_ar, row.title_en)}
                      </Link>
                    ) : (
                      name(row.title_ar, row.title_en, t("crm.dashboard.unlinkedProduct"))
                    ),
                    value: row.value ?? 0,
                    display: <Money value={row.value} />,
                  }))}
                />
              ) : (
                <p className="ui-hint">{t("crm.empty.sales")}</p>
              )}
            </Card>
            <Card title={t("crm.dashboard.dataSources")}>
              <ul className="space-y-3 text-sm" data-testid="data-sources">
                {data.data_sources.map((source) => (
                  <li
                    key={source.code}
                    className="flex flex-wrap items-baseline justify-between gap-2"
                  >
                    <span className="font-medium text-fg">
                      {name(source.name_ar, source.name_en)}
                    </span>
                    <span className="text-fg-muted">
                      {source.updated_at || source.copied_at
                        ? t("crm.dashboard.updatedAt", {
                            when: formatDateTime(
                              (source.updated_at || source.copied_at) as string,
                              lang,
                            ),
                          })
                        : t("crm.dashboard.notCopied")}
                      {" · "}
                      {source.live_updates ? t("crm.dashboard.liveOn") : t("crm.dashboard.liveOff")}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="ui-hint mt-4">{t("crm.dashboard.historicalNote")}</p>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

function WorkItem({ to, label, value }: { to: string; label: string; value: number }) {
  return (
    <li className="flex items-center justify-between gap-3">
      <Link to={to} className="ui-link inline-flex items-center gap-2">
        <PackageSearch aria-hidden className="size-4" />
        {label}
      </Link>
      <span className="text-base font-semibold tabular-nums">
        <Num value={value} />
      </span>
    </li>
  );
}
