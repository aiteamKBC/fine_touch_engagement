import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useUrlState } from "../../lib/urlState";
import { useTranslation } from "react-i18next";

import { Badge, Button, Card, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { useLang } from "../../features/calls/components";
import { RecordLink, type RecordTarget } from "../../features/crm/drill";
import { type AuditEvent, listAuditEvents } from "../../features/users/api";
import { formatDateTime } from "../../lib/format";
import { AuditTable } from "./UsersPages";
import { unrecognised } from "../../lib/labels";

const ACTION_GROUPS = [
  ["", "all"],
  ["auth.", "auth"],
  ["accounts.", "accounts"],
  ["calls.", "calls"],
  ["recordings.", "recordings"],
  ["quality.", "quality"],
  ["business.", "business"],
  ["orders.", "orders"],
  ["leads.", "leads"],
  ["channel_sync.", "channel_sync"],
] as const;

/** Read-only audit log (B015; audit.view_auditevent). */
export function AuditPage() {
  const { t } = useTranslation();
  // Kept in the address (filters and the page cursor): reload, share and "back" keep the list.
  const { values, update } = useUrlState({ action: "", outcome: "", cursor: "" });
  const { action, outcome } = values;
  const cursor = values.cursor || null;
  const setCursor = (next: string | null) => update({ cursor: next ?? "" });
  const events = useQuery({
    queryKey: ["audit", action, outcome, cursor],
    queryFn: () => listAuditEvents({ action, outcome }, cursor),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="space-y-6">
      <PageHeader title={t("nav.audit")} description={t("audit.subtitle")} />
      <Card>
        <div className="mb-5 flex flex-wrap items-end gap-3">
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("audit.category")}</span>
            <select
              value={action}
              onChange={(event) => {
                update({ action: event.target.value, cursor: "" });
              }}
              className="ui-select"
            >
              {ACTION_GROUPS.map(([prefix, label]) => (
                <option key={label} value={prefix}>
                  {t(`audit.groups.${label}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1.5 max-sm:w-full">
            <span className="ui-label">{t("audit.outcome")}</span>
            <select
              value={outcome}
              onChange={(event) => {
                update({ outcome: event.target.value, cursor: "" });
              }}
              className="ui-select"
            >
              <option value="">{t("common.all")}</option>
              {["success", "failure", "denied"].map((o) => (
                <option key={o} value={o}>
                  {t(`audit.outcomes.${o}`)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <ErrorAlert error={events.error} />
        {events.isPending ? <Spinner /> : <AuditTable events={events.data?.results ?? []} />}
        <div className="mt-4 flex justify-end gap-2">
          <Button
            variant="secondary"
            disabled={!events.data?.previous}
            onClick={() => setCursor(events.data?.previous ?? null)}
          >
            {t("common.previous")}
          </Button>
          <Button
            variant="secondary"
            disabled={!events.data?.next}
            onClick={() => setCursor(events.data?.next ?? null)}
          >
            {t("common.next")}
          </Button>
        </div>
      </Card>
    </div>
  );
}

/** Readable label for a recorded detail key ("failed_attempts" → "Failed attempts"). */
function humanise(key: string): string {
  const text = key.replace(/[_.]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function DetailValue({ value }: { value: unknown }) {
  const { t } = useTranslation();
  if (value === null || value === undefined || value === "") return <>—</>;
  if (typeof value === "boolean") return <>{value ? t("common.yes") : t("common.no")}</>;
  if (typeof value === "string" || typeof value === "number") {
    return (
      <span dir="auto" className="break-words">
        {String(value)}
      </span>
    );
  }
  return (
    <pre dir="ltr" className="overflow-x-auto rounded-control bg-surface-2 p-2 text-xs text-start">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

/** Related record of an audit event, opened in the drawer when the viewer may see it. */
function AuditTarget({ event }: { event: AuditEvent }) {
  const { t } = useTranslation();
  const permissions = useSession().data?.user?.permissions ?? [];
  const has = (permission: string) => permissions.includes(permission);
  const id = event.target_id;
  if (!event.target_type) return <>—</>;
  const label = t(`audit.targets.${event.target_type}`, { defaultValue: t("audit.targets.other") });
  let target: RecordTarget | null = null;
  if (id) {
    if (event.target_type === "accounts.user" && has("accounts.manage_users"))
      target = { kind: "user", id };
    else if (event.target_type === "calls.call" && has("calls.view_operations"))
      target = { kind: "call", id, scope: "all" };
    else if (event.target_type === "business.sale" && has("business.view_sales"))
      target = { kind: "sale", key: id };
    else if (event.target_type === "leads.opportunity" && has("business.view_quotes"))
      target = { kind: "opportunity", id };
    else if (event.target_type === "crm.customer" && has("business.view_customers"))
      target = { kind: "customer", id };
  }
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span>{label}</span>
      {target && (
        <RecordLink to={target} testId="audit-target">
          {t("audit.openTarget")}
        </RecordLink>
      )}
    </span>
  );
}

/** One audit event (record drawer). Read-only: audit records are never changed. */
export function AuditEventView({ event }: { event: AuditEvent }) {
  const { t } = useTranslation();
  const lang = useLang();
  const permissions = useSession().data?.user?.permissions ?? [];
  // Internal references are not shown as text; a recorded call opens in the drawer instead.
  const metadata = event.metadata ?? {};
  const callId =
    typeof metadata.call_id === "string" && permissions.includes("calls.view_operations")
      ? metadata.call_id
      : null;
  const details = Object.entries(metadata).filter(([key]) => !key.endsWith("_id"));
  return (
    <div className="space-y-6" data-testid="audit-detail">
      <h3 className="text-base font-semibold text-fg">
        {t(`audit.actions.${event.action}`, { defaultValue: humanise(event.action) })}
      </h3>
      <Card
        title={
          <Badge tone={event.outcome === "success" ? "green" : "red"}>
            {t(`audit.outcomes.${event.outcome}`, { defaultValue: unrecognised(t, event.outcome) })}
          </Badge>
        }
      >
        <dl className="ui-dl">
          <div>
            <dt>{t("audit.time")}</dt>
            <dd>{formatDateTime(event.occurred_at, lang)}</dd>
          </div>
          <div>
            <dt>{t("audit.actor")}</dt>
            <dd dir="ltr" className="text-start">
              {event.actor?.email ?? t(`audit.actorType.${event.actor_type}`)}
            </dd>
          </div>
          <div>
            <dt>{t("audit.target")}</dt>
            <dd>
              <AuditTarget event={event} />
            </dd>
          </div>
          {event.ip_address && (
            <div>
              <dt>{t("audit.ipAddress")}</dt>
              <dd dir="ltr" className="text-start">
                {event.ip_address}
              </dd>
            </div>
          )}
        </dl>
      </Card>
      <Card title={t("audit.recordedDetails")}>
        {callId && (
          <p className="mb-3 text-sm">
            <RecordLink to={{ kind: "call", id: callId, scope: "all" }} testId="audit-call">
              {t("audit.fields.call")}
            </RecordLink>
          </p>
        )}
        {details.length === 0 && !callId ? (
          <p className="ui-hint">{t("audit.noDetails")}</p>
        ) : (
          <dl className="ui-dl" data-testid="audit-details">
            {details.map(([key, value]) => (
              <div key={key}>
                <dt>{t(`audit.fields.${key}`, { defaultValue: humanise(key) })}</dt>
                <dd>
                  <DetailValue value={value} />
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Card>
      <p className="ui-hint">{t("audit.immutable")}</p>
    </div>
  );
}
