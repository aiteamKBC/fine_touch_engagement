/**
 * Call history. Agents see only their own calls (agent/calls/); Super Admins see every call
 * (operations/calls/). The scope is enforced by the backend: each page only calls its own API.
 * Calls open in the record drawer; their pages remain for direct links.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";

import { Button, ErrorAlert, Spinner } from "../../components/ui";
import { getAnyCall, getOwnCall, listAllCalls, listOwnCalls } from "../../features/calls/api";
import { CallDetailView, CallHistoryView, CallTable } from "../../features/calls/components";
import type { CallsDrillParams } from "../../features/crm/drill";
import { CallReviewPanels } from "../../features/operations/CallReviewPanels";

export function OwnCallHistoryPage() {
  const { t } = useTranslation();
  return (
    <CallHistoryView
      title={t("nav.callHistory")}
      description={t("history.subtitleOwn")}
      queryKey="own"
      load={listOwnCalls}
      showAgent={false}
      scope="own"
    />
  );
}

export function OwnCallDetailPage() {
  const { callId = "" } = useParams();
  return (
    <CallDetailView
      queryKey={`own-${callId}`}
      load={() => getOwnCall(callId)}
      backTo="/agent/calls"
    />
  );
}

export function AllCallHistoryPage() {
  const { t } = useTranslation();
  return (
    <CallHistoryView
      title={t("nav.callHistory")}
      description={t("history.subtitleAll")}
      queryKey="all"
      load={listAllCalls}
      showAgent
      scope="all"
    />
  );
}

export function AnyCallDetailPage() {
  const { callId = "" } = useParams();
  return (
    <CallDetailView
      queryKey={`all-${callId}`}
      load={() => getAnyCall(callId)}
      backTo="/operations/calls"
      extra={(call) => <CallReviewPanels call={call} />}
    />
  );
}

/** A call in the record drawer: own calls (agent API) or any call with its reviews (operations). */
export function CallDrawerView({ callId, scope }: { callId: string; scope: "own" | "all" }) {
  return scope === "own" ? (
    <CallDetailView layout="drawer" queryKey={`own-${callId}`} load={() => getOwnCall(callId)} />
  ) : (
    <CallDetailView
      layout="drawer"
      queryKey={`all-${callId}`}
      load={() => getAnyCall(callId)}
      extra={(call) => <CallReviewPanels call={call} />}
    />
  );
}

/** The calls behind an operations figure (one employee's calls in the selected period). */
export function CallsDrill({ params }: { params: CallsDrillParams }) {
  const { t } = useTranslation();
  const [cursor, setCursor] = useState<string | null>(null);
  const calls = useQuery({
    queryKey: ["calls", "drill", params, cursor],
    queryFn: () => listAllCalls(params, cursor),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="space-y-4" data-testid="drill-calls">
      <p className="ui-hint">{t("performance.callsHint")}</p>
      <ErrorAlert error={calls.error} />
      {calls.isPending ? (
        <Spinner />
      ) : (
        <CallTable
          calls={calls.data?.results ?? []}
          showAgent={!params.agent}
          scope="all"
          empty={t("history.empty")}
        />
      )}
      <p className="ui-hint">{t("calls.durationsNote")}</p>
      <div className="flex justify-end gap-2">
        <Button
          variant="secondary"
          disabled={!calls.data?.previous}
          onClick={() => setCursor(calls.data?.previous ?? null)}
        >
          {t("common.previous")}
        </Button>
        <Button
          variant="secondary"
          disabled={!calls.data?.next}
          onClick={() => setCursor(calls.data?.next ?? null)}
        >
          {t("common.next")}
        </Button>
      </div>
    </div>
  );
}
