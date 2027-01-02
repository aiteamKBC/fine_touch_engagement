/** Pieces shared by the quotation, reservation and order pages. */
import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Card, PageHeader, Spinner } from "../../components/ui";
import { AccessError } from "../../features/crm/access";
import {
  type DocumentKind,
  type Person,
  reassignDocument,
  useStaff,
} from "../../features/orders/api";
import { ActionError, StaffSelect, TextArea } from "../../features/orders/components";
import { BackLink } from "./CustomersPages";

/** Supervisors move a document to another employee (with an optional reason). */
export function ReassignControl({
  kind,
  id,
  version,
  current,
  onDone,
}: {
  kind: DocumentKind;
  id: string;
  version: number;
  current: Person | null;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const staff = useStaff();
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const [done, setDone] = useState(false);
  const save = useMutation({
    mutationFn: () =>
      reassignDocument(kind, id, {
        responsible_id: target,
        expected_version: version,
        reason: reason.trim(),
      }),
    onSuccess: () => {
      setTarget("");
      setReason("");
      setDone(true);
      onDone();
    },
  });
  const people = (staff.data?.sales ?? []).filter((p) => p.id !== current?.id);
  return (
    <Card title={t("orders.reassign.title")}>
      <div className="space-y-3" data-testid="reassign">
        {done && <p className="text-sm text-olive">{t("orders.reassign.done")}</p>}
        <StaffSelect
          label={t("orders.reassign.to")}
          people={people}
          value={target}
          onChange={(value) => {
            setDone(false);
            setTarget(value);
          }}
          empty={t("orders.reassign.choose")}
          testId="reassign-target"
        />
        <TextArea
          label={t("orders.reassign.reason")}
          value={reason}
          onChange={setReason}
          maxLength={500}
          rows={2}
        />
        <ActionError error={save.error} />
        <Button
          disabled={!target || save.isPending}
          onClick={() => save.mutate()}
          data-testid="reassign-save"
        >
          {t("orders.reassign.submit")}
        </Button>
      </div>
    </Card>
  );
}

/**
 * Frame of a sales desk record: its own page (header with the way back to the list) or the
 * record drawer, where the drawer header is the way back and the record number heads the content.
 */
export function RecordFrame({
  layout,
  title,
  back,
  query,
  children,
}: {
  layout: "page" | "drawer";
  title: string;
  back: { to: string; label: string };
  query: { error: unknown; isPending: boolean; data: unknown };
  children: ReactNode;
}) {
  const page = layout === "page";
  return (
    <div className={page ? "space-y-6" : "space-y-4"}>
      {page ? (
        <PageHeader title={title} actions={<BackLink to={back.to} label={back.label} />} />
      ) : (
        query.data !== undefined && (
          <h3 className="ui-section-title" data-testid="record-title">
            {title}
          </h3>
        )
      )}
      <AccessError error={query.error} />
      {query.isPending && <Spinner />}
      {query.data !== undefined && children}
    </div>
  );
}
