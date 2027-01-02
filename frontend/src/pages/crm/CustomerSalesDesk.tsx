/**
 * Customer 360: the customer's quotations, reservations, orders and service cases created in the
 * Engagement Center, shortcuts to create them for this customer, and the customer's acquisition
 * source. Only documents the employee may see are listed (the server filters them).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Handshake, Plus } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Button, Card, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import { DateText, Money } from "../../features/crm/components";
import {
  fetchAcquisition,
  fetchCustomerDocuments,
  saveAcquisition,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionError,
  CASE_READERS,
  CodeBadge,
  PersonName,
  SALES_DOCUMENT_READERS,
  SelectField,
  TextArea,
  useDeskPermissions,
  useHasAny,
  useLabel,
  useOptions,
} from "../../features/orders/components";
import { RecordLink } from "../../features/crm/drill";

/** Captures leads and follow-ups (the sales workspace is offered with it). */
const HANDLE_CALLS = "calls.handle_calls";

/** Acquisition codes when the vocabulary is not available to the viewer. */
const ACQUISITION_FALLBACK = [
  "phone",
  "whatsapp",
  "facebook",
  "instagram",
  "showroom",
  "website_assisted",
  "corporate",
  "other",
  "website",
  "referral",
  "returning",
];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold text-fg">{title}</h4>
      {children}
    </div>
  );
}

export function CustomerSalesDesk({ customerId, active }: { customerId: string; active: boolean }) {
  const { t } = useTranslation();
  const perms = useDeskPermissions();
  const hasAny = useHasAny();
  const query = useQuery({
    queryKey: ["orders", "customer-documents", customerId],
    queryFn: () => fetchCustomerDocuments(customerId),
  });
  const data = query.data;
  const create = (path: string, label: string, testId: string) => (
    <Link to={`${path}?customer=${customerId}`} className="ui-btn-secondary" data-testid={testId}>
      <Plus aria-hidden className="size-4" />
      {label}
    </Link>
  );
  return (
    <div className="space-y-6" data-testid="customer-sales-desk">
      {active && (perms.manage_orders || perms.manage_cases || hasAny([HANDLE_CALLS])) && (
        <div className="flex flex-wrap gap-2">
          {(perms.manage_orders || hasAny([HANDLE_CALLS])) && (
            <Link
              to={`/crm/workspace?customer=${customerId}`}
              className="ui-btn-primary"
              data-testid="customer-open-workspace"
            >
              <Handshake aria-hidden className="size-4" />
              {t("salesWorkspace.openForCustomer")}
            </Link>
          )}
          {perms.manage_orders &&
            create("/crm/orders/new", t("orders.orders.new"), "customer-new-order")}
          {perms.manage_orders &&
            create("/crm/quotations/new", t("orders.quotations.new"), "customer-new-quotation")}
          {perms.manage_orders &&
            create(
              "/crm/reservations/new",
              t("orders.reservations.new"),
              "customer-new-reservation",
            )}
          {perms.manage_cases &&
            create("/crm/cases/new", t("orders.cases.new"), "customer-new-case")}
        </div>
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <Card>
          <div className="space-y-6">
            {hasAny(SALES_DOCUMENT_READERS) && (
              <>
                <Section title={t("orders.nav.orders")}>
                  {data.orders.length === 0 ? (
                    <p className="ui-hint">{t("orders.orders.empty")}</p>
                  ) : (
                    <ul className="space-y-1.5 text-sm" data-testid="customer-orders-native">
                      {data.orders.map((row) => (
                        <li key={row.id} className="flex flex-wrap items-center gap-3">
                          <RecordLink to={{ kind: "order", id: row.id }}>
                            <bdi dir="ltr">{row.number}</bdi>
                          </RecordLink>
                          <DateText value={row.created_at} />
                          <CodeBadge group="orderStatus" code={row.status} />
                          <Money value={row.total} currency={row.currency} />
                          {row.balance_due ? (
                            <span className="text-fg-muted">
                              {t("orders.financial.balance_due")}:{" "}
                              <Money value={row.balance_due} currency={row.currency} />
                            </span>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </Section>
                <Section title={t("orders.nav.quotations")}>
                  {data.quotations.length === 0 ? (
                    <p className="ui-hint">{t("orders.quotations.empty")}</p>
                  ) : (
                    <ul className="space-y-1.5 text-sm">
                      {data.quotations.map((row) => (
                        <li key={row.id} className="flex flex-wrap items-center gap-3">
                          <RecordLink to={{ kind: "quotation", id: row.id }}>
                            <bdi dir="ltr">{row.number}</bdi>
                          </RecordLink>
                          <DateText value={row.created_at} />
                          <CodeBadge group="quotationStatus" code={row.status} />
                          <Money value={row.total} currency={row.currency} />
                        </li>
                      ))}
                    </ul>
                  )}
                </Section>
                <Section title={t("orders.nav.reservations")}>
                  {data.reservations.length === 0 ? (
                    <p className="ui-hint">{t("orders.reservations.empty")}</p>
                  ) : (
                    <ul className="space-y-1.5 text-sm">
                      {data.reservations.map((row) => (
                        <li key={row.id} className="flex flex-wrap items-center gap-3">
                          <RecordLink to={{ kind: "reservation", id: row.id }}>
                            <bdi dir="ltr">{row.number}</bdi>
                          </RecordLink>
                          <DateText value={row.created_at} />
                          <CodeBadge group="reservationStatus" code={row.status} />
                        </li>
                      ))}
                    </ul>
                  )}
                </Section>
              </>
            )}
            {hasAny(CASE_READERS) && (
              <Section title={t("orders.nav.cases")}>
                {data.cases.length === 0 ? (
                  <p className="ui-hint">{t("orders.cases.empty")}</p>
                ) : (
                  <ul className="space-y-1.5 text-sm">
                    {data.cases.map((row) => (
                      <li key={row.id} className="flex flex-wrap items-center gap-3">
                        <RecordLink to={{ kind: "case", id: row.id }}>
                          <bdi dir="ltr">{row.number}</bdi>
                        </RecordLink>
                        <span>{row.subject}</span>
                        <CodeBadge group="caseStatus" code={row.status} />
                        <span className="text-fg-muted">
                          <PersonName person={row.owner} />
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

/** How the customer first reached the company (editable with the customer management right). */
export function AcquisitionSource({
  customerId,
  canEdit,
}: {
  customerId: string;
  canEdit: boolean;
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const options = useOptions();
  const hasAny = useHasAny();
  const vocabulary = useVocabulary(hasAny([...SALES_DOCUMENT_READERS, ...CASE_READERS]));
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["orders", "acquisition", customerId],
    queryFn: () => fetchAcquisition(customerId),
  });
  const [editing, setEditing] = useState(false);
  const [channel, setChannel] = useState("");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () =>
      saveAcquisition(customerId, { acquisition_channel: channel, acquisition_note: note.trim() }),
    onSuccess: (result) => {
      queryClient.setQueryData(["orders", "acquisition", customerId], result);
      setEditing(false);
    },
  });
  const data = query.data;
  if (query.isError) return null;
  return (
    <Card
      title={t("orders.acquisition.title")}
      actions={
        canEdit && data && !editing ? (
          <Button
            variant="secondary"
            onClick={() => {
              setChannel(data.acquisition_channel);
              setNote(data.acquisition_note);
              setEditing(true);
            }}
            data-testid="acquisition-edit"
          >
            {t("orders.common.edit")}
          </Button>
        ) : undefined
      }
    >
      {query.isPending && <Spinner />}
      {data && !editing && (
        <dl className="ui-dl" data-testid="acquisition">
          <div>
            <dt>{t("orders.acquisition.channel")}</dt>
            <dd>
              {data.acquisition_channel
                ? label("acquisitionChannel", data.acquisition_channel)
                : t("orders.acquisition.notRecorded")}
            </dd>
          </div>
          {data.acquisition_note && (
            <div>
              <dt>{t("orders.acquisition.note")}</dt>
              <dd className="whitespace-pre-wrap">{data.acquisition_note}</dd>
            </div>
          )}
        </dl>
      )}
      {editing && (
        <div className="space-y-4" data-testid="acquisition-form">
          <SelectField
            label={t("orders.acquisition.channel")}
            value={channel}
            onChange={setChannel}
            empty={t("orders.acquisition.notRecorded")}
            options={options(
              "acquisitionChannel",
              vocabulary.data?.acquisition_channels ?? ACQUISITION_FALLBACK,
            )}
          />
          <TextArea
            label={t("orders.acquisition.note")}
            value={note}
            onChange={setNote}
            maxLength={500}
            rows={2}
          />
          <ActionError error={save.error} />
          <div className="flex gap-2">
            <Button
              disabled={save.isPending}
              onClick={() => save.mutate()}
              data-testid="acquisition-save"
            >
              {t("orders.form.saveChanges")}
            </Button>
            <Button variant="secondary" onClick={() => setEditing(false)}>
              {t("common.cancel")}
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
