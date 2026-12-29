/**
 * Data review for Super Admins: the duplicate check of customer records, product matches, earlier
 * test confirmations, historical rows held for review and the acceptance-test cleanup. Every
 * decision is made by staff and confirmed with its consequence (B044); nothing here merges or
 * classifies records automatically.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCheck,
  Eraser,
  FileSpreadsheet,
  FlaskConical,
  PackageSearch,
  UserRoundSearch,
} from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
  useErrorMessage,
} from "../../components/ui";
import {
  createFromReview,
  decideSuggestion,
  dismissReview,
  fetchHeldRows,
  fetchIdentityReviews,
  fetchProductSuggestions,
  fetchTestRecords,
  linkReview,
  withdrawTestRecord,
  type IdentityReview,
  type ProductSuggestion,
} from "../../features/crm/api";
import {
  ChannelBadge,
  DateText,
  Filters,
  Ltr,
  Money,
  Pagination,
  ProductImage,
  SelectFilter,
  StageBadge,
  useBilingual,
  useCan,
  useListState,
} from "../../features/crm/components";
import { UatCleanup } from "../../features/crm/UatCleanup";
import { useUnsavedChanges } from "../../components/SideDrawer";
import { RecordLink } from "../../features/crm/drill";
import { unrecognised } from "../../lib/labels";

const PAGE_SIZE = 20;
const UAT_CLEANUP = "business.uat_cleanup";

function ReviewTabs() {
  const { t } = useTranslation();
  const can = useCan();
  const tabs = [
    ["/crm/review/identities", t("crm.review.identities"), UserRoundSearch],
    ["/crm/review/products", t("crm.review.products"), PackageSearch],
    ["/crm/review/test-records", t("crm.review.testRecords"), FlaskConical],
    ["/crm/review/historical", t("crm.review.historical"), FileSpreadsheet],
    // The cleanup is offered only to Super Admins holding its permission (enforced server-side).
    ...(can(UAT_CLEANUP)
      ? ([["/crm/review/cleanup", t("crm.review.cleanup"), Eraser]] as const)
      : []),
  ] as const;
  return (
    <nav aria-label={t("crm.nav.review")} className="flex flex-wrap gap-2">
      {tabs.map(([to, label, Icon]) => (
        <NavLink
          key={to}
          to={to}
          className={({ isActive }) =>
            `inline-flex items-center gap-2 rounded-control border px-3 py-1.5 text-sm font-medium ${
              isActive
                ? "border-gold bg-gold-soft/30 text-walnut"
                : "border-line bg-surface text-fg-muted hover:text-fg"
            }`
          }
        >
          <Icon aria-hidden className="size-4" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

function ReviewFrame({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      <PageHeader title={t("crm.nav.review")} description={t("crm.review.subtitle")} />
      <ReviewTabs />
      <Card title={title}>
        <p className="ui-hint mb-3">{description}</p>
        {children}
      </Card>
    </div>
  );
}

export function IdentityReviewPage() {
  const { t } = useTranslation();
  const { filters, update, page, setPage, channel } = useListState({ status: "open" });
  const query = useQuery({
    queryKey: ["crm", "review", "identities", channel, filters, page],
    queryFn: () => fetchIdentityReviews({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ReviewFrame title={t("crm.review.identities")} description={t("crm.review.identitiesHint")}>
      <Filters>
        <SelectFilter
          label={t("crm.columns.status")}
          value={filters.status}
          onChange={(status) => update({ status })}
          options={(["open", "linked", "created", "dismissed"] as const).map(
            (s) => [s, t(`crm.reviewStatus.${s}`)] as [string, string],
          )}
        />
      </Filters>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data &&
        (query.data.results.length === 0 ? (
          <EmptyState icon={CheckCheck}>{t("crm.empty.reviews")}</EmptyState>
        ) : (
          <ul className="space-y-4" data-testid="identity-reviews">
            {query.data.results.map((review) => (
              <IdentityReviewItem key={review.id} review={review} />
            ))}
          </ul>
        ))}
      {query.data && (
        <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
      )}
    </ReviewFrame>
  );
}

export function IdentityReviewItem({ review }: { review: IdentityReview }) {
  const { t } = useTranslation();
  const message = useErrorMessage();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const done = () => queryClient.invalidateQueries({ queryKey: ["crm"] });
  const link = useMutation({
    mutationFn: (customerId: string) => linkReview(review.id, customerId),
    onSuccess: done,
  });
  const create = useMutation({ mutationFn: () => createFromReview(review.id), onSuccess: done });
  // Dismissing asks for the reason first (kept in the audit trail). Confirming a record as a test
  // was retired (final B042 decision): acceptance-test records are removed only by the audited
  // Super Admin cleanup.
  const [dismissing, setDismissing] = useState<{ markTest: boolean; reason: string } | null>(null);
  const dismiss = useMutation({
    mutationFn: (input: { markTest: boolean; reason: string }) =>
      dismissReview(review.id, input.markTest, input.reason.trim()),
    onSuccess: done,
  });
  const busy = link.isPending || create.isPending || dismiss.isPending;
  // In the dashboard drawer, a decision being written or saved is protected from closing.
  useUnsavedChanges(busy || (dismissing !== null && dismissing.reason.trim() !== ""));
  const error = link.error ?? create.error ?? dismiss.error;
  // Linking and creating change customer records: each states its consequence first.
  const askLink = async (customerId: string, customerName: string) => {
    const answer = await confirm({
      title: t("crm.review.linkConfirmTitle"),
      message: t("crm.review.linkConfirmMessage", { name: customerName }),
      confirmLabel: t("crm.review.linkConfirm"),
    });
    if (answer.confirmed) link.mutate(customerId);
  };
  const askCreate = async () => {
    const answer = await confirm({
      title: t("crm.review.createConfirmTitle"),
      message: t("crm.review.createConfirmMessage"),
      confirmLabel: t("crm.review.createConfirm"),
    });
    if (answer.confirmed) create.mutate();
  };
  const record = review.record;
  const open = review.status === "open";
  // Already captured and linked (an earlier possible-test flag): only clearing the flag is offered;
  // linking or creating again is not.
  const linked = Boolean(review.linked_customer_id);
  return (
    <li className="rounded-card border border-line p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <ChannelBadge code={review.channel_code} />
        <Badge tone={review.reason === "suspected_test_record" ? "neutral" : "amber"}>
          {t(`crm.reviewReason.${review.reason}`, { defaultValue: unrecognised(t, review.reason) })}
        </Badge>
        <span className="text-xs text-fg-muted">
          {t(`crm.referenceType.${review.reference_type}`, { defaultValue: review.reference_type })}{" "}
          · <DateText value={review.created_at} />
        </span>
        {!open && <Badge tone="green">{t(`crm.reviewStatus.${review.status}`)}</Badge>}
      </div>
      {record && (
        <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className="text-xs text-fg-muted">{t("crm.columns.customer")}</dt>
            <dd>{record.name || "—"}</dd>
          </div>
          <div>
            <dt className="text-xs text-fg-muted">{t("crm.columns.phone")}</dt>
            <dd>{record.phone ? <Ltr>{record.phone}</Ltr> : "—"}</dd>
          </div>
          <div>
            <dt className="text-xs text-fg-muted">{t("crm.columns.email")}</dt>
            <dd className="truncate">{record.email ? <Ltr>{record.email}</Ltr> : "—"}</dd>
          </div>
          <div>
            <dt className="text-xs text-fg-muted">{t("crm.review.record")}</dt>
            <dd>
              {record.sale_key ? (
                <RecordLink to={{ kind: "sale", key: record.sale_key }}>
                  {t("crm.activity.sale")}
                </RecordLink>
              ) : record.quote_key ? (
                <RecordLink to={{ kind: "quote", key: record.quote_key }}>
                  {t("crm.activity.quote_request")}
                </RecordLink>
              ) : (
                t(`crm.referenceType.${review.reference_type}`, {
                  defaultValue: review.reference_type,
                })
              )}
            </dd>
          </div>
        </dl>
      )}
      {open && linked && review.linked_customer_id && (
        <p className="mt-2 text-sm" data-testid="review-linked">
          {t("crm.review.linkedTo")}{" "}
          <RecordLink to={{ kind: "customer", id: review.linked_customer_id }}>
            {review.linked_customer_name || t("crm.customers.unnamed")}
          </RecordLink>
        </p>
      )}
      {review.customer_id && !linked && (
        <p className="mt-2 text-sm">
          <RecordLink to={{ kind: "customer", id: review.customer_id }}>
            {t("crm.review.openCustomer")}
          </RecordLink>
        </p>
      )}
      {open && !linked && review.related_customers.length > 0 && (
        <div className="mt-3 space-y-2" data-testid="review-related-customers">
          <Alert tone="warning">
            <p>{t("crm.review.relatedCustomersHint")}</p>
          </Alert>
          <ul className="space-y-2">
            {review.related_customers.map((related) => (
              <li key={related.customer_id} className="flex flex-wrap items-center gap-3 text-sm">
                <RecordLink to={{ kind: "customer", id: related.customer_id }}>
                  {related.display_name || t("crm.customers.unnamed")}
                </RecordLink>
                {related.primary_phone && <Ltr>{related.primary_phone}</Ltr>}
                <StageBadge stage={related.lifecycle_stage} />
                <span className="text-xs text-fg-muted">
                  {t("crm.review.sharedContact", {
                    kinds: related.shared
                      .map((kind) =>
                        t(`crm.contactKind.${kind}`, { defaultValue: unrecognised(t, kind) }),
                      )
                      .join(" · "),
                  })}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open && !linked && review.candidate_customers.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="ui-label">{t("crm.review.candidates")}</p>
          <ul className="space-y-2">
            {review.candidate_customers.map((candidate) => (
              <li key={candidate.customer_id} className="flex flex-wrap items-center gap-3 text-sm">
                <RecordLink to={{ kind: "customer", id: candidate.customer_id }}>
                  {candidate.display_name || t("crm.customers.unnamed")}
                </RecordLink>
                {candidate.primary_phone && <Ltr>{candidate.primary_phone}</Ltr>}
                <StageBadge stage={candidate.lifecycle_stage} />
                <Button
                  variant="secondary"
                  disabled={busy}
                  onClick={() =>
                    void askLink(
                      candidate.customer_id,
                      candidate.display_name || t("crm.customers.unnamed"),
                    )
                  }
                >
                  {t("crm.review.linkTo")}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open && (
        <div className="mt-3 flex flex-wrap justify-end gap-2 border-t border-line pt-3">
          <Button
            variant="secondary"
            disabled={busy}
            aria-pressed={dismissing?.markTest === false}
            onClick={() => setDismissing({ markTest: false, reason: dismissing?.reason ?? "" })}
            data-testid="review-dismiss"
          >
            {linked ? t("crm.review.clearTestFlag") : t("crm.review.dismiss")}
          </Button>
          {!linked && (
            <Button variant="secondary" disabled={busy} onClick={() => void askCreate()}>
              {t("crm.review.createCustomer")}
            </Button>
          )}
        </div>
      )}
      {open && dismissing && (
        <form
          className="mt-3 flex flex-wrap items-end gap-3"
          noValidate
          data-testid="review-dismiss-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (dismissing.reason.trim() && !busy) dismiss.mutate(dismissing);
          }}
        >
          <label className="min-w-0 flex-1 basis-64 space-y-1">
            <span className="ui-label">
              {linked ? t("crm.review.clearTestFlagReason") : t("crm.review.dismissReason")}
            </span>
            <input
              className="ui-input w-full"
              maxLength={500}
              value={dismissing.reason}
              onChange={(event) => setDismissing({ ...dismissing, reason: event.target.value })}
            />
          </label>
          <Button variant="secondary" disabled={busy} onClick={() => setDismissing(null)}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={busy || !dismissing.reason.trim()}>
            {dismiss.isPending ? t("common.working") : t("crm.review.confirmDismiss")}
          </Button>
        </form>
      )}
      {error && (
        <div className="mt-3">
          <Alert>{message(error)}</Alert>
        </div>
      )}
      {dialog}
    </li>
  );
}

export function ProductReviewPage() {
  const { t } = useTranslation();
  const { page, setPage, channel } = useListState({});
  const query = useQuery({
    queryKey: ["crm", "review", "products", channel, page],
    queryFn: () => fetchProductSuggestions({ channel, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ReviewFrame title={t("crm.review.products")} description={t("crm.review.productsHint")}>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data &&
        (query.data.results.length === 0 ? (
          <EmptyState icon={CheckCheck}>{t("crm.empty.reviews")}</EmptyState>
        ) : (
          <ul className="space-y-3" data-testid="product-suggestions">
            {query.data.results.map((suggestion) => (
              <SuggestionItem key={suggestion.master_product_id} suggestion={suggestion} />
            ))}
          </ul>
        ))}
      {query.data && (
        <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
      )}
    </ReviewFrame>
  );
}

export function SuggestionItem({ suggestion }: { suggestion: ProductSuggestion }) {
  const { t } = useTranslation();
  const name = useBilingual();
  const message = useErrorMessage();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const decide = useMutation({
    mutationFn: (confirm: boolean) => decideSuggestion(suggestion.master_product_id, confirm),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["crm"] }),
  });
  useUnsavedChanges(decide.isPending);
  const ask = async (same: boolean) => {
    const answer = await confirm({
      title: same ? t("crm.review.sameConfirmTitle") : t("crm.review.differentConfirmTitle"),
      message: same ? t("crm.review.sameConfirmMessage") : t("crm.review.differentConfirmMessage"),
      confirmLabel: same ? t("crm.review.sameProduct") : t("crm.review.differentProducts"),
    });
    if (answer.confirmed) decide.mutate(same);
  };
  return (
    <li className="rounded-card border border-line p-3 sm:p-4">
      <p className="font-medium text-fg">
        {name(suggestion.name_ar, suggestion.name_en)}{" "}
        <span className="text-xs font-normal text-fg-muted">
          {t(`crm.masterKind.${suggestion.kind}`)}
        </span>
      </p>
      <ul className="mt-3 grid gap-3 md:grid-cols-2">
        {suggestion.links.map((link) => (
          <li key={link.link_id} className="flex gap-3 rounded-control bg-surface-2/60 p-3">
            <ProductImage url={link.image_url} alt={name(link.name_ar, link.name_en)} size="sm" />
            <div className="min-w-0 space-y-1 text-sm">
              <ChannelBadge code={link.channel_code} />
              <p>
                {link.product_key ? (
                  <RecordLink to={{ kind: "product", key: link.product_key }}>
                    {name(link.name_ar, link.name_en)}
                  </RecordLink>
                ) : (
                  name(link.name_ar, link.name_en)
                )}
              </p>
              <p className="text-fg-muted">
                <Money value={link.price_min} />
                {link.is_set &&
                  ` · ${
                    link.piece_count
                      ? t("crm.products.set", { count: link.piece_count })
                      : t("crm.products.setUnknown")
                  }`}
              </p>
              {(link.match_evidence?.signals ?? []).length > 0 && (
                <p className="text-xs text-fg-muted">
                  {(link.match_evidence?.signals ?? [])
                    .map((signal) => t(`crm.matchSignal.${signal}`, { defaultValue: signal }))
                    .join(" · ")}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap justify-end gap-2 border-t border-line pt-3">
        <Button variant="secondary" disabled={decide.isPending} onClick={() => void ask(false)}>
          {t("crm.review.differentProducts")}
        </Button>
        <Button disabled={decide.isPending} onClick={() => void ask(true)}>
          {t("crm.review.sameProduct")}
        </Button>
      </div>
      {decide.isError && (
        <div className="mt-3">
          <Alert>{message(decide.error)}</Alert>
        </div>
      )}
      {dialog}
    </li>
  );
}

export function TestRecordsPage() {
  const { t } = useTranslation();
  const message = useErrorMessage();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const { page, setPage, channel } = useListState({});
  const query = useQuery({
    queryKey: ["crm", "review", "tests", channel, page],
    queryFn: () => fetchTestRecords({ channel, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const withdraw = useMutation({
    mutationFn: withdrawTestRecord,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["crm"] }),
  });
  const askWithdraw = async (rowId: string, description: string) => {
    const answer = await confirm({
      title: t("crm.review.withdrawConfirmTitle"),
      message: t("crm.review.withdrawConfirmMessage", { record: description }),
      confirmLabel: t("crm.review.withdraw"),
    });
    if (answer.confirmed) withdraw.mutate(rowId);
  };
  return (
    <ReviewFrame title={t("crm.review.testRecords")} description={t("crm.review.testRecordsHint")}>
      <ErrorAlert error={query.error} />
      {withdraw.isError && <Alert>{message(withdraw.error)}</Alert>}
      {query.isPending && <Spinner />}
      {query.data &&
        (query.data.results.length === 0 ? (
          <EmptyState icon={FlaskConical}>{t("crm.empty.testRecords")}</EmptyState>
        ) : (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="test-records">
              <thead>
                <tr>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("crm.columns.source")}</th>
                  <th>{t("crm.review.record")}</th>
                  <th>{t("crm.review.note")}</th>
                  <th>{t("crm.columns.status")}</th>
                  <th>
                    <span className="sr-only">{t("crm.review.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => {
                  // A business description, never the internal reference of the website record.
                  const description = t(`crm.testEntity.${row.entity}`, {
                    defaultValue: unrecognised(t, row.entity),
                  });
                  return (
                    <tr key={row.id} data-testid="test-record">
                      <td>
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <ChannelBadge code={row.channel_code} />
                      </td>
                      <td>
                        <span className="block">{description}</span>
                        {row.entity === "order" && (
                          // Orders keep their channel key (channel:order id), so they open directly.
                          <RecordLink
                            to={{ kind: "sale", key: `${row.channel_code}:${row.source_pk}` }}
                          >
                            {t("crm.review.openOrder")}
                          </RecordLink>
                        )}
                      </td>
                      <td dir="auto">{row.reason || "—"}</td>
                      <td>
                        <Badge tone={row.status === "active" ? "neutral" : "amber"}>
                          {t(`crm.testStatus.${row.status}`, {
                            defaultValue: unrecognised(t, row.status),
                          })}
                        </Badge>
                      </td>
                      <td className="text-end">
                        {row.status === "active" && (
                          <Button
                            variant="secondary"
                            disabled={withdraw.isPending}
                            onClick={() => void askWithdraw(row.id, description)}
                            data-testid="test-record-withdraw"
                          >
                            {t("crm.review.withdraw")}
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ))}
      {query.data && (
        <Pagination page={page} pageSize={PAGE_SIZE} count={query.data.count} onPage={setPage} />
      )}
      {dialog}
    </ReviewFrame>
  );
}

export function HeldHistoricalPage() {
  const { t } = useTranslation();
  const { filters, update, page, setPage } = useListState({ reason: "" });
  const query = useQuery({
    queryKey: ["crm", "review", "historical", filters, page],
    queryFn: () => fetchHeldRows({ ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ReviewFrame title={t("crm.review.historical")} description={t("crm.review.historicalHint")}>
      {/* Read-only on purpose: the held rows are protected by owner decision. */}
      <div className="mb-3">
        <Alert tone="info">
          <span data-testid="held-protected">{t("crm.review.historicalProtected")}</span>
        </Alert>
      </div>
      <Filters>
        <SelectFilter
          label={t("crm.review.reason")}
          value={filters.reason}
          onChange={(reason) => update({ reason })}
          options={[
            ["", t("common.all")],
            ...(query.data?.reasons ?? []).map(
              (r) =>
                [
                  r.reason,
                  `${t(`crm.heldReason.${r.reason}`, { defaultValue: unrecognised(t, r.reason) })} (${r.n})`,
                ] as [string, string],
            ),
          ]}
        />
      </Filters>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data &&
        (query.data.results.length === 0 ? (
          <EmptyState icon={FileSpreadsheet}>{t("crm.empty.reviews")}</EmptyState>
        ) : (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="held-rows">
              <thead>
                <tr>
                  <th>{t("crm.review.sheet")}</th>
                  <th>{t("crm.review.rowInFile")}</th>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("crm.review.invoice")}</th>
                  <th>{t("crm.columns.customer")}</th>
                  <th>{t("crm.columns.phone")}</th>
                  <th>{t("crm.columns.amount")}</th>
                  <th>{t("crm.review.reason")}</th>
                </tr>
              </thead>
              <tbody>
                {query.data.results.map((row) => (
                  <tr key={row.id}>
                    <td className="text-xs text-fg-muted">
                      <span dir="auto">{row.sheet_name}</span>
                    </td>
                    <td className="text-xs text-fg-muted tabular-nums">{row.row_number}</td>
                    <td>{row.sale_date ? <DateText value={row.sale_date} /> : "—"}</td>
                    <td>{row.invoice_number ? <Ltr>{row.invoice_number}</Ltr> : "—"}</td>
                    <td>{row.customer_name || "—"}</td>
                    <td>{row.phone_original ? <Ltr>{row.phone_original}</Ltr> : "—"}</td>
                    <td>{row.net_amount ? <Money value={Number(row.net_amount)} /> : "—"}</td>
                    <td>
                      <Badge tone="amber">
                        {t(`crm.heldReason.${row.resolution_reason}`, {
                          defaultValue: unrecognised(t, row.resolution_reason),
                        })}
                      </Badge>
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
    </ReviewFrame>
  );
}

/** Acceptance-test cleanup (Super Admin, `business.uat_cleanup`): route `/crm/review/cleanup`. */
export function UatCleanupPage() {
  const { t } = useTranslation();
  return (
    <ReviewFrame title={t("crm.review.cleanup")} description={t("crm.review.cleanupHint")}>
      <UatCleanup />
    </ReviewFrame>
  );
}
