/**
 * Public status page of a data-deletion request (no sign-in): the address the platforms give to
 * the person who asked for their data to be deleted. Only the confirmation code, the state and
 * its dates are shown; an unknown code gets a plain message. Shown in the pre-sign-in layout,
 * so the language can be switched as on the sign-in page.
 */
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";

import { Alert, ErrorAlert, Spinner } from "../../components/ui";
import { fetchPublicDeletionStatus } from "../../features/messaging/api";
import { DateTimeText } from "../../features/messaging/components";
import { DeletionStateBadge } from "../../features/messaging/privacy";
import { ApiError } from "../../lib/http";

export function DataDeletionStatusPage() {
  const { t } = useTranslation();
  const code = (useParams().code ?? "").trim();
  const status = useQuery({
    queryKey: ["data-deletion", code],
    queryFn: () => fetchPublicDeletionStatus(code),
    enabled: code !== "",
    retry: false,
  });
  const unknown = code === "" || (status.error instanceof ApiError && status.error.status === 404);
  return (
    <div className="mx-auto max-w-md space-y-6" data-testid="data-deletion-page">
      <h1 className="ui-page-title">{t("messaging.privacy.public.title")}</h1>
      {status.isPending && !unknown && <Spinner />}
      {unknown ? (
        <Alert tone="info">
          <span data-testid="data-deletion-unknown">{t("messaging.privacy.public.unknown")}</span>
        </Alert>
      ) : (
        <ErrorAlert error={status.error} />
      )}
      {status.data && (
        <div className="space-y-4 rounded-card border border-line bg-surface p-5 shadow-card">
          <p className="text-sm text-fg-muted" data-testid="data-deletion-message">
            {t(`messaging.privacy.public.message.${status.data.status}`, {
              defaultValue: t("messaging.privacy.public.message.received"),
            })}
          </p>
          <dl className="grid gap-3 text-sm">
            <div className="flex flex-wrap justify-between gap-2">
              <dt className="text-fg-muted">{t("messaging.privacy.public.code")}</dt>
              <dd>
                <bdi dir="ltr" className="font-mono" data-testid="data-deletion-code">
                  {status.data.confirmation_code}
                </bdi>
              </dd>
            </div>
            <div className="flex flex-wrap justify-between gap-2">
              <dt className="text-fg-muted">{t("messaging.privacy.public.status")}</dt>
              <dd data-testid="data-deletion-status">
                <DeletionStateBadge status={status.data.status} />
              </dd>
            </div>
            <div className="flex flex-wrap justify-between gap-2">
              <dt className="text-fg-muted">{t("messaging.privacy.public.received")}</dt>
              <dd>
                <DateTimeText value={status.data.received_at} />
              </dd>
            </div>
            {status.data.completed_at && (
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="text-fg-muted">{t("messaging.privacy.public.completed")}</dt>
                <dd>
                  <DateTimeText value={status.data.completed_at} />
                </dd>
              </div>
            )}
          </dl>
        </div>
      )}
    </div>
  );
}
