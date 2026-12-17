/**
 * Call history. Agents see only their own calls (agent/calls/); Super Admins see every call
 * (operations/calls/). The scope is enforced by the backend: each page only calls its own API.
 */
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";

import { getAnyCall, getOwnCall, listAllCalls, listOwnCalls } from "../../features/calls/api";
import { CallDetailView, CallHistoryView } from "../../features/calls/components";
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
      detailPath={(call) => `/agent/calls/${call.id}`}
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
      detailPath={(call) => `/operations/calls/${call.id}`}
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
