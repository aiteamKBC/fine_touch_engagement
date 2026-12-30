/**
 * Erasure of a person's conversation data, at the bottom of the conversation side panel, for
 * channel managers who see every conversation. Asks for a reason, optionally links an open
 * data-deletion request, and requires an explicit acknowledgement that the removal is permanent.
 * The server removes the message content from all of the person's conversations and keeps the
 * dates and records; it refuses while erasure is not enabled by the organisation's policy.
 */
import { useMutation, useQuery } from "@tanstack/react-query";
import { Eraser } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import {
  type ConversationDetail,
  eraseContact,
  fetchDeletionRequests,
  MESSAGING_KEY,
  useMessagingInvalidate,
} from "../../features/messaging/api";
import {
  PrivacyDialog,
  PrivacyErrorAlert,
  usePrivacyAccess,
} from "../../features/messaging/privacy";
import { SelectField, TextArea } from "../../features/orders/components";
import { formatDateTime, formatNumber } from "../../lib/format";

const REASON_MAX = 500;

export function EraseContactAction({ conversation }: { conversation: ConversationDetail }) {
  const allowed = usePrivacyAccess();
  if (!allowed) return null;
  return <EraseContact conversation={conversation} />;
}

/** Open requests (received or in review) that an erasure can complete. */
function useOpenDeletionRequests() {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "deletion-requests", "open"],
    queryFn: async () => {
      const [received, review] = await Promise.all([
        fetchDeletionRequests({ status: "received", page_size: 100 }),
        fetchDeletionRequests({ status: "in_review", page_size: 100 }),
      ]);
      return {
        erasure_enabled: received.erasure_enabled && review.erasure_enabled,
        results: [...received.results, ...review.results].sort((a, b) =>
          (b.received_at ?? "").localeCompare(a.received_at ?? ""),
        ),
      };
    },
  });
}

function EraseContact({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const invalidate = useMessagingInvalidate();
  const requests = useOpenDeletionRequests();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [requestId, setRequestId] = useState("");
  const [understood, setUnderstood] = useState(false);
  const erase = useMutation({
    mutationFn: () =>
      eraseContact(conversation.id, {
        reason: reason.trim(),
        deletion_request_id: requestId || null,
      }),
    onSuccess: () => {
      setOpen(false);
      void invalidate();
    },
  });
  if (!requests.data) return null;
  const enabled = requests.data.erasure_enabled;
  const start = () => {
    setReason("");
    setRequestId("");
    setUnderstood(false);
    erase.reset();
    setOpen(true);
  };
  const counts = erase.data?.counts;
  return (
    <section
      className="mt-4 space-y-2 border-t border-line pt-3"
      data-testid="erase-contact-section"
    >
      <Button
        variant="secondary"
        className="!px-2 !py-1 text-xs text-fg-muted"
        onClick={start}
        disabled={!enabled}
        aria-describedby={enabled ? undefined : "erase-contact-unavailable"}
        data-testid="erase-contact-open"
      >
        <Eraser aria-hidden className="size-3.5" />
        {t("messaging.privacy.erase.action")}
      </Button>
      {!enabled && (
        <p id="erase-contact-unavailable" className="ui-hint" data-testid="erase-contact-disabled">
          {t("messaging.privacy.erase.notEnabled")}
        </p>
      )}
      {erase.isSuccess && (
        <Alert tone="success">
          <span data-testid="erase-contact-done">
            {t("messaging.privacy.erase.done", {
              messages: formatNumber(counts?.messages ?? 0, lang),
              conversations: formatNumber(counts?.conversations ?? 0, lang),
            })}
          </span>
        </Alert>
      )}
      <PrivacyDialog
        open={open}
        onClose={() => setOpen(false)}
        title={t("messaging.privacy.erase.title")}
        description={
          <>
            <p className="font-medium text-danger">{t("messaging.privacy.erase.permanent")}</p>
            <p>{t("messaging.privacy.erase.explanation")}</p>
          </>
        }
        tone="danger"
        submitLabel={erase.isPending ? t("common.working") : t("messaging.privacy.erase.confirm")}
        submitDisabled={!reason.trim() || !understood || erase.isPending}
        onSubmit={() => erase.mutate()}
        testId="erase-contact-dialog"
      >
        <TextArea
          label={t("messaging.privacy.erase.reason")}
          value={reason}
          onChange={setReason}
          maxLength={REASON_MAX}
          rows={2}
          required
          testId="erase-contact-reason"
        />
        <SelectField
          label={t("messaging.privacy.erase.request")}
          value={requestId}
          onChange={setRequestId}
          empty={t("messaging.privacy.erase.noRequest")}
          options={requests.data.results.map((request): [string, string] => [
            request.id,
            `${request.received_at ? formatDateTime(request.received_at, lang) : "—"} · ${request.confirmation_code}`,
          ])}
          testId="erase-contact-request"
        />
        <p className="ui-hint">{t("messaging.privacy.erase.requestHint")}</p>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={understood}
            onChange={(event) => setUnderstood(event.target.checked)}
            data-testid="erase-contact-understood"
          />
          {t("messaging.privacy.erase.understood")}
        </label>
        <PrivacyErrorAlert error={erase.error} />
      </PrivacyDialog>
    </section>
  );
}
