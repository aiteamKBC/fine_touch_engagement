/**
 * Abandoned checkouts of the Shopify stores (store managers): filtered by store, state and dates
 * (kept in the address), with paging. Nothing is followed up automatically: a Super Admin who
 * also supervises work may turn one abandoned checkout into a follow-up for an employee they
 * choose. The server decides whether the checkout can still be followed up.
 */
import { useMutation } from "@tanstack/react-query";
import { ShoppingCart, UserPlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { SideDrawer } from "../../components/SideDrawer";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import {
  DateFilter,
  DateText,
  Filters,
  Money,
  Pagination,
  SelectFilter,
  useListState,
} from "../../features/crm/components";
import { useStaff } from "../../features/orders/api";
import { FormActions, StaffSelect } from "../../features/orders/components";
import {
  type AbandonedCheckout,
  CHECKOUT_STATES,
  createCheckoutFollowUp,
  useShopifyCheckouts,
  useShopifyInvalidate,
  useShopifyOverview,
} from "../../features/shopify/api";
import {
  CheckoutStateBadge,
  ShopifyErrorAlert,
  useCheckoutItems,
  useShopifyAccess,
  useShopifyLabel,
  useStoreName,
} from "../../features/shopify/components";

const PAGE_SIZE = 25;

export function AbandonedCheckoutsPage() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const storeName = useStoreName();
  const items = useCheckoutItems();
  const access = useShopifyAccess();
  const overview = useShopifyOverview();
  const { filters, update, page, setPage } = useListState({
    store: "",
    state: "",
    date_from: "",
    date_to: "",
  });
  const checkouts = useShopifyCheckouts({ ...filters, page, page_size: PAGE_SIZE });
  const [following, setFollowing] = useState<AbandonedCheckout | null>(null);
  const [created, setCreated] = useState(false);
  const stores = overview.data?.stores ?? [];
  const data = checkouts.data;
  return (
    <div className="space-y-4" data-testid="shopify-checkouts">
      <PageHeader
        title={t("shopify.checkouts.title")}
        description={t("shopify.checkouts.subtitle")}
      />
      <Card>
        <Filters>
          <SelectFilter
            label={t("shopify.checkouts.store")}
            value={filters.store}
            onChange={(store) => update({ store })}
            options={[
              ["", t("shopify.checkouts.allStores")],
              ...stores.map((store): [string, string] => [store.ref, storeName(store)]),
            ]}
          />
          <SelectFilter
            label={t("crm.columns.status")}
            value={filters.state}
            onChange={(state) => update({ state })}
            options={[
              ["", t("common.all")],
              ...CHECKOUT_STATES.map((code): [string, string] => [
                code,
                label("checkoutState", code),
              ]),
            ]}
          />
          <DateFilter
            label={t("crm.filters.from")}
            value={filters.date_from}
            onChange={(date_from) => update({ date_from })}
          />
          <DateFilter
            label={t("crm.filters.to")}
            value={filters.date_to}
            onChange={(date_to) => update({ date_to })}
          />
        </Filters>
        <p className="ui-hint mb-3">{t("shopify.checkouts.manualHint")}</p>
        {created && (
          <div className="mb-3">
            <Alert tone="success">
              <span data-testid="follow-up-created">{t("shopify.checkouts.followUpCreated")}</span>
            </Alert>
          </div>
        )}
        <ErrorAlert error={checkouts.error} />
        {checkouts.isPending && <Spinner />}
        {data && data.results.length === 0 && (
          <EmptyState icon={ShoppingCart}>{t("shopify.checkouts.empty")}</EmptyState>
        )}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="checkouts-table">
              <thead>
                <tr>
                  <th>{t("crm.columns.date")}</th>
                  <th>{t("shopify.checkouts.store")}</th>
                  <th>{t("shopify.checkouts.contact")}</th>
                  <th>{t("shopify.checkouts.items")}</th>
                  <th>{t("crm.columns.status")}</th>
                  <th className="text-end">{t("shopify.checkouts.value")}</th>
                  {access.followUp && (
                    <th>
                      <span className="sr-only">{t("team.col.actions")}</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {data.results.map((row) => (
                  <tr key={row.key} data-testid={`checkout-${row.key}`}>
                    <td>
                      <DateText value={row.created_at} />
                    </td>
                    <td>
                      {storeName({
                        store_ref: row.store_ref,
                        name_ar: row.store_name_ar,
                        name_en: row.store_name_en,
                      })}
                    </td>
                    <td>
                      {row.customer_name || row.contact_name || "—"}
                      {row.customer_id && (
                        <span className="block text-xs text-fg-muted">
                          {t("shopify.checkouts.knownCustomer")}
                        </span>
                      )}
                    </td>
                    <td className="max-w-xs text-sm break-words">{items(row) || "—"}</td>
                    <td>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <CheckoutStateBadge state={row.state} />
                        {row.followed_up_at && (
                          <span data-testid="checkout-followed-up">
                            <Badge tone="sky">{t("shopify.checkouts.followedUp")}</Badge>
                          </span>
                        )}
                      </span>
                    </td>
                    <td className="text-end">
                      <Money value={row.total_price} currency={row.currency} />
                    </td>
                    {access.followUp && (
                      <td className="text-end">
                        {row.state === "abandoned" && !row.followed_up_at && (
                          <Button
                            variant="secondary"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => {
                              setCreated(false);
                              setFollowing(row);
                            }}
                            data-testid={`checkout-follow-up-${row.key}`}
                          >
                            <UserPlus aria-hidden className="size-3.5" />
                            {t("shopify.checkouts.createFollowUp")}
                          </Button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />
        )}
      </Card>
      {access.followUp && (
        <SideDrawer
          open={following !== null}
          onClose={() => setFollowing(null)}
          title={t("shopify.checkouts.followUpTitle")}
          testId="follow-up-drawer"
        >
          {following && (
            <FollowUpForm
              key={following.key}
              checkout={following}
              onDone={() => {
                setFollowing(null);
                setCreated(true);
              }}
              onCancel={() => setFollowing(null)}
            />
          )}
        </SideDrawer>
      )}
    </div>
  );
}

function FollowUpForm({
  checkout,
  onDone,
  onCancel,
}: {
  checkout: AbandonedCheckout;
  onDone: () => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const invalidate = useShopifyInvalidate();
  const items = useCheckoutItems();
  const staff = useStaff();
  const [owner, setOwner] = useState("");
  const save = useMutation({
    mutationFn: () => createCheckoutFollowUp(checkout.key, owner),
    onSuccess: onDone,
    onSettled: invalidate,
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (owner && !save.isPending) save.mutate();
  };
  return (
    <form className="space-y-3" onSubmit={submit} noValidate data-testid="follow-up-form">
      <p className="text-sm">
        <span className="font-medium">
          {checkout.customer_name || checkout.contact_name || "—"}
        </span>
        {items(checkout) && <span className="block text-fg-muted">{items(checkout)}</span>}
      </p>
      <p className="ui-hint">{t("shopify.checkouts.followUpHint")}</p>
      <ErrorAlert error={staff.error} />
      <StaffSelect
        label={t("shopify.checkouts.owner")}
        people={staff.data?.sales ?? []}
        value={owner}
        onChange={setOwner}
        empty={t("shopify.checkouts.chooseOwner")}
        testId="follow-up-owner"
      />
      <ShopifyErrorAlert error={save.error} />
      <FormActions>
        <Button variant="secondary" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!owner || save.isPending} data-testid="follow-up-save">
          {save.isPending ? t("common.working") : t("shopify.checkouts.createFollowUp")}
        </Button>
      </FormActions>
    </form>
  );
}
