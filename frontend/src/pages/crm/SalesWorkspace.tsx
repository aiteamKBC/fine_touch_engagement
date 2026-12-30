/**
 * Unified sales workspace (B043 / T031): one screen for a whole customer conversation — find or
 * register the customer, see what is already open, discuss products, then choose ONE outcome.
 *
 * Everything entered is kept in one draft while the outcome changes (progressive disclosure:
 * only the fields of the chosen outcome are shown). One request key per conversation, so a
 * double click or a retry saves once; leaving with unsaved work asks first, and an unfinished
 * conversation can be recovered after a refresh or browser restart (workspaceDraft.ts). The server runs the
 * existing rules (identity, follow-ups, quotations, reservations, orders, conversions, pricing,
 * discount ceiling, permissions) and is authoritative; totals shown here are an estimate.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ExternalLink, Plus, RotateCcw } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useBlocker, useSearchParams } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  PageHeader,
  Spinner,
  fieldErrors,
} from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { createCustomer, type NewCustomer } from "../../features/crm/api";
import { DateText, Money, PERM, useCan } from "../../features/crm/components";
import {
  newRequestKey,
  transitionQuotation,
  transitionReservation,
  useStaff,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionError,
  CodeBadge,
  CustomerPicker,
  emptyCustomLine,
  FormActions,
  type LineDraft,
  LinesEditor,
  linesToInput,
  ORDER_PERM,
  PersonName,
  previewTotals,
  SALES_DOCUMENT_READERS,
  SelectField,
  StaffSelect,
  TextArea,
  TotalsBox,
  useDeskPermissions,
  useHasAny,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import {
  fetchWorkspaceContext,
  type InterestLine,
  saveWorkspaceOutcome,
  type WorkspaceContext,
  type WorkspaceOutcome,
  type WorkspaceOutcomeResult,
  WORKSPACE_OUTCOMES,
} from "../../features/orders/workspace";
import {
  clearDraft,
  readDraft,
  saveDraft,
  type StoredDraft,
} from "../../features/orders/workspaceDraft";
import { businessNowInput, fromBusinessInput } from "../../lib/format";
import { usePhoneOwnerCheck, validateNewCustomer } from "./CustomersPages";

const HANDLE_CALLS = "calls.handle_calls";
const CHANNEL_FALLBACK = [
  "phone",
  "whatsapp",
  "facebook",
  "instagram",
  "showroom",
  "website_assisted",
  "corporate",
  "other",
];
const ACQUISITION_FALLBACK = [...CHANNEL_FALLBACK, "website", "referral", "returning"];
const LOST_REASONS = [
  "price",
  "availability",
  "delivery_time",
  "competitor",
  "no_response",
  "changed_mind",
  "duplicate",
  "other",
];
const RESERVATION_START = ["inquiry", "requested", "confirmed"];
const OPEN_QUOTATIONS = ["draft", "sent", "accepted"];
const OPEN_RESERVATIONS = ["inquiry", "requested", "confirmed"];
const MAX_HOLD_DAYS = 90;
const OPPORTUNITY_OUTCOMES: WorkspaceOutcome[] = ["lead", "follow_up", "no_sale"];

interface PickedCustomer {
  id: string;
  name: string;
}

interface ConvertTarget {
  kind: "quotation" | "reservation";
  id: string;
  number: string;
  version: number;
  status: string;
}

interface Draft {
  customer: PickedCustomer | null;
  channel: string;
  direction: "inbound" | "outbound";
  acquisition: string;
  lines: LineDraft[];
  notes: string;
  outcome: WorkspaceOutcome | null;
  opportunityId: string | null;
  opportunityChosen: boolean;
  convert: ConvertTarget | null;
  followUpAt: string;
  lostReason: string;
  lostNote: string;
  validUntil: string;
  discount: string;
  delivery: string;
  resStatus: string;
  reservedUntil: string;
  address: string;
  deliveryDate: string;
  /** Responsible employee of a new document ("" = the signed-in employee). */
  responsible: string;
}

function pick(doc: { id: string; number: string; version: number; status: string }) {
  return { id: doc.id, number: doc.number, version: doc.version, status: doc.status };
}

function emptyDraft(customer: PickedCustomer | null = null): Draft {
  return {
    customer,
    channel: "phone",
    direction: "inbound",
    acquisition: "",
    lines: [],
    notes: "",
    outcome: null,
    opportunityId: null,
    opportunityChosen: false,
    convert: null,
    followUpAt: "",
    lostReason: "",
    lostNote: "",
    validUntil: "",
    discount: "",
    delivery: "",
    resStatus: "requested",
    reservedUntil: "",
    address: "",
    deliveryDate: "",
    responsible: "",
  };
}

/** A recovered draft: unknown or missing fields fall back to defaults, lines get fresh keys. */
function restoreDraft(stored: StoredDraft<Partial<Draft>>): Draft {
  const saved = stored.draft;
  const lines = Array.isArray(saved.lines) ? saved.lines : [];
  return {
    ...emptyDraft(),
    ...saved,
    lines: lines.map((line) => ({ ...emptyCustomLine(), ...line, key: emptyCustomLine().key })),
  };
}

function plusDaysInput(days: number): string {
  return businessNowInput(new Date(Date.now() + days * 86_400_000));
}

/** Products of an earlier conversation as editable lines (prices come from the catalogue). */
export function draftsFromInterest(lines: InterestLine[]): LineDraft[] {
  return lines.map((line) => ({
    ...emptyCustomLine(),
    kind: line.is_custom ? "custom" : "product",
    product_key: line.product_key,
    variant_key: line.variant_key,
    title: line.title,
    catalogue_price: line.catalogue_unit_price,
    quantity: String(line.quantity),
    description: line.description,
    image_url: line.image_url ?? null,
  }));
}

function isDirty(draft: Draft): boolean {
  return Boolean(
    draft.customer ||
    draft.lines.length > 0 ||
    draft.notes.trim() ||
    draft.outcome ||
    draft.followUpAt ||
    draft.lostReason,
  );
}

/** Worth recovering after a refresh: more than an opened customer. */
function hasWork(draft: Draft): boolean {
  return Boolean(
    draft.lines.length > 0 ||
    draft.notes.trim() ||
    draft.outcome ||
    draft.followUpAt ||
    draft.lostReason ||
    draft.convert,
  );
}

// --- customer --------------------------------------------------------------------------------
function RegisterCustomer({
  onUse,
  onCancel,
}: {
  onUse: (customer: PickedCustomer) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [idempotencyKey] = useState(() => `ec-${crypto.randomUUID()}`);
  const [form, setForm] = useState<Omit<NewCustomer, "idempotency_key">>({
    customer_type: "individual",
    full_name: "",
    organization_name: "",
    preferred_language: "",
    phone: "",
    email: "",
  });
  const [attempted, setAttempted] = useState(false);
  const phoneOwner = usePhoneOwnerCheck();
  const problems = attempted ? validateNewCustomer(form) : {};
  const set = (patch: Partial<typeof form>) => {
    setForm((current) => ({ ...current, ...patch }));
    if ("phone" in patch) phoneOwner.clear();
  };
  const create = useMutation({
    mutationFn: () => createCustomer({ ...form, idempotency_key: idempotencyKey }),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ["crm", "customers"] });
      onUse({
        id: result.customer_id,
        name: form.full_name.trim() || form.organization_name.trim(),
      });
    },
  });
  const errorsFor = (name: keyof typeof problems) => {
    const local = problems[name];
    if (local) return [t(`crm.customers.validation.${local}`)];
    return fieldErrors(create.error, name)?.map((code) =>
      t(`errors.${code}`, { defaultValue: code }),
    );
  };
  // B042: the normalised phone number decides identity. Before registering, find the number's
  // owner; an existing customer is continued (a differently spelled name is not a new person).
  const submit = async () => {
    setAttempted(true);
    if (Object.keys(validateNewCustomer(form)).length > 0) return;
    if (await phoneOwner.findOwner(form.phone)) return;
    create.mutate();
  };
  const found = phoneOwner.owner;
  return (
    <div
      className="space-y-3 rounded-card border border-line bg-surface-2/40 p-3"
      data-testid="ws-register"
    >
      <p className="ui-label">{t("salesWorkspace.customer.register")}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField
          label={t("crm.columns.type")}
          value={form.customer_type}
          onChange={(value) => set({ customer_type: value as NewCustomer["customer_type"] })}
          options={[
            ["individual", t("crm.customerType.individual")],
            ["business", t("crm.customerType.business")],
          ]}
        />
        <Field
          label={t("crm.customers.fullName")}
          name="full_name"
          value={form.full_name}
          maxLength={200}
          onChange={(event) => set({ full_name: event.target.value })}
          error={errorsFor("full_name")}
        />
        {form.customer_type === "business" && (
          <Field
            label={t("crm.customers.organization")}
            name="organization_name"
            value={form.organization_name}
            maxLength={200}
            onChange={(event) => set({ organization_name: event.target.value })}
            error={errorsFor("organization_name")}
          />
        )}
        <Field
          label={t("crm.columns.phone")}
          name="phone"
          dir="ltr"
          inputMode="tel"
          value={form.phone}
          maxLength={30}
          hint={t("crm.customers.phoneHint")}
          onChange={(event) => set({ phone: event.target.value })}
          error={errorsFor("phone")}
          data-testid="ws-register-phone"
        />
        <Field
          label={t("crm.columns.email")}
          name="email"
          type="email"
          dir="ltr"
          value={form.email}
          maxLength={254}
          onChange={(event) => set({ email: event.target.value })}
          error={errorsFor("email")}
        />
      </div>
      {found && (
        <Alert tone="warning">
          <div className="space-y-2" data-testid="ws-phone-owner">
            <p>
              {t("salesWorkspace.customer.phoneOwner", {
                name: found.display_name || t("crm.customers.unnamed"),
              })}
            </p>
            {found.status === "active" ? (
              <Button
                variant="secondary"
                onClick={() =>
                  onUse({ id: found.id, name: found.display_name || t("crm.customers.unnamed") })
                }
                data-testid="ws-use-owner"
              >
                {t("salesWorkspace.customer.useOwner")}
              </Button>
            ) : (
              <p>{t("salesWorkspace.customer.ownerInactive")}</p>
            )}
          </div>
        </Alert>
      )}
      <ActionError error={create.error} />
      <FormActions>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button
          disabled={create.isPending || phoneOwner.checking}
          onClick={() => void submit()}
          data-testid="ws-register-save"
        >
          {create.isPending || phoneOwner.checking
            ? t("common.working")
            : t("orders.form.saveCustomer")}
        </Button>
      </FormActions>
    </div>
  );
}

function CustomerCard({
  context,
  onChange,
}: {
  context: WorkspaceContext | undefined;
  onChange: () => void;
}) {
  const { t } = useTranslation();
  const customer = context?.customer;
  return (
    <div className="space-y-3" data-testid="ws-customer">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="text-base font-semibold" data-testid="ws-customer-name">
            {customer?.display_name || t("crm.customers.unnamed")}
          </p>
          {customer && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={customer.lifecycle_stage === "lead" ? "amber" : "green"}>
                {t(`crm.stage.${customer.lifecycle_stage}`, {
                  defaultValue: customer.lifecycle_stage,
                })}
              </Badge>
              {customer.phones.length > 0 ? (
                customer.phones.map((phone) => (
                  <bdi key={phone} dir="ltr" className="text-fg-muted">
                    {phone}
                  </bdi>
                ))
              ) : (
                <span className="text-fg-muted">{t("salesWorkspace.customer.noPhone")}</span>
              )}
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {customer && (
            <Link
              to={`/crm/customers/${customer.id}`}
              target="_blank"
              rel="noreferrer"
              className="ui-btn-secondary"
              data-testid="ws-open-profile"
            >
              <ExternalLink aria-hidden className="size-4" />
              {t("salesWorkspace.customer.openProfile")}
            </Link>
          )}
          <Button variant="secondary" onClick={onChange} data-testid="ws-change-customer">
            {t("salesWorkspace.customer.change")}
          </Button>
        </div>
      </div>
      {customer && customer.requested_id !== customer.id && (
        <Alert tone="info">{t("salesWorkspace.customer.merged")}</Alert>
      )}
      {customer && customer.status !== "active" && (
        <Alert tone="warning">{t("salesWorkspace.customer.inactive")}</Alert>
      )}
    </div>
  );
}

// --- what is already open --------------------------------------------------------------------
function Section({
  title,
  children,
  count,
  collapsible = false,
}: {
  title: string;
  children: ReactNode;
  /** Shown beside the title of a folded section, so the employee knows what it holds. */
  count?: number;
  /** Reference sections (recent orders, conversations) start folded to keep the column short. */
  collapsible?: boolean;
}) {
  if (collapsible) {
    return (
      <details className="group border-t border-line pt-3">
        <summary className="flex min-h-9 cursor-pointer list-none items-center justify-between gap-2 rounded-control focus-visible:outline-2 focus-visible:outline-gold [&::-webkit-details-marker]:hidden">
          <h3 className="text-sm font-semibold text-fg">
            {title}
            {count !== undefined && (
              <span className="ms-1.5 font-normal text-fg-muted tabular-nums">({count})</span>
            )}
          </h3>
          <ChevronDown
            aria-hidden
            className="size-4 shrink-0 text-fg-muted transition-transform group-open:rotate-180"
          />
        </summary>
        <div className="mt-2">{children}</div>
      </details>
    );
  }
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold text-fg">{title}</h3>
      {children}
    </div>
  );
}

function HistoryPanel({
  context,
  opportunityId,
  convertId,
  canManageOrders,
  onContinue,
  onLoadProducts,
  onConvert,
  onDocumentChanged,
}: {
  context: WorkspaceContext;
  opportunityId: string | null;
  convertId: string | null;
  canManageOrders: boolean;
  onContinue: (opportunityId: string | null) => void;
  onLoadProducts: (lines: InterestLine[]) => void;
  onConvert: (target: ConvertTarget | null) => void;
  onDocumentChanged: () => void;
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const documents = context.documents;
  const quotations = (documents?.quotations ?? []).filter((q) =>
    OPEN_QUOTATIONS.includes(q.status),
  );
  const reservations = (documents?.reservations ?? []).filter((r) =>
    OPEN_RESERVATIONS.includes(r.status),
  );
  const orders = (documents?.orders ?? []).slice(0, 5);
  return (
    <Card title={t("salesWorkspace.context.title")}>
      <div className="space-y-4" data-testid="ws-history">
        <Section title={t("salesWorkspace.context.opportunities")}>
          {context.opportunities.length === 0 ? (
            <p className="ui-hint">{t("salesWorkspace.context.noOpportunities")}</p>
          ) : (
            <ul className="space-y-2">
              {context.opportunities.map((o) => {
                const selected = opportunityId === o.id;
                return (
                  <li
                    key={o.id}
                    className={`space-y-1.5 rounded-card border p-2.5 text-sm ${selected ? "border-walnut bg-surface-2/50" : "border-line"}`}
                    data-testid={`ws-opportunity-${o.id}`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">
                        {t(`crm.opportunityKind.${o.kind}`, { defaultValue: o.kind })}
                      </span>
                      <span className="text-fg-muted">{label("stage", o.stage)}</span>
                      <DateText value={o.created_at} />
                    </div>
                    {o.interest_summary && (
                      <p className="whitespace-pre-wrap">{o.interest_summary}</p>
                    )}
                    <p className="text-fg-muted">
                      {t("salesWorkspace.context.owner")}: <PersonName person={o.owner} />
                      {o.follow_up_due_at && (
                        <>
                          {" · "}
                          {t("salesWorkspace.context.followUpDue")}:{" "}
                          <DateText value={o.follow_up_due_at} />
                        </>
                      )}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {o.can_continue &&
                        (selected ? (
                          <Button
                            variant="secondary"
                            onClick={() => onContinue(null)}
                            data-testid="ws-start-new"
                          >
                            {t("salesWorkspace.context.startNew")}
                          </Button>
                        ) : (
                          <Button
                            variant="secondary"
                            onClick={() => onContinue(o.id)}
                            data-testid="ws-continue"
                          >
                            {t("salesWorkspace.context.continue")}
                          </Button>
                        ))}
                      {o.products.length > 0 && (
                        <Button
                          variant="secondary"
                          onClick={() => onLoadProducts(o.products)}
                          data-testid="ws-load-products"
                        >
                          {t("salesWorkspace.context.loadProducts", { count: o.products.length })}
                        </Button>
                      )}
                    </div>
                    {selected && (
                      <p className="text-olive" data-testid="ws-continuing">
                        {t("salesWorkspace.context.continuing")}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Section>

        {documents && (
          <Section title={t("salesWorkspace.context.openDocuments")}>
            {quotations.length + reservations.length === 0 ? (
              <p className="ui-hint">{t("salesWorkspace.context.noOpenDocuments")}</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {quotations.map((q) => (
                  <OpenDocument
                    key={q.id}
                    kind="quotation"
                    id={q.id}
                    number={q.number}
                    status={q.status}
                    version={q.version}
                    total={<Money value={q.total} currency={q.currency} />}
                    selected={convertId === q.id}
                    canManageOrders={canManageOrders}
                    onConvert={onConvert}
                    onChanged={onDocumentChanged}
                  />
                ))}
                {reservations.map((r) => (
                  <OpenDocument
                    key={r.id}
                    kind="reservation"
                    id={r.id}
                    number={r.number}
                    status={r.status}
                    version={r.version}
                    selected={convertId === r.id}
                    canManageOrders={canManageOrders}
                    onConvert={onConvert}
                    onChanged={onDocumentChanged}
                  />
                ))}
              </ul>
            )}
          </Section>
        )}

        {documents && (
          <Section
            title={t("salesWorkspace.context.recentOrders")}
            count={orders.length}
            collapsible
          >
            {orders.length === 0 ? (
              <p className="ui-hint">{t("salesWorkspace.context.noOrders")}</p>
            ) : (
              <ul className="space-y-1.5 text-sm" data-testid="ws-orders">
                {orders.map((row) => (
                  <li key={row.id} className="flex flex-wrap items-center gap-3">
                    <Link
                      to={`/crm/orders/${row.id}`}
                      target="_blank"
                      rel="noreferrer"
                      className="ui-link"
                    >
                      <bdi dir="ltr">{row.number}</bdi>
                    </Link>
                    <DateText value={row.created_at} />
                    <CodeBadge group="orderStatus" code={row.status} />
                    <Money value={row.total} currency={row.currency} />
                  </li>
                ))}
              </ul>
            )}
          </Section>
        )}

        <Section
          title={t("salesWorkspace.context.conversations")}
          count={Math.min(context.interactions.length, 5)}
          collapsible
        >
          {context.interactions.length === 0 ? (
            <p className="ui-hint">{t("salesWorkspace.context.noConversations")}</p>
          ) : (
            <ul className="space-y-1.5 text-sm" data-testid="ws-conversations">
              {context.interactions.slice(0, 5).map((row) => (
                <li key={row.id} className="space-y-0.5">
                  <p className="text-fg-muted">
                    <DateText value={row.occurred_at} /> ·{" "}
                    {t(`crm.interactions.channel.${row.channel}`, { defaultValue: row.channel })} ·{" "}
                    {t(`crm.interactions.direction.${row.direction}`, {
                      defaultValue: row.direction,
                    })}
                  </p>
                  {row.summary && <p className="whitespace-pre-wrap">{row.summary}</p>}
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>
    </Card>
  );
}

function OpenDocument({
  kind,
  id,
  number,
  status,
  version,
  total,
  selected,
  canManageOrders,
  onConvert,
  onChanged,
}: {
  kind: "quotation" | "reservation";
  id: string;
  number: string;
  status: string;
  version: number;
  total?: ReactNode;
  selected: boolean;
  canManageOrders: boolean;
  onConvert: (target: ConvertTarget | null) => void;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const [holdUntil, setHoldUntil] = useState("");
  const send = useMutation({
    mutationFn: () => transitionQuotation(id, { status: "sent", expected_version: version }),
    onSuccess: onChanged,
  });
  const confirmHold = useMutation({
    mutationFn: () =>
      transitionReservation(id, {
        status: "confirmed",
        expected_version: version,
        reserved_until: fromBusinessInput(holdUntil),
      }),
    onSuccess: onChanged,
  });
  // Existing conversion rules: an accepted quotation (a sent one is accepted on conversion) or a
  // confirmed reservation becomes exactly one order.
  const convertible =
    kind === "quotation" ? status === "sent" || status === "accepted" : status === "confirmed";
  const path = kind === "quotation" ? "quotations" : "reservations";
  return (
    <li
      className={`space-y-2 rounded-card border p-2.5 ${selected ? "border-walnut bg-surface-2/50" : "border-line"}`}
      data-testid={`ws-document-${id}`}
    >
      <div className="flex flex-wrap items-center gap-3">
        <Link to={`/crm/${path}/${id}`} target="_blank" rel="noreferrer" className="ui-link">
          <bdi dir="ltr">{number}</bdi>
        </Link>
        <CodeBadge
          group={kind === "quotation" ? "quotationStatus" : "reservationStatus"}
          code={status}
        />
        {total}
      </div>
      {canManageOrders && (
        <div className="flex flex-wrap items-end gap-2">
          {convertible &&
            (selected ? (
              <Button
                variant="secondary"
                onClick={() => onConvert(null)}
                data-testid="ws-convert-clear"
              >
                {t("salesWorkspace.conversation.useNewProducts")}
              </Button>
            ) : (
              <Button
                variant="secondary"
                onClick={() => onConvert({ kind, id, number, version, status })}
                data-testid="ws-convert"
              >
                {t("salesWorkspace.context.useForOrder")}
              </Button>
            ))}
          {kind === "quotation" && status === "draft" && (
            <Button
              variant="secondary"
              disabled={send.isPending}
              onClick={() => send.mutate()}
              data-testid="ws-quotation-send"
            >
              {t("salesWorkspace.context.markSent")}
            </Button>
          )}
          {kind === "reservation" && status !== "confirmed" && (
            <>
              <Field
                label={t("salesWorkspace.context.holdUntil")}
                type="datetime-local"
                value={holdUntil}
                min={businessNowInput()}
                max={plusDaysInput(MAX_HOLD_DAYS)}
                onChange={(event) => setHoldUntil(event.target.value)}
                data-testid="ws-hold-until"
              />
              <Button
                variant="secondary"
                disabled={!holdUntil || confirmHold.isPending}
                onClick={() => confirmHold.mutate()}
                data-testid="ws-hold-confirm"
              >
                {t("salesWorkspace.context.confirmHold")}
              </Button>
            </>
          )}
        </div>
      )}
      {selected && kind === "quotation" && status === "sent" && (
        <p className="ui-hint">{t("salesWorkspace.context.acceptanceNote")}</p>
      )}
      <ActionError error={send.error ?? confirmHold.error} />
    </li>
  );
}

// --- the page --------------------------------------------------------------------------------
export function SalesWorkspacePage() {
  const { t } = useTranslation();
  const can = useCan();
  const hasAny = useHasAny();
  const options = useOptions();
  const perms = useDeskPermissions();
  const vocabulary = useVocabulary(hasAny(SALES_DOCUMENT_READERS));
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [params, setParams] = useSearchParams();
  const session = useSession();
  const me = session.data?.user ?? null;
  const userId = me?.id ?? "";
  const staff = useStaff(perms.supervise_work);
  const initialCustomer = params.get("customer");
  // Context handed over from a call, follow-up, enquiry or document (B044 D4): the customer, the
  // enquiry to continue, the conversation channel and direction, and a document to convert.
  // Each is only a starting value: the employee can change it, and the server checks it.
  const requestedOpportunity = params.get("opportunity");
  const requestedDocument = params.get("quotation") ?? params.get("reservation");
  // An unfinished conversation of this employee in this tab: offered before anything else.
  const [recovery, setRecovery] = useState(() => readDraft<Partial<Draft>>(userId));
  const [draft, setDraft] = useState<Draft>(() => {
    const start = emptyDraft(initialCustomer ? { id: initialCustomer, name: "" } : null);
    const channel = params.get("channel");
    const direction = params.get("direction");
    return {
      ...start,
      channel: channel && /^[a-z_]{2,32}$/.test(channel) ? channel : start.channel,
      direction: direction === "inbound" || direction === "outbound" ? direction : start.direction,
    };
  });
  // Opened from an inbox conversation: the saved outcome is linked to it (the server checks access).
  const [conversationId, setConversationId] = useState(() => {
    const value = params.get("conversation");
    return value && /^[0-9a-fA-F-]{8,64}$/.test(value) ? value : null;
  });
  const [documentApplied, setDocumentApplied] = useState(false);
  const [requestKey, setRequestKey] = useState(newRequestKey);
  const [registering, setRegistering] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [result, setResult] = useState<WorkspaceOutcomeResult | null>(null);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));

  const customerId = draft.customer?.id ?? null;
  const context = useQuery({
    queryKey: ["orders", "workspace", customerId],
    queryFn: () => fetchWorkspaceContext(customerId ?? ""),
    enabled: Boolean(customerId),
  });
  const data = context.data;

  // A merged customer is continued as the surviving customer; the employee's latest open enquiry
  // is continued by default (never a second enquiry for the same conversation) until they choose.
  const effectiveCustomerId = data?.customer.id ?? customerId;
  const opportunityId = draft.opportunityChosen
    ? draft.opportunityId
    : (data?.opportunities.find((o) => o.id === requestedOpportunity && o.can_continue)?.id ??
      data?.opportunities.find((o) => o.can_continue)?.id ??
      null);
  // A quotation or reservation opened "for an order" is selected once its customer's documents
  // are loaded, only when the existing conversion rule allows it (sent or accepted quotation,
  // confirmed reservation); otherwise nothing is preselected.
  if (data && requestedDocument && !documentApplied && can(ORDER_PERM.manage)) {
    setDocumentApplied(true);
    const quotation = data.documents?.quotations.find((q) => q.id === requestedDocument);
    const reservation = data.documents?.reservations.find((r) => r.id === requestedDocument);
    const target: ConvertTarget | null =
      quotation && (quotation.status === "sent" || quotation.status === "accepted")
        ? { kind: "quotation", ...pick(quotation) }
        : reservation && reservation.status === "confirmed"
          ? { kind: "reservation", ...pick(reservation) }
          : null;
    if (target && !draft.convert)
      setDraft((current) => ({ ...current, convert: target, outcome: "order" }));
  }

  const dirty = isDirty(draft) && !result;
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void confirm({
      title: t("salesWorkspace.leaveTitle"),
      message: t("salesWorkspace.leaveMessage"),
      confirmLabel: t("salesWorkspace.leave"),
      tone: "danger",
    }).then((answer) => (answer.confirmed ? blocker.proceed() : blocker.reset()));
  }, [blocker, confirm, t]);
  // Keep the unfinished conversation for recovery (not while the recovery choice is open).
  const loadedName = data?.customer.display_name ?? "";
  useEffect(() => {
    if (!userId || recovery || result) return;
    if (!hasWork(draft)) {
      clearDraft(userId);
      return;
    }
    const customer = draft.customer && {
      ...draft.customer,
      name: draft.customer.name || loadedName,
    };
    saveDraft(userId, requestKey, { ...draft, customer });
  }, [userId, recovery, result, draft, requestKey, loadedName]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const allowed: WorkspaceOutcome[] =
    data?.allowed_outcomes ??
    WORKSPACE_OUTCOMES.filter((o) =>
      OPPORTUNITY_OUTCOMES.includes(o) ? can(HANDLE_CALLS) : can(ORDER_PERM.manage),
    );
  const outcome = draft.outcome && allowed.includes(draft.outcome) ? draft.outcome : null;
  const converting = outcome === "order" && draft.convert !== null;
  const documentOutcome =
    outcome === "quotation" || outcome === "reservation" || outcome === "order";
  const moneyExtras = (outcome === "quotation" || outcome === "order") && !converting;
  const currency = vocabulary.data?.currency ?? "EGP";
  const totals = previewTotals(
    draft.lines,
    moneyExtras ? draft.discount : "",
    moneyExtras ? draft.delivery : "",
  );
  const showAcquisition = Boolean(data && !data.acquisition_channel && can(PERM.manageCustomers));
  // Existing assignment rule: a new document belongs to the signed-in employee; only supervisors
  // may name someone else (the server checks). Enquiries stay with their owner when continued.
  const choosesResponsible = documentOutcome && !converting && perms.supervise_work;
  const continued = data?.opportunities.find((o) => o.id === opportunityId) ?? null;
  const inactive = Boolean(data && data.customer.status !== "active");

  const save = useMutation({
    mutationFn: () => {
      if (!draft.customer || !outcome) throw new Error("incomplete");
      return saveWorkspaceOutcome({
        request_key: requestKey,
        customer_id: effectiveCustomerId ?? draft.customer.id,
        outcome,
        sales_channel: draft.channel,
        direction: draft.direction,
        notes: draft.notes.trim(),
        acquisition_channel: showAcquisition && draft.acquisition ? draft.acquisition : undefined,
        opportunity_id: opportunityId,
        responsible_id: choosesResponsible && draft.responsible ? draft.responsible : null,
        lines: converting ? [] : linesToInput(draft.lines),
        discount_amount: moneyExtras && draft.discount.trim() ? draft.discount.trim() : null,
        delivery_charge: moneyExtras && draft.delivery.trim() ? draft.delivery.trim() : null,
        follow_up_due_at: outcome === "follow_up" ? fromBusinessInput(draft.followUpAt) : null,
        lost_reason: outcome === "no_sale" ? draft.lostReason : undefined,
        lost_note: outcome === "no_sale" ? draft.lostNote.trim() : undefined,
        valid_until: outcome === "quotation" ? draft.validUntil || null : null,
        reservation_status: outcome === "reservation" ? draft.resStatus : undefined,
        reserved_until:
          outcome === "reservation" && draft.reservedUntil
            ? fromBusinessInput(draft.reservedUntil)
            : null,
        delivery_address: outcome === "order" ? draft.address.trim() : undefined,
        scheduled_delivery_date: outcome === "order" ? draft.deliveryDate || null : null,
        convert:
          converting && draft.convert
            ? {
                kind: draft.convert.kind,
                id: draft.convert.id,
                expected_version: draft.convert.version,
                record_acceptance:
                  draft.convert.kind === "quotation" && draft.convert.status === "sent",
              }
            : null,
        ...(conversationId ? { conversation_id: conversationId } : {}),
      });
    },
    onSuccess: async (row) => {
      clearDraft(userId);
      setResult(row);
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
      await queryClient.invalidateQueries({ queryKey: ["crm"] });
    },
  });

  const validate = (): string | null => {
    if (!draft.customer) return t("salesWorkspace.validation.customer");
    if (!outcome) return t("salesWorkspace.validation.outcome");
    if (inactive) return t("salesWorkspace.customer.inactive");
    if (outcome === "follow_up") {
      if (!draft.followUpAt) return t("salesWorkspace.validation.followUpAt");
      if (!draft.notes.trim()) return t("salesWorkspace.validation.followUpReason");
    }
    if (outcome === "no_sale") {
      if (!draft.lostReason) return t("salesWorkspace.validation.lostReason");
      if (draft.lostReason === "other" && !draft.lostNote.trim())
        return t("salesWorkspace.validation.lostNote");
    }
    if (documentOutcome && !converting && draft.lines.length === 0)
      return t("salesWorkspace.validation.lines");
    if (outcome === "reservation" && draft.resStatus === "confirmed" && !draft.reservedUntil)
      return t("salesWorkspace.validation.reservedUntil");
    return null;
  };

  const submit = async () => {
    const issue = validate();
    setProblem(issue);
    if (issue || save.isPending) return;
    if (outcome === "order") {
      const answer = await confirm({
        title: t("salesWorkspace.outcome.confirmOrderTitle"),
        message: t("salesWorkspace.outcome.confirmOrderMessage"),
        confirmLabel: t("salesWorkspace.outcome.confirmOrder"),
      });
      if (!answer.confirmed) return;
    }
    save.mutate();
  };

  const reset = async (keepCustomer: boolean) => {
    if (dirty) {
      const answer = await confirm({
        title: t("salesWorkspace.discardTitle"),
        message: t("salesWorkspace.discardMessage"),
        confirmLabel: t("salesWorkspace.discard"),
        tone: "danger",
      });
      if (!answer.confirmed) return;
    }
    clearDraft(userId);
    setDraft(emptyDraft(keepCustomer ? draft.customer : null));
    setRequestKey(newRequestKey());
    setResult(null);
    setProblem(null);
    save.reset();
    if (!keepCustomer) setConversationId(null);
    if (!keepCustomer && params.get("customer")) setParams({}, { replace: true });
  };

  const chooseCustomer = (customer: PickedCustomer | null) => {
    // A different customer starts from their own history: enquiry and document choices reset,
    // the products and notes of the conversation are kept.
    setDraft((current) => ({
      ...current,
      customer,
      opportunityId: null,
      opportunityChosen: false,
      convert: null,
      acquisition: "",
    }));
    setRegistering(false);
  };

  const recover = () => {
    if (!recovery) return;
    setDraft(restoreDraft(recovery));
    setRequestKey(recovery.requestKey);
    setRecovery(null);
    setProblem(null);
    // A recovered conversation is not the inbox conversation this page was opened from.
    setConversationId(null);
    if (params.get("customer")) setParams({}, { replace: true });
  };

  const discardRecovery = async () => {
    const answer = await confirm({
      title: t("salesWorkspace.discardTitle"),
      message: t("salesWorkspace.discardMessage"),
      confirmLabel: t("salesWorkspace.discard"),
      tone: "danger",
    });
    if (!answer.confirmed) return;
    clearDraft(userId);
    setRecovery(null);
  };

  if (recovery) {
    const saved = recovery.draft;
    return (
      <div className="space-y-6" data-testid="sales-workspace">
        <PageHeader title={t("salesWorkspace.title")} description={t("salesWorkspace.subtitle")} />
        <Card title={t("salesWorkspace.draft.title")}>
          <div className="space-y-4" data-testid="ws-draft">
            <p>{t("salesWorkspace.draft.message")}</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-fg-muted">{t("salesWorkspace.draft.savedAt")}</dt>
              <dd>
                <DateText value={new Date(recovery.savedAt).toISOString()} />
              </dd>
              {saved.customer && (
                <>
                  <dt className="text-fg-muted">{t("salesWorkspace.customer.title")}</dt>
                  <dd data-testid="ws-draft-customer">
                    {saved.customer.name || t("crm.customers.unnamed")}
                  </dd>
                </>
              )}
              {saved.outcome && (
                <>
                  <dt className="text-fg-muted">{t("salesWorkspace.outcome.title")}</dt>
                  <dd>{t(`salesWorkspace.outcome.${saved.outcome}`)}</dd>
                </>
              )}
            </dl>
            <div className="flex flex-wrap gap-2">
              <Button onClick={recover} data-testid="ws-draft-recover">
                {t("salesWorkspace.draft.recover")}
              </Button>
              <Button
                variant="secondary"
                onClick={() => void discardRecovery()}
                data-testid="ws-draft-discard"
              >
                {t("salesWorkspace.draft.discard")}
              </Button>
            </div>
          </div>
        </Card>
        {dialog}
      </div>
    );
  }

  if (result) {
    return (
      <ResultView
        result={result}
        onNew={() => void reset(false)}
        onSameCustomer={() => void reset(true)}
      />
    );
  }

  return (
    <div className="space-y-5" data-testid="sales-workspace">
      <PageHeader
        title={t("salesWorkspace.title")}
        description={t("salesWorkspace.subtitle")}
        actions={
          <Button variant="secondary" onClick={() => void reset(false)} data-testid="ws-new">
            <RotateCcw aria-hidden className="size-4" />
            {t("salesWorkspace.newConversation")}
          </Button>
        }
      />
      {/* Customer and what is already open on the side; the conversation and its outcome get
          the wider column. One column on phones and tablets. */}
      <div className="grid items-start gap-5 lg:grid-cols-12">
        <div className="min-w-0 space-y-5 lg:col-span-5 xl:col-span-4">
          <Card title={t("salesWorkspace.customer.title")}>
            {draft.customer ? (
              <>
                {context.isPending && <Spinner />}
                <ActionError error={context.error} />
                {!context.isPending && (
                  <CustomerCard context={data} onChange={() => chooseCustomer(null)} />
                )}
              </>
            ) : registering ? (
              <RegisterCustomer onUse={chooseCustomer} onCancel={() => setRegistering(false)} />
            ) : (
              <div className="space-y-3">
                <CustomerPicker value={null} onChange={chooseCustomer} />
                {can(PERM.manageCustomers) && (
                  <Button
                    variant="secondary"
                    onClick={() => setRegistering(true)}
                    data-testid="ws-register-open"
                  >
                    <Plus aria-hidden className="size-4" />
                    {t("salesWorkspace.customer.register")}
                  </Button>
                )}
              </div>
            )}
          </Card>
          {data && (
            <HistoryPanel
              context={data}
              opportunityId={opportunityId}
              convertId={draft.convert?.id ?? null}
              canManageOrders={allowed.includes("order")}
              onContinue={(id) => set({ opportunityId: id, opportunityChosen: true })}
              onLoadProducts={(lines) =>
                set({ lines: [...draft.lines, ...draftsFromInterest(lines)] })
              }
              onConvert={(target) =>
                set({ convert: target, outcome: target ? "order" : draft.outcome })
              }
              onDocumentChanged={() => void context.refetch()}
            />
          )}
        </div>

        <div className="min-w-0 space-y-5 lg:col-span-7 xl:col-span-8">
          <Card title={t("salesWorkspace.conversation.title")}>
            <div className="space-y-4" data-testid="ws-conversation">
              {conversationId && (
                <p className="ui-hint" data-testid="ws-from-inbox">
                  {t("salesWorkspace.conversation.fromInbox")}{" "}
                  <Link to={`/inbox/${conversationId}`} className="ui-link">
                    {t("salesWorkspace.conversation.openInbox")}
                  </Link>
                </p>
              )}
              <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
                <SelectField
                  label={t("salesWorkspace.conversation.channel")}
                  value={draft.channel}
                  onChange={(value) => set({ channel: value })}
                  options={options(
                    "salesChannel",
                    vocabulary.data?.sales_channels ?? CHANNEL_FALLBACK,
                  )}
                  testId="ws-channel"
                />
                <SelectField
                  label={t("salesWorkspace.conversation.direction")}
                  value={draft.direction}
                  onChange={(value) => set({ direction: value as Draft["direction"] })}
                  options={[
                    ["inbound", t("salesWorkspace.conversation.inbound")],
                    ["outbound", t("salesWorkspace.conversation.outbound")],
                  ]}
                  testId="ws-direction"
                />
                {showAcquisition && (
                  <SelectField
                    label={t("salesWorkspace.conversation.acquisition")}
                    value={draft.acquisition}
                    onChange={(value) => set({ acquisition: value })}
                    empty={t("salesWorkspace.conversation.acquisitionNone")}
                    options={options(
                      "acquisitionChannel",
                      vocabulary.data?.acquisition_channels ?? ACQUISITION_FALLBACK,
                    )}
                    testId="ws-acquisition"
                  />
                )}
                {choosesResponsible ? (
                  <StaffSelect
                    label={t("orders.form.responsible")}
                    people={staff.data?.sales ?? []}
                    value={draft.responsible}
                    onChange={(value) => set({ responsible: value })}
                    empty={t("orders.form.responsibleSelf")}
                    testId="ws-responsible"
                  />
                ) : (
                  <div className="space-y-1 text-sm" data-testid="ws-responsible-view">
                    <p className="ui-label">{t("orders.form.responsible")}</p>
                    <p>
                      {converting ? (
                        t("salesWorkspace.conversation.responsibleKept")
                      ) : outcome && OPPORTUNITY_OUTCOMES.includes(outcome) && continued ? (
                        <PersonName person={continued.owner} />
                      ) : (
                        me?.full_name || t("orders.form.responsibleSelf")
                      )}
                    </p>
                  </div>
                )}
              </div>

              {converting && draft.convert ? (
                <Alert tone="info">
                  <div className="space-y-2" data-testid="ws-converting">
                    <p>
                      {t("salesWorkspace.conversation.convertingFrom", {
                        number: draft.convert.number,
                      })}
                    </p>
                    <Button variant="secondary" onClick={() => set({ convert: null })}>
                      {t("salesWorkspace.conversation.useNewProducts")}
                    </Button>
                  </div>
                </Alert>
              ) : (
                <>
                  <LinesEditor
                    lines={draft.lines}
                    onChange={(lines) => set({ lines })}
                    canOverride={perms.override_price}
                    canDiscount={perms.apply_discount}
                    currency={currency}
                    error={save.error}
                    showImages
                  />
                  {!documentOutcome && draft.lines.length > 0 && (
                    <p className="ui-hint">{t("salesWorkspace.conversation.pricesLater")}</p>
                  )}
                </>
              )}

              <TextArea
                label={
                  outcome === "follow_up"
                    ? t("salesWorkspace.conversation.followUpNotes")
                    : t("salesWorkspace.conversation.notes")
                }
                value={draft.notes}
                onChange={(value) => set({ notes: value })}
                maxLength={1000}
                rows={2}
              />
              <p className="ui-hint -mt-2">{t("salesWorkspace.conversation.notesHint")}</p>
            </div>
          </Card>

          <Card title={t("salesWorkspace.outcome.title")}>
            <div className="space-y-4" data-testid="ws-outcome">
              <fieldset>
                <legend className="sr-only">{t("salesWorkspace.outcome.title")}</legend>
                {/* Compact choice tiles: two per row on phones, three on desktops. */}
                <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
                  {WORKSPACE_OUTCOMES.filter((o) => allowed.includes(o)).map((o) => (
                    <label
                      key={o}
                      className={`flex min-h-11 cursor-pointer flex-col gap-0.5 rounded-card border px-3 py-2 text-sm transition-colors focus-within:outline-2 focus-within:outline-gold hover:border-walnut/60 ${outcome === o ? "border-walnut bg-surface-2" : "border-line"}`}
                    >
                      <span className="flex items-center gap-2 font-medium">
                        <input
                          type="radio"
                          name="ws-outcome"
                          value={o}
                          checked={outcome === o}
                          onChange={() =>
                            set({ outcome: o, convert: o === "order" ? draft.convert : null })
                          }
                          data-testid={`ws-outcome-${o}`}
                        />
                        {t(`salesWorkspace.outcome.${o}`)}
                      </span>
                      <span className="text-xs leading-snug text-fg-muted">
                        {t(`salesWorkspace.outcome.hint.${o}`)}
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>

              {outcome === "reservation" && (
                <Alert tone="info">{t("orders.reservations.noStockNote")}</Alert>
              )}

              {/* The chosen outcome's fields in one grid (only those of the outcome are shown). */}
              {(outcome === "follow_up" ||
                outcome === "no_sale" ||
                outcome === "quotation" ||
                outcome === "reservation" ||
                outcome === "order" ||
                moneyExtras) && (
                <div className="grid gap-3 border-t border-line pt-4 sm:grid-cols-2 xl:grid-cols-3">
                  {outcome === "follow_up" && (
                    <Field
                      label={t("salesWorkspace.outcome.followUpAt")}
                      type="datetime-local"
                      value={draft.followUpAt}
                      min={businessNowInput()}
                      onChange={(event) => set({ followUpAt: event.target.value })}
                      error={fieldErrors(save.error, "follow_up_due_at")?.map((c) =>
                        t(`errors.${c}`, { defaultValue: t("errors.invalid_value") }),
                      )}
                      data-testid="ws-follow-up-at"
                    />
                  )}

                  {outcome === "no_sale" && (
                    <>
                      <SelectField
                        label={t("salesWorkspace.outcome.lostReason")}
                        value={draft.lostReason}
                        onChange={(value) => set({ lostReason: value })}
                        empty={t("salesWorkspace.outcome.chooseReason")}
                        options={options(
                          "lostReason",
                          vocabulary.data?.lost_reasons ?? LOST_REASONS,
                        )}
                        testId="ws-lost-reason"
                      />
                      <div className="xl:col-span-2">
                        <TextArea
                          label={t("salesWorkspace.outcome.lostNote")}
                          value={draft.lostNote}
                          onChange={(value) => set({ lostNote: value })}
                          maxLength={500}
                          rows={2}
                        />
                      </div>
                    </>
                  )}

                  {outcome === "quotation" && (
                    <Field
                      label={t("orders.quotations.validUntil")}
                      type="date"
                      value={draft.validUntil}
                      onChange={(event) => set({ validUntil: event.target.value })}
                      hint={t("orders.quotations.validityHint")}
                    />
                  )}

                  {outcome === "reservation" && (
                    <>
                      <SelectField
                        label={t("orders.reservations.initialStatus")}
                        value={draft.resStatus}
                        onChange={(value) => set({ resStatus: value })}
                        options={options("reservationStatus", RESERVATION_START)}
                        testId="ws-reservation-status"
                      />
                      <Field
                        label={t("orders.reservations.reservedUntil")}
                        type="datetime-local"
                        value={draft.reservedUntil}
                        min={businessNowInput()}
                        max={plusDaysInput(MAX_HOLD_DAYS)}
                        required={draft.resStatus === "confirmed"}
                        hint={t("orders.reservations.reservedUntilHint")}
                        onChange={(event) => set({ reservedUntil: event.target.value })}
                        data-testid="ws-reserved-until"
                      />
                    </>
                  )}

                  {moneyExtras && (
                    <>
                      {perms.apply_discount && (
                        <Field
                          label={t("orders.form.documentDiscount")}
                          type="number"
                          min={0}
                          step="0.01"
                          dir="ltr"
                          value={draft.discount}
                          onChange={(event) => set({ discount: event.target.value })}
                          data-testid="ws-discount"
                        />
                      )}
                      <Field
                        label={t("orders.form.deliveryCharge")}
                        type="number"
                        min={0}
                        step="0.01"
                        dir="ltr"
                        value={draft.delivery}
                        onChange={(event) => set({ delivery: event.target.value })}
                        data-testid="ws-delivery"
                      />
                    </>
                  )}

                  {outcome === "order" && (
                    <>
                      <div className="sm:col-span-2">
                        <TextArea
                          label={t("orders.form.deliveryAddress")}
                          value={draft.address}
                          onChange={(value) => set({ address: value })}
                          maxLength={500}
                          rows={2}
                        />
                      </div>
                      <Field
                        label={t("orders.form.scheduledDelivery")}
                        type="date"
                        value={draft.deliveryDate}
                        onChange={(event) => set({ deliveryDate: event.target.value })}
                      />
                    </>
                  )}
                </div>
              )}

              {problem && <Alert>{problem}</Alert>}
              <ActionError error={save.error} />
              {/* Footer: the estimate and the one save action, always at the end. */}
              <div className="flex flex-wrap items-end justify-between gap-4 border-t border-line pt-4">
                <div className="min-w-0 flex-1">
                  {outcome && opportunityId && OPPORTUNITY_OUTCOMES.includes(outcome) && (
                    <p className="ui-hint">{t("salesWorkspace.outcome.continuingHint")}</p>
                  )}
                </div>
                <div className="flex w-full flex-col items-stretch gap-3 sm:w-auto sm:min-w-72 sm:items-end">
                  {!converting && draft.lines.length > 0 && (
                    <div className="w-full">
                      <TotalsBox
                        totals={totals}
                        currency={currency}
                        estimate
                        showDelivery={moneyExtras}
                      />
                    </div>
                  )}
                  <Button
                    disabled={save.isPending || !outcome}
                    onClick={() => void submit()}
                    data-testid="ws-save"
                  >
                    {save.isPending
                      ? t("common.working")
                      : outcome
                        ? t(`salesWorkspace.outcome.save.${outcome}`)
                        : t("salesWorkspace.outcome.saveGeneric")}
                  </Button>
                </div>
              </div>
            </div>
          </Card>
        </div>
      </div>
      {dialog}
    </div>
  );
}

function ResultView({
  result,
  onNew,
  onSameCustomer,
}: {
  result: WorkspaceOutcomeResult;
  onNew: () => void;
  onSameCustomer: () => void;
}) {
  const { t } = useTranslation();
  const row = result;
  const document =
    (row.order && { path: "orders", ...row.order }) ||
    (row.quotation && { path: "quotations", ...row.quotation }) ||
    (row.reservation && { path: "reservations", ...row.reservation }) ||
    null;
  return (
    <div className="space-y-6" data-testid="sales-workspace">
      <PageHeader title={t("salesWorkspace.title")} description={t("salesWorkspace.subtitle")} />
      <Card title={t("salesWorkspace.result.title")}>
        <div className="space-y-4" data-testid="ws-result">
          <Alert tone="success">
            <p data-testid="ws-result-message">
              {t(`salesWorkspace.result.${row.outcome}`, { number: document?.number ?? "" })}
              {row.outcome === "follow_up" && row.follow_up_due_at && (
                <>
                  {" "}
                  <DateText value={row.follow_up_due_at} />
                </>
              )}
            </p>
          </Alert>
          {row.outcome === "order" && (
            <p className="ui-hint">{t("salesWorkspace.result.orderNote")}</p>
          )}
          <div className="flex flex-wrap gap-2">
            {document && (
              <Link
                to={`/crm/${document.path}/${document.id}`}
                className="ui-btn-secondary"
                data-testid="ws-result-open"
              >
                {t("salesWorkspace.result.open", { number: document.number })}
              </Link>
            )}
            <Link to={`/crm/customers/${row.customer_id}`} className="ui-btn-secondary">
              {t("salesWorkspace.customer.openProfile")}
            </Link>
            <Button variant="secondary" onClick={onSameCustomer} data-testid="ws-result-same">
              {t("salesWorkspace.result.sameCustomer")}
            </Button>
            <Button onClick={onNew} data-testid="ws-result-new">
              {t("salesWorkspace.result.newConversation")}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
