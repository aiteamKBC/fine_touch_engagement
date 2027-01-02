/** Customers directory, new customer and the customer 360 profile. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  Ellipsis,
  GitMerge,
  History,
  MessageSquarePlus,
  Pencil,
  Plus,
  UserRound,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  Field,
  fieldErrors,
  PageHeader,
  Spinner,
  useErrorMessage,
} from "../../components/ui";
import {
  addContact,
  createCustomer,
  fetchCustomer,
  fetchCustomers,
  type CustomerProfile,
  type NewCustomer,
  updateCustomer,
} from "../../features/crm/api";
import { ApiError } from "../../lib/http";
import { useUnsavedChanges } from "../../components/SideDrawer";
import { AccessError } from "../../features/crm/access";
import { RecordLink } from "../../features/crm/drill";
import { useChannel } from "../../features/crm/channel";
import {
  AccountStatusBadge,
  ChannelBadge,
  DateText,
  Filters,
  Item,
  Ltr,
  Money,
  Num,
  Pagination,
  PERM,
  SearchBox,
  SelectFilter,
  StageBadge,
  useCan,
  useListState,
} from "../../features/crm/components";
import { Incomplete } from "../../features/crm/finance";
import {
  CustomerActivity,
  CustomerCheckouts,
  CustomerCalls,
  CustomerOrders,
  CustomerPayments,
  CustomerQuotes,
  type CustomerTab,
  ProfileTabs,
} from "./Customer360";
import { DrillProvider } from "./DashboardDrill";
import { AcquisitionSource, CustomerSalesDesk } from "./CustomerSalesDesk";
import {
  CASE_READERS,
  ORDER_PERM,
  SALES_DOCUMENT_READERS,
  useHasAny,
} from "../../features/orders/components";
import { WebsiteAccounts } from "../../features/crm/WebsiteAccounts";
import { type CustomerBrief, identifyPhone } from "../../features/orders/workspace";
import { unrecognised } from "../../lib/labels";
import { CustomerConversations, INBOX_READERS } from "../../features/messaging/components";
import { ExportButtons } from "../../features/crm/ExportButtons";
import {
  CustomerInteractions,
  MergedNotice,
  MergeHistory,
  MergePanel,
} from "../../features/crm/CustomerMerge";
import {
  ContactActions,
  CustomerHistory,
  CustomerNotes,
  CustomerStatusActions,
} from "./CustomerManagement";

const PAGE_SIZE = 25;
const HANDLE_CALLS = "calls.handle_calls";

export function BackLink({ to, label }: { to: string; label: string }) {
  const { i18n } = useTranslation();
  const Back = i18n.dir() === "rtl" ? ArrowRight : ArrowLeft;
  return (
    <Link to={to} className="ui-btn-secondary">
      <Back aria-hidden className="size-4" />
      {label}
    </Link>
  );
}

/** Customers directory. A customer opens in the side drawer over the list, which keeps its
 * search, filters, sorting, page and scroll position; the customer's page URL still works. */
export function CustomersPage() {
  return (
    <DrillProvider keepLayers>
      <CustomersDirectory />
    </DrillProvider>
  );
}

/** Customer name in the directory: opens the drawer; a modified click (new tab) follows the
 * link to the customer page. */
function CustomerOpenLink({ customerId, children }: { customerId: string; children: ReactNode }) {
  return (
    <RecordLink
      to={{ kind: "customer", id: customerId }}
      className="ui-link font-medium"
      testId="customer-open"
    >
      {children}
    </RecordLink>
  );
}

function CustomersDirectory() {
  const { t } = useTranslation();
  const can = useCan();
  const showSales = can(PERM.sales);
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    stage: "",
    account_status: "",
    status: "active",
    sort: "-created",
  });
  const query = useQuery({
    queryKey: ["crm", "customers", channel, filters, page],
    queryFn: () => fetchCustomers({ channel, ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });
  const sorts: [string, string][] = [
    ["-created", t("crm.sort.newest")],
    ["name", t("crm.sort.name")],
    ...(showSales
      ? ([
          ["-sales_value", t("crm.sort.salesValue")],
          ["-last_sale", t("crm.sort.lastSale")],
        ] as [string, string][])
      : []),
  ];
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.nav.customers")}
        description={t("crm.customers.subtitle")}
        actions={
          <div className="flex flex-wrap items-start gap-2">
            {/* A bulk copy of customer details is a management export (customers + reports). */}
            {can(PERM.reports) && (
              <ExportButtons
                path="/api/v1/crm/customers/export/"
                params={{ channel, ...filters }}
                testId="customers-export"
              />
            )}
            {can(PERM.manageCustomers) && (
              <Link to="/crm/customers/new" className="ui-btn-primary">
                <Plus aria-hidden className="size-4" />
                {t("crm.customers.new")}
              </Link>
            )}
          </div>
        }
      />
      <Card>
        <Filters>
          <SearchBox
            label={t("crm.customers.search")}
            value={filters.q}
            onChange={(q) => update({ q })}
          />
          <SelectFilter
            label={t("crm.columns.stage")}
            value={filters.stage}
            onChange={(stage) => update({ stage })}
            options={[
              ["", t("common.all")],
              ...(["lead", "prospect", "customer", "repeat_customer"] as const).map(
                (stage) => [stage, t(`crm.stage.${stage}`)] as [string, string],
              ),
            ]}
          />
          <SelectFilter
            label={t("crm.filters.accountStatus")}
            value={filters.account_status}
            onChange={(account_status) => update({ account_status })}
            options={[
              ["", t("crm.filters.allStatuses")],
              ...(["active", "disabled", "deleted", "none", "unknown"] as const).map(
                (status) => [status, t(`crm.accountStatus.${status}`)] as [string, string],
              ),
            ]}
          />
          <SelectFilter
            label={t("crm.customers.recordStatus")}
            value={filters.status}
            onChange={(status) => update({ status })}
            options={[
              ["active", t("crm.customers.statusActive")],
              ["archived", t("crm.customers.statusArchived")],
            ]}
          />
          <SelectFilter
            label={t("crm.sort.label")}
            value={filters.sort}
            onChange={(sort) => update({ sort })}
            options={sorts}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.results.length === 0 ? (
            <EmptyState icon={UserRound}>{t("crm.empty.customers")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="customers-table">
                <thead>
                  <tr>
                    <th>{t("crm.columns.customer")}</th>
                    <th>{t("crm.columns.phone")}</th>
                    <th>{t("crm.columns.stage")}</th>
                    <th>{t("crm.columns.channels")}</th>
                    <th>{t("crm.columns.websiteAccount")}</th>
                    {showSales && <th>{t("crm.columns.orders")}</th>}
                    {showSales && <th>{t("crm.figures.confirmedSales")}</th>}
                    {showSales && <th>{t("crm.columns.lastSale")}</th>}
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.customer_id}>
                      <td>
                        <CustomerOpenLink customerId={row.customer_id}>
                          {row.display_name || t("crm.customers.unnamed")}
                        </CustomerOpenLink>
                        {row.customer_type === "business" && (
                          <span className="ms-2 text-xs text-fg-muted">
                            {t("crm.customerType.business")}
                          </span>
                        )}
                      </td>
                      <td>{row.primary_phone ? <Ltr>{row.primary_phone}</Ltr> : "—"}</td>
                      <td>
                        <StageBadge stage={row.lifecycle_stage} />
                      </td>
                      <td>
                        <span className="flex flex-wrap gap-1">
                          {(row.channel_codes ?? []).length === 0 ? (
                            <ChannelBadge code={null} />
                          ) : (
                            (row.channel_codes ?? []).map((code) => (
                              <ChannelBadge key={code} code={code} />
                            ))
                          )}
                        </span>
                      </td>
                      <td>
                        <span
                          className="flex flex-wrap gap-1"
                          data-testid={`customer-accounts-${row.customer_id}`}
                        >
                          {(row.website_accounts ?? []).length === 0 ? (
                            <AccountStatusBadge status="none" />
                          ) : (
                            (row.website_accounts ?? []).map((account, index) => (
                              <AccountStatusBadge key={index} status={account.status} />
                            ))
                          )}
                        </span>
                      </td>
                      {showSales && (
                        <td>
                          <Num value={row.sales ?? 0} />
                        </td>
                      )}
                      {showSales && (
                        <td>
                          <Money value={row.confirmed_sales_value} />
                        </td>
                      )}
                      {showSales && (
                        <td>
                          <DateText value={row.last_sale_date} />
                        </td>
                      )}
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

function newKey(): string {
  return `ec-${crypto.randomUUID()}`;
}

// Same acceptance as the server (business/services.py): an Egyptian mobile number (with or
// without the leading 0 or +20) or an international number in E.164 form.
const EGYPT_MOBILE = /^(?:\+?20|0)?1[0125]\d{8}$/;
const INTERNATIONAL = /^\+[1-9]\d{7,14}$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type CustomerProblem =
  "nameRequired" | "organizationRequired" | "contactRequired" | "phoneInvalid" | "emailInvalid";

/** Field → problem for a new customer (empty when it can be sent). */
export function validateNewCustomer(form: Omit<NewCustomer, "idempotency_key">) {
  const problems: Partial<
    Record<"full_name" | "organization_name" | "phone" | "email", CustomerProblem>
  > = {};
  const phone = form.phone.replace(/[\s\-()]/g, "");
  const email = form.email.trim();
  if (form.customer_type === "individual" && !form.full_name.trim())
    problems.full_name = "nameRequired";
  if (form.customer_type === "business" && !form.organization_name.trim())
    problems.organization_name = "organizationRequired";
  if (!phone && !email) problems.phone = "contactRequired";
  else if (phone && !EGYPT_MOBILE.test(phone) && !INTERNATIONAL.test(phone))
    problems.phone = "phoneInvalid";
  if (email && !EMAIL.test(email)) problems.email = "emailInvalid";
  return problems;
}

/**
 * B042: the normalised phone number decides identity. Before a customer is registered, the
 * number's current owner is looked up through the same read-only check the sales workspace uses
 * (`identifyPhone`); an existing owner is offered instead of creating a duplicate. If the check
 * cannot be made the registration is sent, and the server, which refuses a phone number another
 * customer owns, stays authoritative.
 */
export function usePhoneOwnerCheck() {
  const check = useMutation({ mutationFn: (phone: string) => identifyPhone(phone) });
  const [owner, setOwner] = useState<CustomerBrief | null>(null);
  /** The number's current owner, or null when it has none (or the check is unavailable). */
  const findOwner = async (phone: string): Promise<CustomerBrief | null> => {
    const value = phone.trim();
    if (!value) {
      setOwner(null);
      return null;
    }
    const found = await check.mutateAsync(value).catch(() => null);
    setOwner(found?.customer ?? null);
    return found?.customer ?? null;
  };
  return { owner, findOwner, checking: check.isPending, clear: () => setOwner(null) };
}

/** The existing owner of a phone number: open that customer instead of creating a new one. */
function PhoneOwnerNotice({ owner }: { owner: CustomerBrief }) {
  const { t } = useTranslation();
  const name = owner.display_name || t("crm.customers.unnamed");
  return (
    <Alert tone="warning">
      <div className="space-y-2" data-testid="customer-phone-owner">
        <p>{t("salesWorkspace.customer.phoneOwner", { name })}</p>
        {owner.status !== "active" && <p>{t("salesWorkspace.customer.ownerInactive")}</p>}
        <RecordLink
          to={{ kind: "customer", id: owner.id }}
          className="ui-btn-secondary"
          testId="customer-phone-owner-open"
        >
          <UserRound aria-hidden className="size-4" />
          {t("crm.customers.openExisting")}
        </RecordLink>
      </div>
    </Alert>
  );
}

export function CustomerCreatePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  // One key per form: a repeated submit (double click, retry) returns the same customer.
  const [idempotencyKey] = useState(newKey);
  const [form, setForm] = useState<Omit<NewCustomer, "idempotency_key">>({
    customer_type: "individual",
    full_name: "",
    organization_name: "",
    preferred_language: "",
    phone: "",
    email: "",
  });
  const create = useMutation({
    mutationFn: () => createCustomer({ ...form, idempotency_key: idempotencyKey }),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ["crm", "customers"] });
      await navigate(`/crm/customers/${result.customer_id}`);
    },
  });
  const phoneOwner = usePhoneOwnerCheck();
  // Checked on the screen before sending (the server still checks everything): errors appear
  // after the first attempt and update as the employee corrects the form.
  const [attempted, setAttempted] = useState(false);
  const problems = attempted ? validateNewCustomer(form) : {};
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setAttempted(true);
    const found = validateNewCustomer(form);
    const first = Object.keys(found)[0];
    if (first) {
      document.querySelector<HTMLElement>(`[name="${first}"]`)?.focus();
      return;
    }
    // An existing owner of the number is shown, and no new customer is created.
    if (await phoneOwner.findOwner(form.phone)) return;
    create.mutate();
  };
  const set = (patch: Partial<typeof form>) => {
    if (patch.phone !== undefined) phoneOwner.clear();
    setForm((current) => ({ ...current, ...patch }));
  };
  const errorsFor = (name: keyof typeof problems, server?: string[]) => {
    const local = problems[name];
    if (local) return [t(`crm.customers.validation.${local}`)];
    return server?.map((code) => t(`errors.${code}`, { defaultValue: code }));
  };
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.customers.new")}
        description={t("crm.customers.newSubtitle")}
        actions={<BackLink to="/crm/customers" label={t("crm.nav.customers")} />}
      />
      <Card>
        <form
          onSubmit={(event) => void submit(event)}
          className="grid max-w-3xl gap-4 sm:grid-cols-2"
          noValidate
          data-testid="customer-create-form"
        >
          <label className="space-y-1.5">
            <span className="ui-label">{t("crm.columns.type")}</span>
            <select
              className="ui-select"
              value={form.customer_type}
              onChange={(event) =>
                set({ customer_type: event.target.value as NewCustomer["customer_type"] })
              }
            >
              <option value="individual">{t("crm.customerType.individual")}</option>
              <option value="business">{t("crm.customerType.business")}</option>
            </select>
          </label>
          <label className="space-y-1.5">
            <span className="ui-label">{t("crm.customers.language")}</span>
            <select
              className="ui-select"
              value={form.preferred_language}
              onChange={(event) =>
                set({ preferred_language: event.target.value as NewCustomer["preferred_language"] })
              }
            >
              <option value="">{t("crm.customers.languageUnknown")}</option>
              <option value="ar">العربية</option>
              <option value="en">English</option>
            </select>
          </label>
          <Field
            label={t("crm.customers.fullName")}
            name="full_name"
            value={form.full_name}
            maxLength={200}
            required={form.customer_type === "individual"}
            onChange={(event) => set({ full_name: event.target.value })}
            error={errorsFor("full_name", fieldErrors(create.error, "full_name"))}
          />
          <Field
            label={t("crm.customers.organization")}
            name="organization_name"
            value={form.organization_name}
            maxLength={200}
            required={form.customer_type === "business"}
            onChange={(event) => set({ organization_name: event.target.value })}
            error={errorsFor("organization_name", fieldErrors(create.error, "organization_name"))}
          />
          <Field
            label={t("crm.columns.phone")}
            name="phone"
            dir="ltr"
            inputMode="tel"
            value={form.phone}
            maxLength={30}
            hint={t("crm.customers.phoneHint")}
            onChange={(event) => set({ phone: event.target.value })}
            error={errorsFor("phone", fieldErrors(create.error, "phone"))}
          />
          <Field
            label={t("crm.columns.email")}
            name="email"
            type="email"
            dir="ltr"
            value={form.email}
            maxLength={254}
            onChange={(event) => set({ email: event.target.value })}
            error={errorsFor("email", fieldErrors(create.error, "email"))}
          />
          {phoneOwner.owner && (
            <div className="sm:col-span-2">
              <PhoneOwnerNotice owner={phoneOwner.owner} />
            </div>
          )}
          <div className="sm:col-span-2">
            <ErrorAlert error={create.error} />
          </div>
          <div className="flex gap-3 sm:col-span-2">
            <Button
              type="submit"
              disabled={create.isPending || phoneOwner.checking}
              data-testid="customer-create-save"
            >
              {create.isPending || phoneOwner.checking
                ? t("common.working")
                : t("crm.customers.save")}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}

export function CustomerDetailPage() {
  const { customerId = "" } = useParams();
  return <CustomerDetailView customerId={customerId} />;
}

/**
 * Customer 360: the customer page (direct links) and the side drawer (Customers page, dashboard).
 * Sections are tabs; a tab's content is loaded when first opened and kept while the profile is
 * open, so returning from an order or quotation shows the profile as it was left.
 */
export function CustomerDetailView({
  customerId,
  layout = "page",
}: {
  customerId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const can = useCan();
  const hasAny = useHasAny();
  const showSalesDesk = hasAny([...SALES_DOCUMENT_READERS, ...CASE_READERS]);
  const page = layout === "page";
  const showSales = can(PERM.sales);
  const { channel, channelName } = useChannel();
  const idBase = `customer-${useId().replaceAll(":", "")}`;
  const [tab, setTab] = useState<CustomerTab>("overview");
  const [visited, setVisited] = useState<ReadonlySet<CustomerTab>>(() => new Set(["overview"]));
  const [merging, setMerging] = useState(false);
  // Opening the merge history from the header: show the Activity tab, then bring the section
  // into view and give it focus once it is rendered.
  const [historyRequest, setHistoryRequest] = useState(0);
  const historyId = `${idBase}-merge-history`;
  useEffect(() => {
    if (!historyRequest) return;
    const section = document.getElementById(historyId);
    section?.scrollIntoView?.({ block: "start" });
    section?.focus();
  }, [historyRequest, historyId]);
  const profile = useQuery({
    queryKey: ["crm", "customer", customerId, "profile", channel],
    queryFn: () => fetchCustomer(customerId, { channel }),
    placeholderData: keepPreviousData,
  });
  const data = profile.data;
  const heading = data
    ? data.customer.full_name || data.customer.organization_name || t("crm.customers.unnamed")
    : t("crm.customers.profile");
  const tabs: { key: CustomerTab; label: string }[] = [
    { key: "overview", label: t("crm.customer360.tabs.overview") },
    { key: "orders", label: t("crm.customer360.purchases.tab") },
    ...(showSalesDesk ? [{ key: "salesDesk" as const, label: t("orders.customer.tab") }] : []),
    ...(showSales ? [{ key: "payments" as const, label: t("crm.customer360.tabs.payments") }] : []),
    { key: "contacts", label: t("crm.customer360.tabs.contacts") },
    { key: "notes", label: t("crm.customer360.tabs.notes") },
    ...(can(PERM.quotes)
      ? [{ key: "quotes" as const, label: t("crm.customer360.tabs.quotes") }]
      : []),
    { key: "calls", label: t("crm.customer360.tabs.calls") },
    ...(INBOX_READERS.some(can)
      ? [{ key: "conversations" as const, label: t("messaging.customer360.tab") }]
      : []),
    { key: "activity", label: t("crm.customer360.tabs.activity") },
  ];
  const select = (next: CustomerTab) => {
    setTab(next);
    setVisited((current) => (current.has(next) ? current : new Set([...current, next])));
  };
  const panel = (key: CustomerTab): ReactNode => {
    if (!data) return null;
    switch (key) {
      case "overview":
        return (
          <div className="space-y-4">
            <CustomerOverview
              data={data}
              showSales={showSales}
              canEdit={can(PERM.manageCustomers) && data.customer.status === "active"}
            />
            <AcquisitionSource
              customerId={customerId}
              canEdit={can(PERM.manageCustomers) && data.customer.status === "active"}
            />
          </div>
        );
      case "salesDesk":
        return (
          <CustomerSalesDesk customerId={customerId} active={data.customer.status === "active"} />
        );
      case "orders":
        return (
          <div className="space-y-8">
            <CustomerOrders customerId={customerId} showSales={showSales} />
            <CustomerCheckouts customerId={customerId} showAmounts={showSales} />
          </div>
        );
      case "payments":
        return <CustomerPayments customerId={customerId} />;
      case "contacts":
        return (
          <CustomerContacts
            customerId={customerId}
            data={data}
            canManage={can(PERM.manageCustomers)}
          />
        );
      case "quotes":
        return <CustomerQuotes customerId={customerId} />;
      case "calls":
        return (
          <CustomerCalls
            customerId={customerId}
            showFollowUps={can(PERM.quotes)}
            scheduling={
              can(HANDLE_CALLS)
                ? {
                    active: data.customer.status === "active",
                    hasPhone: data.contacts.some((contact) => contact.kind === "phone"),
                  }
                : null
            }
          />
        );
      case "conversations":
        return <CustomerConversations customerId={customerId} />;
      case "notes":
        return (
          <CustomerNotes
            customerId={customerId}
            canAdd={can(PERM.manageCustomers) && data.customer.status === "active"}
          />
        );
      case "activity":
        return (
          <div className="space-y-6">
            <CustomerActivity
              customerId={customerId}
              showSales={showSales}
              canOpenSales={showSales}
              canOpenQuotes={can(PERM.quotes)}
            />
            <CustomerInteractions interactions={data.interactions} />
            {data.merges.length > 0 && (
              <div id={historyId} tabIndex={-1} className="scroll-mt-4 outline-none">
                <MergeHistory
                  merges={data.merges}
                  customerId={data.customer.id}
                  canReverse={can(PERM.mergeCustomers)}
                />
              </div>
            )}
            <CustomerHistory customerId={customerId} />
          </div>
        );
    }
  };
  const channels = data?.channel_activity.map((activity) => activity.channel_code) ?? [];
  // Primary actions (B044 §10): start or continue a conversation in the sales workspace, open a
  // service case. Offered only for an active customer and to employees who may do the work.
  const activeCustomer = data?.customer.status === "active";
  // Archive and restore: same permission rule as before (customer management and review access,
  // never on a merged customer). Archive sits in "More actions"; an archived customer keeps the
  // notice and the restore action visible.
  const canChangeStatus =
    !!data && data.customer.status !== "merged" && can(PERM.manageCustomers) && can(PERM.review);
  const canMerge = !!data && activeCustomer && can(PERM.mergeCustomers);
  const showMergeHistory = () => {
    select("activity");
    setHistoryRequest((count) => count + 1);
  };
  const actions = data ? (
    <>
      {activeCustomer && hasAny([ORDER_PERM.manage]) && (
        <Link
          to={`/crm/workspace?customer=${data.customer.id}`}
          className="ui-btn-primary"
          data-testid="customer-start-conversation"
        >
          <MessageSquarePlus aria-hidden className="size-4" />
          {t("crm.customer360.startConversation")}
        </Link>
      )}
      {activeCustomer && hasAny([ORDER_PERM.manageCases]) && (
        <Link
          to={`/crm/cases/new?customer=${data.customer.id}`}
          className="ui-btn-secondary"
          data-testid="customer-new-case"
        >
          {t("orders.cases.new")}
        </Link>
      )}
      <CustomerMoreActions
        customer={data.customer}
        canArchive={canChangeStatus && activeCustomer}
        canMerge={canMerge}
        hasMergeHistory={data.merges.length > 0}
        onMerge={() => setMerging(true)}
        onMergeHistory={showMergeHistory}
      />
    </>
  ) : null;
  const facts = data && (
    <span className="flex flex-wrap items-center gap-2">
      <span>{t(`crm.customerType.${data.customer.customer_type}`)}</span>
      <StageBadge stage={data.customer.lifecycle_stage} />
      {channels.map((code) => (
        <ChannelBadge key={code} code={code} />
      ))}
    </span>
  );
  return (
    <div className="@container space-y-4" data-testid="customer-360">
      {page ? (
        <PageHeader
          title={heading}
          description={facts}
          actions={
            <div className="flex flex-wrap items-center gap-2" data-testid="customer-actions">
              {actions}
              <BackLink to="/crm/customers" label={t("crm.nav.customers")} />
            </div>
          }
        />
      ) : (
        <div className="space-y-2">
          <h3 className="text-lg font-semibold text-fg" data-testid="customer-name">
            {heading}
          </h3>
          {facts && <div className="text-sm text-fg-muted">{facts}</div>}
          {actions && (
            <div className="flex flex-wrap items-center gap-2" data-testid="customer-actions">
              {actions}
            </div>
          )}
        </div>
      )}
      <AccessError error={profile.error} />
      {data && <MergedNotice customer={data.customer} />}
      {data && !activeCustomer && (
        <CustomerStatusActions customer={data.customer} canChange={canChangeStatus} />
      )}
      {data && canMerge && merging && (
        <MergePanel customer={data.customer} onClose={() => setMerging(false)} />
      )}
      {profile.isPending && <Spinner />}
      {data && (
        <>
          <p className="ui-hint" data-testid="customer-scope">
            {t("crm.customer360.scope", {
              scope: channel === "all" ? t("crm.customer360.allChannels") : channelName(channel),
            })}
          </p>
          <ProfileTabs tabs={tabs} active={tab} onChange={select} idBase={idBase} />
          {tabs
            .filter((item) => visited.has(item.key))
            .map((item) => (
              <div
                key={item.key}
                role="tabpanel"
                id={`${idBase}-panel-${item.key}`}
                aria-labelledby={`${idBase}-tab-${item.key}`}
                hidden={item.key !== tab}
                data-testid={`customer-panel-${item.key}`}
              >
                {panel(item.key)}
              </div>
            ))}
        </>
      )}
    </div>
  );
}

/**
 * Secondary customer actions ("More actions"): merge history, merge and archive. Each keeps its
 * own permission rule, confirmation, required reason and audit (CustomerStatusActions,
 * MergePanel). The list stays mounted while closed so an open confirmation keeps its state; it
 * closes on Escape or a click outside, but never while a confirmation dialog is open.
 */
function CustomerMoreActions({
  customer,
  canArchive,
  canMerge,
  hasMergeHistory,
  onMerge,
  onMergeHistory,
}: {
  customer: CustomerProfile["customer"];
  canArchive: boolean;
  canMerge: boolean;
  hasMergeHistory: boolean;
  onMerge: () => void;
  onMergeHistory: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const menuId = `customer-more-${useId().replaceAll(":", "")}`;
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const confirming = () => document.querySelector("[data-testid='confirm-dialog']") !== null;
    const onPointer = (event: PointerEvent) => {
      if (confirming()) return;
      if (container.current && !container.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || confirming()) return;
      setOpen(false);
      trigger.current?.focus();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  if (!canArchive && !canMerge && !hasMergeHistory) return null;
  const item = "w-full justify-start";
  return (
    <div ref={container} className="relative" data-testid="customer-more">
      <Button
        ref={trigger}
        variant="secondary"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((current) => !current)}
        data-testid="customer-more-toggle"
      >
        <Ellipsis aria-hidden className="size-4" />
        {t("crm.customer360.moreActions")}
      </Button>
      <div
        id={menuId}
        hidden={!open}
        className="absolute end-0 top-full z-30 mt-1 w-64 max-w-[calc(100vw-2rem)] space-y-1 rounded-card border border-line bg-surface p-2 shadow-card"
        data-testid="customer-more-menu"
      >
        {hasMergeHistory && (
          <Button
            variant="secondary"
            className={item}
            onClick={() => {
              setOpen(false);
              onMergeHistory();
            }}
            data-testid="customer-merge-history-open"
          >
            <History aria-hidden className="size-4" />
            {t("crm.merge.history")}
          </Button>
        )}
        {canMerge && (
          <Button
            variant="secondary"
            className={item}
            onClick={() => {
              setOpen(false);
              onMerge();
            }}
            data-testid="customer-merge-open"
          >
            <GitMerge aria-hidden className="size-4" />
            {t("crm.merge.open")}
          </Button>
        )}
        {canArchive && <CustomerStatusActions customer={customer} canChange />}
      </div>
    </div>
  );
}

function CustomerOverview({
  data,
  showSales,
  canEdit,
}: {
  data: CustomerProfile;
  showSales: boolean;
  canEdit: boolean;
}) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<"saved" | "conflict" | null>(null);
  const { channelName } = useChannel();
  const summary = data.summary;
  const currency = summary.currency;
  const reasons = summary.incomplete;
  // Purchases in more than one currency are never added together into one total: the backend
  // gives no single currency then (a missing currency is flagged as incomplete instead).
  const mixed = !currency && summary.without_currency === 0 && summary.orders > 0;
  const total = (value: number | null | undefined) => (mixed ? null : value);
  return (
    <div className="space-y-4" data-testid="customer-overview">
      {(data.test_review_evidence?.length ?? 0) > 0 && (
        <Alert tone="warning">
          <p data-testid="customer-test-review-evidence">
            {t("crm.drill.customerSharesTestContacts", {
              count: data.test_review_evidence?.length ?? 0,
            })}
          </p>
        </Alert>
      )}
      <LifecycleNotice check={data.lifecycle_check} stage={data.customer.lifecycle_stage} />
      <div className="grid gap-4 @3xl:grid-cols-2">
        <Card
          title={t("crm.customer360.profile")}
          actions={
            canEdit && !editing ? (
              <Button
                variant="secondary"
                data-testid="customer-edit"
                onClick={() => {
                  setNotice(null);
                  setEditing(true);
                }}
              >
                <Pencil aria-hidden className="size-4" />
                {t("crm.customers.edit")}
              </Button>
            ) : undefined
          }
        >
          {notice === "saved" && (
            <div className="mb-4">
              <Alert tone="success">{t("crm.customers.updated")}</Alert>
            </div>
          )}
          {notice === "conflict" && (
            <div className="mb-4">
              <Alert tone="warning">{t("crm.customers.editConflict")}</Alert>
            </div>
          )}
          {editing ? (
            <CustomerProfileForm
              customer={data.customer}
              onDone={(result) => {
                setEditing(false);
                setNotice(result);
              }}
            />
          ) : (
            <dl className="ui-dl">
              <Item label={t("crm.customer360.type")}>
                {t(`crm.customerType.${data.customer.customer_type}`)}
              </Item>
              <Item label={t("crm.columns.stage")}>
                <StageBadge stage={data.customer.lifecycle_stage} />
              </Item>
              {data.customer.organization_name && data.customer.full_name && (
                <Item label={t("crm.customers.organization")}>
                  {data.customer.organization_name}
                </Item>
              )}
              <Item label={t("crm.customers.origin")}>
                {t(`crm.source.${data.customer.source_system}`, {
                  defaultValue: channelName(data.customer.source_system),
                })}
              </Item>
              <Item label={t("crm.customers.channels")}>
                {data.channel_activity.length === 0 ? (
                  <span className="text-fg-muted">{t("crm.customers.noChannels")}</span>
                ) : (
                  <span className="flex flex-wrap gap-1" data-testid="customer-channels">
                    {data.channel_activity.map((activity) => (
                      <ChannelBadge key={activity.channel_code} code={activity.channel_code} />
                    ))}
                  </span>
                )}
              </Item>
              <Item label={t("crm.customer360.registered")}>
                <DateText value={data.customer.created_at} />
              </Item>
              <Item label={t("crm.customers.language")}>
                {data.customer.preferred_language === "ar"
                  ? "العربية"
                  : data.customer.preferred_language === "en"
                    ? "English"
                    : t("crm.customers.languageUnknown")}
              </Item>
              <Item label={t("crm.customer360.firstPurchase")}>
                <DateText value={summary.first_sale_date} />
              </Item>
              <Item label={t("crm.customer360.lastPurchase")}>
                <DateText value={summary.last_sale_date} />
              </Item>
            </dl>
          )}
        </Card>
        <Card title={t("crm.customer360.purchasing")}>
          <dl className="ui-dl" data-testid="customer-figures">
            <Item label={t("crm.columns.orders")}>
              <span data-testid="customer-figure-orders">
                <Num value={summary.orders} />
              </span>
            </Item>
            {showSales && (
              <Item label={t("crm.figures.confirmedSales")}>
                <span data-testid="customer-figure-confirmed">
                  <Num value={summary.confirmed_sales} />
                  {" · "}
                  <Money value={total(summary.confirmed_sales_value)} currency={currency} />
                </span>
                <Incomplete reasons={reasons.confirmed_sales_value} />
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.figures.completedCollected")}>
                <span data-testid="customer-figure-collected">
                  <Money value={total(summary.completed_collected_value)} currency={currency} />
                </span>
                {!mixed && <BasisLines summary={summary} />}
                <Incomplete reasons={reasons.completed_collected_value} />
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.orderFinance.verifiedCollected")}>
                <span data-testid="customer-figure-verified">
                  <Money
                    value={total(summary.completed_collected_verified_value)}
                    currency={currency}
                  />
                </span>
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.figures.outstanding")}>
                <span data-testid="customer-figure-outstanding">
                  <Money value={total(summary.receivables_value)} currency={currency} />
                </span>
                <Incomplete reasons={reasons.receivables_value} />
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.customer360.returnedOrders")}>
                <span data-testid="customer-figure-returns">
                  <Num value={summary.returns} />
                  {" · "}
                  <Money value={total(summary.returns_value)} currency={currency} />
                </span>
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.figures.confirmedRefunds")}>
                <span data-testid="customer-figure-refunds">
                  <Num value={summary.confirmed_refunds} />
                  {" · "}
                  <Money value={total(summary.confirmed_refunds_value)} currency={currency} />
                </span>
                {summary.returned_without_refund_record > 0 && (
                  <p className="text-xs text-gold">
                    {t("crm.financeNotes.returnedWithoutRefund", {
                      count: summary.returned_without_refund_record,
                    })}
                  </p>
                )}
              </Item>
            )}
            {showSales && (
              <Item label={t("crm.figures.netCollections")}>
                <span data-testid="customer-figure-net">
                  <Money value={total(summary.net_collections_value)} currency={currency} />
                </span>
                <Incomplete reasons={reasons.net_collections_value} />
              </Item>
            )}
            {summary.payment_unknown + summary.not_paid > 0 && (
              <Item label={t("crm.figures.notConfirmed")}>
                <Num value={summary.payment_unknown + summary.not_paid} />
              </Item>
            )}
            {summary.register_records > 0 && (
              <Item label={t("crm.figures.registerRecords")}>
                <Num value={summary.register_records} />
              </Item>
            )}
          </dl>
          {showSales && mixed && (
            <p className="mt-3 text-xs text-fg-muted" data-testid="customer-mixed-currency">
              {t("crm.customer360.purchases.mixedCurrency")}
            </p>
          )}
        </Card>
      </div>
    </div>
  );
}

/** Collected money by evidence basis (only the bases that apply). */
function BasisLines({ summary }: { summary: CustomerProfile["summary"] }) {
  const { t } = useTranslation();
  const parts = [
    ["gateway_verified", summary.completed_collected_verified_value],
    ["historical_ledger", summary.completed_collected_ledger_value],
    ["historical_settlement", summary.completed_collected_settlement_value],
    ["historical_acceptance", summary.completed_collected_acceptance_value],
    ["recorded_unverified", summary.completed_collected_unverified_value],
  ] as const;
  const shown = parts.filter(([, value]) => (value ?? 0) > 0);
  if (shown.length === 0) return null;
  return (
    <ul className="mt-1 space-y-0.5 text-xs text-fg-muted" data-testid="customer-basis-split">
      {shown.map(([basis, value]) => (
        <li key={basis}>
          {t(`crm.collectionBasis.${basis}`)}: <Money value={value} currency={summary.currency} />
        </li>
      ))}
    </ul>
  );
}

function CustomerContacts({
  customerId,
  data,
  canManage,
}: {
  customerId: string;
  data: CustomerProfile;
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const sourceName = useSourceName();
  return (
    <div className="space-y-4" data-testid="customer-contact-details">
      <ContactsCard
        customerId={customerId}
        contacts={data.contacts}
        canManage={canManage && data.customer.status === "active"}
      />
      <WebsiteAccounts customerId={customerId} canManage={canManage} />
      <Card title={t("crm.customers.addresses")}>
        {data.addresses.length === 0 ? (
          <p className="ui-hint">{t("crm.customer360.noAddresses")}</p>
        ) : (
          <ul className="space-y-3 text-sm" data-testid="customer-addresses">
            {data.addresses.map((address) => (
              <li key={address.id} className="space-y-1">
                <p>
                  {[
                    address.street_line1,
                    address.street_line2,
                    address.district,
                    address.city,
                    address.region,
                  ]
                    .filter(Boolean)
                    .join("، ") || "—"}
                </p>
                <p className="flex flex-wrap gap-2 text-xs text-fg-muted">
                  {address.is_default && <Badge tone="sky">{t("crm.customer360.default")}</Badge>}
                  {typeof address.source_system === "string" && (
                    <span>
                      {t("crm.customer360.source")}: {sourceName(address.source_system)}
                    </span>
                  )}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title={t("crm.customer360.identities")}>
        {data.channel_identities.length === 0 ? (
          <p className="ui-hint">{t("crm.customer360.noIdentities")}</p>
        ) : (
          <ul className="space-y-2 text-sm" data-testid="customer-identities">
            {data.channel_identities.map((identity) => (
              <li
                key={`${identity.channel_code}-${identity.reference_type}-${identity.linked_at}`}
                className="flex flex-wrap items-center gap-2"
              >
                <ChannelBadge code={identity.channel_code} />
                <span>
                  {t(`crm.customer360.referenceType.${identity.reference_type}`, {
                    defaultValue: identity.reference_type,
                  })}
                </span>
                <span className="text-xs text-fg-muted">
                  {t("crm.customer360.linkedOn")} <DateText value={identity.linked_at} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

/** Name of a record's source system (a sales channel, the Engagement Center or the history). */
function useSourceName() {
  const { t } = useTranslation();
  const { channelName } = useChannel();
  return (code: string) => t(`crm.source.${code}`, { defaultValue: channelName(code) });
}

/**
 * Commercial lifecycle check: the stage the customer's qualifying purchases support. A stage is
 * never lowered automatically; a difference (for example after a return) is shown for staff.
 */
function LifecycleNotice({
  check,
  stage,
}: {
  check: CustomerProfile["lifecycle_check"];
  stage: string;
}) {
  const { t } = useTranslation();
  if (!check || check.qualifying_purchases === undefined) return null;
  const supported = check.supported_stage
    ? t(`crm.stage.${check.supported_stage}`, {
        defaultValue: unrecognised(t, check.supported_stage),
      })
    : t("crm.drill.noPurchaseStage");
  if (check.consistent === false) {
    return (
      <Alert tone="warning">
        <p data-testid="lifecycle-unsupported">
          {t("crm.drill.lifecycleUnsupported", {
            stage: t(`crm.stage.${stage}`, { defaultValue: unrecognised(t, stage) }),
            supported,
            count: check.qualifying_purchases,
          })}
        </p>
      </Alert>
    );
  }
  if (check.pending_stage) {
    return (
      <Alert tone="info">
        <p data-testid="lifecycle-pending">
          {t("crm.drill.lifecyclePending", {
            stage: t(`crm.stage.${check.pending_stage}`, {
              defaultValue: unrecognised(t, check.pending_stage),
            }),
            count: check.qualifying_purchases,
          })}
        </p>
      </Alert>
    );
  }
  return null;
}

type EditableProfile = Pick<
  CustomerProfile["customer"],
  "customer_type" | "full_name" | "organization_name" | "preferred_language"
>;
const EDITABLE: (keyof EditableProfile)[] = [
  "customer_type",
  "full_name",
  "organization_name",
  "preferred_language",
];

/**
 * Edit the customer's profile (type, names, preferred language). Only changed fields are sent,
 * with the version the form was opened on: if someone else changed the customer meanwhile the
 * server refuses (version_conflict) and the latest details are shown again, so a change is never
 * overwritten unseen. Validation (a name for an individual, an organisation name for a business)
 * is the server's; its field errors are shown on the fields. Contacts are edited separately.
 */
function CustomerProfileForm({
  customer,
  onDone,
}: {
  customer: CustomerProfile["customer"];
  onDone: (result: "saved" | "conflict" | null) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const idBase = `customer-edit-${useId().replaceAll(":", "")}`;
  // The values and version the form was opened on.
  const [initial] = useState<EditableProfile & { version: number }>(() => ({
    customer_type: customer.customer_type,
    full_name: customer.full_name,
    organization_name: customer.organization_name,
    preferred_language: customer.preferred_language,
    version: customer.version,
  }));
  const [form, setForm] = useState<EditableProfile>(initial);
  const changes = Object.fromEntries(
    EDITABLE.filter((key) => form[key].trim() !== initial[key].trim()).map((key) => [
      key,
      form[key].trim(),
    ]),
  );
  const changed = Object.keys(changes).length > 0;
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["crm", "customer", customer.id] }),
      queryClient.invalidateQueries({ queryKey: ["crm", "customers"] }),
      queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
    ]);
  const save = useMutation({
    mutationFn: () =>
      updateCustomer(customer.id, { expected_version: initial.version, ...changes }),
    onSuccess: async () => {
      await refresh();
      onDone("saved");
    },
    onError: async (error) => {
      if (error instanceof ApiError && error.code === "version_conflict") {
        await refresh();
        onDone("conflict");
      }
    },
  });
  // Inside the drawer, unsaved edits are protected from accidental closing.
  useUnsavedChanges(changed || save.isPending);
  const set = (patch: Partial<EditableProfile>) => setForm((current) => ({ ...current, ...patch }));
  const errorsOf = (name: string) =>
    fieldErrors(save.error, name)?.map((code) => t(`errors.${code}`, { defaultValue: code }));
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (changed && !save.isPending) save.mutate();
  };
  return (
    <form
      onSubmit={submit}
      className="grid gap-4 sm:grid-cols-2"
      noValidate
      data-testid="customer-edit-form"
    >
      <label className="space-y-1.5">
        <span className="ui-label">{t("crm.columns.type")}</span>
        <select
          className="ui-select"
          value={form.customer_type}
          onChange={(event) => set({ customer_type: event.target.value })}
        >
          <option value="individual">{t("crm.customerType.individual")}</option>
          <option value="business">{t("crm.customerType.business")}</option>
        </select>
      </label>
      <label className="space-y-1.5">
        <span className="ui-label">{t("crm.customers.language")}</span>
        <select
          className="ui-select"
          value={form.preferred_language}
          onChange={(event) => set({ preferred_language: event.target.value })}
        >
          <option value="">{t("crm.customers.languageUnknown")}</option>
          <option value="ar">العربية</option>
          <option value="en">English</option>
        </select>
      </label>
      <Field
        id={`${idBase}-full-name`}
        label={t("crm.customers.fullName")}
        name="full_name"
        value={form.full_name}
        maxLength={200}
        required={form.customer_type === "individual"}
        onChange={(event) => set({ full_name: event.target.value })}
        error={errorsOf("full_name")}
      />
      <Field
        id={`${idBase}-organization`}
        label={t("crm.customers.organization")}
        name="organization_name"
        value={form.organization_name}
        maxLength={200}
        required={form.customer_type === "business"}
        onChange={(event) => set({ organization_name: event.target.value })}
        error={errorsOf("organization_name")}
      />
      {save.isError && !(save.error instanceof ApiError && save.error.code === "required") && (
        <div className="sm:col-span-2">
          <ErrorAlert error={save.error} />
        </div>
      )}
      <div className="flex flex-wrap gap-3 sm:col-span-2">
        <Button type="submit" disabled={!changed || save.isPending}>
          {save.isPending ? t("common.working") : t("crm.customers.saveChanges")}
        </Button>
        <Button variant="secondary" disabled={save.isPending} onClick={() => onDone(null)}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function ContactsCard({
  customerId,
  contacts,
  canManage,
}: {
  customerId: string;
  contacts: CustomerProfile["contacts"];
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const message = useErrorMessage();
  const [draft, setDraft] = useState<{ kind: "phone" | "email"; value: string }>({
    kind: "phone",
    value: "",
  });
  const add = useMutation({
    mutationFn: () => addContact(customerId, { ...draft, make_primary: false }),
    onSuccess: async () => {
      setDraft({ kind: draft.kind, value: "" });
      await queryClient.invalidateQueries({ queryKey: ["crm", "customer", customerId] });
      // A new contact can change identity evidence shown on the dashboard and in its drawers.
      await queryClient.invalidateQueries({ queryKey: ["crm", "dashboard"] });
      await queryClient.invalidateQueries({ queryKey: ["crm", "drill"] });
    },
  });
  // Inside the dashboard drawer, a typed but unsaved contact is protected from accidental closing.
  useUnsavedChanges(draft.value.trim() !== "" || add.isPending);
  return (
    <Card title={t("crm.customers.contacts")}>
      <ul className="space-y-2 text-sm" data-testid="customer-contacts">
        {contacts.map((contact) => (
          <li key={contact.id} className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-fg-muted">
              {t(`crm.contactKind.${contact.kind}`, {
                defaultValue: unrecognised(t, contact.kind),
              })}
            </span>
            <Ltr>{contact.value}</Ltr>
            {contact.is_primary && (
              <span className="text-xs text-walnut">{t("crm.customers.primary")}</span>
            )}
            {contact.verified && <Badge tone="green">{t("crm.customer360.verified")}</Badge>}
            <span className="text-xs text-fg-muted">
              {t("crm.customer360.source")}:{" "}
              {t(`crm.source.${contact.source_system}`, { defaultValue: contact.source_system })}
            </span>
            {/* The last contact cannot be removed (the server refuses it too). */}
            {canManage && contacts.length > 1 && (
              <ContactActions customerId={customerId} contact={contact} />
            )}
          </li>
        ))}
        {contacts.length === 0 && <li className="ui-hint">{t("crm.customers.noContacts")}</li>}
      </ul>
      {canManage && (
        <form
          className="mt-5 space-y-3 border-t border-line pt-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (draft.value.trim()) add.mutate();
          }}
        >
          <p className="ui-label">{t("crm.customers.addContact")}</p>
          <div className="flex flex-wrap gap-2">
            <select
              className="ui-select w-auto"
              value={draft.kind}
              aria-label={t("crm.columns.type")}
              onChange={(event) =>
                setDraft({ ...draft, kind: event.target.value as "phone" | "email" })
              }
            >
              <option value="phone">{t("crm.contactKind.phone")}</option>
              <option value="email">{t("crm.contactKind.email")}</option>
            </select>
            <input
              className="ui-input min-w-0 flex-1"
              dir="ltr"
              value={draft.value}
              maxLength={254}
              aria-label={t("crm.customers.contactValue")}
              onChange={(event) => setDraft({ ...draft, value: event.target.value })}
            />
            <Button
              type="submit"
              variant="secondary"
              disabled={add.isPending || !draft.value.trim()}
            >
              {t("crm.customers.add")}
            </Button>
          </div>
          {add.isError && <Alert>{message(add.error)}</Alert>}
        </form>
      )}
    </Card>
  );
}
