/**
 * Reservations: a customer's request to hold products until a date. No website stock is reserved
 * and no deposit is taken; a confirmed reservation can become an order.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Plus } from "lucide-react";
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
  convertReservation,
  fetchQuotation,
  fetchReservation,
  fetchReservations,
  type ReservationDetail,
  transitionReservation,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionBar,
  ActionError,
  CodeBadge,
  CustomerName,
  draftsFromLines,
  Fact,
  FACTS_CLASS,
  FormActions,
  LinesTable,
  PersonName,
  sortActions,
  TimeText,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { businessNowInput, fromBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import { DocumentForm } from "./DocumentForm";
import { ConvertForm, sanitizeValidity, ValidityFilter } from "./QuotationsPages";
import {
  ResponsibleFilter,
  useCanFilterPeople,
  withCurrentStatus,
} from "../../features/orders/listFilters";
import { ReassignControl, RecordFrame } from "./SalesDeskShared";
import { RecordLink, useInDrawer } from "../../features/crm/drill";

const PAGE_SIZE = 25;
const MAX_HOLD_MS = 90 * 86_400_000;
/** Reservations still open (team workload links use the same list). */
const ACTIVE_RESERVATIONS = "inquiry,requested,confirmed";
/** Transitions whose consequences the confirmation explains. */
const EXPLAINED = ["cancelled", "expired", "requested"];
/** Shown last and in the destructive style (B044 action order). */
const DESTRUCTIVE = ["cancelled"];

export function ReservationsPage() {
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
    queryKey: ["orders", "reservations", values, responsible],
    queryFn: () =>
      fetchReservations({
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
        title={t("orders.nav.reservations")}
        description={t("orders.reservations.subtitle")}
        actions={
          perms.manage_orders && (
            <Link
              to="/crm/reservations/new"
              className="ui-btn-primary"
              data-testid="new-reservation"
            >
              <Plus aria-hidden className="size-4" />
              {t("orders.reservations.new")}
            </Link>
          )
        }
      />
      <Alert tone="info">{t("orders.reservations.noStockNote")}</Alert>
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
                [ACTIVE_RESERVATIONS, t("orders.list.active")],
                ...options("reservationStatus", vocabulary.data?.reservation_statuses ?? []),
              ],
              t("orders.list.selectedStatuses"),
            )}
          />
          <ValidityFilter
            value={values.validity}
            onChange={(validity) => update({ validity, page: "1" })}
          />
          <ResponsibleFilter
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
            <EmptyState icon={CalendarClock}>{t("orders.reservations.empty")}</EmptyState>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="reservations-table">
                <thead>
                  <tr>
                    <th>{t("orders.list.date")}</th>
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.reservations.reservedUntil")}</th>
                    <th>{t("orders.list.responsible")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => (
                    <tr key={row.id}>
                      <td className="whitespace-nowrap">
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <RecordLink
                          to={{ kind: "reservation", id: row.id }}
                          testId="reservation-open"
                        >
                          <bdi dir="ltr">{row.number}</bdi>
                        </RecordLink>
                      </td>
                      <td>
                        <CustomerName customer={row.customer} drill />
                      </td>
                      <td>
                        <CodeBadge group="reservationStatus" code={row.status} />
                      </td>
                      <td>
                        <TimeText value={row.reserved_until} />
                      </td>
                      <td>
                        <PersonName person={row.responsible} />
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

export function ReservationCreatePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const quotationId = params.get("quotation");
  // A reservation made from a quotation starts with its customer, items, notes and opportunity.
  const source = useQuery({
    queryKey: ["orders", "quotation", quotationId],
    queryFn: () => fetchQuotation(quotationId ?? ""),
    enabled: Boolean(quotationId),
  });
  const quotation = source.data;
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.reservations.new")}
        description={t("orders.reservations.newSubtitle")}
        actions={<BackLink to="/crm/reservations" label={t("orders.nav.reservations")} />}
      />
      <AccessError error={source.error} />
      {quotationId && source.isPending ? (
        <Spinner />
      ) : (
        <DocumentForm
          kind="reservation"
          prefill={
            quotation
              ? {
                  customerId: quotation.customer.id,
                  customerName: quotation.customer.display_name || t("crm.customers.unnamed"),
                  opportunityId: quotation.opportunity_id ?? params.get("opportunity"),
                  quotationId: quotation.id,
                  lines: draftsFromLines(quotation.lines),
                  notes: quotation.notes ?? undefined,
                  salesChannel: quotation.sales_channel,
                  sourceNote: t("orders.form.fromQuotation", { number: quotation.number }),
                }
              : { customerId: params.get("customer"), opportunityId: params.get("opportunity") }
          }
          onSaved={(id) => void navigate(`/crm/reservations/${id}`, { replace: true })}
        />
      )}
    </div>
  );
}

export function ReservationDetailPage() {
  const { reservationId = "" } = useParams();
  return <ReservationDetailView reservationId={reservationId} />;
}

/** A reservation with its allowed actions: its own page, or the record drawer. */
export function ReservationDetailView({
  reservationId,
  layout = "page",
}: {
  reservationId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "reservation", reservationId],
    queryFn: () => fetchReservation(reservationId),
  });
  return (
    <RecordFrame
      layout={layout}
      title={
        query.data
          ? t("orders.reservations.title", { number: query.data.number })
          : t("orders.reservations.details")
      }
      back={{ to: "/crm/reservations", label: t("orders.nav.reservations") }}
      query={query}
    >
      {query.data && <ReservationView reservation={query.data} />}
    </RecordFrame>
  );
}

function ReservationView({ reservation }: { reservation: ReservationDetail }) {
  const { t } = useTranslation();
  const inDrawer = useInDrawer();
  const label = useLabel();
  const perms = useDeskPermissions();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [confirming, setConfirming] = useState(false);
  const [converting, setConverting] = useState(false);
  const [maxUntil] = useState(() => businessNowInput(new Date(Date.now() + MAX_HOLD_MS)));
  const [until, setUntil] = useState(() =>
    reservation.reserved_until ? businessNowInput(new Date(reservation.reserved_until)) : "",
  );
  const transition = useMutation({
    mutationFn: (input: { status: string; reason?: string; reserved_until?: string | null }) =>
      transitionReservation(reservation.id, { ...input, expected_version: reservation.version }),
    onSuccess: async (detail) => {
      queryClient.setQueryData(["orders", "reservation", detail.id], detail);
      setConfirming(false);
      await queryClient.invalidateQueries({ queryKey: ["orders", "reservations"] });
      await queryClient.invalidateQueries({ queryKey: ["work"] });
    },
  });
  const ask = (next: string) => {
    if (next === "confirmed") return setConfirming(true);
    void confirm({
      title: t(`orders.reservations.action.${next}`, {
        defaultValue: label("reservationStatus", next),
      }),
      message: EXPLAINED.includes(next) ? t(`orders.reservations.confirm.${next}`) : undefined,
      confirmLabel: t(`orders.reservations.action.${next}`),
      tone: next === "cancelled" ? "danger" : "primary",
      reason:
        next === "cancelled" ? { label: t("orders.common.reason"), required: true } : undefined,
    }).then((answer) => {
      if (answer.confirmed) transition.mutate({ status: next, reason: answer.reason });
    });
  };
  const manage = perms.manage_orders;
  const transitions = reservation.allowed_transitions.filter((s) => s !== "converted");
  const canConvert = manage && reservation.allowed_transitions.includes("converted");
  const showConvert = canConvert && !converting;
  const canReassign =
    perms.supervise_work && ["inquiry", "requested", "confirmed"].includes(reservation.status);
  return (
    <div
      className={canReassign && !inDrawer ? "grid items-start gap-5 xl:grid-cols-3" : "space-y-5"}
      data-testid="reservation-detail"
    >
      <div className={canReassign && !inDrawer ? "min-w-0 space-y-5 xl:col-span-2" : "space-y-5"}>
        <Alert tone="info">{t("orders.reservations.noStockNote")}</Alert>
        {reservation.order && (
          <Alert tone="success">
            {t("orders.reservations.convertedTo")}{" "}
            <RecordLink to={{ kind: "order", id: reservation.order.id }}>
              <bdi dir="ltr">{reservation.order.number}</bdi>
            </RecordLink>
          </Alert>
        )}
        <Card title={<CodeBadge group="reservationStatus" code={reservation.status} />}>
          <dl className={FACTS_CLASS}>
            <Fact label={t("orders.list.customer")}>
              <CustomerName customer={reservation.customer} />
            </Fact>
            <Fact label={t("orders.list.date")}>
              <TimeText value={reservation.created_at} />
            </Fact>
            <Fact label={t("orders.reservations.reservedUntil")}>
              <TimeText value={reservation.reserved_until} />
            </Fact>
            <Fact label={t("orders.reservations.estimatedTotal")}>
              <Money value={reservation.estimated_total} currency={reservation.currency} />
            </Fact>
            <Fact label={t("orders.form.salesChannel")}>
              {label("salesChannel", reservation.sales_channel)}
            </Fact>
            <Fact label={t("orders.form.responsible")}>
              <PersonName person={reservation.responsible} />
            </Fact>
            {reservation.quotation_id && (
              <Fact label={t("orders.reservations.fromQuotation")}>
                <RecordLink to={{ kind: "quotation", id: reservation.quotation_id }}>
                  {t("orders.reservations.openQuotation")}
                </RecordLink>
              </Fact>
            )}
            {reservation.close_reason && (
              <Fact label={t("orders.common.reason")} wide>
                {reservation.close_reason}
              </Fact>
            )}
            {reservation.notes && (
              <Fact label={t("orders.form.notes")} wide>
                <span className="whitespace-pre-wrap">{reservation.notes}</span>
              </Fact>
            )}
          </dl>
          {manage && (transitions.length > 0 || canConvert) && (
            <ActionBar testId="reservation-actions">
              {/* Primary first (convert, else the first forward step), cancel last. */}
              {showConvert && (
                <Button onClick={() => setConverting(true)} data-testid="reservation-convert">
                  {t("orders.reservations.convert")}
                </Button>
              )}
              {sortActions(transitions, DESTRUCTIVE).map((next, index) => (
                <Button
                  key={next}
                  variant={
                    DESTRUCTIVE.includes(next)
                      ? "danger"
                      : index === 0 && !showConvert
                        ? "primary"
                        : "secondary"
                  }
                  disabled={transition.isPending}
                  onClick={() => ask(next)}
                  data-testid={`reservation-${next}`}
                >
                  {t(`orders.reservations.action.${next}`)}
                </Button>
              ))}
            </ActionBar>
          )}
          {confirming && (
            <div
              className="mt-4 space-y-3 rounded-card border border-line bg-surface-2/40 p-4"
              data-testid="reservation-confirm"
            >
              <div className="max-w-sm">
                <Field
                  label={t("orders.reservations.reservedUntil")}
                  type="datetime-local"
                  value={until}
                  min={businessNowInput()}
                  max={maxUntil}
                  hint={t("orders.reservations.reservedUntilHint")}
                  onChange={(event) => setUntil(event.target.value)}
                />
              </div>
              <FormActions>
                <Button variant="secondary" onClick={() => setConfirming(false)}>
                  {t("common.cancel")}
                </Button>
                <Button
                  disabled={!until || transition.isPending}
                  onClick={() =>
                    transition.mutate({
                      status: "confirmed",
                      reserved_until: fromBusinessInput(until),
                    })
                  }
                >
                  {t("orders.reservations.action.confirmed")}
                </Button>
              </FormActions>
            </div>
          )}
          <div className="mt-3">
            <ActionError error={transition.error} />
          </div>
        </Card>
        {converting && (
          <ConvertForm
            onCancel={() => setConverting(false)}
            convert={(input) =>
              convertReservation(reservation.id, {
                ...input,
                expected_version: reservation.version,
              })
            }
          />
        )}
        <Card title={t("orders.lines.title")}>
          <LinesTable lines={reservation.lines} currency={reservation.currency} />
        </Card>
      </div>
      {canReassign && (
        <div className="min-w-0 space-y-5">
          <ReassignControl
            kind="reservations"
            id={reservation.id}
            version={reservation.version}
            current={reservation.responsible}
            onDone={() =>
              void queryClient.invalidateQueries({
                queryKey: ["orders", "reservation", reservation.id],
              })
            }
          />
        </div>
      )}
      {dialog}
    </div>
  );
}
