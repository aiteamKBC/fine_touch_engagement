/**
 * Customer management on the customer profile (owner approval 2026-12-18):
 * - archive and restore (Super Admin; reason required; the version the screen showed),
 * - contact actions: make a phone or e-mail primary, remove it (never the last contact),
 * - internal notes (append-only; withdraw your own, or any with review access),
 * - record history: who changed what and when (fields, never values), lifecycle steps and staff
 *   decisions with their reason.
 *
 * Every rule is checked again by the server; the screen only offers what the user may do.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArchiveRestore, History, StickyNote, Trash2, Star } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { useConfirm } from "../../components/ConfirmDialog";
import { useUnsavedChanges } from "../../components/SideDrawer";
import { Alert, Button, EmptyState, ErrorAlert, Spinner } from "../../components/ui";
import {
  addCustomerNote,
  changeCustomerStatus,
  type CustomerProfile,
  fetchCustomerHistory,
  fetchCustomerNotes,
  type HistoryEntry,
  removeContact,
  setPrimaryContact,
  withdrawCustomerNote,
} from "../../features/crm/api";
import { Pagination } from "../../features/crm/components";
import { useLang } from "../../features/calls/components";
import { formatDateTime } from "../../lib/format";
import { unrecognised } from "../../lib/labels";

const NOTE_MAX = 2000;

function useRefreshCustomer(customerId: string) {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["crm", "customer", customerId] }),
      queryClient.invalidateQueries({ queryKey: ["crm", "customers"] }),
      queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
    ]);
}

// --- archive / restore ---------------------------------------------------------------------------
export function CustomerStatusActions({
  customer,
  canChange,
}: {
  customer: CustomerProfile["customer"];
  canChange: boolean;
}) {
  const { t } = useTranslation();
  const refresh = useRefreshCustomer(customer.id);
  const [confirm, dialog] = useConfirm();
  const archived = customer.status === "archived";
  const change = useMutation({
    mutationFn: (reason: string) =>
      changeCustomerStatus(customer.id, archived ? "restore" : "archive", {
        expected_version: customer.version,
        reason,
      }),
    onSettled: refresh,
  });
  const ask = async () => {
    const answer = await confirm({
      title: archived ? t("crm.customers.restore") : t("crm.customers.archive"),
      message: archived ? t("crm.customers.restoreHint") : t("crm.customers.archiveHint"),
      confirmLabel: archived ? t("crm.customers.restore") : t("crm.customers.archive"),
      tone: archived ? "primary" : "danger",
      reason: { label: t("crm.customers.statusReason"), required: true, maxLength: 500 },
    });
    if (answer.confirmed) change.mutate(answer.reason);
  };
  return (
    <div className="space-y-2" data-testid="customer-status">
      {archived && (
        <Alert tone="warning">
          <span data-testid="customer-archived">{t("crm.customers.archivedNotice")}</span>
        </Alert>
      )}
      {canChange && (
        <Button
          variant="secondary"
          disabled={change.isPending}
          onClick={() => void ask()}
          data-testid={archived ? "customer-restore" : "customer-archive"}
        >
          {archived ? (
            <ArchiveRestore aria-hidden className="size-4" />
          ) : (
            <Archive aria-hidden className="size-4" />
          )}
          {archived ? t("crm.customers.restore") : t("crm.customers.archive")}
        </Button>
      )}
      {change.isError && <ErrorAlert error={change.error} />}
      {dialog}
    </div>
  );
}

// --- contact actions -----------------------------------------------------------------------------
export function ContactActions({
  customerId,
  contact,
}: {
  customerId: string;
  contact: CustomerProfile["contacts"][number];
}) {
  const { t } = useTranslation();
  const refresh = useRefreshCustomer(customerId);
  const [confirm, dialog] = useConfirm();
  const primary = useMutation({
    mutationFn: () => setPrimaryContact(customerId, contact.id),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: () => removeContact(customerId, contact.id),
    onSettled: refresh,
  });
  const busy = primary.isPending || remove.isPending;
  const kind = t(`crm.contactKind.${contact.kind}`, { defaultValue: contact.kind });
  const askRemove = async () => {
    const answer = await confirm({
      title: t("crm.customers.removeContactTitle", { kind }),
      message: (
        <>
          <bdi dir="ltr">{contact.value}</bdi> — {t("crm.customers.removeContactHint")}
        </>
      ),
      confirmLabel: t("crm.customers.removeContact"),
      tone: "danger",
    });
    if (answer.confirmed) remove.mutate();
  };
  const error = primary.error ?? remove.error;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {!contact.is_primary && (
        <Button
          variant="secondary"
          className="px-2 py-1 text-xs"
          disabled={busy}
          onClick={() => primary.mutate()}
          aria-label={t("crm.customers.makePrimaryFor", { value: contact.value })}
        >
          <Star aria-hidden className="size-3.5" />
          {t("crm.customers.makePrimary")}
        </Button>
      )}
      <Button
        variant="secondary"
        className="px-2 py-1 text-xs"
        disabled={busy}
        onClick={() => void askRemove()}
        aria-label={t("crm.customers.removeContactFor", { value: contact.value })}
        data-testid={`contact-remove-${contact.id}`}
      >
        <Trash2 aria-hidden className="size-3.5" />
        {t("crm.customers.removeContact")}
      </Button>
      {error && (
        <span className="w-full">
          <ErrorAlert error={error} />
        </span>
      )}
      {dialog}
    </span>
  );
}

// --- notes ---------------------------------------------------------------------------------------
function newKey() {
  return crypto.randomUUID();
}

export function CustomerNotes({
  customerId,
  canAdd,
}: {
  customerId: string;
  /** Customer management access and an active customer. */
  canAdd: boolean;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [draft, setDraft] = useState("");
  // One key per draft: a double click or a retry after a lost answer adds the note once.
  const [requestKey, setRequestKey] = useState(newKey);
  const [confirm, dialog] = useConfirm();
  const key = ["crm", "customer", customerId, "notes"] as const;
  const notes = useQuery({
    queryKey: [...key, page],
    queryFn: () => fetchCustomerNotes(customerId, page),
    placeholderData: keepPreviousData,
  });
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: key }),
      queryClient.invalidateQueries({ queryKey: ["crm", "customer", customerId, "history"] }),
    ]);
  const add = useMutation({
    mutationFn: () => addCustomerNote(customerId, draft.trim(), requestKey),
    onSuccess: async () => {
      setDraft("");
      setRequestKey(newKey());
      setPage(1);
      await refresh();
    },
  });
  const withdraw = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      withdrawCustomerNote(customerId, id, reason),
    onSettled: refresh,
  });
  useUnsavedChanges(draft.trim() !== "" || add.isPending);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (draft.trim() && !add.isPending) add.mutate();
  };
  const data = notes.data;
  if (data && !data.available) {
    return (
      <Alert tone="info">
        <span data-testid="notes-unavailable">{t("crm.notes.unavailable")}</span>
      </Alert>
    );
  }
  return (
    <div className="space-y-5" data-testid="customer-notes">
      {canAdd && (
        <form className="space-y-2" onSubmit={submit} noValidate>
          <label className="block space-y-1.5">
            <span className="ui-label">{t("crm.notes.new")}</span>
            <textarea
              className="ui-input w-full"
              rows={3}
              maxLength={NOTE_MAX}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              data-testid="note-draft"
            />
          </label>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="ui-hint">
              {t("crm.notes.internal")} · {draft.length}/{NOTE_MAX}
            </span>
            <Button type="submit" disabled={!draft.trim() || add.isPending}>
              <StickyNote aria-hidden className="size-4" />
              {add.isPending ? t("common.working") : t("crm.notes.add")}
            </Button>
          </div>
          {add.isError && <ErrorAlert error={add.error} />}
        </form>
      )}
      <ErrorAlert error={notes.error ?? withdraw.error} />
      {notes.isPending ? (
        <Spinner />
      ) : data && data.results.length === 0 ? (
        <EmptyState icon={StickyNote}>{t("crm.notes.none")}</EmptyState>
      ) : data ? (
        <ul className="space-y-3">
          {data.results.map((note) => (
            <li
              key={note.id}
              className="rounded-control border border-line p-3 text-sm"
              data-testid="customer-note"
            >
              <p className="break-words whitespace-pre-wrap text-fg">{note.body}</p>
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                <span className="ui-hint">
                  {note.author.full_name} · <DateTimeText value={note.created_at} />
                </span>
                {note.can_withdraw && (
                  <Button
                    variant="secondary"
                    className="px-2 py-1 text-xs"
                    disabled={withdraw.isPending}
                    onClick={() =>
                      void confirm({
                        title: t("crm.notes.withdraw"),
                        message: t("crm.notes.withdrawHint"),
                        confirmLabel: t("crm.notes.withdraw"),
                        tone: "danger",
                        reason: { label: t("crm.notes.withdrawReason"), maxLength: 500 },
                      }).then((answer) => {
                        if (answer.confirmed)
                          withdraw.mutate({ id: note.id, reason: answer.reason });
                      })
                    }
                  >
                    {t("crm.notes.withdraw")}
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : null}
      {data && (
        <Pagination page={page} pageSize={data.page_size} count={data.count} onPage={setPage} />
      )}
      {dialog}
    </div>
  );
}

// --- record history ------------------------------------------------------------------------------
function useHistoryText() {
  const { t } = useTranslation();
  return (entry: HistoryEntry): { title: string; detail: string } => {
    if (entry.kind === "lifecycle") {
      const to = t(`crm.stage.${entry.to_stage ?? ""}`, { defaultValue: entry.to_stage ?? "" });
      const reason = t(`crm.history.reason.${entry.reason ?? ""}`, {
        defaultValue: unrecognised(t, entry.reason),
      });
      return entry.from_stage
        ? {
            title: t("crm.history.stageChanged", {
              from: t(`crm.stage.${entry.from_stage}`, { defaultValue: entry.from_stage }),
              to,
            }),
            detail: reason,
          }
        : { title: t("crm.history.stageSet", { to }), detail: reason };
    }
    if (entry.kind === "staff") {
      return {
        title: t(`crm.history.staff.${entry.action}`, { defaultValue: entry.action }),
        detail: entry.reason ? t("crm.history.withReason", { reason: entry.reason }) : "",
      };
    }
    const operation = t(`crm.history.operation.${entry.operation}`, { defaultValue: "" });
    const title =
      operation ||
      t(`crm.history.entity.${entry.entity}.${entry.action}`, {
        defaultValue: t("crm.history.updated"),
      });
    const fields = entry.changed_fields
      .map((field) => t(`crm.history.field.${field}`, { defaultValue: field }))
      .join(t("crm.history.separator"));
    return { title, detail: fields ? t("crm.history.fields", { fields }) : "" };
  };
}

export function CustomerHistory({ customerId }: { customerId: string }) {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const text = useHistoryText();
  const history = useQuery({
    queryKey: ["crm", "customer", customerId, "history", page],
    queryFn: () => fetchCustomerHistory(customerId, page),
    placeholderData: keepPreviousData,
  });
  const data = history.data;
  return (
    <section data-testid="customer-history">
      <h4 className="mb-3 text-sm font-semibold text-fg">{t("crm.history.title")}</h4>
      <p className="ui-hint mb-3">{t("crm.history.hint")}</p>
      <ErrorAlert error={history.error} />
      {history.isPending ? (
        <Spinner />
      ) : data && data.results.length === 0 ? (
        <EmptyState icon={History}>{t("crm.history.none")}</EmptyState>
      ) : data ? (
        <ol className="space-y-2">
          {data.results.map((entry) => {
            const { title, detail } = text(entry);
            const who = entry.actor_name ?? t("crm.history.system");
            return (
              <li
                key={entry.entry_id}
                className="rounded-control border border-line px-3 py-2 text-sm"
                data-testid="history-entry"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-medium text-fg">{title}</span>
                  <span className="ui-hint">
                    <DateTimeText value={entry.occurred_at} />
                  </span>
                </div>
                {detail && <p className="text-fg-muted">{detail}</p>}
                <p className="ui-hint">
                  {t("crm.history.by", { who })}
                  {entry.source_system &&
                    entry.source_system !== "engagement_center" &&
                    ` · ${t(`crm.source.${entry.source_system}`, { defaultValue: entry.source_system })}`}
                </p>
              </li>
            );
          })}
        </ol>
      ) : null}
      {data && (
        <Pagination page={page} pageSize={data.page_size} count={data.count} onPage={setPage} />
      )}
    </section>
  );
}

function DateTimeText({ value }: { value: string }) {
  const lang = useLang();
  return <span className="whitespace-nowrap tabular-nums">{formatDateTime(value, lang)}</span>;
}
