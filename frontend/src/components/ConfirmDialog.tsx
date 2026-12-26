/**
 * Confirmation dialog (2026-12-18): replaces the browser's `window.confirm`, which is neither
 * translated, styled nor right-to-left. Built on the installed Radix AlertDialog: focus stays
 * inside, Escape and "Cancel" cancel, focus returns to the control that asked, and the safe
 * choice ("Cancel") has the initial focus. An optional reason field (required or optional) is
 * returned with the answer.
 *
 *   const [confirm, dialog] = useConfirm();
 *   const answer = await confirm({ title, message, confirmLabel, tone: "danger" });
 *   if (answer.confirmed) ...
 *   return <>{...}{dialog}</>;
 */
import { AlertDialog } from "radix-ui";
import { type ReactNode, useCallback, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "./ui";

export interface ConfirmOptions {
  title: string;
  message?: ReactNode;
  confirmLabel: string;
  /** "danger" for irreversible or removing actions. */
  tone?: "danger" | "primary";
  /** Ask for a reason; `required` keeps "confirm" disabled until one is written. */
  reason?: { label: string; required?: boolean; maxLength?: number };
}

export interface ConfirmAnswer {
  confirmed: boolean;
  reason: string;
}

export function useConfirm(): [(options: ConfirmOptions) => Promise<ConfirmAnswer>, ReactNode] {
  const { t, i18n } = useTranslation();
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const [reason, setReason] = useState("");
  const resolver = useRef<((answer: ConfirmAnswer) => void) | null>(null);
  const reasonId = useId();
  const confirm = useCallback(
    (next: ConfirmOptions) =>
      new Promise<ConfirmAnswer>((resolve) => {
        resolver.current?.({ confirmed: false, reason: "" });
        resolver.current = resolve;
        setReason("");
        setOptions(next);
      }),
    [],
  );
  const finish = (confirmed: boolean) => {
    resolver.current?.({ confirmed, reason: confirmed ? reason.trim() : "" });
    resolver.current = null;
    setOptions(null);
  };
  const missingReason = Boolean(options?.reason?.required) && reason.trim() === "";
  const dialog = (
    <AlertDialog.Root
      open={options !== null}
      onOpenChange={(open) => {
        if (!open) finish(false);
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 z-[60] bg-fg/40" />
        <AlertDialog.Content
          dir={i18n.dir()}
          className="fixed top-1/2 left-1/2 z-[61] w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 rounded-panel border border-line bg-surface p-5 shadow-card outline-none"
          data-testid="confirm-dialog"
        >
          <AlertDialog.Title className="ui-section-title">{options?.title}</AlertDialog.Title>
          {options?.message ? (
            <AlertDialog.Description className="mt-2 text-sm text-fg-muted">
              {options.message}
            </AlertDialog.Description>
          ) : (
            <AlertDialog.Description className="sr-only">{options?.title}</AlertDialog.Description>
          )}
          {options?.reason && (
            <label className="mt-4 block space-y-1.5" htmlFor={reasonId}>
              <span className="ui-label">{options.reason.label}</span>
              <textarea
                id={reasonId}
                className="ui-input w-full"
                rows={2}
                maxLength={options.reason.maxLength ?? 500}
                value={reason}
                aria-required={options.reason.required || undefined}
                onChange={(event) => setReason(event.target.value)}
                data-testid="confirm-reason"
              />
            </label>
          )}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <AlertDialog.Cancel asChild>
              <Button variant="secondary">{t("common.cancel")}</Button>
            </AlertDialog.Cancel>
            <Button
              variant={options?.tone === "danger" ? "danger" : "primary"}
              disabled={missingReason}
              onClick={() => finish(true)}
              data-testid="confirm-accept"
            >
              {options?.confirmLabel}
            </Button>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
  return [confirm, dialog];
}
