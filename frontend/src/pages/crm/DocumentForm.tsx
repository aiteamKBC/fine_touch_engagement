/**
 * New and edit form of a quotation, reservation or order. One request key per form opening (a
 * repeated submit creates one record); an edit sends the version it was loaded with, so a record
 * changed by someone else in the meantime is reported instead of overwritten. The totals shown
 * while typing are an estimate: the server prices the lines and computes the totals.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Field, fieldErrors } from "../../components/ui";
import { createCustomer, fetchCustomer, type NewCustomer } from "../../features/crm/api";
import { useCan, PERM } from "../../features/crm/components";
import { RecordLink } from "../../features/crm/drill";
import {
  createOrder,
  createQuotation,
  createReservation,
  newRequestKey,
  type OrderDetail,
  type QuotationDetail,
  updateOrder,
  updateQuotation,
  useStaff,
  useVocabulary,
} from "../../features/orders/api";
import {
  ActionError,
  CustomerPicker,
  draftsFromLines,
  FormActions,
  type LineDraft,
  LinesEditor,
  linesToInput,
  type PickedCustomer,
  previewTotals,
  SelectField,
  StaffSelect,
  TextArea,
  TotalsBox,
  useCustomerName,
  useDeskPermissions,
  useOptions,
} from "../../features/orders/components";
import { businessNowInput, fromBusinessInput } from "../../lib/format";
import { validateNewCustomer } from "./CustomersPages";

export type DocumentFormKind = "order" | "quotation" | "reservation";

const RESERVATION_START = ["inquiry", "requested", "confirmed"];
const MAX_HOLD_DAYS = 90;

function plusDaysInput(days: number): string {
  return businessNowInput(new Date(Date.now() + days * 86_400_000));
}

/** Inline new customer (same checks and request as the Customers page). */
function NewCustomerInline({
  onCreated,
  onCancel,
}: {
  onCreated: (customer: PickedCustomer) => void;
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
  const problems = attempted ? validateNewCustomer(form) : {};
  const create = useMutation({
    mutationFn: () => createCustomer({ ...form, idempotency_key: idempotencyKey }),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: ["crm", "customers"] });
      onCreated({
        id: result.customer_id,
        name: form.full_name.trim() || form.organization_name.trim(),
      });
    },
  });
  const set = (patch: Partial<typeof form>) => setForm((current) => ({ ...current, ...patch }));
  const errorsFor = (name: keyof typeof problems) => {
    const local = problems[name];
    if (local) return [t(`crm.customers.validation.${local}`)];
    return fieldErrors(create.error, name)?.map((code) =>
      t(`errors.${code}`, { defaultValue: code }),
    );
  };
  return (
    <div
      className="space-y-3 rounded-card border border-line bg-surface-2/40 p-4"
      data-testid="inline-customer"
    >
      <p className="ui-label">{t("crm.customers.new")}</p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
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
      <ActionError error={create.error} />
      <FormActions>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button
          disabled={create.isPending}
          onClick={() => {
            setAttempted(true);
            if (Object.keys(validateNewCustomer(form)).length === 0) create.mutate();
          }}
          data-testid="inline-customer-save"
        >
          {create.isPending ? t("common.working") : t("orders.form.saveCustomer")}
        </Button>
      </FormActions>
    </div>
  );
}

type Existing = OrderDetail | QuotationDetail;

/** What a new document may start with (links from a customer, opportunity, quotation or a
 * website quote request). Nothing here is written anywhere until the employee saves. */
export interface DocumentPrefill {
  customerId?: string | null;
  /** Name already known from the source record (shown until the profile answers). */
  customerName?: string | null;
  opportunityId?: string | null;
  /** Reservation made from a quotation (sent as `quotation_id`). */
  quotationId?: string | null;
  lines?: LineDraft[];
  notes?: string;
  salesChannel?: string;
  /** Where the form's starting values came from, shown above the form. */
  sourceNote?: string;
}

/** The customer's default address as one text block (empty when none is recorded). */
function addressText(
  addresses: {
    recipient_name: string;
    street_line1: string;
    street_line2: string;
    district: string;
    city: string;
    region: string;
    is_default: boolean;
  }[],
): string {
  const chosen =
    addresses.find((a) => a.is_default) ?? (addresses.length === 1 ? addresses[0] : null);
  if (!chosen) return "";
  return [
    chosen.recipient_name,
    [chosen.street_line1, chosen.street_line2].filter(Boolean).join(", "),
    [chosen.district, chosen.city, chosen.region].filter(Boolean).join(", "),
  ]
    .filter((part) => part.trim())
    .join("\n");
}

export function DocumentForm({
  kind,
  existing,
  prefill,
  onSaved,
  onCancel,
}: {
  kind: DocumentFormKind;
  /** Edit an existing order or quotation (new document when absent). */
  existing?: Existing;
  prefill?: DocumentPrefill;
  onSaved: (id: string) => void;
  onCancel?: () => void;
}) {
  const { t } = useTranslation();
  const can = useCan();
  const queryClient = useQueryClient();
  const vocabulary = useVocabulary();
  const perms = useDeskPermissions();
  const staff = useStaff(perms.supervise_work);
  const options = useOptions();
  const editing = Boolean(existing);
  const [requestKey] = useState(newRequestKey);
  const prefilledName = useCustomerName(existing ? null : (prefill?.customerId ?? null));
  const [picked, setPicked] = useState<PickedCustomer | null>(null);
  const [creatingCustomer, setCreatingCustomer] = useState(false);
  const knownName = prefilledName ?? prefill?.customerName ?? null;
  const customer: PickedCustomer | null =
    picked ??
    (!existing && prefill?.customerId && knownName
      ? { id: prefill.customerId, name: knownName }
      : null);
  const [customerCleared, setCustomerCleared] = useState(false);
  const effectiveCustomer = customerCleared ? picked : customer;

  const [channel, setChannel] = useState(
    existing?.sales_channel ?? prefill?.salesChannel ?? "phone",
  );
  const [responsible, setResponsible] = useState("");
  const [lines, setLines] = useState<LineDraft[]>(
    existing ? draftsFromLines(existing.lines) : (prefill?.lines ?? []),
  );
  const [discount, setDiscount] = useState(() => {
    if (!existing) return "";
    const lineDiscounts = existing.lines.reduce((sum, l) => sum + (l.discount_amount ?? 0), 0);
    const documentDiscount = (existing.discount_total ?? 0) - lineDiscounts;
    return documentDiscount > 0 ? String(Math.round(documentDiscount * 100) / 100) : "";
  });
  const [delivery, setDelivery] = useState(
    existing?.delivery_charge ? String(existing.delivery_charge) : "",
  );
  const [notes, setNotes] = useState(existing?.notes ?? prefill?.notes ?? "");
  const order = existing && "delivery_address" in existing ? existing : null;
  const [address, setAddress] = useState(order?.delivery_address ?? "");
  const [addressTouched, setAddressTouched] = useState(editing);
  // A new order starts with the chosen customer's default address (same profile request as the
  // customer name); the employee may change it, and an edit never replaces a saved address.
  const profile = useQuery({
    queryKey: ["crm", "customer", effectiveCustomer?.id ?? null, "profile", "all"],
    queryFn: () => fetchCustomer(effectiveCustomer?.id ?? ""),
    enabled: kind === "order" && !editing && Boolean(effectiveCustomer),
  });
  const defaultAddress =
    kind === "order" && !addressTouched && effectiveCustomer && profile.data
      ? addressText(profile.data.addresses)
      : "";
  const shownAddress = addressTouched ? address : defaultAddress;
  const [deliveryDate, setDeliveryDate] = useState(order?.scheduled_delivery_date ?? "");
  const quotation = existing && "valid_until" in existing ? existing : null;
  const [validUntil, setValidUntil] = useState(quotation?.valid_until ?? "");
  const [resStatus, setResStatus] = useState("inquiry");
  const [reservedUntil, setReservedUntil] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const currency = vocabulary.data?.currency ?? "EGP";
  const showMoneyExtras = kind !== "reservation";
  const totals = previewTotals(lines, discount, showMoneyExtras ? delivery : "");

  const save = useMutation({
    mutationFn: async () => {
      const priced = {
        lines: linesToInput(lines),
        discount_amount: showMoneyExtras && discount.trim() ? discount.trim() : null,
        delivery_charge: showMoneyExtras && delivery.trim() ? delivery.trim() : null,
        notes: notes.trim(),
        sales_channel: channel,
      };
      if (existing) {
        const base = { ...priced, expected_version: existing.version };
        const result =
          kind === "order"
            ? await updateOrder(existing.id, {
                ...base,
                delivery_address: address.trim(),
                scheduled_delivery_date: deliveryDate || null,
              })
            : await updateQuotation(existing.id, { ...base, valid_until: validUntil || null });
        return result.id;
      }
      const create = {
        ...priced,
        request_key: requestKey,
        customer_id: effectiveCustomer?.id ?? "",
        opportunity_id: prefill?.opportunityId || null,
        responsible_id: perms.supervise_work && responsible ? responsible : null,
      };
      if (kind === "order") {
        return (
          await createOrder({
            ...create,
            delivery_address: shownAddress.trim(),
            scheduled_delivery_date: deliveryDate || null,
          })
        ).id;
      }
      if (kind === "quotation") {
        return (await createQuotation({ ...create, valid_until: validUntil || null })).id;
      }
      return (
        await createReservation({
          ...create,
          ...(prefill?.quotationId ? { quotation_id: prefill.quotationId } : {}),
          status: resStatus,
          reserved_until: reservedUntil ? fromBusinessInput(reservedUntil) : null,
        })
      ).id;
    },
    onSuccess: async (id) => {
      await queryClient.invalidateQueries({ queryKey: ["orders"] });
      onSaved(id);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!editing && !effectiveCustomer) return setProblem(t("orders.form.customerRequired"));
    if (lines.length === 0) return setProblem(t("orders.form.linesRequired"));
    if (kind === "reservation" && resStatus === "confirmed" && !reservedUntil)
      return setProblem(t("orders.form.reservedUntilRequired"));
    setProblem(null);
    save.mutate();
  };

  return (
    <Card>
      <form onSubmit={submit} className="space-y-5" noValidate data-testid="document-form">
        {kind === "reservation" && (
          <Alert tone="info">{t("orders.reservations.noStockNote")}</Alert>
        )}
        {!editing && prefill?.sourceNote && (
          <Alert tone="info">
            <span data-testid="document-source">{prefill.sourceNote}</span>
          </Alert>
        )}
        {!editing && prefill?.opportunityId && (
          <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="linked-opportunity">
            <span className="ui-label">{t("orders.form.linkedOpportunity")}</span>
            <RecordLink to={{ kind: "opportunity", id: prefill.opportunityId }}>
              {t("orders.form.openOpportunity")}
            </RecordLink>
          </p>
        )}
        {!editing &&
          (creatingCustomer ? (
            <NewCustomerInline
              onCreated={(created) => {
                setPicked(created);
                setCustomerCleared(true);
                setCreatingCustomer(false);
              }}
              onCancel={() => setCreatingCustomer(false)}
            />
          ) : (
            <CustomerPicker
              value={effectiveCustomer}
              onChange={(next) => {
                setPicked(next);
                setCustomerCleared(true);
              }}
              onCreateNew={can(PERM.manageCustomers) ? () => setCreatingCustomer(true) : undefined}
            />
          ))}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <SelectField
            label={t("orders.form.salesChannel")}
            value={channel}
            onChange={setChannel}
            options={options("salesChannel", vocabulary.data?.sales_channels ?? [channel])}
            testId="sales-channel"
          />
          {!editing && perms.supervise_work && (
            <StaffSelect
              label={t("orders.form.responsible")}
              people={staff.data?.sales ?? []}
              value={responsible}
              onChange={setResponsible}
              empty={t("orders.form.responsibleSelf")}
              testId="responsible"
            />
          )}
          {kind === "quotation" && (
            <Field
              label={t("orders.quotations.validUntil")}
              type="date"
              value={validUntil}
              onChange={(event) => setValidUntil(event.target.value)}
              hint={t("orders.quotations.validityHint")}
              error={fieldErrors(save.error, "valid_until")?.map((c) =>
                t(`errors.${c}`, { defaultValue: t("errors.invalid_value") }),
              )}
            />
          )}
          {kind === "reservation" && !editing && (
            <>
              <SelectField
                label={t("orders.reservations.initialStatus")}
                value={resStatus}
                onChange={setResStatus}
                options={options("reservationStatus", RESERVATION_START)}
                testId="reservation-status"
              />
              <Field
                label={t("orders.reservations.reservedUntil")}
                type="datetime-local"
                value={reservedUntil}
                min={businessNowInput()}
                max={plusDaysInput(MAX_HOLD_DAYS)}
                required={resStatus === "confirmed"}
                hint={t("orders.reservations.reservedUntilHint")}
                onChange={(event) => setReservedUntil(event.target.value)}
                data-testid="reserved-until"
              />
            </>
          )}
        </div>

        <div className="border-t border-line pt-5">
          <LinesEditor
            lines={lines}
            onChange={setLines}
            canOverride={perms.override_price}
            canDiscount={perms.apply_discount}
            currency={currency}
            error={save.error}
          />
        </div>

        {/* Delivery and notes beside the amounts on desktops; one column on phones. */}
        <div className="grid gap-5 border-t border-line pt-5 lg:grid-cols-5">
          <div className="space-y-3 lg:col-span-3">
            {kind === "order" && (
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="space-y-1 sm:col-span-2">
                  <TextArea
                    label={t("orders.form.deliveryAddress")}
                    value={shownAddress}
                    onChange={(next) => {
                      setAddressTouched(true);
                      setAddress(next);
                    }}
                    maxLength={500}
                    rows={2}
                    testId="delivery-address"
                  />
                  {!addressTouched && defaultAddress && (
                    <p className="ui-hint" data-testid="address-from-customer">
                      {t("orders.form.addressFromCustomer")}
                    </p>
                  )}
                </div>
                <Field
                  label={t("orders.form.scheduledDelivery")}
                  type="date"
                  value={deliveryDate ?? ""}
                  onChange={(event) => setDeliveryDate(event.target.value)}
                />
              </div>
            )}
            <TextArea label={t("orders.form.notes")} value={notes} onChange={setNotes} rows={2} />
          </div>
          <div className="space-y-3 lg:col-span-2">
            {showMoneyExtras && (
              <div className="grid grid-cols-2 gap-3">
                {perms.apply_discount && (
                  <Field
                    label={t("orders.form.documentDiscount")}
                    type="number"
                    min={0}
                    step="0.01"
                    dir="ltr"
                    value={discount}
                    onChange={(event) => setDiscount(event.target.value)}
                    data-testid="document-discount"
                  />
                )}
                <Field
                  label={t("orders.form.deliveryCharge")}
                  type="number"
                  min={0}
                  step="0.01"
                  dir="ltr"
                  value={delivery}
                  onChange={(event) => setDelivery(event.target.value)}
                  data-testid="delivery-charge"
                />
              </div>
            )}
            <div className="rounded-card bg-surface-2/50 p-3">
              <TotalsBox
                totals={totals}
                currency={currency}
                estimate
                showDelivery={showMoneyExtras}
              />
            </div>
          </div>
        </div>

        {problem && <Alert>{problem}</Alert>}
        <ActionError error={save.error} />
        <div className="border-t border-line pt-4">
          <FormActions>
            {onCancel && (
              <Button variant="secondary" onClick={onCancel}>
                {t("common.cancel")}
              </Button>
            )}
            <Button type="submit" disabled={save.isPending} data-testid="document-save">
              {save.isPending
                ? t("common.working")
                : editing
                  ? t("orders.form.saveChanges")
                  : t(`orders.form.create.${kind}`)}
            </Button>
          </FormActions>
        </div>
      </form>
    </Card>
  );
}
