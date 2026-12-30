/**
 * Marketing (employees with marketing access): the queue of advertising lead forms received from
 * Facebook and Instagram (assignment of leads that found no responsible employee, retry of leads
 * that could not be processed) and campaign performance for a date range: spend, leads, cost per
 * lead, conversations, enquiries, quotations, direct orders, revenue and return on spend.
 * Revenue counts delivered and completed direct sales only; website sales are not attributed.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw, UserRoundCheck } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { SideDrawer } from "../../components/SideDrawer";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import {
  DateFilter,
  Filters,
  Money,
  Num,
  Pagination,
  SelectFilter,
} from "../../features/crm/components";
import {
  assignLead,
  type CampaignRow,
  fetchLeadAds,
  fetchMarketing,
  type LeadSubmission,
  MESSAGING_KEY,
  retryLead,
} from "../../features/messaging/api";
import {
  DateTimeText,
  useAssignableStaff,
  useMessagingLabel,
} from "../../features/messaging/components";
import { FormActions, SelectField } from "../../features/orders/components";
import { dateOrEmpty, pageFrom, useUrlState } from "../../lib/urlState";

const LEAD_STATES = [
  "received",
  "awaiting_retrieval",
  "retrieval_not_approved",
  "awaiting_assignment",
  "processed",
  "failed",
  "duplicate",
];
const LEAD_TONES: Record<string, "neutral" | "green" | "amber" | "red" | "sky"> = {
  processed: "green",
  awaiting_assignment: "amber",
  awaiting_retrieval: "sky",
  retrieval_not_approved: "amber",
  failed: "red",
};

/** YYYY-MM-DD in Cairo time, `days` before today. */
export function daysAgo(days: number, now: Date = new Date()): string {
  const date = new Date(now.getTime() - days * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Cairo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

const TABS = ["leads", "campaigns"] as const;
type Tab = (typeof TABS)[number];

export function MarketingPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && TABS.includes(raw) ? raw : "leads";
  return (
    <div className="space-y-4" data-testid="marketing">
      <PageHeader
        title={t("messaging.marketing.title")}
        description={t("messaging.marketing.subtitle")}
      />
      <div
        role="tablist"
        aria-label={t("messaging.marketing.title")}
        className="flex gap-1 overflow-x-auto border-b border-line"
      >
        {TABS.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setParams(key === "leads" ? {} : { tab: key }, { replace: true })}
            className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
              tab === key
                ? "border-walnut text-fg"
                : "border-transparent text-fg-muted hover:text-fg"
            }`}
            data-testid={`marketing-tab-${key}`}
          >
            {t(`messaging.marketing.tabs.${key}`)}
          </button>
        ))}
      </div>
      {tab === "leads" ? <LeadQueue /> : <Campaigns />}
    </div>
  );
}

function LeadQueue() {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const queryClient = useQueryClient();
  const { values, update } = useUrlState({ tab: "", status: "", page: "1" }, (raw) => ({
    ...raw,
    status: LEAD_STATES.includes(raw.status) ? raw.status : "",
  }));
  const page = pageFrom(values.page);
  const leads = useQuery({
    queryKey: [...MESSAGING_KEY, "lead-ads", values.status, page],
    queryFn: () => fetchLeadAds({ status: values.status || undefined, page }),
    placeholderData: keepPreviousData,
  });
  const retry = useMutation({
    mutationFn: retryLead,
    onSettled: () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
  });
  const [assigning, setAssigning] = useState<LeadSubmission | null>(null);
  return (
    <Card title={t("messaging.marketing.leads.title")}>
      <p className="ui-hint mb-3">{t("messaging.marketing.leads.hint")}</p>
      <Filters>
        <SelectFilter
          label={t("messaging.marketing.leads.status")}
          value={values.status}
          onChange={(status) => update({ status, page: "1" })}
          options={[
            ["", t("common.all")],
            ...LEAD_STATES.map((code): [string, string] => [code, label("leadState", code)]),
          ]}
        />
      </Filters>
      <ErrorAlert error={leads.error} />
      {leads.isPending && <Spinner />}
      {leads.data && leads.data.results.length === 0 && (
        <EmptyState>{t("messaging.marketing.leads.empty")}</EmptyState>
      )}
      {leads.data && leads.data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="lead-ads-table">
            <thead>
              <tr>
                <th>{t("messaging.marketing.leads.received")}</th>
                <th>{t("messaging.marketing.leads.contact")}</th>
                <th>{t("messaging.marketing.leads.campaign")}</th>
                <th>{t("messaging.marketing.leads.status")}</th>
                <th>{t("messaging.marketing.leads.customer")}</th>
                <th>
                  <span className="sr-only">{t("team.col.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {leads.data.results.map((lead) => (
                <tr key={lead.id} data-testid={`lead-${lead.id}`}>
                  <td>
                    <DateTimeText value={lead.created_time ?? lead.created_at} />
                  </td>
                  <td>
                    <span className="font-medium">{lead.full_name || "—"}</span>
                    {lead.phone_masked && (
                      <bdi dir="ltr" className="block text-xs text-fg-muted">
                        {lead.phone_masked}
                      </bdi>
                    )}
                  </td>
                  <td>{lead.campaign_name || t("messaging.marketing.unnamedCampaign")}</td>
                  <td>
                    <Badge tone={LEAD_TONES[lead.status] ?? "neutral"}>
                      {label("leadState", lead.status)}
                    </Badge>
                  </td>
                  <td>{lead.customer?.full_name || "—"}</td>
                  <td className="text-end whitespace-nowrap">
                    {lead.status === "awaiting_assignment" && (
                      <Button
                        variant="secondary"
                        className="!px-2 !py-1 text-xs"
                        onClick={() => setAssigning(lead)}
                        data-testid={`lead-assign-${lead.id}`}
                      >
                        <UserRoundCheck aria-hidden className="size-3.5" />
                        {t("messaging.marketing.leads.assign")}
                      </Button>
                    )}
                    {(lead.status === "failed" || lead.status === "retrieval_not_approved") && (
                      <Button
                        variant="secondary"
                        className="!px-2 !py-1 text-xs"
                        onClick={() => retry.mutate(lead.id)}
                        disabled={retry.isPending}
                        data-testid={`lead-retry-${lead.id}`}
                      >
                        <RotateCcw aria-hidden className="size-3.5" />
                        {t("messaging.marketing.leads.retry")}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {retry.isError && <ErrorAlert error={retry.error} />}
      {leads.data && (
        <Pagination
          page={page}
          pageSize={leads.data.page_size}
          count={leads.data.count}
          onPage={(next) => update({ page: String(next) })}
        />
      )}
      <SideDrawer
        open={assigning !== null}
        onClose={() => setAssigning(null)}
        title={t("messaging.marketing.leads.assignTitle")}
        testId="lead-assign-drawer"
      >
        {assigning && <AssignLead lead={assigning} onDone={() => setAssigning(null)} />}
      </SideDrawer>
    </Card>
  );
}

function AssignLead({ lead, onDone }: { lead: LeadSubmission; onDone: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const staff = useAssignableStaff();
  const [userId, setUserId] = useState("");
  const save = useMutation({
    mutationFn: () => assignLead(lead.id, userId),
    onSettled: () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
  });
  return (
    <form
      className="space-y-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (userId && !save.isPending) save.mutate();
      }}
      data-testid="lead-assign-form"
    >
      <p className="text-sm">
        <span className="font-medium">{lead.full_name || "—"}</span>
        {lead.campaign_name ? ` · ${lead.campaign_name}` : ""}
      </p>
      <SelectField
        label={t("messaging.actions.employee")}
        value={userId}
        onChange={setUserId}
        empty={t("supervision.chooseEmployee")}
        options={(staff.data ?? []).map((person): [string, string] => [person.id, person.name])}
        testId="lead-assign-employee"
      />
      <p className="ui-hint">{t("messaging.marketing.leads.assignHint")}</p>
      {save.isSuccess && <Alert tone="success">{t("messaging.marketing.leads.assigned")}</Alert>}
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onDone}>
          {save.isSuccess ? t("messaging.close") : t("common.cancel")}
        </Button>
        <Button
          type="submit"
          disabled={!userId || save.isPending || save.isSuccess}
          data-testid="lead-assign-submit"
        >
          {t("messaging.marketing.leads.assign")}
        </Button>
      </FormActions>
    </form>
  );
}

function Campaigns() {
  const { t } = useTranslation();
  const [defaults] = useState(() => ({ tab: "", from: daysAgo(30), to: daysAgo(0) }));
  const { values, update } = useUrlState(defaults, (raw) => ({
    ...raw,
    from: dateOrEmpty(raw.from),
    to: dateOrEmpty(raw.to),
  }));
  const report = useQuery({
    queryKey: [...MESSAGING_KEY, "marketing", values.from, values.to],
    queryFn: () => fetchMarketing({ from: values.from || undefined, to: values.to || undefined }),
    placeholderData: keepPreviousData,
  });
  const rows = report.data?.campaigns ?? [];
  const totals = report.data?.totals ?? null;
  return (
    <Card title={t("messaging.marketing.campaigns.title")}>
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
      </Filters>
      <p className="ui-hint mb-3" data-testid="revenue-basis">
        {t("messaging.marketing.campaigns.revenueBasis")}
      </p>
      <ErrorAlert error={report.error} />
      {report.isPending && <Spinner />}
      {report.data && rows.length === 0 && (
        <EmptyState>{t("messaging.marketing.campaigns.empty")}</EmptyState>
      )}
      {rows.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="campaigns-table">
            <thead>
              <tr>
                <th>{t("messaging.marketing.campaigns.campaign")}</th>
                <th>{t("messaging.marketing.campaigns.spend")}</th>
                <th>{t("messaging.marketing.campaigns.leads")}</th>
                <th>{t("messaging.marketing.campaigns.costPerLead")}</th>
                <th>{t("messaging.marketing.campaigns.conversations")}</th>
                <th>{t("messaging.marketing.campaigns.opportunities")}</th>
                <th>{t("messaging.marketing.campaigns.quotations")}</th>
                <th>{t("messaging.marketing.campaigns.orders")}</th>
                <th>{t("messaging.marketing.campaigns.revenue")}</th>
                <th>{t("messaging.marketing.campaigns.return")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <CampaignLine key={row.campaign_id || row.campaign_name} row={row} />
              ))}
            </tbody>
            {totals && (
              <tfoot>
                <CampaignLine
                  total
                  row={{
                    campaign_id: "",
                    campaign_name: t("messaging.marketing.campaigns.total"),
                    spend: totals.spend ?? null,
                    currency: totals.currency || rows.find((row) => row.currency)?.currency || "",
                    leads: totals.leads ?? 0,
                    conversations: totals.conversations ?? 0,
                    opportunities: totals.opportunities ?? 0,
                    won: totals.won ?? 0,
                    quotations: totals.quotations ?? 0,
                    orders: totals.orders ?? 0,
                    revenue: totals.revenue ?? null,
                    cost_per_lead: totals.cost_per_lead ?? null,
                    return_on_spend: totals.return_on_spend ?? null,
                  }}
                />
              </tfoot>
            )}
          </table>
        </div>
      )}
    </Card>
  );
}

function CampaignLine({ row, total = false }: { row: CampaignRow; total?: boolean }) {
  const { t } = useTranslation();
  const currency = row.currency || null;
  return (
    <tr
      className={total ? "font-semibold" : undefined}
      data-testid={total ? "campaign-total" : undefined}
    >
      <td className={total ? "" : "font-medium"}>
        {row.campaign_name || t("messaging.marketing.unnamedCampaign")}
      </td>
      <td>
        <Money value={row.spend} currency={currency} />
      </td>
      <td>
        <Num value={row.leads} />
      </td>
      <td>
        <Money value={row.cost_per_lead} currency={currency} />
      </td>
      <td>
        <Num value={row.conversations} />
      </td>
      <td>
        <Num value={row.opportunities} />
        {row.won > 0 && (
          <span className="block text-xs text-fg-muted">
            {t("messaging.marketing.campaigns.won", { count: row.won })}
          </span>
        )}
      </td>
      <td>
        <Num value={row.quotations} />
      </td>
      <td>
        <Num value={row.orders} />
      </td>
      <td>
        <Money value={row.revenue} currency={currency} />
      </td>
      <td className="tabular-nums">
        {row.return_on_spend === null ? "—" : `${row.return_on_spend.toFixed(2)}×`}
      </td>
    </tr>
  );
}
