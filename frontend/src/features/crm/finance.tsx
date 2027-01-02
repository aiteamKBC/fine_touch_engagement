/**
 * Financial figures shared by the dashboard, sales, payments and reports screens.
 * The rules live in the backend (apps/business/finance.py, API_CONTRACTS §6.1): confirmed
 * sales, collections and receivables are separate figures, and a figure the backend marks
 * incomplete is labelled as such, never shown as if it were complete.
 */
import {
  AlertTriangle,
  Banknote,
  CircleDollarSign,
  HandCoins,
  Receipt,
  RotateCcw,
} from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Badge } from "../../components/ui";
import { Stat } from "../calls/components";
import type { AllFigures, Figures, PaymentFigures } from "./api";
import { Money, Num } from "./components";
import { unrecognised } from "../../lib/labels";

export const FINANCIAL_CLASSES = [
  "confirmed",
  "open",
  "returned",
  "cancelled",
  "payment_unknown",
  "not_paid",
  "unclassified",
  "register_record",
] as const;

const CLASS_TONES: Record<string, "neutral" | "green" | "amber" | "red" | "sky"> = {
  confirmed: "green",
  open: "amber",
  returned: "red",
  cancelled: "neutral",
  payment_unknown: "amber",
  not_paid: "amber",
  unclassified: "amber",
  register_record: "sky",
};

/** Financial class of a sale. A historical ledger return entry (`returned` from the historical
 * import) is labelled as such: it is an adjustment, not a returned purchase order (C-02). An
 * unmapped class is shown as "Unrecognised (code)": never given a business meaning (U-04). */
export function FinancialClassBadge({
  value,
  source,
  recognised = false,
}: {
  value: string | null | undefined;
  source?: string | null;
  /** Counted on the owner-approved historical basis (former Shopify store), not a delivery. */
  recognised?: boolean;
}) {
  const { t } = useTranslation();
  if (!value) return null;
  const key =
    value === "returned" && source === "historical_import"
      ? "historical_return_entry"
      : value === "confirmed" && recognised
        ? "historical_recognition"
        : value;
  return (
    <Badge tone={CLASS_TONES[value] ?? "neutral"}>
      {t(`crm.financialClass.${key}`, {
        defaultValue: unrecognised(t, value),
      })}
    </Badge>
  );
}

/**
 * Reasons of a figure not already stated on the figure shown before it (net collections after
 * gross collections): each warning is read once (presentation only, 2027-01-01).
 */
export function newReasons(reasons: string[] | undefined, shown: string[] | undefined) {
  return reasons?.filter((reason) => !(shown ?? []).includes(reason));
}

/** "Incomplete" marker with the reasons as its accessible description. */
export function Incomplete({ reasons }: { reasons: string[] | undefined }) {
  const { t } = useTranslation();
  if (!reasons?.length) return null;
  const text = reasons
    .map((reason) => t(`crm.incomplete.${reason}`, { defaultValue: unrecognised(t, reason) }))
    .join(" · ");
  return (
    <span
      className="mt-1 flex items-start gap-1 text-xs font-normal text-gold"
      data-testid="figure-incomplete"
    >
      <AlertTriangle aria-hidden className="mt-0.5 size-3.5 shrink-0" />
      <span>
        {t("crm.incomplete.label")}: {text}
      </span>
    </span>
  );
}

function Value({
  value,
  currency,
  reasons,
}: {
  value: number | null | undefined;
  currency?: string | null;
  reasons?: string[];
}) {
  return (
    <span className="flex flex-col">
      <Money value={value} currency={currency} />
      <Incomplete reasons={reasons} />
    </span>
  );
}

/** Headline figures: confirmed sales, collections and receivables never added together. */
export function FinancialFigures({ figures }: { figures: AllFigures }) {
  const { t } = useTranslation();
  const flags = figures.incomplete ?? {};
  const currency = figures.currency;
  const collections = figures.collections_currency;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" data-testid="financial-figures">
      <Stat
        label={t("crm.figures.confirmedSales")}
        value={
          <Value
            value={figures.confirmed_sales_value}
            currency={currency}
            reasons={flags.confirmed_sales_value}
          />
        }
        icon={CircleDollarSign}
        testId="figure-confirmed"
      />
      <Stat
        label={t("crm.figures.grossCollections")}
        value={
          <Value
            value={figures.gross_collections_value}
            currency={collections}
            reasons={flags.gross_collections_value}
          />
        }
        icon={Banknote}
        testId="figure-gross-collections"
      />
      <Stat
        label={t("crm.figures.netCollections")}
        value={
          <Value
            value={figures.net_collections_value}
            currency={collections}
            reasons={newReasons(flags.net_collections_value, flags.gross_collections_value)}
          />
        }
        icon={HandCoins}
        testId="figure-net-collections"
      />
      <Stat
        label={t("crm.figures.receivables")}
        value={
          <Value
            value={figures.receivables_value}
            currency={currency}
            reasons={flags.receivables_value}
          />
        }
        icon={Receipt}
        testId="figure-receivables"
      />
      <Stat
        label={t("crm.figures.confirmedRefunds")}
        value={<Value value={figures.confirmed_refunds_value} currency={collections} />}
        icon={RotateCcw}
      />
      <Stat
        label={t("crm.figures.orderValue")}
        value={
          <Value value={figures.order_value} currency={currency} reasons={flags.order_value} />
        }
      />
    </div>
  );
}

/** Order counts by financial class (sales list and reports). */
export function ClassFigures({ figures }: { figures: Figures }) {
  const { t } = useTranslation();
  const flags = figures.incomplete ?? {};
  const currency = figures.currency;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5" data-testid="class-figures">
      <Stat label={t("crm.figures.orders")} value={<Num value={figures.orders} />} />
      <Stat
        label={t("crm.figures.confirmedSales")}
        value={
          <Value
            value={figures.confirmed_sales_value}
            currency={currency}
            reasons={flags.confirmed_sales_value}
          />
        }
      />
      <Stat
        label={t("crm.figures.receivables")}
        value={
          <Value
            value={figures.receivables_value}
            currency={currency}
            reasons={flags.receivables_value}
          />
        }
      />
      <Stat
        label={t("crm.figures.returns")}
        value={
          <Value value={figures.returns_value} currency={currency} reasons={flags.returns_value} />
        }
      />
      <Stat
        label={t("crm.figures.cancelled")}
        value={<Value value={figures.cancelled_value} currency={currency} />}
      />
    </div>
  );
}

/** Collections strip for the payments screen. */
export function CollectionFigures({ figures }: { figures: PaymentFigures }) {
  const { t } = useTranslation();
  const flags = figures.incomplete ?? {};
  const currency = figures.collections_currency;
  return (
    <div className="grid gap-4 sm:grid-cols-3" data-testid="collection-figures">
      <Stat
        label={t("crm.figures.grossCollections")}
        value={
          <Value
            value={figures.gross_collections_value}
            currency={currency}
            reasons={flags.gross_collections_value}
          />
        }
        icon={Banknote}
      />
      <Stat
        label={t("crm.figures.confirmedRefunds")}
        value={<Value value={figures.confirmed_refunds_value} currency={currency} />}
        icon={RotateCcw}
      />
      <Stat
        label={t("crm.figures.netCollections")}
        value={
          <Value
            value={figures.net_collections_value}
            currency={currency}
            reasons={newReasons(flags.net_collections_value, flags.gross_collections_value)}
          />
        }
        icon={HandCoins}
      />
    </div>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <li className="leading-relaxed">{children}</li>;
}

/**
 * What the figures leave out or cannot verify: each line appears only when it applies, with its
 * count and value, so a reader sees the effect on the totals.
 */
export function FinancialNotes({ figures }: { figures: Partial<AllFigures> }) {
  const { t } = useTranslation();
  const currency = figures.currency;
  const notes: ReactNode[] = [];
  const add = (key: string, count: number | undefined, value?: number | null) => {
    if (!count) return;
    notes.push(
      <Note key={key}>
        {t(`crm.financeNotes.${key}`, { count })}
        {value !== undefined && (
          <>
            {" "}
            (<Money value={value} currency={currency} />)
          </>
        )}
      </Note>,
    );
  };
  add("paymentUnknown", figures.payment_unknown, figures.payment_unknown_value);
  add("notPaid", figures.not_paid, figures.not_paid_value);
  add("unclassified", figures.unclassified, figures.unclassified_value);
  add("registerRecords", figures.register_records);
  add("suspectedTests", figures.suspected_test_orders, figures.suspected_test_order_value);
  if (figures.suspected_test_confirmed_sales) {
    notes.push(
      <Note key="suspectedImpact">
        {t("crm.financeNotes.suspectedImpact", { count: figures.suspected_test_confirmed_sales })} (
        <Money value={figures.suspected_test_confirmed_value} currency={currency} />
        {" · "}
        {t("crm.figures.receivables")}{" "}
        <Money value={figures.suspected_test_receivables_value} currency={currency} />)
      </Note>,
    );
  }
  add(
    "returnedWithoutRefund",
    figures.returned_without_refund_record,
    figures.returned_without_refund_value,
  );
  add("historicalReturns", figures.historical_returns, figures.historical_returns_value);
  add("refundsWithoutAmount", figures.refunds_without_amount);
  add("paidWithoutVerifiedAmount", figures.paid_without_verified_amount);
  add("receivablesUnverified", figures.receivables_unverified);
  add("withoutCurrency", figures.without_currency);
  if (!notes.length) return null;
  return (
    <div className="rounded-card border border-line bg-surface p-4 text-sm text-fg-muted">
      <p className="mb-2 font-medium text-fg">{t("crm.financeNotes.title")}</p>
      <ul className="list-disc space-y-1 ps-5" data-testid="finance-notes">
        {notes}
      </ul>
    </div>
  );
}
