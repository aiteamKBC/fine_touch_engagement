/**
 * Business dashboard: sales operations of the Engagement Center (open work right now, direct
 * sales in the period by employee and by sales channel, the opportunity pipeline and customer
 * acquisition). Every figure is a count or a sum computed by the server; nothing is estimated.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Card, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import { ApiError } from "../../lib/http";
import { Money, Num } from "../../features/crm/components";
import { fetchSalesOperations, type SalesOperations } from "../../features/orders/api";
import { useLabel } from "../../features/orders/components";

const OPERATIONS = [
  "open_opportunities",
  "overdue_follow_ups",
  "open_quotations",
  "quotations_past_validity",
  "active_reservations",
  "orders_awaiting_fulfilment",
  "delivery_exceptions",
  "payments_to_verify",
  "refunds_pending",
  "unresolved_cases",
  "urgent_cases",
  "overdue_cases",
] as const;
const ATTENTION = new Set([
  "overdue_follow_ups",
  "quotations_past_validity",
  "delivery_exceptions",
  "payments_to_verify",
  "urgent_cases",
  "overdue_cases",
]);

function Tile({
  label,
  value,
  attention,
}: {
  label: string;
  value: ReactNode;
  attention?: boolean;
}) {
  return (
    <div className="rounded-card border border-line bg-surface p-3">
      <p className="text-xs text-fg-muted">{label}</p>
      <p
        className={`mt-1 text-lg font-semibold tabular-nums ${attention ? "text-danger" : "text-fg"}`}
      >
        {value}
      </p>
    </div>
  );
}

export function SalesOperationsSection({
  range,
}: {
  range: { date_from: string; date_to: string };
}) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "sales-operations", range],
    queryFn: () => fetchSalesOperations(range),
    placeholderData: keepPreviousData,
  });
  return (
    <section className="space-y-6" data-testid="sales-operations">
      <div>
        <h2 className="ui-section-title">{t("orders.report.title")}</h2>
        <p className="ui-hint">{t("orders.report.subtitle")}</p>
      </div>
      {!(query.error instanceof ApiError && query.error.status === 404) && (
        <AccessError error={query.error} />
      )}
      {query.isPending && <Spinner />}
      {query.data && <ReportBody data={query.data} />}
    </section>
  );
}

function ReportBody({ data }: { data: SalesOperations }) {
  const { t } = useTranslation();
  const label = useLabel();
  const direct = data.direct_sales;
  const currency = "EGP";
  return (
    <>
      <Card title={t("orders.report.operations")}>
        <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6" data-testid="operations-tiles">
          {OPERATIONS.map((key) => (
            <Tile
              key={key}
              label={t(`orders.report.ops.${key}`)}
              value={<Num value={data.operations[key]} />}
              attention={ATTENTION.has(key) && data.operations[key] > 0}
            />
          ))}
        </div>
      </Card>

      <Card title={t("orders.report.directSales")}>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="direct-sales">
          <Tile
            label={t("orders.report.orders")}
            value={
              <>
                <Num value={direct.orders ?? 0} /> ·{" "}
                <Money value={direct.order_value ?? 0} currency={currency} />
              </>
            }
          />
          <Tile
            label={t("orders.report.confirmedSales")}
            value={
              <>
                <Num value={direct.confirmed_sales ?? 0} /> ·{" "}
                <Money value={direct.confirmed_sales_value ?? 0} currency={currency} />
              </>
            }
          />
          <Tile
            label={t("orders.report.collected")}
            value={<Money value={direct.completed_collected_value ?? 0} currency={currency} />}
          />
          <Tile
            label={t("orders.report.verified")}
            value={<Money value={direct.completed_verified_value ?? 0} currency={currency} />}
          />
          <Tile
            label={t("orders.report.receivables")}
            value={<Money value={direct.receivables_value ?? 0} currency={currency} />}
          />
          <Tile
            label={t("orders.report.openOrders")}
            value={
              <>
                <Num value={direct.open_orders ?? 0} /> ·{" "}
                <Money value={direct.open_value ?? 0} currency={currency} />
              </>
            }
          />
          <Tile
            label={t("orders.report.cancelled")}
            value={<Num value={direct.cancelled ?? 0} />}
          />
        </div>
        <p className="ui-hint mt-3">{t("orders.report.directNote")}</p>
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title={t("orders.report.byEmployee")}>
          {data.by_employee.length === 0 ? (
            <p className="ui-hint">{t("orders.report.noSales")}</p>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="by-employee">
                <thead>
                  <tr>
                    <th>{t("orders.report.employee")}</th>
                    <th>{t("orders.report.orders")}</th>
                    <th>{t("orders.report.confirmedSales")}</th>
                    <th>{t("orders.report.collected")}</th>
                    <th>{t("orders.report.receivables")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_employee.map((row) => (
                    <tr key={row.employee_id}>
                      <td className="font-medium">{row.employee_name}</td>
                      <td>
                        <Num value={row.orders} />
                      </td>
                      <td>
                        <Money value={row.confirmed_sales_value} currency={currency} />
                        <span className="block text-xs text-fg-muted">
                          <Num value={row.confirmed_sales} />
                        </span>
                      </td>
                      <td>
                        <Money value={row.completed_collected_value} currency={currency} />
                      </td>
                      <td>
                        <Money value={row.receivables_value} currency={currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card title={t("orders.report.byChannel")}>
          {data.by_channel.length === 0 ? (
            <p className="ui-hint">{t("orders.report.noSales")}</p>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="by-channel">
                <thead>
                  <tr>
                    <th>{t("orders.form.salesChannel")}</th>
                    <th>{t("orders.report.orders")}</th>
                    <th>{t("orders.report.confirmedSales")}</th>
                    <th>{t("orders.report.collected")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_channel.map((row) => (
                    <tr key={row.sales_channel}>
                      <td className="font-medium">{label("salesChannel", row.sales_channel)}</td>
                      <td>
                        <Num value={row.orders} />
                      </td>
                      <td>
                        <Money value={row.confirmed_sales_value} currency={currency} />
                        <span className="block text-xs text-fg-muted">
                          <Num value={row.confirmed_sales} />
                        </span>
                      </td>
                      <td>
                        <Money value={row.completed_collected_value} currency={currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title={t("orders.report.pipeline")}>
          <div className="space-y-5">
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="pipeline-stages">
                <thead>
                  <tr>
                    <th>{t("orders.pipeline.stage")}</th>
                    <th>{t("orders.report.opportunities")}</th>
                    <th>{t("orders.pipeline.estimatedValue")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.pipeline.open_by_stage.map((row) => (
                    <tr key={row.stage}>
                      <td>{label("stage", row.stage)}</td>
                      <td>
                        <Num value={row.opportunities} />
                      </td>
                      <td>
                        <Money value={row.estimated_value} currency={currency} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Tile
                label={t("orders.report.won")}
                value={<Num value={data.pipeline.closed.won ?? 0} />}
              />
              <Tile
                label={t("orders.report.lost")}
                value={<Num value={data.pipeline.closed.lost ?? 0} />}
              />
            </div>
            {data.pipeline.lost_reasons.length > 0 && (
              <div>
                <p className="ui-label mb-1">{t("orders.report.lostReasons")}</p>
                <ul className="space-y-1 text-sm" data-testid="lost-reasons">
                  {data.pipeline.lost_reasons.map((row) => (
                    <li key={row.reason} className="flex justify-between gap-3">
                      <span>{label("lostReason", row.reason)}</span>
                      <Num value={row.opportunities} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </Card>
        <div className="space-y-6">
          <Card title={t("orders.report.quotationsByStatus")}>
            {data.pipeline.quotations_by_status.length === 0 ? (
              <p className="ui-hint">{t("orders.quotations.empty")}</p>
            ) : (
              <ul className="space-y-1 text-sm" data-testid="quotations-by-status">
                {data.pipeline.quotations_by_status.map((row) => (
                  <li key={row.status} className="flex justify-between gap-3">
                    <span>{label("quotationStatus", row.status)}</span>
                    <span>
                      <Num value={row.quotations} /> ·{" "}
                      <Money value={row.value} currency={currency} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title={t("orders.report.acquisition")}>
            {data.acquisition.length === 0 ? (
              <p className="ui-hint">{t("orders.report.noCustomers")}</p>
            ) : (
              <ul className="space-y-1 text-sm" data-testid="acquisition-report">
                {data.acquisition.map((row) => (
                  <li key={row.acquisition_channel} className="flex justify-between gap-3">
                    <span>
                      {row.acquisition_channel === "unknown"
                        ? t("orders.acquisition.notRecorded")
                        : label("acquisitionChannel", row.acquisition_channel)}
                    </span>
                    <Num value={row.customers} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
