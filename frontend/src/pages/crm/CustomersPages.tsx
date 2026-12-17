/** Customers directory, new customer and the customer 360 profile. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Plus, UserRound } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import {
  Alert,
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
  fetchTimeline,
  type CustomerProfile,
  type NewCustomer,
} from "../../features/crm/api";
import { useUnsavedChanges } from "../../components/SideDrawer";
import { AccessError } from "../../features/crm/access";
import { RecordLink } from "../../features/crm/drill";
import { useChannel } from "../../features/crm/channel";
import {
  ChannelBadge,
  DateText,
  Filters,
  Item,
  Ltr,
  Money,
  Num,
  OrderStatusBadge,
  Pagination,
  PERM,
  SearchBox,
  SelectFilter,
  StageBadge,
  useCan,
  useListState,
} from "../../features/crm/components";
import { FinancialClassBadge, Incomplete } from "../../features/crm/finance";

const PAGE_SIZE = 25;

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

export function CustomersPage() {
  const { t } = useTranslation();
  const can = useCan();
  const showSales = can(PERM.sales);
  const { filters, update, page, setPage, channel } = useListState({
    q: "",
    stage: "",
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
          can(PERM.manageCustomers) && (
            <Link to="/crm/customers/new" className="ui-btn-primary">
              <Plus aria-hidden className="size-4" />
              {t("crm.customers.new")}
            </Link>
          )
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
                    {showSales && <th>{t("crm.columns.orders")}</th>}
                    {showSales && <th>{t("crm.figures.confirmedSales")}</th>}
                    {showSales && <th>{t("crm.columns.lastSale")}</th>}
                  </tr>
                </thead>
                <tbody>
                  {query.data.results.map((row) => (
                    <tr key={row.customer_id}>
                      <td>
                        <Link
                          to={`/crm/customers/${row.customer_id}`}
                          className="ui-link font-medium"
                        >
                          {row.display_name || t("crm.customers.unnamed")}
                        </Link>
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
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate();
  };
  const set = (patch: Partial<typeof form>) => setForm((current) => ({ ...current, ...patch }));
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("crm.customers.new")}
        description={t("crm.customers.newSubtitle")}
        actions={<BackLink to="/crm/customers" label={t("crm.nav.customers")} />}
      />
      <Card>
        <form onSubmit={submit} className="grid max-w-3xl gap-5 sm:grid-cols-2" noValidate>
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
            onChange={(event) => set({ full_name: event.target.value })}
            error={fieldErrors(create.error, "full_name")}
          />
          <Field
            label={t("crm.customers.organization")}
            name="organization_name"
            value={form.organization_name}
            maxLength={200}
            onChange={(event) => set({ organization_name: event.target.value })}
            error={fieldErrors(create.error, "organization_name")}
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
            error={fieldErrors(create.error, "phone")?.map((code) =>
              t(`errors.${code}`, { defaultValue: code }),
            )}
          />
          <Field
            label={t("crm.columns.email")}
            name="email"
            type="email"
            dir="ltr"
            value={form.email}
            maxLength={254}
            onChange={(event) => set({ email: event.target.value })}
            error={fieldErrors(create.error, "email")?.map((code) =>
              t(`errors.${code}`, { defaultValue: code }),
            )}
          />
          <div className="sm:col-span-2">
            <ErrorAlert error={create.error} />
          </div>
          <div className="flex gap-3 sm:col-span-2">
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? t("common.working") : t("crm.customers.save")}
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

/** Customer 360: the customer page and the dashboard drawer (layout "drawer": one column). */
export function CustomerDetailView({
  customerId,
  layout = "page",
}: {
  customerId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const can = useCan();
  const page = layout === "page";
  const showSales = can(PERM.sales);
  const { channel, channelName } = useChannel();
  const [timelinePage, setTimelinePage] = useState(1);
  const profile = useQuery({
    queryKey: ["crm", "customer", customerId],
    queryFn: () => fetchCustomer(customerId),
  });
  const timeline = useQuery({
    queryKey: ["crm", "customer", customerId, "timeline", channel, timelinePage],
    queryFn: () => fetchTimeline(customerId, { channel, page: timelinePage, page_size: 20 }),
    placeholderData: keepPreviousData,
  });
  const data = profile.data;
  const heading = data
    ? data.customer.full_name || data.customer.organization_name || t("crm.customers.unnamed")
    : t("crm.customers.profile");
  return (
    <div className="space-y-6">
      {page ? (
        <PageHeader
          title={heading}
          description={data && t(`crm.customerType.${data.customer.customer_type}`)}
          actions={<BackLink to="/crm/customers" label={t("crm.nav.customers")} />}
        />
      ) : (
        <h3 className="text-base font-semibold text-fg">{heading}</h3>
      )}
      <AccessError error={profile.error} />
      {profile.isPending && <Spinner />}
      {data && (
        <>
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
          <div className={page ? "grid gap-6 xl:grid-cols-3" : "grid gap-6"}>
            <div className={page ? "space-y-6 xl:col-span-2" : "space-y-6"}>
              <Card title={t("crm.customers.profile")}>
                <dl className="ui-dl">
                  <Item label={t("crm.columns.stage")}>
                    <StageBadge stage={data.customer.lifecycle_stage} />
                  </Item>
                  {data.customer.organization_name && data.customer.full_name && (
                    <Item label={t("crm.customers.organization")}>
                      {data.customer.organization_name}
                    </Item>
                  )}
                  <Item label={t("crm.customers.language")}>
                    {data.customer.preferred_language === "ar"
                      ? "العربية"
                      : data.customer.preferred_language === "en"
                        ? "English"
                        : t("crm.customers.languageUnknown")}
                  </Item>
                  <Item label={t("crm.customers.origin")}>
                    {t(`crm.source.${data.customer.source_system}`, {
                      defaultValue: channelName(data.customer.source_system),
                    })}
                  </Item>
                  <Item label={t("crm.customers.since")}>
                    <DateText value={data.customer.created_at} />
                  </Item>
                  <Item label={t("crm.columns.orders")}>
                    <Num value={data.summary.orders} />
                  </Item>
                  {showSales && (
                    <Item label={t("crm.figures.confirmedSales")}>
                      <Money
                        value={data.summary.confirmed_sales_value}
                        currency={data.summary.currency}
                      />
                      <Incomplete reasons={data.summary.incomplete.confirmed_sales_value} />
                    </Item>
                  )}
                  {showSales && (
                    <Item label={t("crm.figures.receivables")}>
                      <Money
                        value={data.summary.receivables_value}
                        currency={data.summary.currency}
                      />
                      <Incomplete reasons={data.summary.incomplete.receivables_value} />
                    </Item>
                  )}
                  {data.summary.payment_unknown + data.summary.not_paid > 0 && (
                    <Item label={t("crm.figures.notConfirmed")}>
                      <Num value={data.summary.payment_unknown + data.summary.not_paid} />
                    </Item>
                  )}
                  {data.summary.register_records > 0 && (
                    <Item label={t("crm.figures.registerRecords")}>
                      <Num value={data.summary.register_records} />
                    </Item>
                  )}
                  <Item label={t("crm.columns.lastSale")}>
                    <DateText value={data.summary.last_sale_date} />
                  </Item>
                </dl>
              </Card>
              <Card title={t("crm.customers.activity")}>
                <ErrorAlert error={timeline.error} />
                {timeline.data &&
                  (timeline.data.results.length === 0 ? (
                    <p className="ui-hint">{t("crm.empty.activity")}</p>
                  ) : (
                    <div className="ui-table-wrap">
                      <table className="ui-table" data-testid="customer-timeline">
                        <thead>
                          <tr>
                            <th>{t("crm.columns.date")}</th>
                            <th>{t("crm.columns.activity")}</th>
                            <th>{t("crm.columns.source")}</th>
                            <th>{t("crm.columns.status")}</th>
                            {showSales && <th>{t("crm.columns.amount")}</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {timeline.data.results.map((row) => (
                            <tr key={row.entry_key}>
                              <td>
                                <DateText value={row.occurred_at} />
                              </td>
                              <td>
                                {row.entry_type === "sale" && can(PERM.sales) ? (
                                  <RecordLink to={{ kind: "sale", key: row.entry_key }}>
                                    {t("crm.activity.sale")}
                                  </RecordLink>
                                ) : row.entry_type === "quote_request" && can(PERM.quotes) ? (
                                  <RecordLink to={{ kind: "quote", key: row.entry_key }}>
                                    {t("crm.activity.quote_request")}
                                  </RecordLink>
                                ) : (
                                  t(`crm.activity.${row.entry_type}`, {
                                    defaultValue: row.entry_type,
                                  })
                                )}
                              </td>
                              <td>
                                {row.channel_code ? (
                                  <ChannelBadge code={row.channel_code} />
                                ) : row.source_system === "engagement_center" ? (
                                  t("crm.source.engagement_center")
                                ) : (
                                  <ChannelBadge code={null} />
                                )}
                              </td>
                              <td>
                                {row.entry_type === "sale" && row.financial_class ? (
                                  <FinancialClassBadge value={row.financial_class} />
                                ) : row.entry_type === "sale" && row.status ? (
                                  <OrderStatusBadge status={row.status} />
                                ) : (
                                  t(`crm.activityStatus.${(row.status ?? "").toLowerCase()}`, {
                                    defaultValue: row.status ?? "—",
                                  })
                                )}
                              </td>
                              {showSales && (
                                <td>
                                  <Money value={row.amount} />
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ))}
                {timeline.data && (
                  <Pagination
                    page={timelinePage}
                    pageSize={20}
                    count={timeline.data.count}
                    onPage={setTimelinePage}
                  />
                )}
              </Card>
            </div>
            <div className="space-y-6">
              <ContactsCard
                customerId={customerId}
                contacts={data.contacts}
                canManage={can(PERM.manageCustomers)}
              />
              {data.addresses.length > 0 && (
                <Card title={t("crm.customers.addresses")}>
                  <ul className="space-y-3 text-sm">
                    {data.addresses.map((address) => (
                      <li key={address.id}>
                        {[
                          address.street_line1,
                          address.street_line2,
                          address.district,
                          address.city,
                          address.region,
                        ]
                          .filter(Boolean)
                          .join("، ")}
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
              <Card title={t("crm.customers.channels")}>
                {data.channel_activity.length === 0 ? (
                  <p className="ui-hint">{t("crm.customers.noChannels")}</p>
                ) : (
                  <ul className="space-y-3 text-sm">
                    {data.channel_activity.map((activity) => (
                      <li key={activity.channel_code} className="space-y-1">
                        <ChannelBadge code={activity.channel_code} />
                        <p className="text-fg-muted">
                          {t("crm.customers.channelSummary", {
                            orders: activity.orders,
                            quotes: activity.quote_requests,
                          })}
                        </p>
                        {activity.last_activity_at && (
                          <p className="text-fg-muted">
                            {t("crm.customers.lastActivity")}{" "}
                            <DateText value={activity.last_activity_at} />
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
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
    ? t(`crm.stage.${check.supported_stage}`, { defaultValue: check.supported_stage })
    : t("crm.drill.noPurchaseStage");
  if (check.consistent === false) {
    return (
      <Alert tone="warning">
        <p data-testid="lifecycle-unsupported">
          {t("crm.drill.lifecycleUnsupported", {
            stage: t(`crm.stage.${stage}`, { defaultValue: stage }),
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
            stage: t(`crm.stage.${check.pending_stage}`, { defaultValue: check.pending_stage }),
            count: check.qualifying_purchases,
          })}
        </p>
      </Alert>
    );
  }
  return null;
}

function ContactsCard({
  customerId,
  contacts,
  canManage,
}: {
  customerId: string;
  contacts: { id: string; kind: string; value: string; is_primary: boolean; verified: boolean }[];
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
              {t(`crm.contactKind.${contact.kind}`, { defaultValue: contact.kind })}
            </span>
            <Ltr>{contact.value}</Ltr>
            {contact.is_primary && (
              <span className="text-xs text-walnut">{t("crm.customers.primary")}</span>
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
