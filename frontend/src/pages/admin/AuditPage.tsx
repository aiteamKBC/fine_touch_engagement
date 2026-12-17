import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Card, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { listAuditEvents } from "../../features/users/api";
import { AuditTable } from "./UsersPages";

const ACTION_GROUPS = [
  ["", "all"],
  ["auth.", "auth"],
  ["accounts.", "accounts"],
  ["calls.", "calls"],
] as const;

/** Read-only audit log (B015; audit.view_auditevent). */
export function AuditPage() {
  const { t } = useTranslation();
  const [action, setAction] = useState("");
  const [outcome, setOutcome] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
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
                setCursor(null);
                setAction(event.target.value);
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
                setCursor(null);
                setOutcome(event.target.value);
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
