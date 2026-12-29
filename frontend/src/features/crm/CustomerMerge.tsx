/**
 * Customer merge on the customer profile (owner approval 2026-12-28, Super Admin only).
 *
 * The customer shown on the page is the one kept. The Super Admin searches for the duplicate,
 * reviews both records and every affected relationship side by side, writes the reason and
 * confirms. The duplicate is never deleted: it is marked as merged and points to this customer,
 * and its orders, payments, quotations, follow-ups, notes and history appear here. Every rule is
 * checked again by the server (permission, versions, reason, both customers active).
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitMerge, Undo2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useConfirm } from "../../components/ConfirmDialog";
import { Alert, Button, ErrorAlert, Spinner } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { useLang } from "../calls/components";
import {
  type CustomerProfile,
  fetchCustomers,
  fetchMergePreview,
  fetchMergeReversalPreview,
  type Interaction,
  type MergePreview,
  type MergeRecord,
  type MergeReversalPreview,
  mergeCustomers,
  reverseMerge,
} from "./api";
import { StageBadge } from "./components";
import { RecordLink } from "./drill";

export const MERGE_REASON_MIN = 10;
export const MERGE_REASON_MAX = 500;

/** The relationship rows of the preview, in display order. */
export const MERGE_RELATIONSHIPS = [
  "contact_points",
  "addresses",
  "website_links",
  "website_sales",
  "historical_sales",
  "native_orders",
  "native_payments",
  "quotations",
  "reservations",
  "service_cases",
  "opportunities",
  "open_follow_ups",
  "call_outcomes",
  "notes",
  "interactions",
  "open_identity_reviews",
] as const;

/** Shown on a merged customer's profile: where its records are now. */
export function MergedNotice({ customer }: { customer: CustomerProfile["customer"] }) {
  const { t } = useTranslation();
  if (customer.status !== "merged" || !customer.merged_into_id) return null;
  return (
    <Alert tone="warning">
      <span data-testid="customer-merged">
        {t("crm.merge.mergedNotice")}{" "}
        <RecordLink to={{ kind: "customer", id: customer.merged_into_id }}>
          {customer.merged_into_name || t("crm.customers.unnamed")}
        </RecordLink>
      </span>
    </Alert>
  );
}

export function MergeHistory({
  merges,
  customerId,
  canReverse = false,
}: {
  merges: MergeRecord[];
  customerId: string;
  canReverse?: boolean;
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const [reversing, setReversing] = useState<string | null>(null);
  if (merges.length === 0) return null;
  return (
    <section className="space-y-2" data-testid="merge-history">
      <h4 className="text-sm font-semibold text-fg">{t("crm.merge.history")}</h4>
      <ul className="space-y-2 text-sm">
        {merges.map((m) => {
          const received = m.target_customer_id === customerId;
          return (
            <li key={m.id} className="space-y-2 text-fg-muted" data-testid="merge-history-item">
              <div>
                <span>{formatDateTime(m.merged_at, lang)}</span>
                {" · "}
                {received ? (
                  <>
                    {t("crm.merge.receivedFrom")}{" "}
                    <RecordLink to={{ kind: "customer", id: m.source_customer_id }}>
                      {m.source_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  </>
                ) : (
                  <>
                    {t("crm.merge.mergedInto")}{" "}
                    <RecordLink to={{ kind: "customer", id: m.target_customer_id }}>
                      {m.target_name || t("crm.customers.unnamed")}
                    </RecordLink>
                  </>
                )}
                {" · "}
                <span>{m.reason}</span>
                {m.reversed_at && (
                  <span data-testid="merge-reversed">
                    {" · "}
                    {t("crm.merge.reversal.reversedOn", {
                      date: formatDateTime(m.reversed_at, lang),
                    })}
                    {m.reversal_reason ? <> · {m.reversal_reason}</> : null}
                  </span>
                )}
              </div>
              {canReverse && !m.reversed_at && reversing !== m.id && (
                <Button
                  variant="secondary"
                  onClick={() => setReversing(m.id)}
                  data-testid="merge-reverse-open"
                >
                  <Undo2 aria-hidden className="size-4" />
                  {t("crm.merge.reversal.open")}
                </Button>
              )}
              {canReverse && !m.reversed_at && reversing === m.id && (
                <MergeReversalPanel mergeId={m.id} onClose={() => setReversing(null)} />
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Restores the merged customer and moves back the records it had (Super Admin, audited). */
function MergeReversalPanel({ mergeId, onClose }: { mergeId: string; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [reason, setReason] = useState("");
  const [done, setDone] = useState(false);
  const preview = useQuery({
    queryKey: ["crm", "merge-reversal-preview", mergeId],
    queryFn: () => fetchMergeReversalPreview(mergeId),
  });
  const run = useMutation({
    mutationFn: (p: MergeReversalPreview) =>
      reverseMerge(mergeId, {
        source_version: p.source.version,
        target_version: p.target.version,
        reason: reason.trim(),
      }),
    onSuccess: async () => {
      setDone(true);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["crm", "customer"] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "customers"] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
      ]);
    },
  });
  const data = preview.data;
  const blocked = !data || data.blockers.length > 0;
  const reasonOk = reason.trim().length >= MERGE_REASON_MIN;

  const ask = async () => {
    if (!data) return;
    const answer = await confirm({
      title: t("crm.merge.reversal.confirmTitle"),
      message: t("crm.merge.reversal.confirmMessage", {
        restored: data.source.display_name || t("crm.customers.unnamed"),
        kept: data.target.display_name || t("crm.customers.unnamed"),
      }),
      confirmLabel: t("crm.merge.reversal.confirm"),
      tone: "danger",
    });
    if (answer.confirmed) run.mutate(data);
  };

  if (done) {
    return (
      <Alert tone="success">
        <span data-testid="merge-reverse-done">{t("crm.merge.reversal.done")}</span>
      </Alert>
    );
  }
  return (
    <div className="ui-card space-y-3 p-4" data-testid="merge-reversal">
      <p className="ui-hint">{t("crm.merge.reversal.hint")}</p>
      {preview.isPending && <Spinner />}
      {preview.isError && <ErrorAlert error={preview.error} />}
      {data && (
        <>
          {data.blockers.map((code) => (
            <Alert key={code} tone="error">
              <span data-testid={`merge-reversal-blocker-${code}`}>
                {t(`crm.merge.reversal.blocker.${code}`, {
                  defaultValue: t("crm.merge.blocker.other"),
                })}
              </span>
            </Alert>
          ))}
          {data.warnings.map((code) => (
            <Alert key={code} tone="warning">
              <span data-testid={`merge-reversal-warning-${code}`}>
                {t(`crm.merge.reversal.warning.${code}`, {
                  defaultValue: t("crm.merge.warning.other"),
                })}
              </span>
            </Alert>
          ))}
          <table className="ui-table w-full text-sm">
            <thead>
              <tr>
                <th scope="col">{t("crm.merge.field")}</th>
                <th scope="col">{t("crm.merge.reversal.restored")}</th>
                <th scope="col">{t("crm.merge.reversal.notRestored")}</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(data.restores).map((key) => (
                <tr key={key} data-testid={`merge-reversal-row-${key}`}>
                  <th scope="row">{t(`crm.merge.relationship.${key}`)}</th>
                  <td>{data.restores[key]}</td>
                  <td>{data.not_restored[key] ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="ui-hint">{t("crm.merge.reversal.recordsReturn")}</p>
          {data.blockers.length === 0 && (
            <label className="block space-y-1 text-sm">
              <span className="font-medium text-fg">{t("crm.merge.reason")}</span>
              <textarea
                className="ui-input min-h-20 w-full"
                value={reason}
                maxLength={MERGE_REASON_MAX}
                onChange={(e) => setReason(e.target.value)}
                data-testid="merge-reversal-reason"
              />
              <span className="ui-hint">
                {t("crm.merge.reasonHint", { min: MERGE_REASON_MIN })}
              </span>
            </label>
          )}
        </>
      )}
      {run.isError && <ErrorAlert error={run.error} />}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="danger"
          disabled={blocked || !reasonOk || run.isPending}
          onClick={() => void ask()}
          data-testid="merge-reversal-confirm"
        >
          <Undo2 aria-hidden className="size-4" />
          {t("crm.merge.reversal.confirm")}
        </Button>
        <Button variant="secondary" onClick={onClose} data-testid="merge-reversal-cancel">
          {t("common.cancel")}
        </Button>
      </div>
      {dialog}
    </div>
  );
}

export function CustomerMergeAction({
  customer,
  canMerge,
}: {
  customer: CustomerProfile["customer"];
  canMerge: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (!canMerge || customer.status !== "active") return null;
  return (
    <div className="space-y-3" data-testid="customer-merge">
      {!open ? (
        <Button variant="secondary" onClick={() => setOpen(true)} data-testid="customer-merge-open">
          <GitMerge aria-hidden className="size-4" />
          {t("crm.merge.open")}
        </Button>
      ) : (
        <MergePanel customer={customer} onClose={() => setOpen(false)} />
      )}
    </div>
  );
}

/**
 * The merge panel itself ("Merge customers"), for placement from a profile menu: render it when
 * the menu item is chosen and close it with `onClose`. Show it only to holders of
 * `business.merge_customers` on an active customer, as `CustomerMergeAction` does.
 */
export function MergePanel({
  customer,
  onClose,
}: {
  customer: CustomerProfile["customer"];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState(false);
  const term = search.trim();
  const results = useQuery({
    queryKey: ["crm", "merge-search", term],
    queryFn: () => fetchCustomers({ q: term, page_size: 8 }),
    enabled: term.length >= 2,
    placeholderData: keepPreviousData,
  });
  const preview = useQuery({
    queryKey: ["crm", "merge-preview", customer.id, selected],
    queryFn: () => fetchMergePreview(customer.id, selected as string),
    enabled: Boolean(selected),
  });
  const run = useMutation({
    mutationFn: (p: MergePreview) =>
      mergeCustomers(customer.id, {
        merge: p.source.id,
        merge_version: p.source.version,
        keep_version: p.target.version,
        reason: reason.trim(),
      }),
    onSuccess: async () => {
      setDone(true);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["crm", "customer"] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "customers"] }),
        queryClient.invalidateQueries({ queryKey: ["crm", "drill"] }),
      ]);
    },
  });
  const reasonOk = reason.trim().length >= MERGE_REASON_MIN;
  const data = preview.data;
  const blocked = !data || data.blockers.length > 0;
  const candidates = (results.data?.results ?? []).filter((row) => row.customer_id !== customer.id);

  const ask = async () => {
    if (!data) return;
    const answer = await confirm({
      title: t("crm.merge.confirmTitle"),
      message: t("crm.merge.confirmMessage", {
        merged: data.source.display_name || t("crm.customers.unnamed"),
        kept: data.target.display_name || t("crm.customers.unnamed"),
      }),
      confirmLabel: t("crm.merge.confirm"),
      tone: "danger",
    });
    if (answer.confirmed) run.mutate(data);
  };

  if (done) {
    return (
      <Alert tone="success">
        <span data-testid="customer-merge-done">{t("crm.merge.done")}</span>
      </Alert>
    );
  }

  return (
    <section className="ui-card space-y-4 p-4" aria-labelledby="merge-title">
      <div className="space-y-1">
        <h4 id="merge-title" className="text-base font-semibold text-fg">
          {t("crm.merge.title")}
        </h4>
        <p className="ui-hint">{t("crm.merge.hint")}</p>
      </div>
      <label className="block space-y-1 text-sm">
        <span className="font-medium text-fg">{t("crm.merge.search")}</span>
        <input
          className="ui-input w-full"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setSelected(null);
          }}
          placeholder={t("crm.customers.search")}
          data-testid="merge-search"
        />
      </label>
      {term.length >= 2 && !selected && (
        <ul
          className="divide-y divide-line rounded-card border border-line"
          data-testid="merge-results"
        >
          {results.isPending && (
            <li className="px-3 py-2">
              <Spinner />
            </li>
          )}
          {!results.isPending && candidates.length === 0 && (
            <li className="px-3 py-2 text-sm text-fg-muted">{t("crm.merge.noResults")}</li>
          )}
          {candidates.map((row) => (
            <li key={row.customer_id}>
              <button
                type="button"
                className="flex w-full items-center justify-between gap-3 px-3 py-2 text-start text-sm hover:bg-surface-2"
                onClick={() => setSelected(row.customer_id)}
                data-testid="merge-candidate"
              >
                <span className="font-medium text-fg">
                  {row.display_name || t("crm.customers.unnamed")}
                </span>
                <span className="text-fg-muted" dir="ltr">
                  {row.primary_phone ?? ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {selected && preview.isPending && <Spinner />}
      {preview.isError && <ErrorAlert error={preview.error} />}
      {data && <MergeComparison preview={data} />}
      {data && data.blockers.length === 0 && (
        <label className="block space-y-1 text-sm">
          <span className="font-medium text-fg">{t("crm.merge.reason")}</span>
          <textarea
            className="ui-input min-h-20 w-full"
            value={reason}
            maxLength={MERGE_REASON_MAX}
            onChange={(e) => setReason(e.target.value)}
            data-testid="merge-reason"
          />
          <span className="ui-hint">{t("crm.merge.reasonHint", { min: MERGE_REASON_MIN })}</span>
        </label>
      )}
      {run.isError && <ErrorAlert error={run.error} />}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="danger"
          disabled={blocked || !reasonOk || run.isPending}
          onClick={() => void ask()}
          data-testid="merge-confirm"
        >
          <GitMerge aria-hidden className="size-4" />
          {t("crm.merge.confirm")}
        </Button>
        <Button variant="secondary" onClick={onClose} data-testid="merge-cancel">
          {t("common.cancel")}
        </Button>
      </div>
      {dialog}
    </section>
  );
}

export function MergeComparison({ preview }: { preview: MergePreview }) {
  const { t } = useTranslation();
  const sides = [
    { key: "source", label: t("crm.merge.duplicate"), data: preview.source },
    { key: "target", label: t("crm.merge.kept"), data: preview.target },
  ] as const;
  return (
    <div className="space-y-3" data-testid="merge-preview">
      {preview.blockers.map((code) => (
        <Alert key={code} tone="error">
          <span data-testid={`merge-blocker-${code}`}>
            {t(`crm.merge.blocker.${code}`, { defaultValue: t("crm.merge.blocker.other") })}
          </span>
        </Alert>
      ))}
      {preview.warnings.map((code) => (
        <Alert key={code} tone="warning">
          <span data-testid={`merge-warning-${code}`}>
            {t(`crm.merge.warning.${code}`, { defaultValue: t("crm.merge.warning.other") })}
          </span>
        </Alert>
      ))}
      <div className="overflow-x-auto">
        <table className="ui-table w-full text-sm">
          <thead>
            <tr>
              <th scope="col">{t("crm.merge.field")}</th>
              {sides.map((side) => (
                <th key={side.key} scope="col">
                  {side.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">{t("crm.columns.customer")}</th>
              {sides.map((side) => (
                <td key={side.key}>{side.data.display_name || t("crm.customers.unnamed")}</td>
              ))}
            </tr>
            <tr>
              <th scope="row">{t("crm.merge.phone")}</th>
              {sides.map((side) => (
                <td key={side.key} dir="ltr">
                  {side.data.primary_phone ?? "—"}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">{t("crm.merge.email")}</th>
              {sides.map((side) => (
                <td key={side.key} dir="ltr">
                  {side.data.primary_email ?? "—"}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">{t("crm.merge.stage")}</th>
              {sides.map((side) => (
                <td key={side.key}>
                  <StageBadge stage={side.data.lifecycle_stage} />
                </td>
              ))}
            </tr>
            {MERGE_RELATIONSHIPS.filter(
              (key) =>
                preview.source.relationships[key] !== undefined ||
                preview.target.relationships[key] !== undefined,
            ).map((key) => (
              <tr key={key} data-testid={`merge-row-${key}`}>
                <th scope="row">{t(`crm.merge.relationship.${key}`)}</th>
                {sides.map((side) => (
                  <td key={side.key}>{side.data.relationships[key] ?? 0}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-sm text-fg" data-testid="merge-result-stage">
        {t("crm.merge.resultingStage")} <StageBadge stage={preview.resulting_stage} />
      </p>
      <p className="ui-hint">{t("crm.merge.keepsHistory")}</p>
    </div>
  );
}

/** Conversations and messages recorded for this customer (communication platforms). */
export function CustomerInteractions({ interactions }: { interactions: Interaction[] }) {
  const { t } = useTranslation();
  const lang = useLang();
  if (interactions.length === 0) return null;
  return (
    <section className="space-y-2" data-testid="customer-interactions">
      <h4 className="text-sm font-semibold text-fg">{t("crm.interactions.title")}</h4>
      <ul className="space-y-1 text-sm">
        {interactions.map((item) => (
          <li key={item.id} className="text-fg-muted">
            <span>{formatDateTime(item.occurred_at, lang)}</span>
            {" · "}
            <span>
              {t(`crm.interactions.channel.${item.channel}`, {
                defaultValue: t("crm.interactions.channel.other"),
              })}
            </span>
            {" · "}
            <span>{t(`crm.interactions.direction.${item.direction}`)}</span>
            {item.summary ? <> · {item.summary}</> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
