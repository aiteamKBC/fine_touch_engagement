/** Quotation requests (awaiting assignment until an assignment rule exists) and opportunities. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileQuestion, Target } from "lucide-react";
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
import { fetchOpportunities, fetchQuote, fetchQuotes } from "../../features/crm/api";
import { useLang } from "../../features/calls/components";
import {
  ChannelBadge,
  DateText,
  Filters,
  Item,
  Ltr,
  Num,
  Pagination,
  PERM,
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

const PAGE_SIZE = 25;

export function QuotesPage() {
  const { t } = useTranslation();
  const name = useBilingual();
  const { filters, update, page, setPage, channel } = useListState({ include_test: "false" });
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
                    <th>{t("crm.products.quantity")}</th>
                    <th>{t("crm.columns.status")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.quote_key}>
                      <td>
                        <DateText value={row.requested_at} />
                      </td>
                      <td>
                        <Link
                          to={`/crm/quotes/${encodeURIComponent(row.quote_key)}`}
                          className="ui-link"
                        >
                          <Ltr>{row.source_reference || "—"}</Ltr>
                        </Link>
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
                          <Link to={`/crm/customers/${row.customer_id}`} className="ui-link">
                            {row.customer_name || t("crm.customers.unnamed")}
                          </Link>
                        ) : (
                          <span className="text-fg-muted">{t("crm.quotes.unmatched")}</span>
                        )}
                      </td>
                      <td>
                        {row.product_key
                          ? name(row.product_name_ar, row.product_name_en)
                          : t("crm.quotes.general")}
                      </td>
                      <td>
                        <Num value={row.quantity} />
                      </td>
                      <td>
                        {row.awaiting_assignment ? (
                          <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>
                        ) : (
                          <Badge>
                            {t(`crm.activityStatus.${(row.source_status ?? "").toLowerCase()}`, {
                              defaultValue: row.source_status ?? "—",
                            })}
                          </Badge>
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
    <div className="space-y-6">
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
        <div className={page ? "grid gap-6 xl:grid-cols-3" : "grid gap-6"}>
          <div className={page ? "space-y-6 xl:col-span-2" : "space-y-6"}>
            <Card
              title={
                <span className="flex flex-wrap items-center gap-2">
                  <ChannelBadge code={data.channel_code} />
                  {data.is_test && <TestBadge />}
                  {!data.opportunity_id && <Badge tone="amber">{t("crm.quotes.awaiting")}</Badge>}
                </span>
              }
            >
              <dl className="ui-dl">
                <Item label={t("crm.columns.date")}>
                  {data.requested_at ? formatDateTime(data.requested_at, lang) : "—"}
                </Item>
                <Item label={t("crm.columns.product")}>
                  {data.product_key ? (
                    <RecordLink to={{ kind: "product", key: data.product_key }}>
                      {name(data.product_name_ar, data.product_name_en)}
                    </RecordLink>
                  ) : (
                    t("crm.quotes.general")
                  )}
                </Item>
                {(detail?.finish_name_ar || detail?.finish_name_en) && (
                  <Item label={t("crm.quotes.finish")}>
                    {name(detail?.finish_name_ar, detail?.finish_name_en)}
                  </Item>
                )}
                <Item label={t("crm.products.quantity")}>
                  <Num value={data.quantity} />
                </Item>
                <Item label={t("crm.quotes.confidential")}>
                  {data.confidential ? t("common.yes") : t("common.no")}
                </Item>
                <Item label={t("crm.columns.customer")}>
                  {data.customer_id ? (
                    <RecordLink to={{ kind: "customer", id: data.customer_id }}>
                      {data.customer_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  ) : (
                    t("crm.quotes.unmatched")
                  )}
                </Item>
              </dl>
              {detail?.message && (
                <div className="mt-5 space-y-1.5">
                  <p className="ui-label">{t("crm.quotes.message")}</p>
                  <p className="text-sm whitespace-pre-line">{detail.message}</p>
                </div>
              )}
              {hasEntries(detail?.request_details) && (
                <div className="mt-5 space-y-1.5">
                  <p className="ui-label">{t("crm.quotes.additionalDetails")}</p>
                  <JsonList value={detail?.request_details} />
                </div>
              )}
              {hasEntries(detail?.personalization) && (
                <div className="mt-5 space-y-1.5">
                  <p className="ui-label">{t("crm.quotes.personalisation")}</p>
                  <JsonList value={detail?.personalization} />
                </div>
              )}
            </Card>
            {data.identity_review && (
              <Alert tone="warning">
                {t("crm.quotes.underReview", {
                  reason: t(`crm.reviewReason.${data.identity_review.reason}`, {
                    defaultValue: data.identity_review.reason,
                  }),
                })}{" "}
                {can(PERM.review) && page && (
                  <Link to="/crm/review/identities" className="ui-link">
                    {t("crm.review.identities")}
                  </Link>
                )}
              </Alert>
            )}
          </div>
          {detail && (
            <Card title={t("crm.quotes.contact")}>
              <dl className="space-y-3 text-sm">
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
  const { page, setPage, channel } = useListState({});
  const query = useQuery({
    queryKey: ["crm", "opportunities", channel, page],
    queryFn: () => fetchOpportunities({ channel, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.opportunities")}
        description={t("crm.opportunities.subtitle")}
      />
      <Card>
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
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        {row.customer_id ? (
                          <Link to={`/crm/customers/${row.customer_id}`} className="ui-link">
                            {row.customer_name || t("crm.customers.unnamed")}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>{t(`crm.opportunityKind.${row.kind}`, { defaultValue: row.kind })}</td>
                      <td className="max-w-80 truncate">{row.interest_summary || "—"}</td>
                      <td>
                        <Badge>
                          {t(`crm.opportunityStatus.${row.status}`, { defaultValue: row.status })}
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
