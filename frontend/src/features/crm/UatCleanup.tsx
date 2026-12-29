/**
 * Acceptance-test cleanup for Super Admins (`business.uat_cleanup`; B042 final decision, B044
 * screen). Records are never classified as tests automatically: the Super Admin searches the
 * existing sales, website quote requests and customers and adds each record by hand. Nothing is
 * ever pre-selected or suggested.
 *
 * Flow: explicit selection → "Check impact" (read-only preview: blockers, warnings, impact and a
 * confirmation token) → required reason → danger confirmation → apply with the token of the latest
 * preview. Changing the selection after a preview requires a new preview. Every rule is checked
 * again by the server (apps/business/uat_cleanup.py); nothing is deleted and a batch can be
 * restored with a reason.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eraser, Plus, RotateCcw, Search, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  Spinner,
  useErrorMessage,
} from "../../components/ui";
import { ApiError } from "../../lib/http";
import {
  applyUatCleanup,
  fetchCustomers,
  fetchQuotes,
  fetchSales,
  fetchUatBatches,
  previewUatCleanup,
  restoreUatBatch,
  UAT_REASON_MAX,
  UAT_REASON_MIN,
  type UatPreview,
  type UatRecordRef,
} from "./api";
import { useChannel } from "./channel";
import {
  ChannelBadge,
  DateFilter,
  DateText,
  Ltr,
  Money,
  Pagination,
  SearchBox,
  SelectFilter,
  StageBadge,
  useBilingual,
} from "./components";

const PAGE_SIZE = 10;
const HISTORICAL_SOURCE = "historical_import";

/** A record the Super Admin added, with the description shown in the selection. */
export interface SelectedRecord extends UatRecordRef {
  title: string;
  detail: string;
}

const id = (record: UatRecordRef) => `${record.kind}:${record.key}`;
const signature = (records: UatRecordRef[]) => records.map(id).sort().join("|");

type Source = "sales" | "quotes" | "customers";

export function UatCleanup() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [selection, setSelection] = useState<SelectedRecord[]>([]);
  const [checked, setChecked] = useState<{ data: UatPreview; signature: string } | null>(null);
  const [reason, setReason] = useState("");
  const [applied, setApplied] = useState<number | null>(null);
  const message = useUatErrorMessage();

  const current = signature(selection);
  const fresh = checked !== null && checked.signature === current;
  const preview = useMutation({
    mutationFn: (records: UatRecordRef[]) => previewUatCleanup(records),
    onSuccess: (data, records) => setChecked({ data, signature: signature(records) }),
  });
  const apply = useMutation({
    mutationFn: applyUatCleanup,
    onSuccess: async (result) => {
      setApplied(result.records);
      setSelection([]);
      setChecked(null);
      setReason("");
      await queryClient.invalidateQueries({ queryKey: ["crm"] });
    },
    onError: (error) => {
      // The records changed since the preview: the old token is no longer valid.
      if (error instanceof ApiError && error.code === "preview_changed") setChecked(null);
    },
  });

  const add = (record: SelectedRecord) => {
    setApplied(null);
    setSelection((items) => (items.some((i) => id(i) === id(record)) ? items : [...items, record]));
  };
  const remove = (record: UatRecordRef) =>
    setSelection((items) => items.filter((i) => id(i) !== id(record)));
  const selected = new Set(selection.map(id));

  const data = checked && checked.signature === current ? checked.data : null;
  const notInstalled = Boolean(data?.blockers.some((b) => b.code === "cleanup_not_installed"));
  const trimmed = reason.trim();
  const reasonOk = trimmed.length >= UAT_REASON_MIN && trimmed.length <= UAT_REASON_MAX;
  const canApply =
    data !== null && data.blockers.length === 0 && reasonOk && !apply.isPending && !notInstalled;

  const ask = async () => {
    if (!data) return;
    const answer = await confirm({
      title: t("crm.uat.confirmTitle"),
      message: (
        <span data-testid="uat-confirm-message">
          {t("crm.uat.confirmMessage", {
            sales: data.impact.sales,
            quotes: data.impact.quote_requests,
            customers: data.impact.customers,
          })}
        </span>
      ),
      confirmLabel: t("crm.uat.apply"),
      tone: "danger",
    });
    if (!answer.confirmed) return;
    apply.mutate({
      records: selection.map(({ kind, key }) => ({ kind, key })),
      reason: trimmed,
      confirmation_token: data.confirmation_token,
    });
  };

  return (
    <div className="space-y-4" data-testid="uat-cleanup">
      <Explanation />
      {applied !== null && (
        <Alert tone="success">
          <span data-testid="uat-applied">{t("crm.uat.applied", { count: applied })}</span>
        </Alert>
      )}
      <RecordSearch selected={selected} onAdd={add} />

      <Card title={t("crm.uat.selectionTitle")}>
        {selection.length === 0 ? (
          <p className="ui-hint" data-testid="uat-selection-empty">
            {t("crm.uat.selectionEmpty")}
          </p>
        ) : (
          <ul className="divide-y divide-line" data-testid="uat-selection">
            {selection.map((record) => (
              <SelectionRow
                key={id(record)}
                record={record}
                preview={data}
                onRemove={() => remove(record)}
              />
            ))}
          </ul>
        )}
        {checked !== null && !fresh && selection.length > 0 && (
          <div className="mt-3">
            <Alert tone="warning">
              <span data-testid="uat-preview-stale">{t("crm.uat.previewStale")}</span>
            </Alert>
          </div>
        )}
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button
            variant="secondary"
            disabled={selection.length === 0 || preview.isPending}
            onClick={() => preview.mutate(selection.map(({ kind, key }) => ({ kind, key })))}
            data-testid="uat-check"
          >
            <Search aria-hidden className="size-4" />
            {preview.isPending ? t("common.working") : t("crm.uat.check")}
          </Button>
        </div>
        {preview.isError && (
          <div className="mt-3">
            <Alert>{message(preview.error)}</Alert>
          </div>
        )}
      </Card>

      {data && (
        <Card title={t("crm.uat.impactTitle")}>
          <div className="space-y-3" data-testid="uat-preview">
            {notInstalled && (
              <Alert tone="info">
                <span data-testid="uat-not-installed">{t("crm.uat.notInstalled")}</span>
              </Alert>
            )}
            {data.blockers.length > 0 && !notInstalled && (
              <Alert>
                <span data-testid="uat-blocked">{t("crm.uat.blocked")}</span>
              </Alert>
            )}
            <Impact preview={data} />
            {data.blockers.length === 0 && (
              <>
                <label className="block space-y-1">
                  <span className="ui-label">{t("crm.uat.reason")}</span>
                  <textarea
                    className="ui-input min-h-20 w-full"
                    maxLength={UAT_REASON_MAX}
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                    data-testid="uat-reason"
                  />
                  <span className="ui-hint">
                    {t("crm.uat.reasonHint", { min: UAT_REASON_MIN, max: UAT_REASON_MAX })}
                  </span>
                </label>
                {/* Destructive and confirmed: set apart at the end, never the default action. */}
                <div className="flex justify-end border-t border-line pt-3">
                  <Button
                    variant="danger"
                    disabled={!canApply}
                    onClick={() => void ask()}
                    data-testid="uat-apply"
                  >
                    <Eraser aria-hidden className="size-4" />
                    {apply.isPending ? t("common.working") : t("crm.uat.apply")}
                  </Button>
                </div>
              </>
            )}
          </div>
        </Card>
      )}
      {apply.isError && <Alert>{message(apply.error)}</Alert>}

      <History />
      {dialog}
    </div>
  );
}

/** Error text: a cleanup code explains why, other codes use the shared messages. */
function useUatErrorMessage() {
  const { t, i18n } = useTranslation();
  const generic = useErrorMessage();
  return (error: unknown) => {
    if (error instanceof ApiError) {
      for (const prefix of ["crm.uat.blocker", "crm.uat.error"]) {
        const key = `${prefix}.${error.code}`;
        if (i18n.exists(key)) return t(key);
      }
    }
    return generic(error);
  };
}

function Explanation() {
  const { t } = useTranslation();
  return (
    <Card title={t("crm.uat.aboutTitle")}>
      <div className="grid gap-3 text-sm md:grid-cols-2" data-testid="uat-explanation">
        <div className="space-y-1.5">
          <p className="ui-label">{t("crm.uat.whatTitle")}</p>
          <ul className="list-disc space-y-1 ps-5">
            <li>{t("crm.uat.what1")}</li>
            <li>{t("crm.uat.what2")}</li>
            <li>{t("crm.uat.what3")}</li>
            <li>{t("crm.uat.what4")}</li>
          </ul>
        </div>
        <div className="space-y-1.5">
          <p className="ui-label">{t("crm.uat.protectedTitle")}</p>
          <ul className="list-disc space-y-1 ps-5">
            <li>{t("crm.uat.protected1")}</li>
            <li>{t("crm.uat.protected2")}</li>
            <li>{t("crm.uat.protected3")}</li>
          </ul>
        </div>
      </div>
    </Card>
  );
}

/** Search the existing lists; each result is added by hand. Nothing is pre-selected. */
function RecordSearch({
  selected,
  onAdd,
}: {
  selected: Set<string>;
  onAdd: (record: SelectedRecord) => void;
}) {
  const { t } = useTranslation();
  const { channels, channelName } = useChannel();
  const [source, setSource] = useState<Source>("sales");
  const [q, setQ] = useState("");
  const [channel, setChannel] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const change = (patch: () => void) => {
    patch();
    setPage(1);
  };
  const websites = channels.map((c) => [c.code, channelName(c.code)] as [string, string]);
  const channelOptions: [string, string][] =
    source === "sales"
      ? [
          ["", t("crm.channel.all")],
          ["websites", channelName("websites")],
          ...websites,
          ["direct", channelName("direct")],
          ["historical", channelName("historical")],
        ]
      : [["", t("crm.channel.all")], ...websites];
  const sources: [Source, string][] = [
    ["sales", t("crm.uat.sourceSales")],
    ["quotes", t("crm.uat.sourceQuotes")],
    ["customers", t("crm.uat.sourceCustomers")],
  ];
  return (
    <Card title={t("crm.uat.searchTitle")}>
      <p className="ui-hint mb-3">{t("crm.uat.searchHint")}</p>
      <div
        role="tablist"
        aria-label={t("crm.uat.searchTitle")}
        className="mb-3 flex flex-wrap gap-2"
      >
        {sources.map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={source === value}
            className={`rounded-control border px-3 py-1.5 text-sm font-medium ${
              source === value
                ? "border-gold bg-gold-soft/30 text-walnut"
                : "border-line bg-surface text-fg-muted hover:text-fg"
            }`}
            onClick={() =>
              change(() => {
                setSource(value);
                setChannel("");
              })
            }
            data-testid={`uat-source-${value}`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <SearchBox
          label={source === "quotes" ? t("crm.uat.searchQuotesLabel") : t("crm.uat.searchLabel")}
          value={q}
          onChange={(value) => change(() => setQ(value))}
        />
        <SelectFilter
          label={t("crm.uat.channelLabel")}
          value={channel}
          onChange={(value) => change(() => setChannel(value))}
          options={channelOptions}
        />
        {source !== "customers" && (
          <>
            <DateFilter
              label={t("crm.uat.dateFrom")}
              value={dateFrom}
              onChange={(value) => change(() => setDateFrom(value))}
            />
            <DateFilter
              label={t("crm.uat.dateTo")}
              value={dateTo}
              onChange={(value) => change(() => setDateTo(value))}
            />
          </>
        )}
      </div>
      {source === "sales" && (
        <SalesResults
          params={{ q, channel, date_from: dateFrom, date_to: dateTo, page }}
          selected={selected}
          onAdd={onAdd}
          onPage={setPage}
        />
      )}
      {source === "quotes" && (
        <QuoteResults
          params={{ q, channel, date_from: dateFrom, date_to: dateTo, page }}
          selected={selected}
          onAdd={onAdd}
          onPage={setPage}
        />
      )}
      {source === "customers" && (
        <CustomerResults
          params={{ q, channel, page }}
          selected={selected}
          onAdd={onAdd}
          onPage={setPage}
        />
      )}
    </Card>
  );
}

interface ResultsProps<P> {
  params: P & { page: number };
  selected: Set<string>;
  onAdd: (record: SelectedRecord) => void;
  onPage: (page: number) => void;
}

function AddButton({
  record,
  selected,
  onAdd,
}: {
  record: SelectedRecord;
  selected: Set<string>;
  onAdd: (record: SelectedRecord) => void;
}) {
  const { t } = useTranslation();
  const added = selected.has(id(record));
  return (
    <Button
      variant="secondary"
      disabled={added}
      onClick={() => onAdd(record)}
      data-testid="uat-add"
    >
      <Plus aria-hidden className="size-4" />
      {added ? t("crm.uat.added") : t("crm.uat.add")}
    </Button>
  );
}

function ResultList({
  pending,
  error,
  count,
  page,
  onPage,
  children,
}: {
  pending: boolean;
  error: unknown;
  count: number | undefined;
  page: number;
  onPage: (page: number) => void;
  children: React.ReactNode;
}) {
  const { t } = useTranslation();
  if (error) return <ErrorAlert error={error} />;
  if (pending) return <Spinner />;
  if (!count) return <EmptyState icon={Search}>{t("crm.uat.noResults")}</EmptyState>;
  return (
    <>
      <ul
        className="divide-y divide-line rounded-card border border-line"
        data-testid="uat-results"
      >
        {children}
      </ul>
      <Pagination page={page} pageSize={PAGE_SIZE} count={count} onPage={onPage} />
    </>
  );
}

function SalesResults({
  params,
  selected,
  onAdd,
  onPage,
}: ResultsProps<{ q: string; channel: string; date_from: string; date_to: string }>) {
  const { t } = useTranslation();
  const { channelName } = useChannel();
  const query = useQuery({
    queryKey: ["crm", "uat-search", "sales", params],
    queryFn: () => fetchSales({ ...params, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ResultList
      pending={query.isPending}
      error={query.error}
      count={query.data?.count}
      page={params.page}
      onPage={onPage}
    >
      {query.data?.results.map((row) => {
        const historical = row.source_system === HISTORICAL_SOURCE;
        const source =
          !row.channel_code && row.source_system === "engagement_center"
            ? channelName("direct")
            : channelName(row.channel_code);
        const record: SelectedRecord = {
          kind: "sale",
          key: row.sale_key,
          title: row.source_reference
            ? t("crm.uat.saleWithReference", { reference: row.source_reference })
            : t("crm.uat.sale"),
          detail: [source, row.customer_name, row.sale_date].filter(Boolean).join(" · "),
        };
        return (
          <li
            key={row.sale_key}
            className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 text-sm"
          >
            <div className="min-w-0 space-y-1">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-fg">{record.title}</span>
                <ChannelBadge code={row.channel_code} source={row.source_system} />
                <span className="text-fg-muted">{row.customer_name || "—"}</span>
              </p>
              <p className="text-xs text-fg-muted">
                <DateText value={row.sale_at ?? row.sale_date} /> ·{" "}
                <Money value={row.net_amount} currency={row.currency} />
              </p>
            </div>
            {historical ? (
              <span className="max-w-sm text-xs text-fg-muted" data-testid="uat-ineligible">
                {t("crm.uat.blocker.historical_record")}
              </span>
            ) : (
              <AddButton record={record} selected={selected} onAdd={onAdd} />
            )}
          </li>
        );
      })}
    </ResultList>
  );
}

function QuoteResults({
  params,
  selected,
  onAdd,
  onPage,
}: ResultsProps<{ q: string; channel: string; date_from: string; date_to: string }>) {
  const { t } = useTranslation();
  const name = useBilingual();
  const { channelName } = useChannel();
  const query = useQuery({
    queryKey: ["crm", "uat-search", "quotes", params],
    queryFn: () => fetchQuotes({ ...params, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ResultList
      pending={query.isPending}
      error={query.error}
      count={query.data?.count}
      page={params.page}
      onPage={onPage}
    >
      {query.data?.results.map((row) => {
        const product = name(row.product_name_ar ?? "", row.product_name_en ?? "");
        const record: SelectedRecord = {
          kind: "quote_request",
          key: row.quote_key,
          title: row.source_reference
            ? t("crm.uat.quoteWithReference", { reference: row.source_reference })
            : t("crm.uat.quote"),
          detail: [channelName(row.channel_code), row.customer_name, product]
            .filter(Boolean)
            .join(" · "),
        };
        return (
          <li
            key={row.quote_key}
            className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 text-sm"
          >
            <div className="min-w-0 space-y-1">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-fg">{record.title}</span>
                <ChannelBadge code={row.channel_code} />
                <span className="text-fg-muted">{row.customer_name || "—"}</span>
              </p>
              <p className="text-xs text-fg-muted">
                <DateText value={row.requested_at} />
                {product ? ` · ${product}` : ""}
              </p>
            </div>
            <AddButton record={record} selected={selected} onAdd={onAdd} />
          </li>
        );
      })}
    </ResultList>
  );
}

function CustomerResults({
  params,
  selected,
  onAdd,
  onPage,
}: ResultsProps<{ q: string; channel: string }>) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["crm", "uat-search", "customers", params],
    queryFn: () => fetchCustomers({ ...params, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  return (
    <ResultList
      pending={query.isPending}
      error={query.error}
      count={query.data?.count}
      page={params.page}
      onPage={onPage}
    >
      {query.data?.results.map((row) => {
        const record: SelectedRecord = {
          kind: "customer",
          key: row.customer_id,
          title: row.display_name || t("crm.customers.unnamed"),
          detail: [t("crm.uat.customer"), row.primary_phone].filter(Boolean).join(" · "),
        };
        return (
          <li
            key={row.customer_id}
            className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 text-sm"
          >
            <div className="min-w-0 space-y-1">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-fg">{record.title}</span>
                <StageBadge stage={row.lifecycle_stage} />
              </p>
              <p className="text-xs text-fg-muted">
                {row.primary_phone ? <Ltr>{row.primary_phone}</Ltr> : "—"} ·{" "}
                <DateText value={row.created_at} />
              </p>
            </div>
            <AddButton record={record} selected={selected} onAdd={onAdd} />
          </li>
        );
      })}
    </ResultList>
  );
}

function SelectionRow({
  record,
  preview,
  onRemove,
}: {
  record: SelectedRecord;
  preview: UatPreview | null;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const mine = (issue: { kind: string; key: string }) =>
    issue.kind === record.kind && issue.key === record.key;
  const blockers = preview?.blockers.filter(mine) ?? [];
  const warnings = preview?.warnings.filter(mine) ?? [];
  const item = preview?.records.find(mine);
  const unselected = {
    sales: item?.unselected_sales ?? 0,
    quotes: item?.unselected_quote_requests ?? 0,
  };
  return (
    <li className="space-y-2 py-3 text-sm" data-testid="uat-selected">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-fg-muted">{t(`crm.uat.kind.${record.kind}`)}</span>
            <span className="font-medium text-fg">{record.title}</span>
            {preview &&
              (blockers.length > 0 ? (
                <Badge tone="red">{t("crm.uat.statusProtected")}</Badge>
              ) : (
                <Badge tone="green">{t("crm.uat.statusReady")}</Badge>
              ))}
          </p>
          {record.detail && <p className="text-xs text-fg-muted">{record.detail}</p>}
        </div>
        <Button variant="secondary" onClick={onRemove} data-testid="uat-remove">
          <X aria-hidden className="size-4" />
          {t("crm.uat.remove")}
        </Button>
      </div>
      {blockers.map((issue) => (
        <p key={issue.code} className="text-danger" data-testid={`uat-blocker-${issue.code}`}>
          {t(`crm.uat.blocker.${issue.code}`, { defaultValue: t("crm.uat.blocker.other") })}
          {issue.code === "customer_has_unselected_records" && (
            <> {t("crm.uat.unselectedCounts", unselected)}</>
          )}
        </p>
      ))}
      {warnings.map((issue) => (
        <p key={issue.code} className="text-walnut" data-testid={`uat-warning-${issue.code}`}>
          {t(`crm.uat.warning.${issue.code}`, { defaultValue: t("crm.uat.warning.other") })}
        </p>
      ))}
    </li>
  );
}

/** Amounts per currency, from the selected sales (amounts are never added across currencies). */
function perCurrency(preview: UatPreview) {
  const totals = new Map<string, { order: number; collected: number }>();
  for (const item of preview.records) {
    if (item.kind !== "sale" || item.net_amount === null) continue;
    const currency = item.currency || "";
    const entry = totals.get(currency) ?? { order: 0, collected: 0 };
    entry.order += item.net_amount ?? 0;
    entry.collected += item.collected_amount ?? 0;
    totals.set(currency, entry);
  }
  return [...totals.entries()];
}

function Impact({ preview }: { preview: UatPreview }) {
  const { t } = useTranslation();
  const { impact } = preview;
  const amounts = perCurrency(preview);
  const single = amounts.length === 1 ? amounts[0]?.[0] || null : null;
  const counts: [string, number][] = [
    [t("crm.uat.impactSales"), impact.sales],
    [t("crm.uat.impactConfirmed"), impact.confirmed_sales],
    [t("crm.uat.impactPurchases"), impact.purchases],
    [t("crm.uat.impactQuotes"), impact.quote_requests],
    [t("crm.uat.impactCustomers"), impact.customers],
  ];
  return (
    <div className="space-y-3" data-testid="uat-impact">
      <p className="ui-label">{t("crm.uat.impactHint")}</p>
      <dl className="ui-dl">
        {counts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {amounts.length > 0 && (
        <table className="ui-table w-full text-sm" data-testid="uat-amounts">
          <thead>
            <tr>
              <th scope="col">{t("crm.uat.currency")}</th>
              <th scope="col">{t("crm.uat.orderValue")}</th>
              <th scope="col">{t("crm.uat.collected")}</th>
            </tr>
          </thead>
          <tbody>
            {amounts.map(([currency, value]) => (
              <tr key={currency || "none"}>
                <th scope="row">{currency || t("crm.uat.currencyUnknown")}</th>
                <td>
                  <Money value={value.order} currency={currency || null} />
                </td>
                <td>
                  <Money value={value.collected} currency={currency || null} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {amounts.length === 1 && impact.confirmed_sales > 0 && (
        <p className="text-sm text-fg-muted">
          {t("crm.uat.confirmedValue")}{" "}
          <Money value={impact.confirmed_sales_value} currency={single} /> ·{" "}
          {t("crm.uat.receivables")} <Money value={impact.receivables_value} currency={single} />
        </p>
      )}
    </div>
  );
}

function History() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const message = useUatErrorMessage();
  const [short, setShort] = useState(false);
  const query = useQuery({ queryKey: ["crm", "uat-batches"], queryFn: fetchUatBatches });
  const restore = useMutation({
    mutationFn: (input: { batchId: string; reason: string }) =>
      restoreUatBatch(input.batchId, input.reason),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["crm"] }),
  });
  const ask = async (
    batchId: string,
    counts: { sales: number; quotes: number; customers: number },
  ) => {
    setShort(false);
    const answer = await confirm({
      title: t("crm.uat.restoreTitle"),
      message: t("crm.uat.restoreMessage", counts),
      confirmLabel: t("crm.uat.restore"),
      tone: "danger",
      reason: { label: t("crm.uat.restoreReason"), required: true, maxLength: UAT_REASON_MAX },
    });
    if (!answer.confirmed) return;
    if (answer.reason.length < UAT_REASON_MIN) {
      setShort(true);
      return;
    }
    restore.mutate({ batchId, reason: answer.reason });
  };
  const rows = query.data?.results ?? [];
  return (
    <Card title={t("crm.uat.historyTitle")}>
      <ErrorAlert error={query.error} />
      {short && <Alert>{t("crm.uat.reasonTooShort", { min: UAT_REASON_MIN })}</Alert>}
      {restore.isError && <Alert>{message(restore.error)}</Alert>}
      {query.isPending ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <p className="ui-hint" data-testid="uat-history-empty">
          {t("crm.uat.historyEmpty")}
        </p>
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="uat-history">
            <thead>
              <tr>
                <th>{t("crm.columns.date")}</th>
                <th>{t("crm.uat.reasonColumn")}</th>
                <th>{t("crm.uat.recordsColumn")}</th>
                <th>{t("crm.columns.status")}</th>
                <th>
                  <span className="sr-only">{t("crm.review.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((batch) => {
                const counts = {
                  sales: batch.sales,
                  quotes: batch.quote_requests,
                  customers: batch.customers,
                };
                return (
                  <tr key={batch.batch_id} data-testid="uat-batch">
                    <td>
                      <DateText value={batch.cleaned_at} />
                    </td>
                    <td dir="auto">{batch.reason}</td>
                    <td className="text-xs">{t("crm.uat.batchCounts", counts)}</td>
                    <td>
                      <Badge tone={batch.restored ? "neutral" : "amber"}>
                        {batch.restored ? t("crm.uat.restored") : t("crm.uat.removed")}
                      </Badge>
                    </td>
                    <td className="text-end">
                      {!batch.restored && (
                        <Button
                          variant="secondary"
                          disabled={restore.isPending}
                          onClick={() => void ask(batch.batch_id, counts)}
                          data-testid="uat-restore"
                        >
                          <RotateCcw aria-hidden className="size-4" />
                          {t("crm.uat.restore")}
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {dialog}
    </Card>
  );
}
