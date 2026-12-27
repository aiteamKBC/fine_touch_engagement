/** Pieces shared by the quotation, reservation and order pages. */
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Card } from "../../components/ui";
import {
  type DocumentKind,
  type Person,
  reassignDocument,
  useStaff,
} from "../../features/orders/api";
import { ActionError, StaffSelect, TextArea } from "../../features/orders/components";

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
