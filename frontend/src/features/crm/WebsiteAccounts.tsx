/**
 * Website accounts of a CRM customer and the CRM → website requests (B040 D2; API_CONTRACTS
 * §6.6). A request is queued for the website's own service and shown with its real state: while
 * that service is not connected it stays "Waiting", never shown as sent or confirmed.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { Badge, Button, Card, ErrorAlert, Spinner } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { unrecognised } from "../../lib/labels";
import { useLang } from "../calls/components";
import {
  cancelWebsiteRequest,
  fetchWebsiteAccounts,
  requestWebsiteAccount,
  type WebsiteRequest,
} from "./api";
import { useChannel } from "./channel";
import { AccountStatusBadge } from "./components";

const STATUS_TONES: Record<string, "neutral" | "green" | "amber" | "red" | "sky"> = {
  pending: "amber",
  sending: "sky",
  sent: "sky",
  confirmed: "green",
  failed: "red",
  cancelled: "neutral",
};

export function WebsiteAccounts({
  customerId,
  canManage,
}: {
  customerId: string;
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const { channelName } = useChannel();
  const queryClient = useQueryClient();
  const key = ["crm", "customer", customerId, "website-accounts"];
  const query = useQuery({ queryKey: key, queryFn: () => fetchWebsiteAccounts(customerId) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });
  const send = useMutation({
    mutationFn: (input: { channel: string; action: "invite" | "update" }) =>
      requestWebsiteAccount(customerId, input),
    onSuccess: refresh,
  });
  const cancel = useMutation({
    mutationFn: (requestId: string) => cancelWebsiteRequest(customerId, requestId),
    onSuccess: refresh,
  });
  const busy = send.isPending || cancel.isPending;

  const requestLabel = (row: WebsiteRequest) =>
    t(`crm.websiteAccounts.operation.${row.operation}`, {
      defaultValue: unrecognised(t, row.operation),
    });

  return (
    <Card title={t("crm.websiteAccounts.title")}>
      <ErrorAlert error={query.error ?? send.error ?? cancel.error} />
      {query.isPending && <Spinner />}
      {query.data && (
        <ul className="space-y-4 text-sm" data-testid="website-accounts">
          {query.data.channels.map((site) => (
            <li key={site.channel} className="space-y-2" data-testid={`website-${site.channel}`}>
              <p className="font-medium text-fg">{channelName(site.channel)}</p>
              {!site.accounts_supported ? (
                <p className="ui-hint">{t("crm.websiteAccounts.noAccounts")}</p>
              ) : (
                <>
                  {site.accounts.length === 0 ? (
                    <p className="ui-hint">{t("crm.websiteAccounts.notLinked")}</p>
                  ) : (
                    <ul className="space-y-1" data-testid="website-account-list">
                      {site.accounts.map((account, index) => (
                        <li key={index} className="flex flex-wrap items-center gap-2">
                          <AccountStatusBadge status={account.status} />
                          {account.linked_at && (
                            <span className="text-xs text-fg-muted">
                              {t("crm.websiteAccounts.linkedOn", {
                                date: formatDateTime(account.linked_at, lang),
                              })}
                            </span>
                          )}
                          {account.removed_at && (
                            <span className="text-xs text-fg-muted">
                              {t("crm.websiteAccounts.removedOn", {
                                date: formatDateTime(account.removed_at, lang),
                              })}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  {!site.delivery_available && (
                    <p className="ui-hint" data-testid="website-delivery-unavailable">
                      {t("crm.websiteAccounts.deliveryUnavailable")}
                    </p>
                  )}
                  {canManage && (site.can_invite || site.can_send_update) && (
                    <div className="flex flex-wrap gap-2">
                      {site.can_invite && (
                        <Button
                          variant="secondary"
                          disabled={busy}
                          onClick={() => send.mutate({ channel: site.channel, action: "invite" })}
                        >
                          {t("crm.websiteAccounts.invite")}
                        </Button>
                      )}
                      {site.can_send_update && (
                        <Button
                          variant="secondary"
                          disabled={busy}
                          onClick={() => send.mutate({ channel: site.channel, action: "update" })}
                        >
                          {t("crm.websiteAccounts.sendUpdate")}
                        </Button>
                      )}
                    </div>
                  )}
                  {site.requests.length > 0 && (
                    <ul className="space-y-2" data-testid="website-requests">
                      {site.requests.map((row) => (
                        <li key={row.id} className="flex flex-wrap items-center gap-2">
                          <span>{requestLabel(row)}</span>
                          <Badge tone={STATUS_TONES[row.status] ?? "neutral"}>
                            {t(`crm.websiteAccounts.status.${row.status}`, {
                              defaultValue: unrecognised(t, row.status),
                            })}
                          </Badge>
                          {row.fields.length > 0 && (
                            <span className="text-xs text-fg-muted">
                              {row.fields
                                .map((field) => t(`crm.websiteAccounts.fields.${field}`))
                                .join("، ")}
                            </span>
                          )}
                          <span className="text-xs text-fg-muted">
                            {formatDateTime(row.created_at, lang)}
                          </span>
                          {canManage && (row.status === "pending" || row.status === "failed") && (
                            <Button
                              variant="secondary"
                              disabled={busy}
                              onClick={() => cancel.mutate(row.id)}
                            >
                              {t("crm.websiteAccounts.cancel")}
                            </Button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
