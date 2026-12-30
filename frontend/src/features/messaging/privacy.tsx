/**
 * Shared presentation of the privacy tools of the unified inbox (contract §12.5): the request
 * state badge, the translated refusal messages and the modal frame used by the erasure and
 * "complete with a note" dialogs. The server decides who may act and whether erasure is
 * enabled; these pieces only show its answer.
 */
import { AlertDialog } from "radix-ui";
import type { FormEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Badge, Button, useErrorMessage } from "../../components/ui";
import { ApiError } from "../../lib/http";
import { useMessagingVocabulary } from "./api";

/** Refusals of the privacy endpoints that have their own wording. */
const PRIVACY_ERRORS = [
  "erasure_not_approved",
  "already_erased",
  "request_completed",
  "invalid_value",
  "not_found",
  "messaging_not_ready",
];

export function PrivacyErrorAlert({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const generic = useErrorMessage();
  if (!error) return null;
  const code = error instanceof ApiError ? error.code : "";
  return (
    <Alert>
      {PRIVACY_ERRORS.includes(code) ? t(`messaging.privacy.errors.${code}`) : generic(error)}
    </Alert>
  );
}

const STATE_TONES: Record<string, "neutral" | "amber" | "green"> = {
  received: "neutral",
  in_review: "amber",
  completed: "green",
};

export function DeletionStateBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={STATE_TONES[status] ?? "neutral"}>
      {t(`messaging.privacy.state.${status}`, { defaultValue: t("messaging.privacy.state.other") })}
    </Badge>
  );
}

/** Whether the signed-in employee may handle privacy requests (from the server's vocabulary). */
export function usePrivacyAccess(enabled = true): boolean {
  const vocabulary = useMessagingVocabulary(enabled).data;
  return vocabulary?.can_manage_channels === true && vocabulary.can_view_all === true;
}

/** A modal form: focus stays inside, Escape and "Cancel" close it, "Cancel" has first focus. */
export function PrivacyDialog({
  open,
  onClose,
  title,
  description,
  onSubmit,
  submitLabel,
  submitDisabled,
  tone = "primary",
  testId,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: ReactNode;
  onSubmit: () => void;
  submitLabel: string;
  submitDisabled: boolean;
  tone?: "primary" | "danger";
  testId: string;
  children?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!submitDisabled) onSubmit();
  };
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 z-[60] bg-fg/40" />
        <AlertDialog.Content
          dir={i18n.dir()}
          className="fixed top-1/2 left-1/2 z-[61] max-h-[calc(100dvh-2rem)] w-[min(34rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-panel border border-line bg-surface p-5 shadow-card outline-none"
          data-testid={testId}
        >
          <form onSubmit={submit} noValidate className="space-y-4">
            <AlertDialog.Title className="ui-section-title">{title}</AlertDialog.Title>
            <AlertDialog.Description asChild>
              <div className="space-y-2 text-sm text-fg-muted">{description}</div>
            </AlertDialog.Description>
            {children}
            <div className="flex flex-wrap justify-end gap-2">
              <AlertDialog.Cancel asChild>
                <Button variant="secondary">{t("common.cancel")}</Button>
              </AlertDialog.Cancel>
              <Button
                type="submit"
                variant={tone}
                disabled={submitDisabled}
                data-testid={`${testId}-submit`}
              >
                {submitLabel}
              </Button>
            </div>
          </form>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
