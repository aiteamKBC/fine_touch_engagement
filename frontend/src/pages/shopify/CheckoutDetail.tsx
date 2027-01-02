/**
 * One abandoned checkout, opened in the application-wide record drawer from the unified
 * abandoned-checkout workspace (owner prompt "Unified Abandoned Checkouts", 2027-01-01). Opening it
 * reads only: nothing is created, assigned or changed. It shows the checkout's reference, date,
 * source, customer and contact details, products with their original prices, value, status and
 * follow-up; authorised staff can open the linked customer, add an internal note to that customer
 * (existing customer notes), and create, review or reassign the checkout's follow-up (existing
 * follow-up assignment, audited). The imported checkout itself is never changed and is never a
 * sale; nobody is contacted from here.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus, UserRoundCheck } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Badge, Button, Card, Spinner, fieldErrors } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { AccessError } from "../../features/crm/access";
import { useChannel } from "../../features/crm/channel";
import { DateText, Ltr, Money, Num, PERM, useCan } from "../../features/crm/components";
import { RecordLink } from "../../features/crm/drill";
import { listOperationsAgents } from "../../features/operations/api";
import { Fact, FACTS_CLASS, FormActions } from "../../features/orders/components";
import {
  type CheckoutDetail,
  type CheckoutFollowUpState,
  createCheckoutFollowUp,
  useCheckoutDetail,
  useShopifyInvalidate,
} from "../../features/shopify/api";
import {
  CheckoutStateBadge,
  ShopifyErrorAlert,
  useStoreName,
} from "../../features/shopify/components";
import { ApiError } from "../../lib/http";
import { businessNowInput, formatDateTime, fromBusinessInput } from "../../lib/format";
import { CustomerNotes } from "../crm/CustomerManagement";

const REASON_MAX_LENGTH = 500;
const ASSIGNMENT_CONFLICTS = ["follow_up_exists", "owner_not_eligible"];
/** The only source that provides abandoned checkouts today (apps.shopify.selectors). */
const CHECKOUT_SOURCE = "shopify";

export function CheckoutDetailView({ checkoutKey }: { checkoutKey: string }) {
  const { t } = useTranslation();
  const query = useCheckoutDetail(checkoutKey);
  const data = query.data;
  return (
    <div className="space-y-4" data-testid="checkout-detail">
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {data && (
        <>
          <CheckoutFacts data={data} />
          <CheckoutCustomer data={data} />
          <CheckoutLines data={data} />
          <CheckoutFollowUpCard data={data} />
          <CheckoutNotes data={data} />
          <p className="ui-hint">{t("shopify.checkouts.detail.notASale")}</p>
        </>
      )}
    </div>
  );
}

function CheckoutFacts({ data }: { data: CheckoutDetail }) {
  const { t } = useTranslation();
  const storeName = useStoreName();
  const { channelName } = useChannel();
  return (
    <Card
      title={
        <span className="flex flex-wrap items-center gap-2">
          <Ltr>{data.reference || data.key}</Ltr>
          <CheckoutStateBadge state={data.state} />
          {data.follow_up && <Badge tone="sky">{t("shopify.checkouts.followedUp")}</Badge>}
        </span>
      }
    >
      <dl className={FACTS_CLASS} data-testid="checkout-facts">
        <Fact label={t("shopify.checkouts.detail.reference")}>
          <Ltr>{data.reference || "—"}</Ltr>
        </Fact>
        <Fact label={t("crm.columns.date")}>
          <DateText value={data.created_at} />
        </Fact>
        <Fact label={t("shopify.checkouts.detail.source")}>{channelName(CHECKOUT_SOURCE)}</Fact>
        <Fact label={t("shopify.checkouts.store")}>
          {storeName({
            store_ref: data.store_ref,
            name_ar: data.store_name_ar,
            name_en: data.store_name_en,
          })}
        </Fact>
        <Fact label={t("crm.columns.status")}>
          <CheckoutStateBadge state={data.state} />
        </Fact>
        {data.completed_at && (
          <Fact label={t("shopify.checkouts.detail.completedAt")}>
            <DateText value={data.completed_at} />
          </Fact>
        )}
        <Fact label={t("shopify.checkouts.value")}>
          <span data-testid="checkout-total">
            <Money value={data.total_price} currency={data.currency} />
          </span>
        </Fact>
      </dl>
    </Card>
  );
}

function CheckoutCustomer({ data }: { data: CheckoutDetail }) {
  const { t } = useTranslation();
  const can = useCan();
  const name = data.customer_name || data.contact_name;
  return (
    <Card title={t("shopify.checkouts.detail.customerTitle")}>
      <dl className={FACTS_CLASS} data-testid="checkout-customer">
        <Fact label={t("shopify.checkouts.contact")}>
          {data.customer_id && can(PERM.customers) ? (
            <RecordLink
              to={{ kind: "customer", id: data.customer_id }}
              testId="checkout-customer-link"
            >
              {name || t("crm.customers.unnamed")}
            </RecordLink>
          ) : (
            name || "—"
          )}
        </Fact>
        <Fact label={t("shopify.checkouts.detail.phone")}>
          {data.contact_phone ? <Ltr>{data.contact_phone}</Ltr> : "—"}
        </Fact>
        <Fact label={t("shopify.checkouts.detail.email")}>
          {data.contact_email ? <Ltr>{data.contact_email}</Ltr> : "—"}
        </Fact>
      </dl>
      {!data.customer_id && (
        <p className="ui-hint mt-3" data-testid="checkout-not-linked">
          {t("shopify.checkouts.detail.notLinked")}
        </p>
      )}
      {data.redacted_at && <p className="ui-hint mt-2">{t("shopify.checkouts.detail.redacted")}</p>}
    </Card>
  );
}

function CheckoutLines({ data }: { data: CheckoutDetail }) {
  const { t } = useTranslation();
  return (
    <Card title={t("shopify.checkouts.items")}>
      {data.lines.length === 0 ? (
        <p className="ui-hint">{t("shopify.checkouts.detail.noItems")}</p>
      ) : (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="checkout-lines">
            <thead>
              <tr>
                <th>{t("shopify.checkouts.detail.product")}</th>
                <th className="text-end">{t("shopify.checkouts.detail.quantity")}</th>
                <th className="text-end">{t("shopify.checkouts.detail.price")}</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((line, index) => (
                <tr key={`${line.title ?? ""}-${index}`}>
                  <td className="break-words">{line.title || "—"}</td>
                  <td className="text-end">
                    <Num value={line.quantity} />
                  </td>
                  <td className="text-end">
                    <Money value={line.price} currency={data.currency} />
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={2}>{t("shopify.checkouts.detail.total")}</th>
                <th className="text-end">
                  <Money value={data.total_price} currency={data.currency} />
                </th>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </Card>
  );
}

function CheckoutFollowUpCard({ data }: { data: CheckoutDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const [editing, setEditing] = useState(false);
  const followUp = data.follow_up;
  const canCreate = data.can_follow_up && data.state === "abandoned" && !followUp;
  const canReassign =
    data.can_follow_up && data.state === "abandoned" && followUp?.status === "open";
  return (
    <Card title={t("shopify.checkouts.detail.followUpTitle")}>
      <div className="space-y-3 text-sm" data-testid="checkout-follow-up">
        {followUp ? (
          <dl className={FACTS_CLASS}>
            <Fact label={t("shopify.checkouts.owner")}>
              <span data-testid="checkout-follow-up-owner">{followUp.owner.full_name}</span>
            </Fact>
            <Fact label={t("shopify.checkouts.detail.followUpDue")}>
              {followUp.follow_up_done_at ? (
                <Badge tone="green">{t("crm.quoteAssignment.followUpDone")}</Badge>
              ) : followUp.follow_up_due_at ? (
                formatDateTime(followUp.follow_up_due_at, lang)
              ) : (
                <span className="text-fg-muted">{t("crm.quoteAssignment.noFollowUp")}</span>
              )}
            </Fact>
            <Fact label={t("crm.columns.status")}>
              {t(`crm.opportunityStatus.${followUp.status}`, { defaultValue: followUp.status })}
            </Fact>
            <Fact label={t("shopify.checkouts.detail.opportunity")}>
              <RecordLink
                to={{ kind: "opportunity", id: followUp.opportunity_id }}
                testId="checkout-opportunity-link"
              >
                {t("shopify.checkouts.detail.openOpportunity")}
              </RecordLink>
            </Fact>
          </dl>
        ) : (
          <p className="ui-hint" data-testid="checkout-no-follow-up">
            {t("shopify.checkouts.detail.noFollowUp")}
          </p>
        )}
        {!editing && (canCreate || canReassign) && (
          <Button
            variant="secondary"
            onClick={() => setEditing(true)}
            data-testid="checkout-follow-up-start"
          >
            {followUp ? (
              <UserRoundCheck aria-hidden className="size-4" />
            ) : (
              <UserPlus aria-hidden className="size-4" />
            )}
            {followUp ? t("crm.quoteAssignment.reassign") : t("shopify.checkouts.createFollowUp")}
          </Button>
        )}
        {editing && (
          <FollowUpForm
            checkoutKey={data.key}
            followUp={followUp}
            onClose={() => setEditing(false)}
          />
        )}
        {data.can_follow_up && !followUp && (
          <p className="ui-hint">{t("shopify.checkouts.manualHint")}</p>
        )}
      </div>
    </Card>
  );
}

function defaultDue(): string {
  return businessNowInput(new Date(Date.now() + 60 * 60 * 1000));
}

/**
 * Create (no follow-up yet) or reassign the checkout's follow-up: an employee who handles calls
 * and a follow-up time in Cairo time. Reassignment carries the employee the screen showed, so a
 * follow-up moved meanwhile is refused, not overwritten.
 */
function FollowUpForm({
  checkoutKey,
  followUp,
  onClose,
}: {
  checkoutKey: string;
  followUp: CheckoutFollowUpState | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const invalidate = useShopifyInvalidate();
  const agents = useQuery({ queryKey: ["operations", "agents"], queryFn: listOperationsAgents });
  const [ownerId, setOwnerId] = useState("");
  const [due, setDue] = useState(defaultDue);
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () =>
      createCheckoutFollowUp(checkoutKey, {
        owner_id: ownerId,
        due_at: fromBusinessInput(due) ?? due,
        expected_owner_id: followUp?.owner.id ?? null,
        reason: reason.trim(),
      }),
    onSuccess: onClose,
    // Success, or a refusal because someone else changed it: show the current state either way.
    onSettled: () =>
      Promise.all([
        invalidate(),
        queryClient.invalidateQueries({ queryKey: ["crm", "opportunity"] }),
      ]),
  });
  useUnsavedChanges(ownerId !== "" || reason !== "" || save.isPending);
  const ready = ownerId !== "" && fromBusinessInput(due) !== null;
  const others = (agents.data?.agents ?? []).filter((agent) => agent.id !== followUp?.owner.id);
  const errorFor = (name: string) =>
    fieldErrors(save.error, name)?.map((code) =>
      t(`crm.quoteAssignment.errors.${code}`, { defaultValue: code }),
    );
  // Refusals about the chosen employee (not eligible, already following this customer) read as
  // such; other refusals use the usual messages.
  const code = save.error instanceof ApiError ? save.error.code : "";
  const conflict = ASSIGNMENT_CONFLICTS.includes(code)
    ? t(`crm.quoteAssignment.errors.${code}`)
    : null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready && !save.isPending) save.mutate();
  };
  return (
    <form
      className="space-y-3 rounded-card border border-line bg-surface-2/40 p-3"
      onSubmit={submit}
      noValidate
      data-testid="follow-up-form"
    >
      <label className="block space-y-1.5">
        <span className="ui-label">{t("shopify.checkouts.owner")}</span>
        <select
          className="ui-select w-full"
          value={ownerId}
          onChange={(event) => setOwnerId(event.target.value)}
          data-testid="follow-up-owner"
        >
          <option value="">{t("shopify.checkouts.chooseOwner")}</option>
          {others.map((agent) => (
            <option key={agent.id} value={agent.id}>
              {agent.full_name}
            </option>
          ))}
        </select>
        {errorFor("owner_id")?.map((message) => (
          <span key={message} className="block text-xs text-danger">
            {message}
          </span>
        ))}
      </label>
      <label className="block space-y-1.5">
        <span className="ui-label">{t("crm.quoteAssignment.due")}</span>
        <input
          type="datetime-local"
          className="ui-input"
          min={businessNowInput()}
          value={due}
          onChange={(event) => setDue(event.target.value)}
          data-testid="follow-up-due"
        />
        {errorFor("due_at")?.map((message) => (
          <span key={message} className="block text-xs text-danger">
            {message}
          </span>
        ))}
      </label>
      {followUp && (
        <label className="block space-y-1.5">
          <span className="ui-label">{t("supervision.reasonOptional")}</span>
          <input
            className="ui-input w-full"
            maxLength={REASON_MAX_LENGTH}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
      )}
      <p className="ui-hint">{t("shopify.checkouts.followUpHint")}</p>
      {conflict ? (
        <Alert tone="warning">
          <span data-testid="follow-up-conflict">{conflict}</span>
        </Alert>
      ) : (
        <ShopifyErrorAlert error={save.error} />
      )}
      <FormActions>
        <Button variant="secondary" disabled={save.isPending} onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!ready || save.isPending} data-testid="follow-up-save">
          {save.isPending
            ? t("common.working")
            : followUp
              ? t("shopify.checkouts.detail.confirmReassign")
              : t("shopify.checkouts.createFollowUp")}
        </Button>
      </FormActions>
    </form>
  );
}

/**
 * Internal notes belong to the customer (existing customer notes, audited); a checkout that is
 * not linked to a customer has no notes of its own.
 */
function CheckoutNotes({ data }: { data: CheckoutDetail }) {
  const { t } = useTranslation();
  const can = useCan();
  if (!data.customer_id || !can(PERM.customers)) {
    return null;
  }
  return (
    <Card title={t("shopify.checkouts.detail.notesTitle")}>
      <p className="ui-hint mb-3">{t("shopify.checkouts.detail.notesHint")}</p>
      <CustomerNotes customerId={data.customer_id} canAdd={can(PERM.manageCustomers)} />
    </Card>
  );
}
