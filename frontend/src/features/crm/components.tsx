/**
 * Presentational building blocks shared by the business CRM screens. No business rules here:
 * values, statuses and permissions come from the backend.
 */
import { ChevronLeft, ChevronRight, ImageOff, Search } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { Badge, Button } from "../../components/ui";
import { formatCompact, formatDate, formatMoney, formatNumber } from "../../lib/format";
import { useSession } from "../auth/api";
import { useLang } from "../calls/components";
import { useChannel } from "./channel";
import { unrecognised } from "../../lib/labels";

type Tone = "neutral" | "green" | "amber" | "red" | "sky";

export function Money({
  value,
  currency,
}: {
  value: number | null | undefined;
  currency?: string | null;
}) {
  const lang = useLang();
  return (
    <bdi dir="ltr" className="tabular-nums whitespace-nowrap">
      {formatMoney(value, lang, currency || null)}
    </bdi>
  );
}

export function Num({ value }: { value: number | null | undefined }) {
  const lang = useLang();
  return (
    <span className="tabular-nums">
      {value === null || value === undefined ? "—" : formatNumber(value, lang)}
    </span>
  );
}

export function DateText({ value }: { value: string | null | undefined }) {
  const lang = useLang();
  return (
    <span className="whitespace-nowrap tabular-nums">{value ? formatDate(value, lang) : "—"}</span>
  );
}

/** Phone numbers and e-mail addresses are always left-to-right. */
export function Ltr({ children }: { children: ReactNode }) {
  return (
    <bdi dir="ltr" className="whitespace-nowrap">
      {children}
    </bdi>
  );
}

/**
 * Where a record comes from: its website channel, direct sales (orders created by employees in the
 * Engagement Center, source "engagement_center") or the historical data.
 */
export function ChannelBadge({
  code,
  source,
}: {
  code: string | null | undefined;
  source?: string | null;
}) {
  const { channelName } = useChannel();
  if (!code && source === "engagement_center") {
    return <Badge tone="sky">{channelName("direct")}</Badge>;
  }
  return <Badge tone={code ? "sky" : "neutral"}>{channelName(code)}</Badge>;
}

const ORDER_TONES: Record<string, Tone> = {
  completed: "green",
  open: "amber",
  cancelled: "neutral",
  returned: "red",
  unknown: "neutral",
};
const PAYMENT_TONES: Record<string, Tone> = {
  paid: "green",
  unpaid: "amber",
  refunded: "red",
  failed: "red",
  unknown: "neutral",
};

export function OrderStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={ORDER_TONES[status] ?? "neutral"}>
      {t(`crm.orderStatus.${status}`, { defaultValue: unrecognised(t, status) })}
    </Badge>
  );
}

export function PaymentStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={PAYMENT_TONES[status] ?? "neutral"}>
      {t(`crm.paymentStatus.${status}`, { defaultValue: unrecognised(t, status) })}
    </Badge>
  );
}

export function StageBadge({ stage }: { stage: string }) {
  const { t } = useTranslation();
  const tone: Tone = stage === "repeat_customer" ? "green" : stage === "customer" ? "sky" : "amber";
  return (
    <Badge tone={tone}>{t(`crm.stage.${stage}`, { defaultValue: unrecognised(t, stage) })}</Badge>
  );
}

const ACCOUNT_TONES: Record<string, "neutral" | "green" | "amber" | "red"> = {
  active: "green",
  disabled: "amber",
  deleted: "red",
  none: "neutral",
  unknown: "neutral",
};

/** A website account's status, only as the website records it (unknown when it does not). */
export function AccountStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={ACCOUNT_TONES[status] ?? "neutral"}>
      {t(`crm.accountStatus.${status}`, { defaultValue: unrecognised(t, status) })}
    </Badge>
  );
}

/** A record the website no longer has: kept in the CRM with its last recorded details. */
export function RemovedFromWebsiteBadge() {
  const { t } = useTranslation();
  return <Badge tone="neutral">{t("crm.removedFromWebsite")}</Badge>;
}

/** A confirmed test record, or (suspected) one under an open review: never decided here. */
export function TestBadge({ suspected = false }: { suspected?: boolean }) {
  const { t } = useTranslation();
  return (
    <Badge tone={suspected ? "amber" : "neutral"}>
      {t(suspected ? "crm.suspectedTest" : "crm.testRecord")}
    </Badge>
  );
}

/** The bilingual name of a record in the interface language, falling back to the other one. */
export function useBilingual() {
  const { i18n } = useTranslation();
  return (ar: string | null | undefined, en: string | null | undefined, fallback = "—") =>
    (i18n.language === "en" ? en || ar : ar || en) || fallback;
}

export function ProductImage({
  url,
  alt,
  size = "md",
}: {
  url: string | null | undefined;
  alt: string;
  size?: "sm" | "md" | "lg";
}) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState(false);
  const sizes = { sm: "size-12", md: "size-16", lg: "aspect-square w-full" };
  if (!url || failed) {
    return (
      <span
        className={`${sizes[size]} inline-flex shrink-0 flex-col items-center justify-center gap-1 rounded-control border border-dashed border-line bg-surface-2 text-center text-[0.625rem] text-fg-muted`}
        title={t("crm.media.unavailable")}
      >
        <ImageOff aria-hidden className="size-4" />
        {size === "lg" && <span>{t("crm.media.unavailable")}</span>}
        <span className="sr-only">{t("crm.media.unavailable")}</span>
      </span>
    );
  }
  return (
    <img
      src={url}
      alt={alt}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className={`${sizes[size]} shrink-0 rounded-control border border-line bg-surface-2 object-cover`}
    />
  );
}

/** Debounced search input. */
export function SearchBox({
  value,
  onChange,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  const [draft, setDraft] = useState(value);
  const [synced, setSynced] = useState(value);
  if (synced !== value) {
    // The committed value changed outside this box (cleared filter, navigation): follow it.
    setSynced(value);
    setDraft(value);
  }
  useEffect(() => {
    if (draft === value) return;
    const timer = window.setTimeout(() => onChange(draft.trim()), 350);
    return () => window.clearTimeout(timer);
  }, [draft, value, onChange]);
  return (
    <label className="space-y-1 max-sm:w-full">
      <span className="ui-label">{label}</span>
      <span className="relative block">
        <Search
          aria-hidden
          className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-fg-muted"
        />
        <input
          type="search"
          value={draft}
          maxLength={100}
          onChange={(event) => setDraft(event.target.value)}
          className="ui-input ps-9 sm:w-64"
        />
      </span>
    </label>
  );
}

export function SelectFilter({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: [value: string, label: string][];
}) {
  return (
    <label className="space-y-1 max-sm:w-full">
      <span className="ui-label">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="ui-select"
      >
        {options.map(([optionValue, optionLabel]) => (
          <option key={optionValue} value={optionValue}>
            {optionLabel}
          </option>
        ))}
      </select>
    </label>
  );
}

export function DateFilter({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="space-y-1 max-sm:w-full">
      <span className="ui-label">{label}</span>
      <input
        type="date"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="ui-input"
      />
    </label>
  );
}

export function Filters({ children }: { children: ReactNode }) {
  return <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">{children}</div>;
}

export function Pagination({
  page,
  pageSize,
  count,
  onPage,
}: {
  page: number;
  pageSize: number;
  count: number;
  onPage: (page: number) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = useLang();
  const pages = Math.max(1, Math.ceil(count / pageSize));
  const Prev = i18n.dir() === "rtl" ? ChevronRight : ChevronLeft;
  const Next = i18n.dir() === "rtl" ? ChevronLeft : ChevronRight;
  if (count === 0) return null;
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(count, page * pageSize);
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-sm text-fg-muted">
      <p className="tabular-nums" data-testid="pagination-summary">
        {t("crm.pagination.range", {
          first: formatNumber(first, lang),
          last: formatNumber(last, lang),
          count: formatNumber(count, lang),
        })}
      </p>
      <div className="flex gap-2">
        <Button variant="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <Prev aria-hidden className="size-4" />
          {t("common.previous")}
        </Button>
        <Button variant="secondary" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          {t("common.next")}
          <Next aria-hidden className="size-4" />
        </Button>
      </div>
    </div>
  );
}

/** Horizontal bars for a small ranked list (values are compared with the largest). */
export function BarList({
  items,
}: {
  items: { key: string; label: ReactNode; value: number; display: ReactNode }[];
}) {
  const max = Math.max(1, ...items.map((item) => Math.abs(item.value)));
  return (
    <ul className="space-y-2.5">
      {items.map((item) => (
        <li key={item.key} className="space-y-1">
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0 truncate text-fg">{item.label}</span>
            <span className="shrink-0 font-medium text-fg">{item.display}</span>
          </div>
          <div className="h-2 rounded-full bg-surface-2" aria-hidden>
            <div
              className="h-2 rounded-full bg-gold"
              style={{ width: `${Math.max(2, (Math.abs(item.value) / max) * 100)}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Vertical bars over time (one value per period). */
export function ColumnChart({
  items,
  label,
}: {
  items: { key: string; label: string; value: number; title: string }[];
  label: string;
}) {
  const max = Math.max(1, ...items.map((item) => item.value));
  if (items.length === 0) return null;
  return (
    <figure aria-label={label}>
      <div
        className="flex h-44 items-end gap-1 overflow-x-auto border-b border-line pb-px"
        dir="ltr"
      >
        {items.map((item) => (
          <div
            key={item.key}
            className="flex h-full min-w-5 max-w-16 flex-1 flex-col justify-end"
            title={item.title}
          >
            <div
              className="rounded-t-sm bg-walnut/80 hover:bg-gold"
              style={{ height: `${Math.max(item.value > 0 ? 2 : 0, (item.value / max) * 100)}%` }}
            />
          </div>
        ))}
      </div>
      <div
        className="mt-1 flex justify-between gap-2 text-[0.6875rem] text-fg-muted tabular-nums"
        dir="ltr"
      >
        <span>{items[0]?.label}</span>
        <span>{items[items.length - 1]?.label}</span>
      </div>
    </figure>
  );
}

export function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/**
 * Page-level list state: page, search and filters, reset to page 1 when a filter changes.
 *
 * Kept in the URL query (U-01), so a reload, a new tab, a shared link or "back" from a record
 * shows the same list. Only values that differ from the defaults are written, and the URL is
 * replaced rather than pushed, so typing in a search box does not fill the browser history.
 * The page belongs to one data-source selection: switching source starts again at page 1.
 */
export function useListState<F extends Record<string, string>>(initial: F) {
  const { channel } = useChannel();
  const [params, setParams] = useSearchParams();
  const [initialFilters] = useState(initial);
  const filters = Object.fromEntries(
    Object.entries(initialFilters).map(([key, fallback]) => [key, params.get(key) ?? fallback]),
  ) as F;
  const requested = Number.parseInt(params.get(PAGE_PARAM) ?? "", 10);
  const [pageChannel, setPageChannel] = useState(channel);
  const page = pageChannel === channel && requested > 1 ? requested : 1;
  const write = (patch: Record<string, string | number>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          const fallback = key === PAGE_PARAM ? "1" : initialFilters[key];
          if (String(value) === fallback || value === "") next.delete(key);
          else next.set(key, String(value));
        }
        return next;
      },
      { replace: true },
    );
  const setPage = (next: number) => {
    setPageChannel(channel);
    write({ [PAGE_PARAM]: next });
  };
  const update = (patch: Partial<F>) => {
    setPageChannel(channel);
    write({ ...(patch as Record<string, string>), [PAGE_PARAM]: 1 });
  };
  return { filters, update, page, setPage, channel };
}

const PAGE_PARAM = "page";

/** Permission check for showing or hiding interface elements (the backend still enforces it). */
export function useCan() {
  const user = useSession().data?.user;
  return (permission: string) => Boolean(user?.permissions.includes(permission));
}

export const PERM = {
  customers: "business.view_customers",
  manageCustomers: "business.manage_customers",
  catalogue: "business.view_catalogue",
  sales: "business.view_sales",
  quotes: "business.view_quotes",
  reports: "business.view_reports",
  review: "business.review_data",
  mergeCustomers: "business.merge_customers",
} as const;

export interface PeriodBar {
  key: string;
  label: string;
  value: number;
  /** Accessible and hover description, e.g. "2026-12: EGP 18,500 (2 sales)". */
  title: string;
}

/**
 * Bars over consecutive periods with a value axis. Bars have a bounded width, so one period never
 * fills the chart; periods without records are shown at zero (they must be passed in); every bar
 * has a period label and, when `onSelect` is given, opens that period's records.
 */
export function PeriodChart({
  items,
  label,
  onSelect,
}: {
  items: PeriodBar[];
  label: string;
  onSelect?: (key: string) => void;
}) {
  const lang = useLang();
  if (items.length === 0) return null;
  const max = Math.max(0, ...items.map((item) => item.value));
  const top = max > 0 ? max : 1;
  const ticks = max > 0 ? [max, max / 2, 0] : [0];
  const showValues = items.length <= 12;
  return (
    <figure aria-label={label} data-testid="period-chart">
      <div className="flex gap-2" dir="ltr">
        <div
          className="flex h-48 w-14 shrink-0 flex-col justify-between text-end text-[0.6875rem] text-fg-muted tabular-nums"
          aria-hidden
        >
          {ticks.map((tick) => (
            <span key={tick}>{formatCompact(tick, lang)}</span>
          ))}
        </div>
        <div className="min-w-0 flex-1 overflow-x-auto">
          <div className="relative flex h-48 items-end gap-2 border-b border-s border-line px-1">
            {max > 0 && (
              <span
                aria-hidden
                className="pointer-events-none absolute inset-x-0 top-1/2 border-t border-dashed border-line"
              />
            )}
            {items.map((item) => {
              const height = item.value > 0 ? Math.max(2, (item.value / top) * 100) : 0;
              const bar = (
                <>
                  {showValues && item.value > 0 && (
                    <span className="mb-1 block text-center text-[0.625rem] text-fg-muted tabular-nums">
                      {formatCompact(item.value, lang)}
                    </span>
                  )}
                  <span
                    className={`block w-full rounded-t-sm ${item.value > 0 ? "bg-walnut/80 group-hover:bg-gold" : "bg-transparent"}`}
                    style={{ height: `${height}%` }}
                  />
                </>
              );
              return (
                <div
                  key={item.key}
                  className="flex h-full w-12 min-w-8 shrink-0 flex-col justify-end"
                  data-testid="period-bar"
                  data-value={item.value}
                >
                  {onSelect && item.value > 0 ? (
                    <button
                      type="button"
                      className="group flex h-full w-full flex-col justify-end focus-visible:outline-2 focus-visible:outline-gold"
                      title={item.title}
                      aria-label={item.title}
                      onClick={() => onSelect(item.key)}
                    >
                      {bar}
                    </button>
                  ) : (
                    <div className="flex h-full w-full flex-col justify-end" title={item.title}>
                      {bar}
                      <span className="sr-only">{item.title}</span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          <div
            className="mt-1 flex gap-2 px-1 text-[0.625rem] text-fg-muted tabular-nums"
            aria-hidden
          >
            {items.map((item) => (
              <span key={item.key} className="w-12 min-w-8 shrink-0 text-center">
                {item.label}
              </span>
            ))}
          </div>
        </div>
      </div>
    </figure>
  );
}

/** A dashboard figure that opens its records: a card-sized button with a restrained cue. */
export function MetricCard({
  label,
  value,
  detail,
  icon: Icon,
  onOpen,
  testId,
  openLabel,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  icon?: import("lucide-react").LucideIcon;
  onOpen?: () => void;
  testId?: string;
  openLabel?: string;
}) {
  const body = (
    <>
      <span className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-fg-muted">{label}</span>
        {Icon && <Icon aria-hidden className="size-4 shrink-0 text-gold" />}
      </span>
      <span className="mt-1.5 block text-xl leading-tight font-semibold text-fg tabular-nums sm:text-2xl">
        {value}
      </span>
      {detail && <span className="mt-1 block text-xs text-fg-muted">{detail}</span>}
      {onOpen && openLabel && (
        <span className="mt-auto inline-flex items-center gap-1 self-start pt-2 text-xs font-medium text-walnut group-hover:text-gold">
          {openLabel}
          <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
        </span>
      )}
    </>
  );
  const className =
    "flex h-full flex-col rounded-card border border-line bg-surface p-3.5 shadow-card text-start";
  if (!onOpen) {
    return (
      <div className={className} data-testid={testId}>
        {body}
      </div>
    );
  }
  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid={testId}
      className={`group w-full ${className} transition hover:border-gold/60 focus-visible:outline-2 focus-visible:outline-gold`}
    >
      {body}
    </button>
  );
}
