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
  Item,
  Money,
  Pagination,
  SearchBox,
  SelectFilter,
} from "../../features/crm/components";
import {
  convertReservation,
  fetchReservation,
  fetchReservations,
  type ReservationDetail,
  transitionReservation,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionError,
  CodeBadge,
  CustomerName,
  LinesTable,
  PersonName,
  TimeText,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { businessNowInput, fromBusinessInput } from "../../lib/format";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { BackLink } from "./CustomersPages";
import { DocumentForm } from "./DocumentForm";
import { ConvertForm } from "./QuotationsPages";
import { ReassignControl } from "./SalesDeskShared";

const PAGE_SIZE = 25;
const MAX_HOLD_MS = 90 * 86_400_000;

export function ReservationsPage() {
  const { t } = useTranslation();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const options = useOptions();
  const { values, update } = useUrlState({ status: "", mine: "", q: "", page: "1" });
  const page = pageFrom(values.page);
  const query = useQuery({
    queryKey: ["orders", "reservations", values],
    queryFn: () =>
      fetchReservations({
        status: values.status,
        mine: values.mine === "1",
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
            options={[
              ["", t("common.all")],
              ...options("reservationStatus", vocabulary.data?.reservation_statuses ?? []),
            ]}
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
                    <th>{t("orders.list.number")}</th>
                    <th>{t("orders.list.date")}</th>
                    <th>{t("orders.list.customer")}</th>
                    <th>{t("orders.list.status")}</th>
                    <th>{t("orders.reservations.reservedUntil")}</th>
                    <th>{t("orders.list.responsible")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <Link
                          to={`/crm/reservations/${row.id}`}
                          className="ui-link"
                          data-testid="reservation-open"
                        >
                          <bdi dir="ltr">{row.number}</bdi>
                        </Link>
                      </td>
                      <td>
                        <DateText value={row.created_at} />
                      </td>
                      <td>
                        <CustomerName customer={row.customer} />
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
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("orders.reservations.new")}
        description={t("orders.reservations.newSubtitle")}
        actions={<BackLink to="/crm/reservations" label={t("orders.nav.reservations")} />}
      />
      <DocumentForm
        kind="reservation"
        prefill={{ customerId: params.get("customer"), opportunityId: params.get("opportunity") }}
        onSaved={(id) => void navigate(`/crm/reservations/${id}`, { replace: true })}
      />
    </div>
  );
}

export function ReservationDetailPage() {
  const { reservationId = "" } = useParams();
  const { t } = useTranslation();
  const query = useQuery({
    queryKey: ["orders", "reservation", reservationId],
    queryFn: () => fetchReservation(reservationId),
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={
          query.data
            ? t("orders.reservations.title", { number: query.data.number })
            : t("orders.reservations.details")
        }
        actions={<BackLink to="/crm/reservations" label={t("orders.nav.reservations")} />}
      />
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && <ReservationView reservation={query.data} />}
    </div>
  );
}

function ReservationView({ reservation }: { reservation: ReservationDetail }) {
  const { t } = useTranslation();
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
    },
  });
  const ask = (next: string) => {
    if (next === "confirmed") return setConfirming(true);
    void confirm({
      title: label("reservationStatus", next),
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
  return (
    <div className="grid gap-6 xl:grid-cols-3" data-testid="reservation-detail">
      <div className="space-y-6 xl:col-span-2">
        <Alert tone="info">{t("orders.reservations.noStockNote")}</Alert>
        {reservation.order && (
          <Alert tone="success">
            {t("orders.reservations.convertedTo")}{" "}
            <Link to={`/crm/orders/${reservation.order.id}`} className="ui-link">
              <bdi dir="ltr">{reservation.order.number}</bdi>
            </Link>
          </Alert>
        )}
        <Card title={<CodeBadge group="reservationStatus" code={reservation.status} />}>
          <dl className="ui-dl">
            <Item label={t("orders.list.customer")}>
              <CustomerName customer={reservation.customer} />
            </Item>
            <Item label={t("orders.form.salesChannel")}>
              {label("salesChannel", reservation.sales_channel)}
            </Item>
            <Item label={t("orders.form.responsible")}>
              <PersonName person={reservation.responsible} />
            </Item>
            <Item label={t("orders.list.date")}>
              <TimeText value={reservation.created_at} />
            </Item>
            <Item label={t("orders.reservations.reservedUntil")}>
              <TimeText value={reservation.reserved_until} />
            </Item>
            <Item label={t("orders.reservations.estimatedTotal")}>
              <Money value={reservation.estimated_total} currency={reservation.currency} />
            </Item>
            {reservation.quotation_id && (
              <Item label={t("orders.reservations.fromQuotation")}>
                <Link to={`/crm/quotations/${reservation.quotation_id}`} className="ui-link">
                  {t("orders.reservations.openQuotation")}
                </Link>
              </Item>
            )}
            {reservation.close_reason && (
              <Item label={t("orders.common.reason")}>{reservation.close_reason}</Item>
            )}
            {reservation.notes && (
              <Item label={t("orders.form.notes")}>
                <span className="whitespace-pre-wrap">{reservation.notes}</span>
              </Item>
            )}
          </dl>
          {manage && (transitions.length > 0 || canConvert) && (
            <div
              className="mt-5 flex flex-wrap gap-2 border-t border-line pt-4"
              data-testid="reservation-actions"
            >
              {transitions.map((next) => (
                <Button
                  key={next}
                  variant={next === "cancelled" ? "danger" : "secondary"}
                  disabled={transition.isPending}
                  onClick={() => ask(next)}
                  data-testid={`reservation-${next}`}
                >
                  {t(`orders.reservations.action.${next}`)}
                </Button>
              ))}
              {canConvert && !converting && (
                <Button onClick={() => setConverting(true)} data-testid="reservation-convert">
                  {t("orders.reservations.convert")}
                </Button>
              )}
            </div>
          )}
          {confirming && (
            <div
              className="mt-4 space-y-3 rounded-card border border-line p-4"
              data-testid="reservation-confirm"
            >
              <Field
                label={t("orders.reservations.reservedUntil")}
                type="datetime-local"
                value={until}
                min={businessNowInput()}
                max={maxUntil}
                hint={t("orders.reservations.reservedUntilHint")}
                onChange={(event) => setUntil(event.target.value)}
              />
              <div className="flex gap-2">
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
                <Button variant="secondary" onClick={() => setConfirming(false)}>
                  {t("common.cancel")}
                </Button>
              </div>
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
      <div className="space-y-6">
        {perms.supervise_work &&
          ["inquiry", "requested", "confirmed"].includes(reservation.status) && (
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
          )}
      </div>
      {dialog}
    </div>
  );
}
