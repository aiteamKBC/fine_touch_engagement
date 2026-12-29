/**
 * Shared presentation for the sales desk (quotations, reservations, orders, service cases):
 * translated labels, status badges, people and customer pickers, the lines editor with its
 * totals preview, document tables and the record history. The server computes and checks every
 * amount and rule; the preview here only helps the employee while typing.
 */
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Plus, Search, Trash2 } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Alert, Badge, Button, Field, useErrorMessage } from "../../components/ui";
import { ApiError } from "../../lib/http";
import { formatDateTime, formatMoney } from "../../lib/format";
import { unrecognised } from "../../lib/labels";
import { useSession } from "../auth/api";
import { useLang } from "../calls/components";
import { fetchCustomer, fetchCustomers, fetchProduct, fetchProducts } from "../crm/api";
import { Money, ProductImage, useBilingual } from "../crm/components";
import { RecordLink } from "../crm/drill";
import {
  type DocumentLine,
  type LineInput,
  type Person,
  type SalesDeskPermissions,
  useVocabulary,
} from "./api";

// --- permissions -----------------------------------------------------------------------------
/** Permission codenames of the sales desk (the backend enforces each one). */
export const ORDER_PERM = {
  view: "orders.view_orders",
  manage: "orders.manage_orders",
  overridePrice: "orders.override_price",
  applyDiscount: "orders.apply_discount",
  cancel: "orders.cancel_orders",
  recordPayments: "orders.record_payments",
  verifyPayments: "orders.verify_payments",
  manageRefunds: "orders.manage_refunds",
  manageCases: "orders.manage_cases",
  supervise: "orders.supervise_work",
} as const;

/** Who may open quotations, reservations and orders (same rule as the backend). */
export const SALES_DOCUMENT_READERS = [
  ORDER_PERM.view,
  ORDER_PERM.manage,
  ORDER_PERM.recordPayments,
  ORDER_PERM.supervise,
];
/** Who may open service cases. */
export const CASE_READERS = [ORDER_PERM.manageCases, ORDER_PERM.view, ORDER_PERM.supervise];

const NO_PERMISSIONS: SalesDeskPermissions = {
  view_all: false,
  manage_orders: false,
  override_price: false,
  apply_discount: false,
  cancel_orders: false,
  record_payments: false,
  verify_payments: false,
  manage_refunds: false,
  manage_cases: false,
  supervise_work: false,
};

/** True when the signed-in user holds any of the permissions. */
export function useHasAny() {
  const user = useSession().data?.user;
  return (permissions: readonly string[]) =>
    Boolean(user && permissions.some((p) => user.permissions.includes(p)));
}

/** Sales desk permission flags (from the vocabulary endpoint; none until it answers). */
export function useDeskPermissions(): SalesDeskPermissions {
  const hasAny = useHasAny();
  const enabled = hasAny([...SALES_DOCUMENT_READERS, ...CASE_READERS]);
  const vocabulary = useVocabulary(enabled);
  return vocabulary.data?.permissions ?? NO_PERMISSIONS;
}

// --- labels ----------------------------------------------------------------------------------
export type LabelGroup =
  | "quotationStatus"
  | "reservationStatus"
  | "orderStatus"
  | "refundStatus"
  | "paymentState"
  | "orderPayment"
  | "caseStatus"
  | "casePriority"
  | "caseCategory"
  | "salesChannel"
  | "paymentMethod"
  | "acquisitionChannel"
  | "stage"
  | "lostReason"
  | "workKind"
  | "orderEvent"
  | "caseActivity";

/** Translated label of a code (an unknown code is shown as unrecognised, never as known). */
export function useLabel() {
  const { t } = useTranslation();
  return (group: LabelGroup, code: string | null | undefined) =>
    code ? t(`orders.${group}.${code}`, { defaultValue: unrecognised(t, code) }) : "—";
}

type Tone = "neutral" | "green" | "amber" | "red" | "sky";
/**
 * One tone scheme for every native status (B044): cancelled, closed and replaced are neutral,
 * failures and past-due states red, anything waiting on someone amber, active work sky and
 * finished outcomes green.
 */
const TONES: Partial<Record<LabelGroup, Record<string, Tone>>> = {
  quotationStatus: {
    draft: "neutral",
    sent: "amber",
    accepted: "green",
    rejected: "red",
    expired: "neutral",
    superseded: "neutral",
    converted: "green",
    cancelled: "neutral",
  },
  reservationStatus: {
    inquiry: "neutral",
    requested: "amber",
    confirmed: "green",
    expired: "neutral",
    converted: "green",
    cancelled: "neutral",
  },
  orderStatus: {
    confirmed: "sky",
    preparing: "amber",
    ready_for_dispatch: "amber",
    shipped: "sky",
    delivery_failed: "red",
    delivery_postponed: "amber",
    delivered: "green",
    completed: "green",
    cancelled: "neutral",
  },
  refundStatus: { requested: "amber", initiated: "sky", completed: "green", cancelled: "neutral" },
  paymentState: { recorded: "amber", verified: "green", voided: "neutral" },
  orderPayment: {
    unpaid: "amber",
    partly_paid: "sky",
    paid: "green",
    awaiting_verification: "amber",
  },
  caseStatus: {
    open: "amber",
    in_progress: "sky",
    waiting_customer: "amber",
    resolved: "green",
    closed: "neutral",
    cancelled: "neutral",
  },
  casePriority: { low: "neutral", normal: "sky", high: "amber", urgent: "red" },
};

export function CodeBadge({ group, code }: { group: LabelGroup; code: string | null | undefined }) {
  const label = useLabel();
  return <Badge tone={(code && TONES[group]?.[code]) || "neutral"}>{label(group, code)}</Badge>;
}

/** Validity of a quotation as the server reports it (`expiring` amber, `past` red; none: nothing). */
export function ValidityBadge({ validity }: { validity: "expiring" | "past" | null | undefined }) {
  const { t } = useTranslation();
  if (!validity) return null;
  return (
    <span data-testid="validity-badge">
      <Badge tone={validity === "past" ? "red" : "amber"}>{t(`orders.validity.${validity}`)}</Badge>
    </span>
  );
}

/** Options of a select from a code list. */
export function useOptions() {
  const label = useLabel();
  return (group: LabelGroup, codes: readonly string[]): [string, string][] =>
    codes.map((code) => [code, label(group, code)]);
}

// --- small pieces ----------------------------------------------------------------------------
export function PersonName({ person }: { person: Person | null | undefined }) {
  return <>{person?.full_name ?? "—"}</>;
}

export function TimeText({ value }: { value: string | null | undefined }) {
  const lang = useLang();
  return (
    <span className="whitespace-nowrap tabular-nums">
      {value ? formatDateTime(value, lang) : "—"}
    </span>
  );
}

export function CustomerName({
  customer,
  drill = false,
}: {
  customer: { id: string; display_name: string | null };
  /** Open the customer in the record drawer on a plain click (lists); a real link otherwise. */
  drill?: boolean;
}) {
  const { t } = useTranslation();
  const text = customer.display_name || t("crm.customers.unnamed");
  if (drill) return <RecordLink to={{ kind: "customer", id: customer.id }}>{text}</RecordLink>;
  return (
    <Link to={`/crm/customers/${customer.id}`} className="ui-link">
      {text}
    </Link>
  );
}

/** A labelled select (empty option optional). */
export function SelectField({
  label,
  value,
  onChange,
  options,
  empty,
  name,
  disabled,
  required,
  error,
  testId,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: [string, string][];
  empty?: string;
  name?: string;
  disabled?: boolean;
  required?: boolean;
  error?: string[];
  testId?: string;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="ui-label">
        {label}
      </label>
      <select
        id={id}
        name={name}
        className="ui-select w-full"
        value={value}
        disabled={disabled}
        aria-required={required || undefined}
        aria-invalid={error?.length ? true : undefined}
        onChange={(event) => onChange(event.target.value)}
        data-testid={testId}
      >
        {empty !== undefined && <option value="">{empty}</option>}
        {options.map(([code, text]) => (
          <option key={code} value={code}>
            {text}
          </option>
        ))}
      </select>
      {error?.length ? (
        <ul className="text-xs text-danger">
          {error.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function TextArea({
  label,
  value,
  onChange,
  maxLength = 2000,
  rows = 3,
  required,
  name,
  error,
  testId,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  maxLength?: number;
  rows?: number;
  required?: boolean;
  name?: string;
  error?: string[];
  testId?: string;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="ui-label">
        {label}
      </label>
      <textarea
        id={id}
        name={name}
        className="ui-input w-full"
        rows={rows}
        maxLength={maxLength}
        value={value}
        aria-required={required || undefined}
        aria-invalid={error?.length ? true : undefined}
        onChange={(event) => onChange(event.target.value)}
        data-testid={testId}
      />
      {error?.length ? (
        <ul className="text-xs text-danger">
          {error.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Translated messages of the server's field errors (`lines.0.unit_price` → "Line 1: …"). */
export function useFieldMessages() {
  const { t } = useTranslation();
  return (error: unknown, prefix?: string): string[] => {
    if (!(error instanceof ApiError)) return [];
    const messages: string[] = [];
    for (const [field, codes] of Object.entries(error.fields)) {
      if (prefix !== undefined && field !== prefix && !field.startsWith(`${prefix}.`)) continue;
      const line = /^lines\.(\d+)\./.exec(field);
      for (const code of codes) {
        const message = t(`errors.${code}`, { defaultValue: t("errors.invalid_value") });
        messages.push(
          line ? t("orders.lines.lineError", { line: Number(line[1]) + 1, message }) : message,
        );
      }
    }
    return [...new Set(messages)];
  };
}

/** The error of a failed action, with the server's field errors listed under it. */
export function ActionError({ error }: { error: unknown }) {
  const message = useErrorMessage();
  const fields = useFieldMessages();
  const { t } = useTranslation();
  if (!error) return null;
  const conflict = error instanceof ApiError && error.status === 409;
  const details = fields(error);
  return (
    <Alert tone={conflict ? "warning" : "error"}>
      <p data-testid="action-error">
        {conflict && error instanceof ApiError && error.code === "record_changed"
          ? t("orders.changedElsewhere")
          : message(error)}
      </p>
      {details.length > 0 && (
        <ul className="mt-1 list-inside list-disc text-xs">
          {details.map((detail) => (
            <li key={detail}>{detail}</li>
          ))}
        </ul>
      )}
    </Alert>
  );
}

// --- people ----------------------------------------------------------------------------------
export function StaffSelect({
  label,
  people,
  value,
  onChange,
  empty,
  testId,
}: {
  label: string;
  people: Person[];
  value: string;
  onChange: (value: string) => void;
  empty?: string;
  testId?: string;
}) {
  return (
    <SelectField
      label={label}
      value={value}
      onChange={onChange}
      empty={empty}
      options={people.map((p) => [p.id, p.full_name])}
      testId={testId}
    />
  );
}

// --- customer picker -------------------------------------------------------------------------
export interface PickedCustomer {
  id: string;
  name: string;
}

/** Name of a customer chosen elsewhere (pre-filled forms). */
export function useCustomerName(customerId: string | null) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["crm", "customer", customerId, "profile", "all"],
    queryFn: () => fetchCustomer(customerId ?? ""),
    enabled: Boolean(customerId),
  });
  const c = query.data?.customer;
  return c ? c.full_name || c.organization_name || t("crm.customers.unnamed") : null;
}

/** Search the customer directory and pick one customer. */
export function CustomerPicker({
  value,
  onChange,
  onCreateNew,
}: {
  value: PickedCustomer | null;
  onChange: (customer: PickedCustomer | null) => void;
  /** Offered when the employee may create customers. */
  onCreateNew?: () => void;
}) {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(term.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [term]);
  const results = useQuery({
    queryKey: ["orders", "customer-search", query],
    queryFn: () => fetchCustomers({ q: query, page_size: 8 }),
    enabled: query.length >= 2,
  });
  const id = useId();
  if (value) {
    return (
      <div className="space-y-1.5">
        <span className="ui-label">{t("orders.form.customer")}</span>
        <div className="flex flex-wrap items-center gap-3" data-testid="picked-customer">
          <span className="font-medium">{value.name}</span>
          <Button variant="secondary" onClick={() => onChange(null)}>
            {t("orders.form.changeCustomer")}
          </Button>
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      <label htmlFor={id} className="ui-label">
        {t("orders.form.customer")}
      </label>
      <span className="relative block">
        <Search
          aria-hidden
          className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-fg-muted"
        />
        <input
          id={id}
          type="search"
          className="ui-input w-full ps-9"
          value={term}
          maxLength={100}
          placeholder={t("orders.form.customerSearch")}
          onChange={(event) => setTerm(event.target.value)}
          data-testid="customer-search"
        />
      </span>
      {query.length >= 2 && results.data && (
        <ul className="divide-y divide-line rounded-card border border-line" role="listbox">
          {results.data.results.length === 0 && (
            <li className="px-3 py-2 text-sm text-fg-muted">{t("orders.form.noCustomers")}</li>
          )}
          {results.data.results.map((row) => (
            <li key={row.customer_id}>
              <button
                type="button"
                role="option"
                aria-selected={false}
                className="flex w-full flex-wrap items-center justify-between gap-2 px-3 py-2 text-start text-sm hover:bg-surface-2"
                onClick={() =>
                  onChange({
                    id: row.customer_id,
                    name: row.display_name || t("crm.customers.unnamed"),
                  })
                }
                data-testid="customer-option"
              >
                <span className="font-medium">
                  {row.display_name || t("crm.customers.unnamed")}
                </span>
                {row.primary_phone && (
                  <bdi dir="ltr" className="text-fg-muted">
                    {row.primary_phone}
                  </bdi>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
      {onCreateNew && (
        <Button variant="secondary" onClick={onCreateNew} data-testid="customer-create-new">
          <Plus aria-hidden className="size-4" />
          {t("orders.form.newCustomer")}
        </Button>
      )}
    </div>
  );
}

// --- lines editor ----------------------------------------------------------------------------
export interface LineDraft {
  key: string;
  kind: "product" | "custom";
  product_key: string;
  variant_key: string;
  title: string;
  /** Catalogue unit price at the time of choosing (null: price on request / no single price). */
  catalogue_price: number | null;
  unit_price: string;
  quantity: string;
  discount: string;
  description: string;
  /** Website stock shown for information only (never reserved). */
  stock: number | null;
  /** Catalogue thumbnail for display only (existing product media; never sent to the server). */
  image_url?: string | null;
}

let draftCounter = 0;
function draftKey() {
  draftCounter += 1;
  return `line-${draftCounter}`;
}

export function emptyCustomLine(): LineDraft {
  return {
    key: draftKey(),
    kind: "custom",
    product_key: "",
    variant_key: "",
    title: "",
    catalogue_price: null,
    unit_price: "",
    quantity: "1",
    discount: "",
    description: "",
    stock: null,
  };
}

/** Editable drafts of a document's saved lines. */
export function draftsFromLines(lines: DocumentLine[]): LineDraft[] {
  return lines.map((line) => ({
    key: draftKey(),
    kind: line.is_custom ? "custom" : "product",
    product_key: line.product_key ?? "",
    variant_key: line.variant_key ?? "",
    title: line.title,
    catalogue_price: line.catalogue_unit_price,
    unit_price: line.unit_price === null ? "" : String(line.unit_price),
    quantity: String(line.quantity),
    discount: line.discount_amount ? String(line.discount_amount) : "",
    description: line.description ?? "",
    stock: null,
  }));
}

function toNumber(value: string): number {
  const n = Number(value.trim() || "0");
  return Number.isFinite(n) ? n : 0;
}

/** The unit price that applies to a draft (catalogue price unless one was typed). */
export function effectivePrice(line: LineDraft): number | null {
  if (line.unit_price.trim() !== "") return toNumber(line.unit_price);
  return line.catalogue_price;
}

/** Whether a line's agreed price differs from the catalogue (or has no catalogue price). */
export function isOverridden(line: LineDraft): boolean {
  const price = effectivePrice(line);
  return line.kind === "custom" || line.catalogue_price === null || price !== line.catalogue_price;
}

/** Lines as the API takes them (the catalogue price is sent only when it was changed). */
export function linesToInput(lines: LineDraft[]): LineInput[] {
  return lines.map((line) => {
    const quantity = Number.parseInt(line.quantity, 10) || 0;
    const discount = line.discount.trim() ? line.discount.trim() : null;
    const description = line.description.trim() || undefined;
    if (line.kind === "custom") {
      return {
        title: line.title.trim(),
        quantity,
        unit_price: line.unit_price.trim() || null,
        discount_amount: discount,
        description,
      };
    }
    const typed = line.unit_price.trim();
    const changed = typed !== "" && toNumber(typed) !== line.catalogue_price;
    return {
      product_key: line.product_key,
      ...(line.variant_key ? { variant_key: line.variant_key } : {}),
      quantity,
      unit_price: changed || line.catalogue_price === null ? typed || null : null,
      discount_amount: discount,
      description,
    };
  });
}

export interface TotalsPreview {
  subtotal: number;
  discount: number;
  delivery: number;
  total: number;
}

/** Estimate of the totals while typing (the server recalculates and is authoritative). */
export function previewTotals(
  lines: LineDraft[],
  documentDiscount: string,
  delivery: string,
): TotalsPreview {
  let subtotal = 0;
  let lineDiscounts = 0;
  for (const line of lines) {
    const quantity = Number.parseInt(line.quantity, 10) || 0;
    subtotal += (effectivePrice(line) ?? 0) * quantity;
    lineDiscounts += toNumber(line.discount);
  }
  const discount = lineDiscounts + toNumber(documentDiscount);
  const deliveryCharge = toNumber(delivery);
  const round = (n: number) => Math.round(n * 100) / 100;
  return {
    subtotal: round(subtotal),
    discount: round(discount),
    delivery: round(deliveryCharge),
    total: round(subtotal - discount + deliveryCharge),
  };
}

export function TotalsBox({
  totals,
  currency,
  estimate = false,
  showDelivery = true,
}: {
  totals: {
    subtotal: number | null;
    discount: number | null;
    delivery: number | null;
    total: number | null;
  };
  currency: string | null;
  estimate?: boolean;
  showDelivery?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-1.5" data-testid={estimate ? "totals-preview" : "document-totals"}>
      <dl className="ms-auto grid max-w-sm grid-cols-2 gap-x-6 gap-y-1 text-sm">
        <dt className="text-fg-muted">{t("orders.totals.subtotal")}</dt>
        <dd className="text-end" data-testid="totals-subtotal">
          <Money value={totals.subtotal} currency={currency} />
        </dd>
        <dt className="text-fg-muted">{t("orders.totals.discount")}</dt>
        <dd className="text-end" data-testid="totals-discount">
          <Money value={totals.discount} currency={currency} />
        </dd>
        {showDelivery && (
          <>
            <dt className="text-fg-muted">{t("orders.totals.delivery")}</dt>
            <dd className="text-end" data-testid="totals-delivery">
              <Money value={totals.delivery} currency={currency} />
            </dd>
          </>
        )}
        <dt className="font-semibold">{t("orders.totals.total")}</dt>
        <dd className="text-end font-semibold" data-testid="totals-total">
          <Money value={totals.total} currency={currency} />
        </dd>
      </dl>
      {estimate && <p className="ui-hint text-end">{t("orders.totals.estimateNote")}</p>}
    </div>
  );
}

/** Catalogue search: returns the chosen product (and variant) as a line draft. */
function ProductSearch({
  onPick,
  showImages = false,
}: {
  onPick: (line: LineDraft) => void;
  showImages?: boolean;
}) {
  const { t } = useTranslation();
  const name = useBilingual();
  const lang = useLang();
  const [term, setTerm] = useState("");
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(term.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [term]);
  const results = useQuery({
    queryKey: ["orders", "product-search", query],
    queryFn: () => fetchProducts({ q: query, page_size: 8 }),
    enabled: query.length >= 2,
  });
  const detail = useQuery({
    queryKey: ["crm", "product", chosen],
    queryFn: () => fetchProduct(chosen ?? ""),
    enabled: Boolean(chosen),
  });
  const id = useId();
  const pickProduct = (product_key: string) => {
    const row = results.data?.results.find((r) => r.product_key === product_key);
    if (!row) return;
    if ((row.variants ?? 0) > 0) {
      setChosen(product_key);
      return;
    }
    const single =
      !row.price_on_request && row.price_min !== null && row.price_min === row.price_max
        ? row.price_min
        : null;
    onPick({
      ...emptyCustomLine(),
      kind: "product",
      product_key,
      title: name(row.name_ar, row.name_en) || product_key,
      catalogue_price: single,
      stock: row.available_qty,
      image_url: row.image_url,
    });
    setTerm("");
    setQuery("");
  };
  const product = detail.data;
  return (
    <div className="space-y-2 rounded-card border border-line p-3">
      <label htmlFor={id} className="ui-label">
        {t("orders.lines.searchProduct")}
      </label>
      <input
        id={id}
        type="search"
        className="ui-input w-full"
        value={term}
        maxLength={100}
        onChange={(event) => {
          setTerm(event.target.value);
          setChosen(null);
        }}
        data-testid="product-search"
      />
      {chosen && product ? (
        <div className="space-y-2">
          <p className="flex items-center gap-2 text-sm font-medium">
            {showImages && (
              <ProductImage
                url={product.product.image_url}
                alt={name(product.product.name_ar, product.product.name_en)}
                size="sm"
              />
            )}
            <span>
              {name(product.product.name_ar, product.product.name_en)} —{" "}
              {t("orders.lines.chooseVariant")}
            </span>
          </p>
          <ul className="divide-y divide-line rounded-card border border-line">
            {product.variants.map((variant) => (
              <li key={variant.variant_key}>
                <button
                  type="button"
                  className="flex w-full flex-wrap justify-between gap-2 px-3 py-2 text-start text-sm hover:bg-surface-2"
                  onClick={() => {
                    const label = name(variant.name_ar, variant.name_en) || variant.sku || "";
                    onPick({
                      ...emptyCustomLine(),
                      kind: "product",
                      product_key: product.product.product_key,
                      variant_key: variant.variant_key,
                      title: `${name(product.product.name_ar, product.product.name_en)}${label ? ` — ${label}` : ""}`,
                      catalogue_price: variant.price,
                      stock: variant.available_qty,
                      image_url: product.product.image_url,
                    });
                    setChosen(null);
                    setTerm("");
                    setQuery("");
                  }}
                  data-testid="variant-option"
                >
                  <span>{name(variant.name_ar, variant.name_en) || variant.sku || "—"}</span>
                  <span className="text-fg-muted">
                    {formatMoney(variant.price, lang, product.product.price_currency ?? null)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        query.length >= 2 &&
        results.data && (
          <ul className="divide-y divide-line rounded-card border border-line">
            {results.data.results.length === 0 && (
              <li className="px-3 py-2 text-sm text-fg-muted">{t("orders.lines.noProducts")}</li>
            )}
            {results.data.results.map((row) => (
              <li key={row.product_key}>
                <button
                  type="button"
                  className="flex w-full flex-wrap justify-between gap-2 px-3 py-2 text-start text-sm hover:bg-surface-2"
                  onClick={() => pickProduct(row.product_key)}
                  data-testid="product-option"
                >
                  <span className="flex items-center gap-2">
                    {showImages && (
                      <ProductImage
                        url={row.image_url}
                        alt={name(row.name_ar, row.name_en) || row.product_key}
                        size="sm"
                      />
                    )}
                    {name(row.name_ar, row.name_en) || row.product_key}
                    {row.product_code && (
                      <bdi dir="ltr" className="ms-2 text-xs text-fg-muted">
                        {row.product_code}
                      </bdi>
                    )}
                  </span>
                  <span className="text-fg-muted">
                    {row.price_on_request
                      ? t("orders.lines.priceOnRequest")
                      : row.price_min === row.price_max
                        ? formatMoney(row.price_min, lang, row.price_currency ?? null)
                        : `${formatMoney(row.price_min, lang)} – ${formatMoney(row.price_max, lang, row.price_currency ?? null)}`}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  );
}

/**
 * Lines of a quotation, reservation or order. Prices default to the catalogue; changing a price
 * or adding a custom line needs `override_price`, any discount needs `apply_discount` (the inputs
 * are read-only otherwise and the server refuses them anyway).
 */
export function LinesEditor({
  lines,
  onChange,
  canOverride,
  canDiscount,
  currency,
  error,
  showImages = false,
}: {
  lines: LineDraft[];
  onChange: (lines: LineDraft[]) => void;
  canOverride: boolean;
  canDiscount: boolean;
  currency: string | null;
  error?: unknown;
  /** Catalogue thumbnails in the search results and chosen products (opt-in per screen). */
  showImages?: boolean;
}) {
  const { t } = useTranslation();
  const fields = useFieldMessages();
  const set = (key: string, patch: Partial<LineDraft>) =>
    onChange(lines.map((line) => (line.key === key ? { ...line, ...patch } : line)));
  const lineErrors = fields(error, "lines");
  return (
    <div className="space-y-3" data-testid="lines-editor">
      <p className="ui-label">{t("orders.lines.title")}</p>
      {lines.length === 0 && <p className="ui-hint">{t("orders.lines.empty")}</p>}
      {lines.map((line, index) => {
        const price = effectivePrice(line);
        const needsPrice = line.catalogue_price === null && !canOverride;
        return (
          <div
            key={line.key}
            className="grid gap-3 rounded-card border border-line p-3 sm:grid-cols-12"
            data-testid="line-row"
          >
            <div className="sm:col-span-5">
              {line.kind === "custom" ? (
                <Field
                  label={t("orders.lines.customTitle", { line: index + 1 })}
                  value={line.title}
                  maxLength={300}
                  onChange={(event) => set(line.key, { title: event.target.value })}
                  data-testid="line-title"
                />
              ) : (
                <div className="flex items-start gap-3">
                  {showImages && (
                    <span data-testid="line-image" className="shrink-0">
                      <ProductImage url={line.image_url} alt={line.title} size="sm" />
                    </span>
                  )}
                  <div className="min-w-0 space-y-1">
                    <p className="ui-label">{t("orders.lines.product", { line: index + 1 })}</p>
                    <p className="text-sm font-medium">{line.title}</p>
                    {line.stock !== null && (
                      <p className="ui-hint" data-testid="line-stock">
                        {t("orders.lines.stockInfo", { count: line.stock })}
                      </p>
                    )}
                  </div>
                </div>
              )}
            </div>
            <div className="sm:col-span-2">
              <Field
                label={t("orders.lines.quantity")}
                type="number"
                min={1}
                max={10000}
                inputMode="numeric"
                value={line.quantity}
                onChange={(event) => set(line.key, { quantity: event.target.value })}
                data-testid="line-quantity"
              />
            </div>
            <div className="sm:col-span-2">
              <Field
                label={t("orders.lines.unitPrice")}
                type="number"
                min={0}
                step="0.01"
                inputMode="decimal"
                dir="ltr"
                value={
                  line.unit_price !== "" ? line.unit_price : price === null ? "" : String(price)
                }
                readOnly={!canOverride}
                aria-readonly={!canOverride || undefined}
                onChange={(event) => set(line.key, { unit_price: event.target.value })}
                data-testid="line-price"
              />
            </div>
            <div className="sm:col-span-2">
              {canDiscount ? (
                <Field
                  label={t("orders.lines.discount")}
                  type="number"
                  min={0}
                  step="0.01"
                  inputMode="decimal"
                  dir="ltr"
                  value={line.discount}
                  onChange={(event) => set(line.key, { discount: event.target.value })}
                  data-testid="line-discount"
                />
              ) : null}
            </div>
            <div className="flex items-end justify-end sm:col-span-1">
              <Button
                variant="secondary"
                aria-label={t("orders.lines.remove", { line: index + 1 })}
                onClick={() => onChange(lines.filter((l) => l.key !== line.key))}
              >
                <Trash2 aria-hidden className="size-4" />
              </Button>
            </div>
            {line.kind === "product" && line.catalogue_price !== null && isOverridden(line) && (
              <p className="text-xs text-walnut sm:col-span-12" data-testid="line-overridden">
                {t("orders.lines.priceChanged")}{" "}
                <Money value={line.catalogue_price} currency={currency} />
              </p>
            )}
            {needsPrice && (
              <p className="text-xs text-danger sm:col-span-12">{t("orders.lines.needsPrice")}</p>
            )}
          </div>
        );
      })}
      {lineErrors.length > 0 && (
        <ul className="text-xs text-danger" data-testid="line-errors">
          {lineErrors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      )}
      <ProductSearch onPick={(line) => onChange([...lines, line])} showImages={showImages} />
      {canOverride && (
        <Button
          variant="secondary"
          onClick={() => onChange([...lines, emptyCustomLine()])}
          data-testid="add-custom-line"
        >
          <Plus aria-hidden className="size-4" />
          {t("orders.lines.addCustom")}
        </Button>
      )}
      <p className="ui-hint">{t("orders.lines.stockNote")}</p>
    </div>
  );
}

// --- saved documents -------------------------------------------------------------------------
export function LinesTable({ lines, currency }: { lines: DocumentLine[]; currency: string }) {
  const { t } = useTranslation();
  const { i18n } = useTranslation();
  if (lines.length === 0) return <p className="ui-hint">{t("orders.lines.empty")}</p>;
  return (
    <div className="ui-table-wrap">
      <table className="ui-table" data-testid="document-lines">
        <thead>
          <tr>
            <th>{t("orders.lines.item")}</th>
            <th className="text-end">{t("orders.lines.quantity")}</th>
            <th className="text-end">{t("orders.lines.unitPrice")}</th>
            <th className="text-end">{t("orders.lines.discount")}</th>
            <th className="text-end">{t("orders.lines.lineTotal")}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line) => (
            <tr key={line.id}>
              <td>
                <span className="font-medium">
                  {i18n.language === "en" && line.title_en ? line.title_en : line.title}
                </span>
                {line.sku && (
                  <bdi dir="ltr" className="ms-2 text-xs text-fg-muted">
                    {line.sku}
                  </bdi>
                )}
                {line.is_custom && (
                  <span className="ms-2">
                    <Badge>{t("orders.lines.customBadge")}</Badge>
                  </span>
                )}
                {line.description && <p className="text-xs text-fg-muted">{line.description}</p>}
              </td>
              <td className="text-end tabular-nums">{line.quantity}</td>
              <td className="text-end">
                <Money value={line.unit_price} currency={currency} />
                {!line.is_custom && line.price_overridden && (
                  <p className="text-xs text-walnut" data-testid="price-overridden">
                    {t("orders.lines.catalogueWas")}{" "}
                    <Money value={line.catalogue_unit_price} currency={currency} />
                  </p>
                )}
              </td>
              <td className="text-end">
                <Money value={line.discount_amount} currency={currency} />
              </td>
              <td className="text-end font-medium">
                <Money value={line.line_total} currency={currency} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- page layout (B044) ----------------------------------------------------------------------
/**
 * Dense key facts of a document page: two columns on phones, three on desktops and four on
 * wide screens (overrides the looser `ui-dl` rhythm; utilities win over component classes).
 */
export const FACTS_CLASS = "ui-dl grid-cols-2 gap-x-6 gap-y-3 lg:grid-cols-3 2xl:grid-cols-4";

/** One key fact; `wide` spans the whole row on phones and two columns elsewhere (notes, addresses). */
export function Fact({
  label,
  children,
  wide = false,
}: {
  label: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <div className={wide ? "col-span-2" : "min-w-0"}>
      <dt>{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

/**
 * Order of the action buttons on every document page: the forward actions keep the server's
 * order and come first, the destructive ones (`danger`) always come last.
 */
export function sortActions(codes: readonly string[], danger: readonly string[]): string[] {
  return [...codes.filter((c) => !danger.includes(c)), ...codes.filter((c) => danger.includes(c))];
}

/** The action row under a document's key facts (one placement on every document page). */
export function ActionBar({ testId, children }: { testId?: string; children: ReactNode }) {
  return (
    <div
      className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4 max-sm:[&>*]:flex-1"
      data-testid={testId}
    >
      {children}
    </div>
  );
}

/**
 * The buttons that end a form: cancel first, the primary submit last, both aligned to the end
 * (the same place on every sales desk form); full width and stacked on phones.
 */
export function FormActions({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-2 max-sm:[&>*]:flex-1">
      {children}
    </div>
  );
}

/**
 * A secondary card that starts folded (history, activity): the content stays in the page, so
 * nothing is hidden from assistive technology once opened, and the count shows what it holds.
 */
export function CollapsibleCard({
  title,
  count,
  children,
  defaultOpen = false,
  testId,
}: {
  title: ReactNode;
  count?: number;
  children: ReactNode;
  defaultOpen?: boolean;
  testId?: string;
}) {
  return (
    <details className="group ui-card" open={defaultOpen} data-testid={testId}>
      <summary className="-m-1 flex min-h-9 cursor-pointer list-none items-center justify-between gap-3 rounded-control p-1 focus-visible:outline-2 focus-visible:outline-gold [&::-webkit-details-marker]:hidden">
        <h2 className="ui-section-title">
          {title}
          {count !== undefined && (
            <span className="ms-2 text-sm font-normal text-fg-muted tabular-nums">({count})</span>
          )}
        </h2>
        <ChevronDown
          aria-hidden
          className="size-4 shrink-0 text-fg-muted transition-transform group-open:rotate-180"
        />
      </summary>
      <div className="mt-4">{children}</div>
    </details>
  );
}

export function History({
  entries,
}: {
  entries: {
    id: string | number;
    at: string;
    label: ReactNode;
    detail?: ReactNode;
    actor?: Person | null;
  }[];
}) {
  const { t } = useTranslation();
  const lang = useLang();
  if (entries.length === 0) return <p className="ui-hint">{t("orders.history.empty")}</p>;
  return (
    <ol className="space-y-3 text-sm" data-testid="document-history">
      {entries.map((entry) => (
        <li key={entry.id} className="border-s-2 border-line ps-3">
          <p className="flex flex-wrap gap-x-3">
            <span className="text-fg-muted tabular-nums">{formatDateTime(entry.at, lang)}</span>
            <span className="font-medium">{entry.label}</span>
            {entry.actor && <span className="text-fg-muted">{entry.actor.full_name}</span>}
          </p>
          {entry.detail && (
            <p className="mt-0.5 whitespace-pre-wrap text-fg-muted">{entry.detail}</p>
          )}
        </li>
      ))}
    </ol>
  );
}
