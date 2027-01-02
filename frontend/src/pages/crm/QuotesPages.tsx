/** Quotation requests (awaiting assignment until an assignment rule exists) and opportunities. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileQuestion, Target } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import {
  Alert,
  Badge,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import {
  fetchOpportunities,
  fetchOpportunity,
  fetchQuote,
  fetchQuotes,
  type OpportunityDetail,
} from "../../features/crm/api";
import { useLang } from "../../features/calls/components";
import {
  ChannelBadge,
  DateFilter,
  DateText,
  Filters,
  Item,
  Ltr,
  Num,
  Pagination,
  PERM,
  SearchBox,
  SelectFilter,
  TestBadge,
  useBilingual,
  useCan,
  useListState,
} from "../../features/crm/components";
import { formatDateTime } from "../../lib/format";
import { AccessError } from "../../features/crm/access";
import { RecordLink } from "../../features/crm/drill";
import { BackLink } from "./CustomersPages";
import { unrecognised } from "../../lib/labels";
import {
  ActionBar,
  CodeBadge,
  CollapsibleCard,
  Fact,
  FACTS_CLASS,
  SALES_DOCUMENT_READERS,
  useDeskPermissions,
  useHasAny,
} from "../../features/orders/components";
import { fetchOpportunityDocuments } from "../../features/orders/opportunityDocuments";
import { QuoteAssignmentCard } from "./QuoteAssignment";
import { OpportunityPipelineCard } from "./OpportunityPipeline";

const PAGE_SIZE = 25;

export function QuotesPage() {
  const { t } = useTranslation();
  const name = useBilingual();
  const { filters, update, page, setPage, channel } = useListState({
    include_test: "false",
    open_only: "",
    q: "",
    date_from: "",
    date_to: "",
  });
  const query = useQuery({
    queryKey: ["crm", "quotes", channel, filters, page],
    queryFn: () => fetchQuotes({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader title={t("crm.nav.quotes")} description={t("crm.quotes.subtitle")} />
      <Alert tone="info">{t("crm.quotes.assignmentNote")}</Alert>
      <Card>
        <Filters>
          <SearchBox
            label={t("crm.quotes.search")}
            value={filters.q}
            onChange={(q) => update({ q })}
          />
          <SelectFilter
            label={t("crm.columns.status")}
            value={filters.open_only}
            onChange={(open_only) => update({ open_only })}
            options={[
              ["", t("common.all")],
              ["true", t("crm.quotes.openOnly")],
            ]}
          />
          <DateFilter
            label={t("crm.quotes.dateFrom")}
            value={filters.date_from}
            onChange={(date_from) => update({ date_from })}
          />
          <DateFilter
            label={t("crm.quotes.dateTo")}
            value={filters.date_to}
            onChange={(date_to) => update({ date_to })}
          />
          <SelectFilter
            label={t("crm.quotes.show")}
            value={filters.include_test}
            onChange={(include_test) => update({ include_test })}
            options={[
              ["false", t("crm.quotes.businessOnly")],
              ["true", t("crm.quotes.includeTests")],
            ]}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={FileQuestion}>{t("crm.empty.quotes")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="quotes-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.date")}</th>
                    <th>{t("crm.columns.reference")}</th>
                    <th>{t("crm.columns.source")}</th>
                    <th>{t("crm.columns.customer")}</th>
                    <th>{t("crm.columns.product")}</th>
                    <th className="text-end">{t("crm.products.quantity")}</th>
                    <th>{t("crm.columns.status")}</th>
                    <th>{t("crm.quoteAssignment.assignedTo")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.quote_key}>
                      <td className="whitespace-nowrap">
                        <DateText value={row.requested_at} />
                      </td>
                      <td>
                        <RecordLink to={{ kind: "quote", key: row.quote_key }} testId="quote-open">
                          <Ltr>{row.source_reference || "—"}</Ltr>
                        </RecordLink>
                        {row.is_test && (
                          <span className="ms-2">
                            <TestBadge />
                          </span>
                        )}
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} />
                      </td>
                      <td>
                        {row.customer_id ? (
                          <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                            {row.customer_name || t("crm.customers.unnamed")}
                          </RecordLink>
                        ) : (
                          <span className="text-fg-muted">{t("crm.quotes.unmatched")}</span>
                        )}
                      </td>
                      <td>
                        {row.product_key ? (
                          <RecordLink to={{ kind: "product", key: row.product_key }}>
                            {name(row.product_name_ar, row.product_name_en)}
                          </RecordLink>
                        ) : (
                          t("crm.quotes.general")
                        )}
                      </td>
                      <td className="text-end tabular-nums">
                        <Num value={row.quantity} />
                      </td>
                      <td>
                        <Badge>
                          {t(`crm.activityStatus.${(row.source_status ?? "").toLowerCase()}`, {
                            defaultValue: unrecognised(t, row.source_status),
                          })}
                        </Badge>
                      </td>
                      <td data-testid="quote-assigned-to">
                        {row.assignment ? (
                          row.assignment.owner.full_name
                        ) : (
                          <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

/**
 * Next steps for a website quote request: prepare a quotation in the Engagement Center (sales
 * desk employees) or continue with the linked customer in the sales workspace. Nothing is
 * written back to the website.
 */
function QuoteActions({
  quoteKey,
  customerId,
  opportunityId,
}: {
  quoteKey: string;
  customerId: string | null | undefined;
  opportunityId: string | null | undefined;
}) {
  const { t } = useTranslation();
  const perms = useDeskPermissions();
  const can = useCan();
  if (!perms.manage_orders) return null;
  const quotation = new URLSearchParams({ quote: quoteKey });
  if (customerId) quotation.set("customer", customerId);
  const workspace = new URLSearchParams();
  if (customerId) workspace.set("customer", customerId);
  if (opportunityId) workspace.set("opportunity", opportunityId);
  return (
    <div data-testid="quote-actions">
      <ActionBar>
        <Link
          to={`/crm/quotations/new?${quotation.toString()}`}
          className="ui-btn-primary"
          data-testid="quote-create-quotation"
        >
          {t("crm.quotes.createQuotation")}
        </Link>
        {customerId && can(PERM.customers) && (
          <Link
            to={`/crm/workspace?${workspace.toString()}`}
            className="ui-btn-secondary"
            data-testid="quote-continue-workspace"
          >
            {t("crm.quotes.continueWorkspace")}
          </Link>
        )}
      </ActionBar>
      <p className="ui-hint mt-2">{t("crm.quotes.createQuotationNote")}</p>
    </div>
  );
}

function hasEntries(value: unknown): boolean {
  return !!value && typeof value === "object" && Object.keys(value).length > 0;
}

function humanise(key: string): string {
  const words = key.replaceAll(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Structured request details as a readable list: translated labels where known, nested values as
 * nested lists (never raw JSON). */
function JsonList({ value }: { value: unknown }) {
  const { t } = useTranslation();
  if (!value || typeof value !== "object") return null;
  if (Array.isArray(value)) {
    const items = value.filter((v) => v !== null && v !== "");
    if (items.length === 0) return null;
    return (
      <ul className="list-inside list-disc space-y-1 text-sm">
        {items.map((v, index) => (
          <li key={index}>{typeof v === "object" ? <JsonList value={v} /> : String(v)}</li>
        ))}
      </ul>
    );
  }
  const entries = Object.entries(value as Record<string, unknown>).filter(
    ([, v]) =>
      v !== null && v !== "" && (typeof v !== "object" || Object.keys(v as object).length > 0),
  );
  if (entries.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm">
      {entries.map(([key, v]) => (
        <li key={key}>
          <span className="text-fg-muted">
            {t(`crm.quotes.field.${key}`, { defaultValue: humanise(key) })}:{" "}
          </span>
          {typeof v === "object" ? (
            <div className="ms-4">
              <JsonList value={v} />
            </div>
          ) : typeof v === "boolean" ? (
            t(v ? "crm.common.yes" : "crm.common.no")
          ) : (
            String(v)
          )}
        </li>
      ))}
    </ul>
  );
}

export function QuoteDetailPage() {
  const { quoteKey = "" } = useParams();
  return <QuoteDetailView quoteKey={quoteKey} />;
}

/** Quotation request details: the quote page and the dashboard drawer (one column there). */
export function QuoteDetailView({
  quoteKey,
  layout = "page",
}: {
  quoteKey: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const can = useCan();
  const page = layout === "page";
  const query = useQuery({
    queryKey: ["crm", "quote", quoteKey],
    queryFn: () => fetchQuote(quoteKey),
  });
  const data = query.data;
  const detail = data?.detail;
  const heading = data
    ? t("crm.quotes.request", { reference: data.source_reference || "—" })
    : t("crm.quotes.details");
  return (
    <div className="space-y-5">
      {page ? (
        <PageHeader
          title={heading}
          actions={<BackLink to="/crm/quotes" label={t("crm.nav.quotes")} />}
        />
      ) : (
        <h3 className="text-base font-semibold text-fg">{heading}</h3>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <div className={page ? "grid items-start gap-5 xl:grid-cols-3" : "grid gap-5"}>
          <div className={page ? "min-w-0 space-y-5 xl:col-span-2" : "space-y-5"}>
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={data.channel_code} />
                  {data.is_test && <TestBadge />}
                  {!data.opportunity_id && <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>}
                </span>
              }
            >
              <dl className={FACTS_CLASS}>
                <Fact label={t("crm.columns.date")}>
                  {data.requested_at ? formatDateTime(data.requested_at, lang) : "—"}
                </Fact>
                <Fact label={t("crm.columns.product")}>
                  {data.product_key ? (
                    <RecordLink to={{ kind: "product", key: data.product_key }}>
                      {name(data.product_name_ar, data.product_name_en)}
                    </RecordLink>
                  ) : (
                    t("crm.quotes.general")
                  )}
                </Fact>
                {(detail?.finish_name_ar || detail?.finish_name_en) && (
                  <Fact label={t("crm.quotes.finish")}>
                    {name(detail?.finish_name_ar, detail?.finish_name_en)}
                  </Fact>
                )}
                <Fact label={t("crm.products.quantity")}>
                  <Num value={data.quantity} />
                </Fact>
                <Fact label={t("crm.quotes.confidential")}>
                  {data.confidential ? t("common.yes") : t("common.no")}
                </Fact>
                <Fact label={t("crm.columns.customer")}>
                  {data.customer_id && can(PERM.customers) ? (
                    <RecordLink to={{ kind: "customer", id: data.customer_id }}>
                      {data.customer_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  ) : data.customer_id ? (
                    data.customer_name || t("crm.customers.unnamed")
                  ) : (
                    t("crm.quotes.unmatched")
                  )}
                </Fact>
                <Fact label={t("crm.quotes.opportunity")}>
                  {data.opportunity_id ? (
                    <RecordLink
                      to={{ kind: "opportunity", id: data.opportunity_id }}
                      testId="quote-opportunity"
                    >
                      {t("crm.quotes.viewOpportunity")}
                    </RecordLink>
                  ) : (
                    <span className="text-fg-muted">{t("crm.quotes.noOpportunity")}</span>
                  )}
                </Fact>
              </dl>
              {detail?.message && (
                <div className="mt-4 space-y-1 border-t border-line pt-3">
                  <p className="ui-label">{t("crm.quotes.message")}</p>
                  <p className="text-sm whitespace-pre-line">{detail.message}</p>
                </div>
              )}
              {hasEntries(detail?.request_details) && (
                <div className="mt-4 space-y-1 border-t border-line pt-3">
                  <p className="ui-label">{t("crm.quotes.additionalDetails")}</p>
                  <JsonList value={detail?.request_details} />
                </div>
              )}
              {hasEntries(detail?.personalization) && (
                <div className="mt-4 space-y-1 border-t border-line pt-3">
                  <p className="ui-label">{t("crm.quotes.personalisation")}</p>
                  <JsonList value={detail?.personalization} />
                </div>
              )}
              <QuoteActions
                quoteKey={quoteKey}
                customerId={data.customer_id}
                opportunityId={data.opportunity_id}
              />
            </Card>
            {data.identity_review && (
              <Alert tone="warning">
                {t("crm.quotes.underReview", {
                  reason: t(`crm.reviewReason.${data.identity_review.reason}`, {
                    defaultValue: unrecognised(t, data.identity_review.reason),
                  }),
                })}{" "}
                {can(PERM.review) && page && (
                  <Link to="/crm/review/identities" className="ui-link">
                    {t("crm.review.identities")}
                  </Link>
                )}
              </Alert>
            )}
            {!page && (
              <QuoteAssignmentCard
                quoteKey={quoteKey}
                assignment={data.assignment}
                canAssign={data.can_assign}
              />
            )}
          </div>
          {page && (
            <QuoteAssignmentCard
              quoteKey={quoteKey}
              assignment={data.assignment}
              canAssign={data.can_assign}
            />
          )}
          {detail && (
            <Card title={t("crm.quotes.contact")}>
              <dl className="ui-dl grid-cols-2 gap-x-6 gap-y-3 xl:grid-cols-1">
                {detail.contact_name && (
                  <Item label={t("crm.columns.customer")}>{detail.contact_name}</Item>
                )}
                {detail.organization && (
                  <Item label={t("crm.customers.organization")}>{detail.organization}</Item>
                )}
                {detail.contact_phone && (
                  <Item label={t("crm.columns.phone")}>
                    <Ltr>{detail.contact_phone}</Ltr>
                  </Item>
                )}
                {detail.contact_email && (
                  <Item label={t("crm.columns.email")}>
                    <Ltr>{detail.contact_email}</Ltr>
                  </Item>
                )}
                {detail.country && <Item label={t("crm.quotes.country")}>{detail.country}</Item>}
              </dl>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

export function OpportunitiesPage() {
  const { t } = useTranslation();
  const { filters, update, page, setPage, channel } = useListState({ status: "" });
  // An edited link never sends an unknown status.
  const status = ["open", "won", "lost"].includes(filters.status) ? filters.status : "";
  const query = useQuery({
    queryKey: ["crm", "opportunities", channel, status, page],
    queryFn: () => fetchOpportunities({ channel, status, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.opportunities")}
        description={t("crm.opportunities.subtitle")}
      />
      <Card>
        <div className="mb-4 flex flex-wrap items-end gap-3">
          <label className="space-y-1">
            <span className="ui-label">{t("crm.columns.status")}</span>
            <select
              className="ui-select"
              value={status}
              onChange={(event) => update({ status: event.target.value })}
              data-testid="opportunity-status-filter"
            >
              <option value="">{t("crm.opportunities.allStatuses")}</option>
              {["open", "won", "lost"].map((value) => (
                <option key={value} value={value}>
                  {t(`crm.opportunityStatus.${value}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={Target}>{t("crm.empty.opportunities")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.date")}</th>
                    <th>{t("crm.columns.customer")}</th>
                    <th>{t("crm.columns.type")}</th>
                    <th>{t("crm.opportunities.interest")}</th>
                    <th>{t("crm.columns.status")}</th>
                    <th>{t("crm.opportunities.followUp")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <RecordLink
                          to={{ kind: "opportunity", id: row.id }}
                          testId="opportunity-open"
                          label={t("crm.opportunities.open")}
                        >
                          <DateText value={row.created_at} />
                        </RecordLink>
                      </td>
                      <td>
                        {row.customer_id ? (
                          <RecordLink to={{ kind: "customer", id: row.customer_id }}>
                            {row.customer_name || t("crm.customers.unnamed")}
                          </RecordLink>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {t(`crm.opportunityKind.${row.kind}`, {
                          defaultValue: unrecognised(t, row.kind),
                        })}
                      </td>
                      <td className="max-w-80 truncate">{row.interest_summary || "—"}</td>
                      <td>
                        <Badge>
                          {t(`crm.opportunityStatus.${row.status}`, {
                            defaultValue: unrecognised(t, row.status),
                          })}
                        </Badge>
                      </td>
                      <td>
                        <DateText value={row.follow_up_due_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        {query.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
        )}
      </Card>
    </div>
  );
}

/**
 * One opportunity (record drawer): who it is for, where it came from, its owner, the quotation
 * requests assigned to it, the call it was captured in (with the agent's note) and its recorded
 * dates. Only recorded facts are shown: no probability, forecast or expected revenue.
 */
export function OpportunityDetailView({ opportunityId }: { opportunityId: string }) {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const can = useCan();
  const query = useQuery({
    queryKey: ["crm", "opportunity", opportunityId],
    queryFn: () => fetchOpportunity(opportunityId),
  });
  const data = query.data;
  const time = (value: string | null | undefined) => (value ? formatDateTime(value, lang) : "—");
  return (
    <div className="space-y-4" data-testid="opportunity-detail">
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <>
          <h3 className="text-base font-semibold text-fg">
            {t(`crm.opportunityKind.${data.kind}`, { defaultValue: unrecognised(t, data.kind) })}
          </h3>
          <Card
            title={
              <span className="flex flex-wrap items-center gap-2">
                {data.channel_code && <ChannelBadge code={data.channel_code} />}
                <Badge
                  tone={
                    data.status === "open" ? "amber" : data.status === "won" ? "green" : "neutral"
                  }
                >
                  {t(`crm.opportunityStatus.${data.status}`, {
                    defaultValue: unrecognised(t, data.status),
                  })}
                </Badge>
                {data.is_test && <TestBadge />}
              </span>
            }
          >
            <dl className={FACTS_CLASS}>
              <Fact label={t("crm.columns.customer")}>
                {data.customer_id && can(PERM.customers) ? (
                  <RecordLink to={{ kind: "customer", id: data.customer_id }}>
                    {data.customer_name || t("crm.customers.unnamed")}
                  </RecordLink>
                ) : (
                  data.customer_name ||
                  data.contact_name || (
                    <span className="text-fg-muted">{t("crm.opportunities.noCustomer")}</span>
                  )
                )}
              </Fact>
              <Fact label={t("crm.opportunities.source")}>
                {t(`crm.opportunitySource.${data.source_channel}`, {
                  defaultValue: data.source_channel,
                })}
              </Fact>
              <Fact label={t("crm.opportunities.interest")} wide>
                {data.interest_summary || "—"}
              </Fact>
              <Fact label={t("crm.opportunities.owner")}>{data.owner_name || "—"}</Fact>
              <Fact label={t("crm.opportunities.createdBy")}>{data.created_by_name || "—"}</Fact>
              <Fact label={t("crm.opportunities.nextFollowUp")}>
                <FollowUp data={data} />
              </Fact>
            </dl>
            <p className="ui-hint mt-3">{t("crm.opportunities.valueNote")}</p>
          </Card>

          <OpportunityPipelineCard data={data} />

          <OpportunityDocumentsCard opportunityId={data.id} customerId={data.customer_id} />

          <Card title={t("crm.opportunities.quotes")}>
            {data.quote_requests.length === 0 ? (
              <p className="ui-hint">{t("crm.opportunities.noQuotes")}</p>
            ) : (
              <ul className="space-y-2 text-sm" data-testid="opportunity-quotes">
                {data.quote_requests.map((quote) => (
                  <li key={quote.quote_key} className="flex flex-wrap items-center gap-3">
                    <RecordLink to={{ kind: "quote", key: quote.quote_key }}>
                      <Ltr>{quote.source_reference || t("crm.drill.openRecord")}</Ltr>
                    </RecordLink>
                    <DateText value={quote.requested_at} />
                    {quote.product_key ? (
                      <RecordLink to={{ kind: "product", key: quote.product_key }}>
                        {name(quote.product_name_ar, quote.product_name_en)}
                      </RecordLink>
                    ) : (
                      <span>{t("crm.quotes.general")}</span>
                    )}
                    {quote.quantity !== null && (
                      <span className="text-fg-muted">
                        {t("crm.products.quantity")}: <Num value={quote.quantity} />
                      </span>
                    )}
                    {quote.is_test && <TestBadge />}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card title={t("crm.opportunities.originCall")}>
            {data.origin_call ? (
              <dl className={FACTS_CLASS} data-testid="opportunity-call">
                <Fact label={t("history.startedAt")}>
                  {can(VIEW_OPERATIONS) ? (
                    <RecordLink to={{ kind: "call", id: data.origin_call.id, scope: "all" }}>
                      {time(data.origin_call.started_at)}
                    </RecordLink>
                  ) : (
                    time(data.origin_call.started_at)
                  )}
                </Fact>
                <Fact label={t("history.columns.agent")}>{data.origin_call.agent_name || "—"}</Fact>
                <Fact label={t("outcome.choose")}>
                  {data.origin_call.outcome
                    ? t(`outcome.options.${data.origin_call.outcome}`, {
                        defaultValue: unrecognised(t, data.origin_call.outcome),
                      })
                    : "—"}
                </Fact>
                <Fact label={t("outcome.note")} wide>
                  {data.origin_call.note ? (
                    <span className="whitespace-pre-wrap">{data.origin_call.note}</span>
                  ) : (
                    "—"
                  )}
                </Fact>
              </dl>
            ) : (
              <p className="ui-hint">{t("crm.opportunities.noCall")}</p>
            )}
          </Card>

          <CollapsibleCard title={t("crm.opportunities.history")}>
            <OpportunityHistory data={data} />
          </CollapsibleCard>
        </>
      )}
    </div>
  );
}

const VIEW_OPERATIONS = "calls.view_operations";

/**
 * Native quotations, reservations and orders prepared for an opportunity (sales desk readers),
 * with a shortcut to continue the conversation in the sales workspace. Separate from the
 * opportunity's next follow-up date shown above.
 */
function OpportunityDocumentsCard({
  opportunityId,
  customerId,
}: {
  opportunityId: string;
  customerId: string | null | undefined;
}) {
  const { t } = useTranslation();
  const hasAny = useHasAny();
  const can = useCan();
  const perms = useDeskPermissions();
  const readable = hasAny(SALES_DOCUMENT_READERS);
  const query = useQuery({
    queryKey: ["orders", "opportunity-documents", opportunityId],
    queryFn: () => fetchOpportunityDocuments(opportunityId),
    enabled: readable,
  });
  if (!readable) return null;
  const docs = query.data;
  const rows = docs
    ? [
        ...docs.quotations.map((d) => ({
          id: d.id,
          number: d.number,
          target: { kind: "quotation" as const, id: d.id },
          kind: t("orders.nav.quotations"),
          badge: <CodeBadge group="quotationStatus" code={d.status} />,
          created: d.created_at,
        })),
        ...docs.reservations.map((d) => ({
          id: d.id,
          number: d.number,
          target: { kind: "reservation" as const, id: d.id },
          kind: t("orders.nav.reservations"),
          badge: <CodeBadge group="reservationStatus" code={d.status} />,
          created: d.created_at,
        })),
        ...docs.orders.map((d) => ({
          id: d.id,
          number: d.number,
          target: { kind: "order" as const, id: d.id },
          kind: t("orders.nav.orders"),
          badge: <CodeBadge group="orderStatus" code={d.status} />,
          created: d.created_at,
        })),
      ]
    : [];
  const workspace =
    customerId && perms.manage_orders && can(PERM.customers)
      ? `/crm/workspace?customer=${customerId}&opportunity=${opportunityId}`
      : null;
  return (
    <Card
      title={t("crm.opportunities.documents")}
      actions={
        workspace ? (
          <Link
            to={workspace}
            className="ui-btn-secondary"
            data-testid="opportunity-continue-workspace"
          >
            {t("crm.opportunities.continueWorkspace")}
          </Link>
        ) : undefined
      }
    >
      <p className="ui-hint mb-3">{t("crm.opportunities.documentsHint")}</p>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {docs &&
        (rows.length === 0 ? (
          <p className="ui-hint">{t("crm.opportunities.noDocuments")}</p>
        ) : (
          <ul className="space-y-2 text-sm" data-testid="opportunity-documents">
            {rows.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-3">
                <span className="text-fg-muted">{row.kind}</span>
                <RecordLink to={row.target}>
                  <bdi dir="ltr">{row.number}</bdi>
                </RecordLink>
                {row.badge}
                <DateText value={row.created} />
              </li>
            ))}
          </ul>
        ))}
    </Card>
  );
}

function FollowUp({ data }: { data: OpportunityDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  if (!data.follow_up_due_at) return <>{t("crm.opportunities.noFollowUp")}</>;
  if (data.follow_up_done_at) {
    return (
      <>
        {t("crm.opportunities.followUpDone", {
          time: formatDateTime(data.follow_up_done_at, lang),
        })}
      </>
    );
  }
  return (
    <>{t("crm.opportunities.followUpDue", { time: formatDateTime(data.follow_up_due_at, lang) })}</>
  );
}

/** Recorded dates of the opportunity in order (no events are inferred). */
function OpportunityHistory({ data }: { data: OpportunityDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const entries: { at: string; label: ReactNode }[] = [
    { at: data.created_at, label: t("crm.opportunities.events.created") },
  ];
  if (data.follow_up_due_at)
    entries.push({ at: data.follow_up_due_at, label: t("crm.opportunities.events.followUpDue") });
  if (data.follow_up_done_at)
    entries.push({ at: data.follow_up_done_at, label: t("crm.opportunities.events.followUpDone") });
  if (data.closed_at)
    entries.push({
      at: data.closed_at,
      label: t("crm.opportunities.events.closed", {
        status: t(`crm.opportunityStatus.${data.status}`, {
          defaultValue: unrecognised(t, data.status),
        }),
      }),
    });
  entries.sort((a, b) => a.at.localeCompare(b.at));
  return (
    <ol className="space-y-2 text-sm" data-testid="opportunity-history">
      {entries.map((entry) => (
        <li key={`${entry.at}-${String(entry.label)}`} className="flex flex-wrap gap-x-3">
          <span className="text-fg-muted tabular-nums">{formatDateTime(entry.at, lang)}</span>
          <span className="font-medium">{entry.label}</span>
        </li>
      ))}
    </ol>
  );
}

/** A quotation request assigned to the signed-in employee, opened from their follow-up list
 * (D-C): what was requested, without links to screens their role cannot open. */
export function AssignedQuoteDetails({ quoteKey }: { quoteKey: string }) {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const query = useQuery({
    queryKey: ["crm", "quote", quoteKey],
    queryFn: () => fetchQuote(quoteKey),
  });
  const data = query.data;
  const detail = data?.detail;
  return (
    <div
      className="mt-2 space-y-2 rounded-card border border-line p-3 text-sm"
      data-testid="assigned-quote"
    >
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <>
          <p className="font-medium text-fg">
            {t("crm.quotes.request", { reference: data.source_reference || "—" })}
          </p>
          <dl className={FACTS_CLASS}>
            <Item label={t("crm.columns.date")}>
              {data.requested_at ? formatDateTime(data.requested_at, lang) : "—"}
            </Item>
            <Item label={t("crm.columns.product")}>
              {data.product_key
                ? name(data.product_name_ar, data.product_name_en)
                : t("crm.quotes.general")}
            </Item>
            <Item label={t("crm.products.quantity")}>
              <Num value={data.quantity} />
            </Item>
            {detail?.organization && (
              <Item label={t("crm.customers.organization")}>{detail.organization}</Item>
            )}
            {detail?.contact_email && (
              <Item label={t("crm.columns.email")}>
                <Ltr>{detail.contact_email}</Ltr>
              </Item>
            )}
          </dl>
          {detail?.message && <p className="whitespace-pre-line">{detail.message}</p>}
          {hasEntries(detail?.request_details) && <JsonList value={detail?.request_details} />}
          <p className="ui-hint">{t("crm.quoteAssignment.pricingOnWebsite")}</p>
        </>
      )}
    </div>
  );
}
