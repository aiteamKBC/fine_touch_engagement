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
import { AccessError } from "../../features/crm/access";
import {
  DateText,
  Filters,
  Item,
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
  History,
  type PickedCustomer,
  PersonName,
  SelectField,
  StaffSelect,
  TextArea,
  TimeText,
  useCustomerName,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { businessNowInput, fromBusinessInput, toBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";

const PAGE_SIZE = 25;

export function CasesPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  const { values, update } = useUrlState({
    status: "",
    priority: "",
    overdue: "",
    mine: "",
    q: "",
    page: "1",
  });
  const page = pageFrom(values.page);
  const query = useQuery({
    queryKey: ["orders", "cases", values],
    queryFn: () =>
      fetchCases({
        status: values.status,
        priority: values.priority,
        overdue: values.overdue === "1",
        mine: values.mine === "1",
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
            options={[
              ["", t("common.all")],
              ["open,in_progress,waiting_customer", t("orders.cases.unresolved")],
              ...options("caseStatus", vocabulary.data?.case_statuses ?? []),
            ]}
          />
          <SelectFilter
            label={t("orders.cases.priority")}
            value={values.priority}
            onChange={(priority) => update({ priority, page: "1" })}
            options={[
              ["", t("common.all")],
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
          {perms.view_all && (
            <SelectFilter
              label={t("orders.cases.owner")}
              value={values.mine}
              onChange={(mine) => update({ mine, page: "1" })}
              options={[
                ["", t("orders.list.everyone")],
                ["1", t("orders.list.mine")],
              ]}
            />
          )}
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
                          <Link
                            to={`/crm/cases/${row.id}`}
                            className="ui-link"
                            data-testid="case-open"
                          >
                            <bdi dir="ltr">{row.number}</bdi>
                          </Link>
                        </td>
                        <td className="max-w-72 truncate">{row.subject}</td>
                        <td>
                          <CustomerName customer={row.customer} />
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
  const staff = useStaff();
  const prefillCustomer = params.get("customer");
  const orderId = params.get("order");
  const saleKey = params.get("sale");
  const prefilledName = useCustomerName(prefillCustomer);
  const [picked, setPicked] = useState<PickedCustomer | null>(null);
  const [touched, setTouched] = useState(false);
  const customer =
    touched || !prefillCustomer || !prefilledName
      ? picked
      : { id: prefillCustomer, name: prefilledName };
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
        sale_key: saleKey || undefined,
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
            }}
          />
          {orderId && (
            <p className="text-sm">
              {t("orders.cases.forOrder")}{" "}
              <Link to={`/crm/orders/${orderId}`} className="ui-link">
                {t("orders.orders.open")}
              </Link>
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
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
            <StaffSelect
              label={t("orders.cases.owner")}
              people={staff.data?.cases ?? []}
              value={owner}
              onChange={setOwner}
              empty={t("orders.form.responsibleSelf")}
            />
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
          <Button type="submit" disabled={save.isPending} data-testid="case-save">
            {save.isPending ? t("common.working") : t("orders.cases.create")}
          </Button>
        </form>
      </Card>
    </div>
  );
}

export function CaseDetailPage() {
  const { caseId = "" } = useParams();
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "case", caseId],
    queryFn: () => fetchCase(caseId),
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          query.data
            ? t("orders.cases.title", { number: query.data.number })
            : t("orders.cases.details")
        }
        actions={<BackLink to="/crm/cases" label={t("orders.nav.cases")} />}
      />
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && <CaseView key={`${query.data.id}-${query.data.version}`} item={query.data} />}
    </div>
  );
}

function CaseView({ item }: { item: CaseDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const perms = useDeskPermissions();
  const options = useOptions();
  const vocabulary = useVocabulary();
  const staff = useStaff(perms.manage_cases);
  const queryClient = useQueryClient();
  const apply = async (detail: CaseDetail) => {
    queryClient.setQueryData(["orders", "case", detail.id], detail);
    await queryClient.invalidateQueries({ queryKey: ["orders", "cases"] });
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
  const textRequired = nextStatus === "resolved" || nextStatus === "cancelled";
  const open = ["open", "in_progress", "waiting_customer"].includes(item.status);
  const changed =
    priority !== item.priority ||
    owner !== (item.owner?.id ?? "") ||
    due !== (item.due_at ? toBusinessInput(item.due_at) : "");
  return (
    <div className="grid gap-6 xl:grid-cols-3" data-testid="case-detail">
      <div className="space-y-6 xl:col-span-2">
        <Card
          title={
            <span className="flex flex-wrap items-center gap-2">
              <CodeBadge group="caseStatus" code={item.status} />
              <CodeBadge group="casePriority" code={item.priority} />
            </span>
          }
        >
          <h3 className="mb-3 text-base font-semibold">{item.subject}</h3>
          <dl className="ui-dl">
            <Item label={t("orders.list.customer")}>
              <CustomerName customer={item.customer} />
            </Item>
            <Item label={t("orders.cases.category")}>{label("caseCategory", item.category)}</Item>
            <Item label={t("orders.cases.owner")}>
              <PersonName person={item.owner} />
            </Item>
            <Item label={t("orders.common.createdBy")}>
              <PersonName person={item.created_by} />
            </Item>
            <Item label={t("orders.list.date")}>
              <TimeText value={item.created_at} />
            </Item>
            <Item label={t("orders.cases.dueAt")}>
              <TimeText value={item.due_at} />
            </Item>
            {item.order_id && (
              <Item label={t("orders.cases.order")}>
                <Link to={`/crm/orders/${item.order_id}`} className="ui-link">
                  {t("orders.orders.open")}
                </Link>
              </Item>
            )}
            {item.sale_key && !item.order_id && (
              <Item label={t("orders.cases.sale")}>
                <Link to={`/crm/sales/${encodeURIComponent(item.sale_key)}`} className="ui-link">
                  {t("orders.cases.openSale")}
                </Link>
              </Item>
            )}
            {item.resolved_at && (
              <Item label={t("orders.cases.resolvedAt")}>
                <DateText value={item.resolved_at} />
              </Item>
            )}
          </dl>
          {item.description && (
            <p className="mt-4 text-sm whitespace-pre-wrap">{item.description}</p>
          )}
          {item.resolution && (
            <div className="mt-4 rounded-card border border-line p-3 text-sm">
              <p className="ui-label">{t("orders.cases.resolution")}</p>
              <p className="whitespace-pre-wrap">{item.resolution}</p>
            </div>
          )}
          {perms.manage_cases && item.allowed_transitions.length > 0 && (
            <div className="mt-5 space-y-3 border-t border-line pt-4">
              <div className="flex flex-wrap gap-2" data-testid="case-transitions">
                {item.allowed_transitions.map((next) => (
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
                  className="space-y-3 rounded-card border border-line p-4"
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
                  <div className="flex gap-2">
                    <Button
                      disabled={status.isPending || (textRequired && !statusText.trim())}
                      onClick={() => status.mutate()}
                      data-testid="case-status-save"
                    >
                      {t(`orders.cases.action.${nextStatus}`)}
                    </Button>
                    <Button variant="secondary" onClick={() => setNextStatus(null)}>
                      {t("common.cancel")}
                    </Button>
                  </div>
                </div>
              )}
              <ActionError error={status.error} />
            </div>
          )}
        </Card>
        <Card title={t("orders.cases.activity")}>
          {perms.manage_cases && (
            <div className="mb-5 space-y-2">
              <TextArea
                label={t("orders.cases.addNote")}
                value={note}
                onChange={setNote}
                rows={2}
                testId="case-note"
              />
              <ActionError error={addNote.error} />
              <Button
                variant="secondary"
                disabled={!note.trim() || addNote.isPending}
                onClick={() => addNote.mutate()}
                data-testid="case-note-save"
              >
                {t("orders.cases.saveNote")}
              </Button>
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
        <div className="space-y-6">
          <Card title={t("orders.cases.manage")}>
            <div className="space-y-4" data-testid="case-edit">
              <SelectField
                label={t("orders.cases.priority")}
                value={priority}
                onChange={setPriority}
                options={options("casePriority", vocabulary.data?.case_priorities ?? [priority])}
              />
              <StaffSelect
                label={t("orders.cases.owner")}
                people={staff.data?.cases ?? (item.owner ? [item.owner] : [])}
                value={owner}
                onChange={setOwner}
                empty={t("orders.cases.noOwner")}
              />
              <Field
                label={t("orders.cases.dueAt")}
                type="datetime-local"
                value={due}
                onChange={(event) => setDue(event.target.value)}
              />
              <ActionError error={edit.error} />
              <Button
                disabled={!changed || edit.isPending}
                onClick={() => edit.mutate()}
                data-testid="case-edit-save"
              >
                {t("orders.form.saveChanges")}
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
