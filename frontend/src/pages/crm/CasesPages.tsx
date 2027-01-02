/**
 * Customer service cases (complaints, damaged or wrong products, delivery issues, after-sales):
 * list, new case and the case page with its status workflow, owner, priority, due date, notes
 * and activity. A resolution is required to resolve a case and a note to cancel one.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LifeBuoy, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  Field,
  PageHeader,
  Spinner,
} from "../../components/ui";
import {
  DateText,
  Filters,
  Pagination,
  SearchBox,
  SelectFilter,
} from "../../features/crm/components";
import {
  addCaseNote,
  type CaseDetail,
  changeCaseStatus,
  createCase,
  fetchCase,
  fetchCases,
  fetchOrder,
  fetchOrders,
  newRequestKey,
  updateCase,
  useStaff,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionError,
  CodeBadge,
  CustomerName,
  CustomerPicker,
  Fact,
  FACTS_CLASS,
  FormActions,
  History,
  type PickedCustomer,
  PersonName,
  SALES_DOCUMENT_READERS,
  SelectField,
  sortActions,
  StaffSelect,
  TextArea,
  TimeText,
  useCustomerName,
  useDeskPermissions,
  useHasAny,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import {
  ResponsibleFilter,
  useCanFilterPeople,
  withCurrentStatus,
} from "../../features/orders/listFilters";
import { businessNowInput, fromBusinessInput, toBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import { RecordLink, useInDrawer } from "../../features/crm/drill";
import { RecordFrame } from "./SalesDeskShared";

const PAGE_SIZE = 25;
const UNRESOLVED = "open,in_progress,waiting_customer";
const ALL_STATUSES = "all";

/**
 * Link to a case's order labelled with its number ("Order SO-…"). The case lists carry only the
 * order id, so the number is read from the order (cached per order); employees who cannot open
 * orders see a plain label.
 */
function OrderNumberLink({ orderId, number }: { orderId: string; number?: string | null }) {
  const { t } = useTranslation();
  const hasAny = useHasAny();
  const readable = hasAny(SALES_DOCUMENT_READERS);
  // The case already carries the order number; the order is only read when it does not.
  const query = useQuery({
    queryKey: ["orders", "order", orderId],
    queryFn: () => fetchOrder(orderId),
    enabled: readable && !number,
    staleTime: 60_000,
  });
  const known = number ?? query.data?.number;
  const text = known
    ? t("orders.cases.orderLabel", { number: known })
    : t("orders.cases.viewOrder");
  if (!readable) return <span>{t("orders.cases.order")}</span>;
  return (
    <RecordLink to={{ kind: "order", id: orderId }} testId="case-order-link">
      <bdi>{text}</bdi>
    </RecordLink>
  );
}

export function CasesPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  // Unresolved cases by default; "All statuses" is an explicit choice kept in the address.
  const { values, update } = useUrlState({
    status: UNRESOLVED,
    priority: "",
    overdue: "",
    mine: "",
    responsible_id: "",
    q: "",
    page: "1",
  });
  const page = pageFrom(values.page);
  const responsible = useCanFilterPeople() ? values.responsible_id : "";
  const query = useQuery({
    queryKey: ["orders", "cases", values, responsible],
    queryFn: () =>
      fetchCases({
        status: values.status === ALL_STATUSES ? "" : values.status,
        priority: values.priority,
        overdue: values.overdue === "1",
        mine: values.mine === "1",
        responsible_id: responsible,
        q: values.q,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  const [now] = useState(() => Date.now());
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.nav.cases")}
        description={t("orders.cases.subtitle")}
        actions={
          perms.manage_cases && (
            <Link to="/crm/cases/new" className="ui-btn-primary" data-testid="new-case">
              <Plus aria-hidden className="size-4" />
              {t("orders.cases.new")}
            </Link>
          )
        }
      />
      <Card>
        <Filters>
          <SearchBox
            label={t("orders.list.search")}
            value={values.q}
            onChange={(q) => update({ q, page: "1" })}
          />
          <SelectFilter
            label={t("orders.list.status")}
            value={values.status}
            onChange={(status) => update({ status, page: "1" })}
            options={withCurrentStatus(
              values.status,
              [
                [UNRESOLVED, t("orders.cases.unresolved")],
                [ALL_STATUSES, t("orders.common.allStatuses")],
                ...options("caseStatus", vocabulary.data?.case_statuses ?? []),
              ],
              t("orders.list.selectedStatuses"),
            )}
          />
          <SelectFilter
            label={t("orders.cases.priority")}
            value={values.priority}
            onChange={(priority) => update({ priority, page: "1" })}
            options={[
              ["", t("common.all")],
              ["high,urgent", t("orders.cases.highOrUrgent")],
              ...options("casePriority", vocabulary.data?.case_priorities ?? []),
            ]}
          />
          <SelectFilter
            label={t("orders.cases.due")}
            value={values.overdue}
            onChange={(overdue) => update({ overdue, page: "1" })}
            options={[
              ["", t("common.all")],
              ["1", t("orders.cases.overdueOnly")],
            ]}
          />
          <ResponsibleFilter
            people="cases"
            label={t("orders.cases.owner")}
            value={values.responsible_id}
            onChange={(responsible_id) => update({ responsible_id, page: "1" })}
            mine={perms.view_all ? values.mine : undefined}
            onMineChange={(mine, responsible_id) => update({ mine, responsible_id, page: "1" })}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.items.length === 0 ? (
            <EmptyState icon={LifeBuoy}>{t("orders.cases.empty")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="cases-table">
                <thead>
                  <tr>
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.cases.subject")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.cases.linkedOrder")}</th>
                    <th>{t("orders.cases.category")}</th>
                    <th>{t("orders.cases.priority")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.cases.owner")}</th>
                    <th>{t("orders.cases.dueAt")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => {
                    const overdue =
                      row.due_at &&
                      ["open", "in_progress", "waiting_customer"].includes(row.status) &&
                      new Date(row.due_at).getTime() < now;
                    return (
                      <tr key={row.id}>
                        <td>
                          <RecordLink to={{ kind: "case", id: row.id }} testId="case-open">
                            <bdi dir="ltr">{row.number}</bdi>
                          </RecordLink>
                        </td>
                        <td className="max-w-72 truncate">{row.subject}</td>
                        <td>
                          <CustomerName customer={row.customer} drill />
                        </td>
                        <td data-testid="case-order">
                          {row.order_id ? (
                            <OrderNumberLink orderId={row.order_id} number={row.order_number} />
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>{options("caseCategory", [row.category])[0]?.[1]}</td>
                        <td>
                          <CodeBadge group="casePriority" code={row.priority} />
                        </td>
                        <td>
                          <CodeBadge group="caseStatus" code={row.status} />
                        </td>
                        <td>
                          <PersonName person={row.owner} />
                        </td>
                        <td>
                          <TimeText value={row.due_at} />
                          {overdue && (
                            <span className="ms-2">
                              <Badge tone="red">{t("orders.cases.overdue")}</Badge>
                            </span>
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
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={query.data.count}
            onPage={(next) => update({ page: String(next) })}
          />
        )}
      </Card>
    </div>
  );
}

export function CaseCreatePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const vocabulary = useVocabulary();
  const options = useOptions();
  const label = useLabel();
  const perms = useDeskPermissions();
  const hasAny = useHasAny();
  const staff = useStaff(perms.supervise_work);
  const prefillCustomer = params.get("customer");
  const saleKey = params.get("sale");
  const prefilledName = useCustomerName(prefillCustomer);
  const [picked, setPicked] = useState<PickedCustomer | null>(null);
  const [touched, setTouched] = useState(false);
  const customer =
    touched || !prefillCustomer || !prefilledName
      ? picked
      : { id: prefillCustomer, name: prefilledName };
  // The order is chosen among the chosen customer's orders; changing the customer clears it.
  const [orderId, setOrderId] = useState(params.get("order") ?? "");
  const canReadOrders = hasAny(SALES_DOCUMENT_READERS);
  const customerOrders = useQuery({
    queryKey: ["orders", "orders", "of-customer", customer?.id ?? null],
    queryFn: () => fetchOrders({ customer_id: customer?.id ?? "", page_size: 50 }),
    enabled: canReadOrders && Boolean(customer),
  });
  const orderOptions: [string, string][] = (customerOrders.data?.items ?? []).map((row) => [
    row.id,
    `${row.number} · ${label("orderStatus", row.status)}`,
  ]);
  if (orderId && !orderOptions.some(([id]) => id === orderId)) {
    orderOptions.unshift([orderId, t("orders.cases.linkedOrder")]);
  }
  const [requestKey] = useState(newRequestKey);
  const [category, setCategory] = useState("complaint");
  const [priority, setPriority] = useState("normal");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      createCase({
        request_key: requestKey,
        customer_id: customer?.id ?? "",
        order_id: orderId || null,
        sale_key: orderId ? undefined : saleKey || undefined,
        category,
        priority,
        subject: subject.trim(),
        description: description.trim(),
        owner_id: owner || null,
        due_at: due ? fromBusinessInput(due) : null,
      }),
    onSuccess: async (created) => {
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
      await navigate(`/crm/cases/${created.id}`, { replace: true });
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!customer) return setProblem(t("orders.form.customerRequired"));
    if (!subject.trim()) return setProblem(t("orders.cases.subjectRequired"));
    setProblem(null);
    save.mutate();
  };
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.cases.new")}
        description={t("orders.cases.newSubtitle")}
        actions={<BackLink to="/crm/cases" label={t("orders.nav.cases")} />}
      />
      <Card>
        <form onSubmit={submit} className="space-y-5" noValidate data-testid="case-form">
          <CustomerPicker
            value={customer}
            onChange={(next) => {
              setTouched(true);
              setPicked(next);
              setOrderId("");
            }}
          />
          {customer && canReadOrders ? (
            <div className="max-w-xl space-y-1">
              <SelectField
                label={t("orders.cases.linkedOrder")}
                value={orderId}
                onChange={setOrderId}
                empty={t("orders.cases.noOrder")}
                options={orderOptions}
                testId="case-order-select"
              />
              <p className="ui-hint">{t("orders.cases.orderHint")}</p>
            </div>
          ) : (
            orderId && (
              <p className="text-sm">
                {t("orders.cases.forOrder")} <OrderNumberLink orderId={orderId} />
              </p>
            )
          )}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <SelectField
              label={t("orders.cases.category")}
              value={category}
              onChange={setCategory}
              options={options("caseCategory", vocabulary.data?.case_categories ?? [category])}
            />
            <SelectField
              label={t("orders.cases.priority")}
              value={priority}
              onChange={setPriority}
              options={options("casePriority", vocabulary.data?.case_priorities ?? [priority])}
            />
            {perms.supervise_work ? (
              <StaffSelect
                label={t("orders.cases.owner")}
                people={staff.data?.cases ?? []}
                value={owner}
                onChange={setOwner}
                empty={t("orders.cases.assignToMe")}
                testId="case-owner"
              />
            ) : (
              <div className="space-y-1.5 text-sm">
                <p className="ui-label">{t("orders.cases.owner")}</p>
                <p data-testid="case-owner-self">{t("orders.cases.assignedToYou")}</p>
              </div>
            )}
            <Field
              label={t("orders.cases.dueAt")}
              type="datetime-local"
              value={due}
              min={businessNowInput()}
              onChange={(event) => setDue(event.target.value)}
            />
          </div>
          <Field
            label={t("orders.cases.subject")}
            value={subject}
            maxLength={300}
            onChange={(event) => setSubject(event.target.value)}
            data-testid="case-subject"
          />
          <TextArea
            label={t("orders.cases.description")}
            value={description}
            onChange={setDescription}
          />
          {problem && <Alert>{problem}</Alert>}
          <ActionError error={save.error} />
          <div className="border-t border-line pt-4">
            <FormActions>
              <Button type="submit" disabled={save.isPending} data-testid="case-save">
                {save.isPending ? t("common.working") : t("orders.cases.create")}
              </Button>
            </FormActions>
          </div>
        </form>
      </Card>
    </div>
  );
}

export function CaseDetailPage() {
  const { caseId = "" } = useParams();
  return <CaseDetailView caseId={caseId} />;
}

/** A service case with its allowed actions: its own page, or the record drawer. */
export function CaseDetailView({
  caseId,
  layout = "page",
}: {
  caseId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "case", caseId],
    queryFn: () => fetchCase(caseId),
  });
  return (
    <RecordFrame
      layout={layout}
      title={
        query.data
          ? t("orders.cases.title", { number: query.data.number })
          : t("orders.cases.details")
      }
      back={{ to: "/crm/cases", label: t("orders.nav.cases") }}
      query={query}
    >
      {query.data && <CaseView key={`${query.data.id}-${query.data.version}`} item={query.data} />}
    </RecordFrame>
  );
}

function CaseView({ item }: { item: CaseDetail }) {
  const { t } = useTranslation();
  const inDrawer = useInDrawer();
  const label = useLabel();
  const perms = useDeskPermissions();
  const options = useOptions();
  const vocabulary = useVocabulary();
  const staff = useStaff(perms.manage_cases);
  const queryClient = useQueryClient();
  const apply = async (detail: CaseDetail) => {
    queryClient.setQueryData(["orders", "case", detail.id], detail);
    await queryClient.invalidateQueries({ queryKey: ["orders", "cases"] });
    await queryClient.invalidateQueries({ queryKey: ["work"] });
  };
  const [nextStatus, setNextStatus] = useState<string | null>(null);
  const [statusText, setStatusText] = useState("");
  const status = useMutation({
    mutationFn: () =>
      changeCaseStatus(item.id, {
        status: nextStatus ?? "",
        expected_version: item.version,
        ...(nextStatus === "resolved"
          ? { resolution: statusText.trim() }
          : { note: statusText.trim() }),
      }),
    onSuccess: async (detail) => {
      setNextStatus(null);
      setStatusText("");
      await apply(detail);
    },
  });
  const [priority, setPriority] = useState(item.priority);
  const [owner, setOwner] = useState(item.owner?.id ?? "");
  const [due, setDue] = useState(item.due_at ? toBusinessInput(item.due_at) : "");
  const edit = useMutation({
    mutationFn: () =>
      updateCase(item.id, {
        expected_version: item.version,
        priority,
        owner_id: owner || null,
        due_at: due ? fromBusinessInput(due) : null,
      }),
    onSuccess: apply,
  });
  const [note, setNote] = useState("");
  const addNote = useMutation({
    mutationFn: () => addCaseNote(item.id, note.trim()),
    onSuccess: async (detail) => {
      setNote("");
      await apply(detail);
    },
  });
  const staffCases = staff.data?.cases ?? [];
  const ownerChoices =
    item.owner && !staffCases.some((person) => person.id === item.owner?.id)
      ? [item.owner, ...staffCases]
      : staffCases;
  const textRequired = nextStatus === "resolved" || nextStatus === "cancelled";
  const open = ["open", "in_progress", "waiting_customer"].includes(item.status);
  const changed =
    priority !== item.priority ||
    owner !== (item.owner?.id ?? "") ||
    due !== (item.due_at ? toBusinessInput(item.due_at) : "");
  return (
    <div
      className={inDrawer ? "space-y-5" : "grid items-start gap-5 xl:grid-cols-3"}
      data-testid="case-detail"
    >
      <div className={inDrawer ? "space-y-5" : "min-w-0 space-y-5 xl:col-span-2"}>
        <Card
          title={
            <span className="flex flex-wrap items-center gap-2">
              <CodeBadge group="caseStatus" code={item.status} />
              <CodeBadge group="casePriority" code={item.priority} />
            </span>
          }
        >
          <h3 className="mb-3 text-base font-semibold break-words">{item.subject}</h3>
          <dl className={FACTS_CLASS}>
            <Fact label={t("orders.list.customer")}>
              <CustomerName customer={item.customer} />
            </Fact>
            <Fact label={t("orders.cases.category")}>{label("caseCategory", item.category)}</Fact>
            <Fact label={t("orders.cases.owner")}>
              <PersonName person={item.owner} />
            </Fact>
            <Fact label={t("orders.common.createdBy")}>
              <PersonName person={item.created_by} />
            </Fact>
            <Fact label={t("orders.list.date")}>
              <TimeText value={item.created_at} />
            </Fact>
            <Fact label={t("orders.cases.dueAt")}>
              <TimeText value={item.due_at} />
            </Fact>
            {item.order_id && (
              <Fact label={t("orders.cases.order")}>
                <OrderNumberLink orderId={item.order_id} number={item.order_number} />
              </Fact>
            )}
            {item.sale_key && !item.order_id && (
              <Fact label={t("orders.cases.sale")}>
                <RecordLink to={{ kind: "sale", key: item.sale_key }}>
                  {t("orders.cases.openSale")}
                </RecordLink>
              </Fact>
            )}
            {item.resolved_at && (
              <Fact label={t("orders.cases.resolvedAt")}>
                <DateText value={item.resolved_at} />
              </Fact>
            )}
          </dl>
          {item.description && (
            <p className="mt-4 border-t border-line pt-3 text-sm whitespace-pre-wrap">
              {item.description}
            </p>
          )}
          {item.resolution && (
            <div className="mt-4 rounded-card border border-line p-3 text-sm">
              <p className="ui-label">{t("orders.cases.resolution")}</p>
              <p className="whitespace-pre-wrap">{item.resolution}</p>
            </div>
          )}
          {perms.manage_cases && item.allowed_transitions.length > 0 && (
            <div className="mt-4 space-y-3 border-t border-line pt-4">
              <div
                className="flex flex-wrap gap-2 max-sm:[&>*]:flex-1"
                data-testid="case-transitions"
              >
                {sortActions(item.allowed_transitions, ["cancelled"]).map((next) => (
                  <Button
                    key={next}
                    variant={
                      next === "cancelled"
                        ? "danger"
                        : nextStatus === next
                          ? "primary"
                          : "secondary"
                    }
                    onClick={() => {
                      setNextStatus(next);
                      setStatusText("");
                    }}
                    data-testid={`case-status-${next}`}
                  >
                    {t(`orders.cases.action.${next}`)}
                  </Button>
                ))}
              </div>
              {nextStatus && (
                <div
                  className="space-y-3 rounded-card border border-line bg-surface-2/40 p-4"
                  data-testid="case-status-form"
                >
                  <TextArea
                    label={
                      nextStatus === "resolved"
                        ? t("orders.cases.resolution")
                        : nextStatus === "cancelled"
                          ? t("orders.cases.cancelNote")
                          : t("orders.cases.statusNote")
                    }
                    value={statusText}
                    onChange={setStatusText}
                    required={textRequired}
                    testId="case-status-text"
                  />
                  <FormActions>
                    <Button variant="secondary" onClick={() => setNextStatus(null)}>
                      {t("common.cancel")}
                    </Button>
                    <Button
                      variant={nextStatus === "cancelled" ? "danger" : "primary"}
                      disabled={status.isPending || (textRequired && !statusText.trim())}
                      onClick={() => status.mutate()}
                      data-testid="case-status-save"
                    >
                      {t(`orders.cases.action.${nextStatus}`)}
                    </Button>
                  </FormActions>
                </div>
              )}
              <ActionError error={status.error} />
            </div>
          )}
        </Card>
        <Card title={t("orders.cases.activity")}>
          {perms.manage_cases && (
            <div className="mb-4 space-y-2 border-b border-line pb-4">
              <TextArea
                label={t("orders.cases.addNote")}
                value={note}
                onChange={setNote}
                rows={2}
                testId="case-note"
              />
              <ActionError error={addNote.error} />
              <FormActions>
                <Button
                  variant="secondary"
                  disabled={!note.trim() || addNote.isPending}
                  onClick={() => addNote.mutate()}
                  data-testid="case-note-save"
                >
                  {t("orders.cases.saveNote")}
                </Button>
              </FormActions>
            </div>
          )}
          <History
            entries={[...item.activities].reverse().map((activity) => ({
              id: activity.id,
              at: activity.occurred_at,
              actor: activity.actor,
              label:
                activity.kind === "status" && activity.to_value
                  ? t("orders.caseActivity.statusTo", {
                      status: label("caseStatus", activity.to_value),
                    })
                  : activity.kind === "priority" && activity.to_value
                    ? t("orders.caseActivity.priorityTo", {
                        priority: label("casePriority", activity.to_value),
                      })
                    : label("caseActivity", activity.kind),
              detail: activity.body,
            }))}
          />
        </Card>
      </div>
      {perms.manage_cases && open && (
        <div className="min-w-0 space-y-5">
          <Card title={t("orders.cases.manage")}>
            <div className="space-y-3" data-testid="case-edit">
              <SelectField
                label={t("orders.cases.priority")}
                value={priority}
                onChange={setPriority}
                options={options("casePriority", vocabulary.data?.case_priorities ?? [priority])}
              />
              {/* A case always has an owner (the server cannot unassign one): only supervisors
                  may hand it to another employee. */}
              {perms.supervise_work ? (
                <StaffSelect
                  label={t("orders.cases.owner")}
                  people={ownerChoices}
                  value={owner}
                  onChange={setOwner}
                  empty={item.owner ? undefined : t("orders.cases.noOwner")}
                  testId="case-owner"
                />
              ) : (
                <div className="space-y-1 text-sm">
                  <p className="ui-label">{t("orders.cases.owner")}</p>
                  <p>
                    <PersonName person={item.owner} />
                  </p>
                </div>
              )}
              <Field
                label={t("orders.cases.dueAt")}
                type="datetime-local"
                value={due}
                onChange={(event) => setDue(event.target.value)}
              />
              <ActionError error={edit.error} />
              <FormActions>
                <Button
                  disabled={!changed || edit.isPending}
                  onClick={() => edit.mutate()}
                  data-testid="case-edit-save"
                >
                  {t("orders.form.saveChanges")}
                </Button>
              </FormActions>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
