/**
 * Business dashboard: sales operations of the Engagement Center. The open work right now feeds the
 * dashboard's "Needs attention" section (each count opens the matching list, company-wide); the
 * direct sales of the period by employee and by sales channel, the opportunity pipeline and
 * customer acquisition form the "Operations" view. Every figure is a count or a sum computed by
 * the server; nothing is estimated.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Card, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import { ApiError } from "../../lib/http";
import { Money, Num } from "../../features/crm/components";
import { fetchSalesOperations, type SalesOperations } from "../../features/orders/api";
import {
  CASE_READERS,
  ORDER_PERM,
  SALES_DOCUMENT_READERS,
  useHasAny,
  useLabel,
} from "../../features/orders/components";

type Range = { date_from: string; date_to: string };

/** The sales operations report (open work and the period's direct sales). */
export function useSalesOperations(range: Range) {
  return useQuery({
    queryKey: ["orders", "sales-operations", range],
    queryFn: () => fetchSalesOperations(range),
    placeholderData: keepPreviousData,
  });
}

/** A report that is not available on this server (404) is left out silently. */
function notAvailable(error: unknown) {
  return error instanceof ApiError && error.status === 404;
}

// --- needs attention ---------------------------------------------------------------------------

export type AttentionItem = {
  key: string;
  label: string;
  value: number | null;
  amount?: ReactNode;
  detail?: string;
  /** A list page (company-wide scope: never `mine=1`). */
  to?: string;
  /** A drill-down drawer with the records behind a financial figure. */
  onOpen?: () => void;
  /** Shown in red when above zero. */
  attention?: boolean;
  testId?: string;
};

/** One "Needs attention" tile: a link, a drill-down button or a plain figure. */
export function AttentionTile({ item }: { item: AttentionItem }) {
  const { t } = useTranslation();
  const urgent = Boolean(item.attention && (item.value ?? 0) > 0);
  const body = (
    <>
      <span className="block text-xs font-medium text-fg-muted">{item.label}</span>
      <span className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
        <span
          className={`text-xl leading-tight font-semibold tabular-nums ${urgent ? "text-danger" : "text-fg"}`}
        >
          {item.value === null ? t("crm.dashboard.notAvailable") : <Num value={item.value} />}
        </span>
        {item.amount && <span className="text-xs text-fg-muted">{item.amount}</span>}
      </span>
      {item.detail && <span className="mt-0.5 block text-xs text-fg-muted">{item.detail}</span>}
      {(item.to || item.onOpen) && (
        <span className="mt-auto inline-flex items-center gap-1 self-start pt-1.5 text-xs font-medium text-walnut group-hover:text-gold">
          {item.to ? t("crm.dashboard.openList") : t("crm.drill.viewRecords")}
          <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
        </span>
      )}
    </>
  );
  // Equal-height tiles in a row; the "open" cue sits at the bottom. Overdue counts are framed.
  const box = `flex h-full w-full flex-col rounded-control border px-3 py-2.5 text-start ${
    urgent ? "border-danger/35 bg-danger/[0.03]" : "border-line bg-surface"
  }`;
  const interactive = `group ${box} transition hover:border-gold/60 focus-visible:outline-2 focus-visible:outline-gold`;
  return (
    <li data-testid={item.testId ?? `attention-${item.key}`}>
      {item.to ? (
        <Link to={item.to} className={interactive} data-testid="attention-link">
          {body}
        </Link>
      ) : item.onOpen ? (
        <button type="button" onClick={item.onOpen} className={interactive}>
          {body}
        </button>
      ) : (
        <div className={box}>{body}</div>
      )}
    </li>
  );
}

/** Where each open-work count leads (the list pages show every record to a Super Admin). */
export const OPERATION_LINKS = {
  payments_to_verify: "/finance/verify?tab=payments",
  refunds_pending: "/finance/verify?tab=refunds",
  overdue_follow_ups: "/management/team?tab=follow-ups",
  open_quotations: "/crm/quotations?status=draft,sent,accepted",
  quotations_past_validity: "/crm/quotations?validity=past",
  active_reservations: "/crm/reservations?status=inquiry,requested,confirmed",
  orders_awaiting_fulfilment: "/crm/orders?awaiting=1",
  delivery_exceptions: "/crm/orders?delivery=exceptions",
  unresolved_cases: "/crm/cases?status=open,in_progress,waiting_customer",
  overdue_cases: "/crm/cases?overdue=1",
  urgent_cases: "/crm/cases?priority=high,urgent&status=open,in_progress,waiting_customer",
} as const;
type LinkedKey = keyof typeof OPERATION_LINKS;
/** Open opportunities stay a plain count: the opportunities list has no "open only" filter. */
type OperationKey = LinkedKey | "open_opportunities";

const ATTENTION = new Set<OperationKey>([
  "overdue_follow_ups",
  "quotations_past_validity",
  "delivery_exceptions",
  "payments_to_verify",
  "urgent_cases",
  "overdue_cases",
]);

/** Open-work tiles grouped for the "Needs attention" section, linked when the user may open the list. */
export function useOperationItems(data: SalesOperations | undefined): {
  money: AttentionItem[];
  documents: AttentionItem[];
  service: AttentionItem[];
} {
  const { t } = useTranslation();
  const hasAny = useHasAny();
  const allowed: Record<LinkedKey, boolean> = {
    payments_to_verify: hasAny([ORDER_PERM.verifyPayments, ORDER_PERM.recordPayments]),
    refunds_pending: hasAny([ORDER_PERM.manageRefunds, ORDER_PERM.recordPayments]),
    overdue_follow_ups: hasAny([ORDER_PERM.supervise]),
    open_quotations: hasAny(SALES_DOCUMENT_READERS),
    quotations_past_validity: hasAny(SALES_DOCUMENT_READERS),
    active_reservations: hasAny(SALES_DOCUMENT_READERS),
    orders_awaiting_fulfilment: hasAny(SALES_DOCUMENT_READERS),
    delivery_exceptions: hasAny(SALES_DOCUMENT_READERS),
    unresolved_cases: hasAny(CASE_READERS),
    overdue_cases: hasAny(CASE_READERS),
    urgent_cases: hasAny(CASE_READERS),
  };
  const item = (key: OperationKey): AttentionItem => ({
    key,
    label: t(`orders.report.ops.${key}`),
    value: data ? data.operations[key] : null,
    to: data && key !== "open_opportunities" && allowed[key] ? OPERATION_LINKS[key] : undefined,
    attention: ATTENTION.has(key),
    testId: `ops-${key}`,
  });
  if (!data) return { money: [], documents: [], service: [] };
  return {
    money: [item("payments_to_verify"), item("refunds_pending")],
    documents: [
      item("overdue_follow_ups"),
      item("quotations_past_validity"),
      item("orders_awaiting_fulfilment"),
      item("delivery_exceptions"),
      item("open_opportunities"),
      item("open_quotations"),
      item("active_reservations"),
    ],
    service: [item("overdue_cases"), item("urgent_cases"), item("unresolved_cases")],
  };
}

/** Error state of the report (a report missing on this server is left out silently). */
export function SalesOperationsError({ error }: { error: unknown }) {
  if (notAvailable(error)) return null;
  return <AccessError error={error} />;
}

// --- operations view -----------------------------------------------------------------------------

function Tile({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-card border border-line bg-surface p-3">
      <p className="text-xs text-fg-muted">{label}</p>
      <p className="mt-1 text-lg font-semibold tabular-nums text-fg">{value}</p>
    </div>
  );
}

/** A figure the server did not give: "Not available", never a zero. */
function Figure({ value, money }: { value: number | null | undefined; money?: boolean }) {
  const { t } = useTranslation();
  if (value === null || value === undefined)
    return (
      <span className="text-sm font-normal text-fg-muted">{t("crm.dashboard.notAvailable")}</span>
    );
  return money ? <Money value={value} currency="EGP" /> : <Num value={value} />;
}

/** The "Operations" view: direct sales, by employee and channel, pipeline and acquisition. */
export function SalesOperationsReport({ query }: { query: ReturnType<typeof useSalesOperations> }) {
  const { t } = useTranslation();
  return (
    <section className="space-y-4" data-testid="sales-operations">
      <div>
        <h2 className="ui-section-title">{t("orders.report.title")}</h2>
        <p className="ui-hint">{t("orders.report.subtitle")}</p>
      </div>
      <SalesOperationsError error={query.error} />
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
      <Card title={t("orders.report.directSales")}>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="direct-sales">
          <Tile
            label={t("orders.report.orders")}
            value={
              <>
                <Figure value={direct.orders} /> · <Figure value={direct.order_value} money />
              </>
            }
          />
          <Tile
            label={t("orders.report.confirmedSales")}
            value={
              <>
                <Figure value={direct.confirmed_sales} /> ·{" "}
                <Figure value={direct.confirmed_sales_value} money />
              </>
            }
          />
          <Tile
            label={t("orders.report.collected")}
            value={
              <span title={t("crm.dashboard.recordedCollectionsHint")}>
                <Figure value={direct.completed_collected_value} money />
                <span className="block text-xs font-normal text-fg-muted">
                  {t("crm.dashboard.includesUnverified")}
                </span>
              </span>
            }
          />
          <Tile
            label={t("orders.report.verified")}
            value={<Figure value={direct.completed_verified_value} money />}
          />
          <Tile
            label={t("orders.report.receivables")}
            value={<Figure value={direct.receivables_value} money />}
          />
          <Tile
            label={t("orders.report.openOrders")}
            value={
              <>
                <Figure value={direct.open_orders} /> · <Figure value={direct.open_value} money />
              </>
            }
          />
          <Tile label={t("orders.report.cancelled")} value={<Figure value={direct.cancelled} />} />
        </div>
        <p className="ui-hint mt-3">{t("orders.report.directNote")}</p>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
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
          <p className="ui-hint mt-3">{t("crm.dashboard.recordedCollectionsHint")}</p>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={t("orders.report.pipeline")}>
          <div className="space-y-4">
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
                value={<Figure value={data.pipeline.closed.won} />}
              />
              <Tile
                label={t("orders.report.lost")}
                value={<Figure value={data.pipeline.closed.lost} />}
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
        <div className="space-y-4">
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
