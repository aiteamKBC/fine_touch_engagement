/**
 * Data deletion requests (messaging administration, for channel managers who see every
 * conversation): the requests people sent through the platforms, filtered by state, with
 * "Mark in review" and "Complete with a note". Whether erasure of conversation content is
 * enabled is shown, not decided, here: the organisation's privacy policy controls it.
 */
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, EmptyState, ErrorAlert, Spinner } from "../../components/ui";
import {
  DELETION_STATES,
  type DeletionRequest,
  setDeletionRequestStatus,
  useDeletionRequests,
  useMessagingInvalidate,
} from "../../features/messaging/api";
import { DateTimeText } from "../../features/messaging/components";
import {
  DeletionStateBadge,
  PrivacyDialog,
  PrivacyErrorAlert,
} from "../../features/messaging/privacy";
import { SelectField, TextArea } from "../../features/orders/components";

const NOTE_MAX = 500;
const PAGE_SIZE = 25;

export function DeletionRequestsSection() {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [completing, setCompleting] = useState<DeletionRequest | null>(null);
  const [note, setNote] = useState("");
  const requests = useDeletionRequests({ status, page, page_size: PAGE_SIZE });
  const review = useMutation({
    mutationFn: (id: string) => setDeletionRequestStatus(id, { status: "in_review" }),
    onSettled: invalidate,
  });
  const complete = useMutation({
    mutationFn: () =>
      setDeletionRequestStatus(completing?.id ?? "", { status: "completed", note: note.trim() }),
    onSuccess: () => setCompleting(null),
    onSettled: invalidate,
  });
  const data = requests.data;
  const pages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;
  const startCompleting = (request: DeletionRequest) => {
    setNote("");
    complete.reset();
    setCompleting(request);
  };
  return (
    <Card title={t("messaging.privacy.requests.title")}>
      <div className="space-y-3" data-testid="deletion-requests">
        <p className="ui-hint">{t("messaging.privacy.requests.hint")}</p>
        {data && (
          <Alert tone={data.erasure_enabled ? "info" : "warning"}>
            <span data-testid="deletion-erasure-state">
              {data.erasure_enabled
                ? t("messaging.privacy.requests.erasureOn")
                : t("messaging.privacy.requests.erasureOff")}
            </span>
          </Alert>
        )}
        <div className="max-w-xs">
          <SelectField
            label={t("messaging.privacy.requests.filter")}
            value={status}
            onChange={(value) => {
              setStatus(value);
              setPage(1);
            }}
            empty={t("messaging.privacy.requests.allStates")}
            options={DELETION_STATES.map((code) => [code, t(`messaging.privacy.state.${code}`)])}
            testId="deletion-filter"
          />
        </div>
        <ErrorAlert error={requests.error} />
        {requests.isPending && <Spinner />}
        {data && data.results.length === 0 && (
          <EmptyState>{t("messaging.privacy.requests.empty")}</EmptyState>
        )}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="deletion-table">
              <thead>
                <tr>
                  <th>{t("messaging.privacy.requests.received")}</th>
                  <th>{t("messaging.privacy.requests.code")}</th>
                  <th>{t("messaging.privacy.requests.status")}</th>
                  <th>{t("messaging.privacy.requests.handledBy")}</th>
                  <th>{t("messaging.privacy.requests.completed")}</th>
                  <th>{t("messaging.privacy.requests.note")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((request) => (
                  <tr key={request.id} data-testid={`deletion-${request.id}`}>
                    <td>
                      <DateTimeText value={request.received_at} />
                    </td>
                    <td>
                      <bdi dir="ltr" className="font-mono text-xs">
                        {request.confirmation_code}
                      </bdi>
                    </td>
                    <td>
                      <DeletionStateBadge status={request.status} />
                    </td>
                    <td>{request.handled_by?.name || "—"}</td>
                    <td>
                      <DateTimeText value={request.completed_at} />
                    </td>
                    <td className="max-w-xs text-sm break-words whitespace-pre-wrap">
                      {request.note || "—"}
                    </td>
                    <td className="text-end">
                      {request.status !== "completed" && (
                        <div className="flex flex-wrap justify-end gap-1.5">
                          {request.status === "received" && (
                            <Button
                              variant="secondary"
                              className="!px-2 !py-1 text-xs"
                              onClick={() => review.mutate(request.id)}
                              disabled={review.isPending}
                              data-testid={`deletion-review-${request.id}`}
                            >
                              {t("messaging.privacy.requests.markReview")}
                            </Button>
                          )}
                          <Button
                            variant="secondary"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => startCompleting(request)}
                            data-testid={`deletion-complete-${request.id}`}
                          >
                            {t("messaging.privacy.requests.complete")}
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && pages > 1 && (
          <div className="flex items-center justify-end gap-2 text-sm">
            <Button
              variant="secondary"
              disabled={page <= 1}
              onClick={() => setPage((current) => current - 1)}
            >
              {t("messaging.privacy.requests.previous")}
            </Button>
            <span className="tabular-nums">
              {t("messaging.privacy.requests.page", { page, pages })}
            </span>
            <Button
              variant="secondary"
              disabled={page >= pages}
              onClick={() => setPage((current) => current + 1)}
            >
              {t("messaging.privacy.requests.next")}
            </Button>
          </div>
        )}
        <PrivacyErrorAlert error={review.error} />
        {complete.isSuccess && (
          <Alert tone="success">{t("messaging.privacy.requests.completedDone")}</Alert>
        )}
      </div>
      <PrivacyDialog
        open={completing !== null}
        onClose={() => setCompleting(null)}
        title={t("messaging.privacy.requests.completeTitle")}
        description={
          <p>
            {t("messaging.privacy.requests.completeHint", {
              code: completing?.confirmation_code ?? "",
            })}
          </p>
        }
        submitLabel={
          complete.isPending ? t("common.working") : t("messaging.privacy.requests.completeSubmit")
        }
        submitDisabled={!note.trim() || complete.isPending}
        onSubmit={() => complete.mutate()}
        testId="deletion-complete-dialog"
      >
        <TextArea
          label={t("messaging.privacy.requests.noteLabel")}
          value={note}
          onChange={setNote}
          maxLength={NOTE_MAX}
          rows={3}
          required
          testId="deletion-complete-note"
        />
        <PrivacyErrorAlert error={complete.error} />
      </PrivacyDialog>
    </Card>
  );
}
