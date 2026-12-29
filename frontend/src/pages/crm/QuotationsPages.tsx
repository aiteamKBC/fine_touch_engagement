/**
 * Quotations prepared by employees: list, new quotation and the quotation page with its
 * workflow (send, accept, reject, cancel), revisions and conversion to an order. Available
 * actions come from the server's `allowed_transitions`.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import {
  Alert,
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
  Money,
  Pagination,
  SearchBox,
  SelectFilter,
} from "../../features/crm/components";
import {
  convertQuotation,
  fetchQuotation,
  fetchQuotations,
  newRequestKey,
  type QuotationDetail,
  reviseQuotation,
  transitionQuotation,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionBar,
  ActionError,
  CodeBadge,
  CustomerName,
  Fact,
  FACTS_CLASS,
  FormActions,
  LinesTable,
  PersonName,
  TextArea,
  TimeText,
  TotalsBox,
  useDeskPermissions,
  useLabel,
  useOptions,
  ValidityBadge,
} from "../../features/orders/components";
import { fetchQuote } from "../../features/crm/api";
import {
  ResponsibleFilter,
  useCanFilterPeople,
  withCurrentStatus,
} from "../../features/orders/listFilters";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import { DocumentForm } from "./DocumentForm";
import { ReassignControl } from "./SalesDeskShared";

const PAGE_SIZE = 25;
/** Transitions offered as buttons (superseded and converted have their own actions; expiry is
 * applied by the daily expiry run). */
const BUTTON_TRANSITIONS = ["sent", "accepted", "rejected", "cancelled"];
const NEEDS_REASON = ["rejected", "cancelled"];
/** Shown last and in the destructive style (B044 action order). */
const DESTRUCTIVE = ["rejected", "cancelled"];
const REVISABLE = ["sent", "accepted", "rejected", "expired"];
const VALIDITY_FILTERS = ["expiring", "past"];
/** Quotations still awaiting an outcome (team workload links use the same list). */
const OPEN_QUOTATIONS = "draft,sent,accepted";

/** An edited link never sends an unknown validity filter (quotations and reservations). */
export function sanitizeValidity<F extends { validity: string }>(values: F): F {
  return { ...values, validity: VALIDITY_FILTERS.includes(values.validity) ? values.validity : "" };
}

/** Validity filter of the quotation and reservation lists. */
export function ValidityFilter({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <SelectFilter
      label={t("orders.list.validity")}
      value={value}
      onChange={onChange}
      options={[
        ["", t("common.all")],
        ["expiring", t("orders.list.validityExpiring")],
        ["past", t("orders.list.validityPast")],
      ]}
    />
  );
}

export function QuotationsPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  const { values, update } = useUrlState(
    { status: "", mine: "", responsible_id: "", validity: "", q: "", page: "1" },
    sanitizeValidity,
  );
  const page = pageFrom(values.page);
  const responsible = useCanFilterPeople() ? values.responsible_id : "";
  const query = useQuery({
    queryKey: ["orders", "quotations", values, responsible],
    queryFn: () =>
      fetchQuotations({
        status: values.status,
        mine: values.mine === "1",
        responsible_id: responsible,
        validity: values.validity,
        q: values.q,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.nav.quotations")}
        description={t("orders.quotations.subtitle")}
        actions={
          perms.manage_orders && (
            <Link to="/crm/quotations/new" className="ui-btn-primary" data-testid="new-quotation">
              <Plus aria-hidden className="size-4" />
              {t("orders.quotations.new")}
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
                ["", t("common.all")],
                [OPEN_QUOTATIONS, t("orders.list.open")],
                ...options("quotationStatus", vocabulary.data?.quotation_statuses ?? []),
              ],
              t("orders.list.selectedStatuses"),
            )}
          />
          <ValidityFilter
            value={values.validity}
            onChange={(validity) => update({ validity, page: "1" })}
          />
          {perms.view_all && (
            <SelectFilter
              label={t("orders.list.responsible")}
              value={values.mine}
              onChange={(mine) => update({ mine, page: "1" })}
              options={[
                ["", t("orders.list.everyone")],
                ["1", t("orders.list.mine")],
              ]}
            />
          )}
          <ResponsibleFilter
            value={values.responsible_id}
            onChange={(responsible_id) => update({ responsible_id, page: "1" })}
          />
        </Filters>
        <ErrorAlert error={query.error} />
        {query.isPending && <Spinner />}
        {query.data &&
          (query.data.items.length === 0 ? (
            <EmptyState icon={FileText}>{t("orders.quotations.empty")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="quotations-table">
                <thead>
                  <tr>
                    <th>{t("orders.list.date")}</th>
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.quotations.validUntil")}</th>
                    <th>{t("orders.list.responsible")}</th>
                    <th className="text-end">{t("orders.totals.total")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => (
                    <tr key={row.id}>
                      <td className="whitespace-nowrap">
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <Link
                          to={`/crm/quotations/${row.id}`}
                          className="ui-link"
                          data-testid="quotation-open"
                        >
                          <bdi dir="ltr">{row.number}</bdi>
                        </Link>
                      </td>
                      <td>
                        <CustomerName customer={row.customer} drill />
                      </td>
                      <td>
                        <CodeBadge group="quotationStatus" code={row.status} />
                      </td>
                      <td>
                        <span className="flex flex-wrap items-center gap-2">
                          <DateText value={row.valid_until} />
                          <ValidityBadge validity={row.validity} />
                        </span>
                      </td>
                      <td>
                        <PersonName person={row.responsible} />
                      </td>
                      <td className="text-end whitespace-nowrap">
                        <Money value={row.total} currency={row.currency} />
                      </td>
                    </tr>
                  ))}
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

export function QuotationCreatePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const quoteKey = params.get("quote");
  // A website quote request only pre-fills the form: nothing is written back to the website.
  const quote = useQuery({
    queryKey: ["crm", "quote", quoteKey],
    queryFn: () => fetchQuote(quoteKey ?? ""),
    enabled: Boolean(quoteKey),
  });
  const waiting = Boolean(quoteKey) && quote.isPending;
  const data = quote.data;
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.quotations.new")}
        description={t("orders.quotations.newSubtitle")}
        actions={<BackLink to="/crm/quotations" label={t("orders.nav.quotations")} />}
      />
      <ErrorAlert error={quote.error} />
      {waiting ? (
        <Spinner />
      ) : (
        <DocumentForm
          kind="quotation"
          prefill={{
            customerId: params.get("customer") ?? data?.customer_id ?? null,
            customerName:
              data?.customer_id && (params.get("customer") ?? data.customer_id) === data.customer_id
                ? data.customer_name || t("crm.customers.unnamed")
                : null,
            opportunityId: params.get("opportunity") ?? data?.opportunity_id ?? null,
            notes: data?.detail?.message ?? undefined,
            sourceNote: data
              ? t("orders.form.fromQuote", { reference: data.source_reference || "—" })
              : undefined,
          }}
          onSaved={(id) => void navigate(`/crm/quotations/${id}`, { replace: true })}
        />
      )}
    </div>
  );
}

export function QuotationDetailPage() {
  const { quotationId = "" } = useParams();
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "quotation", quotationId],
    queryFn: () => fetchQuotation(quotationId),
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          query.data
            ? t("orders.quotations.title", { number: query.data.number })
            : t("orders.quotations.details")
        }
        actions={<BackLink to="/crm/quotations" label={t("orders.nav.quotations")} />}
      />
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && <QuotationView key={query.data.id} quotation={query.data} />}
    </div>
  );
}

function QuotationView({ quotation }: { quotation: QuotationDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const perms = useDeskPermissions();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [converting, setConverting] = useState(false);
  const [confirm, dialog] = useConfirm();
  const [reviseKey] = useState(newRequestKey);
  const apply = async (detail: QuotationDetail) => {
    queryClient.setQueryData(["orders", "quotation", detail.id], detail);
    await queryClient.invalidateQueries({ queryKey: ["orders", "quotations"] });
  };
  const transition = useMutation({
    mutationFn: (input: { status: string; reason: string }) =>
      transitionQuotation(quotation.id, { ...input, expected_version: quotation.version }),
    onSuccess: apply,
  });
  const revise = useMutation({
    mutationFn: () =>
      reviseQuotation(quotation.id, {
        request_key: reviseKey,
        expected_version: quotation.version,
      }),
    onSuccess: async (revision) => {
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
      await navigate(`/crm/quotations/${revision.id}`);
    },
  });
  const ask = (next: string) =>
    void confirm({
      title: t(`orders.quotations.action.${next}`),
      message: t(`orders.quotations.confirm.${next}`),
      confirmLabel: t(`orders.quotations.action.${next}`),
      tone: next === "cancelled" || next === "rejected" ? "danger" : "primary",
      reason: NEEDS_REASON.includes(next)
        ? { label: t("orders.common.reason"), required: true }
        : undefined,
    }).then((answer) => {
      if (answer.confirmed) transition.mutate({ status: next, reason: answer.reason });
    });
  if (editing) {
    return (
      <DocumentForm
        kind="quotation"
        existing={quotation}
        onSaved={() => {
          setEditing(false);
          void queryClient.invalidateQueries({ queryKey: ["orders", "quotation", quotation.id] });
        }}
        onCancel={() => setEditing(false)}
      />
    );
  }
  const askRevise = () =>
    void confirm({
      title: t("orders.quotations.revise"),
      message: t("orders.quotations.reviseConfirm"),
      confirmLabel: t("orders.quotations.revise"),
    }).then((answer) => {
      if (answer.confirmed) revise.mutate();
    });
  const manage = perms.manage_orders;
  const transitions = quotation.allowed_transitions.filter((s) => BUTTON_TRANSITIONS.includes(s));
  const forward = transitions.filter((s) => !DESTRUCTIVE.includes(s));
  const destructive = transitions.filter((s) => DESTRUCTIVE.includes(s));
  const canConvert = manage && quotation.allowed_transitions.includes("converted");
  const canRevise = manage && REVISABLE.includes(quotation.status) && !quotation.revised_by;
  const canReserve = manage && quotation.status === "accepted" && !quotation.order;
  const canReassign =
    perms.supervise_work && ["draft", "sent", "accepted"].includes(quotation.status);
  const showConvert = canConvert && !converting;
  return (
    <div
      className={canReassign ? "grid items-start gap-5 xl:grid-cols-3" : "space-y-5"}
      data-testid="quotation-detail"
    >
      <div className={canReassign ? "min-w-0 space-y-5 xl:col-span-2" : "space-y-5"}>
        {quotation.validity && (
          <Alert tone={quotation.validity === "past" ? "warning" : "info"}>
            <span data-testid="quotation-validity-note">
              {quotation.validity === "past"
                ? t("orders.quotations.validityPast")
                : t("orders.quotations.validityExpiring")}
            </span>
          </Alert>
        )}
        {quotation.status === "superseded" && quotation.revised_by && (
          <Alert tone="info">
            {t("orders.quotations.supersededBy")}{" "}
            <Link to={`/crm/quotations/${quotation.revised_by.id}`} className="ui-link">
              <bdi dir="ltr">{quotation.revised_by.number}</bdi>
            </Link>
          </Alert>
        )}
        {quotation.order && (
          <Alert tone="success">
            {t("orders.quotations.convertedTo")}{" "}
            <Link
              to={`/crm/orders/${quotation.order.id}`}
              className="ui-link"
              data-testid="quotation-order"
            >
              <bdi dir="ltr">{quotation.order.number}</bdi>
            </Link>
          </Alert>
        )}
        <Card
          title={
            <span className="flex flex-wrap items-center gap-2">
              <CodeBadge group="quotationStatus" code={quotation.status} />
              <ValidityBadge validity={quotation.validity} />
              <span className="text-sm text-fg-muted">
                {t("orders.quotations.revision", { number: quotation.revision })}
              </span>
            </span>
          }
          actions={
            manage && quotation.status === "draft" ? (
              <Button
                variant="secondary"
                onClick={() => setEditing(true)}
                data-testid="quotation-edit"
              >
                <Pencil aria-hidden className="size-4" />
                {t("orders.common.edit")}
              </Button>
            ) : undefined
          }
        >
          <dl className={FACTS_CLASS}>
            <Fact label={t("orders.list.customer")}>
              <CustomerName customer={quotation.customer} />
            </Fact>
            <Fact label={t("orders.list.date")}>
              <TimeText value={quotation.created_at} />
            </Fact>
            <Fact label={t("orders.quotations.validUntil")}>
              <DateText value={quotation.valid_until} />
            </Fact>
            {quotation.sent_at && (
              <Fact label={t("orders.quotations.sentAt")}>
                <TimeText value={quotation.sent_at} />
              </Fact>
            )}
            {quotation.decided_at && (
              <Fact label={t("orders.quotations.decidedAt")}>
                <TimeText value={quotation.decided_at} />
              </Fact>
            )}
            <Fact label={t("orders.form.salesChannel")}>
              {label("salesChannel", quotation.sales_channel)}
            </Fact>
            <Fact label={t("orders.form.responsible")}>
              <PersonName person={quotation.responsible} />
            </Fact>
            {quotation.revises && (
              <Fact label={t("orders.quotations.revises")}>
                <Link to={`/crm/quotations/${quotation.revises.id}`} className="ui-link">
                  <bdi dir="ltr">{quotation.revises.number}</bdi>
                </Link>
              </Fact>
            )}
            {quotation.revised_by && (
              <Fact label={t("orders.quotations.revisedBy")}>
                <Link to={`/crm/quotations/${quotation.revised_by.id}`} className="ui-link">
                  <bdi dir="ltr">{quotation.revised_by.number}</bdi>
                </Link>
              </Fact>
            )}
            {quotation.decision_reason && (
              <Fact label={t("orders.common.reason")} wide>
                {quotation.decision_reason}
              </Fact>
            )}
            {quotation.notes && (
              <Fact label={t("orders.form.notes")} wide>
                <span className="whitespace-pre-wrap">{quotation.notes}</span>
              </Fact>
            )}
          </dl>
          {manage && (transitions.length > 0 || canConvert || canRevise || canReserve) && (
            <ActionBar testId="quotation-actions">
              {/* Primary first (convert, else the first forward step), destructive last. */}
              {showConvert && (
                <Button onClick={() => setConverting(true)} data-testid="quotation-convert">
                  {t("orders.quotations.convert")}
                </Button>
              )}
              {forward.map((next, index) => (
                <Button
                  key={next}
                  variant={index === 0 && !showConvert ? "primary" : "secondary"}
                  disabled={transition.isPending}
                  onClick={() => ask(next)}
                  data-testid={`quotation-${next}`}
                >
                  {t(`orders.quotations.action.${next}`)}
                </Button>
              ))}
              {canReserve && (
                <Link
                  to={`/crm/reservations/new?quotation=${quotation.id}&customer=${quotation.customer.id}`}
                  className="ui-btn-secondary"
                  data-testid="quotation-reserve"
                >
                  {t("orders.quotations.createReservation")}
                </Link>
              )}
              {canRevise && (
                <Button
                  variant="secondary"
                  disabled={revise.isPending}
                  onClick={askRevise}
                  data-testid="quotation-revise"
                >
                  {t("orders.quotations.revise")}
                </Button>
              )}
              {destructive.map((next) => (
                <Button
                  key={next}
                  variant="danger"
                  disabled={transition.isPending}
                  onClick={() => ask(next)}
                  data-testid={`quotation-${next}`}
                >
                  {t(`orders.quotations.action.${next}`)}
                </Button>
              ))}
            </ActionBar>
          )}
          <div className="mt-3 space-y-2">
            <ActionError error={transition.error ?? revise.error} />
          </div>
        </Card>
        {converting && (
          <ConvertForm
            onCancel={() => setConverting(false)}
            convert={(input) =>
              convertQuotation(quotation.id, { ...input, expected_version: quotation.version })
            }
          />
        )}
        <Card title={t("orders.lines.title")}>
          <LinesTable lines={quotation.lines} currency={quotation.currency} />
          <div className="mt-4">
            <TotalsBox
              currency={quotation.currency}
              totals={{
                subtotal: quotation.subtotal,
                discount: quotation.discount_total,
                delivery: quotation.delivery_charge,
                total: quotation.total,
              }}
            />
          </div>
        </Card>
      </div>
      {canReassign && (
        <div className="min-w-0 space-y-5">
          <ReassignControl
            kind="quotations"
            id={quotation.id}
            version={quotation.version}
            current={quotation.responsible}
            onDone={() =>
              void queryClient.invalidateQueries({
                queryKey: ["orders", "quotation", quotation.id],
              })
            }
          />
        </div>
      )}
      {dialog}
    </div>
  );
}

/** Delivery details asked when a quotation or reservation becomes an order. */
export function ConvertForm({
  convert,
  onCancel,
}: {
  convert: (input: {
    request_key: string;
    delivery_address: string;
    scheduled_delivery_date: string | null;
  }) => Promise<{ id: string }>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [requestKey] = useState(newRequestKey);
  const [address, setAddress] = useState("");
  const [date, setDate] = useState("");
  const submit = useMutation({
    mutationFn: () =>
      convert({
        request_key: requestKey,
        delivery_address: address.trim(),
        scheduled_delivery_date: date || null,
      }),
    onSuccess: async (order) => {
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
      await navigate(`/crm/orders/${order.id}`);
    },
  });
  return (
    <Card title={t("orders.convert.title")}>
      <div className="space-y-4" data-testid="convert-form">
        <p className="ui-hint">{t("orders.convert.note")}</p>
        <div className="grid gap-3 md:grid-cols-3">
          <div className="md:col-span-2">
            <TextArea
              label={t("orders.form.deliveryAddress")}
              value={address}
              onChange={setAddress}
              maxLength={500}
              rows={2}
            />
          </div>
          <Field
            label={t("orders.form.scheduledDelivery")}
            type="date"
            value={date}
            onChange={(event) => setDate(event.target.value)}
          />
        </div>
        <ActionError error={submit.error} />
        <FormActions>
          <Button variant="secondary" onClick={onCancel}>
            {t("common.cancel")}
          </Button>
          <Button
            disabled={submit.isPending}
            onClick={() => submit.mutate()}
            data-testid="convert-save"
          >
            {submit.isPending ? t("common.working") : t("orders.convert.submit")}
          </Button>
        </FormActions>
      </div>
    </Card>
  );
}
