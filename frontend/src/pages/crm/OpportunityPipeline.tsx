/**
 * Sales pipeline of one opportunity: stage and estimated value, closing as lost with a reason,
 * and creating a quotation or an order for it. Winning is recorded by the server when an order
 * is created from the opportunity.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Alert, Button, Card, Field } from "../../components/ui";
import type { OpportunityDetail } from "../../features/crm/api";
import { Money } from "../../features/crm/components";
import { loseOpportunity, updatePipeline, useVocabulary } from "../../features/orders/api";
import {
  ActionError,
  FACTS_CLASS,
  FormActions,
  SelectField,
  TextArea,
  useDeskPermissions,
  useLabel,
  useOptions,
} from "../../features/orders/components";

export function OpportunityPipelineCard({ data }: { data: OpportunityDetail }) {
  const { t } = useTranslation();
  const label = useLabel();
  const options = useOptions();
  const perms = useDeskPermissions();
  const vocabulary = useVocabulary(perms.manage_orders);
  const queryClient = useQueryClient();
  const [knownStage, setKnownStage] = useState(data.stage ?? "new");
  const [stage, setStage] = useState(data.stage ?? "new");
  const [value, setValue] = useState(
    data.estimated_value === null ? "" : String(data.estimated_value),
  );
  const [saved, setSaved] = useState(false);
  const [losing, setLosing] = useState(false);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ["crm", "opportunity", data.id] });
  const pipeline = useMutation({
    mutationFn: () =>
      updatePipeline(data.id, {
        expected_stage: knownStage,
        stage,
        ...(value.trim() ? { estimated_value: value.trim() } : { clear_estimated_value: true }),
      }),
    onSuccess: async (result) => {
      setKnownStage(result.stage);
      setSaved(true);
      await refresh();
    },
  });
  const lose = useMutation({
    mutationFn: () => loseOpportunity(data.id, { reason, note: note.trim() }),
    onSuccess: async () => {
      setLosing(false);
      await refresh();
      await queryClient.invalidateQueries({ queryKey: ["crm", "opportunities"] });
    },
  });
  if (data.status !== "open") {
    return (
      <Card title={t("orders.pipeline.title")}>
        <dl className={FACTS_CLASS} data-testid="opportunity-outcome">
          <div>
            <dt>{t("orders.pipeline.outcome")}</dt>
            <dd>{t(`crm.opportunityStatus.${data.status}`, { defaultValue: data.status })}</dd>
          </div>
          {data.lost_reason && (
            <div>
              <dt>{t("orders.pipeline.lostReason")}</dt>
              <dd>{label("lostReason", data.lost_reason)}</dd>
            </div>
          )}
          {data.close_note && (
            <div className="col-span-2">
              <dt>{t("orders.pipeline.note")}</dt>
              <dd className="whitespace-pre-wrap">{data.close_note}</dd>
            </div>
          )}
        </dl>
      </Card>
    );
  }
  if (!perms.manage_orders) {
    return data.stage ? (
      <Card title={t("orders.pipeline.title")}>
        <dl className={FACTS_CLASS}>
          <div>
            <dt>{t("orders.pipeline.stage")}</dt>
            <dd>{label("stage", data.stage)}</dd>
          </div>
          {data.estimated_value !== null && (
            <div>
              <dt>{t("orders.pipeline.estimatedValue")}</dt>
              <dd>
                <Money value={data.estimated_value} currency="EGP" />
              </dd>
            </div>
          )}
        </dl>
      </Card>
    ) : null;
  }
  const noteRequired = reason === "other";
  return (
    <Card title={t("orders.pipeline.title")}>
      <div className="space-y-3" data-testid="opportunity-pipeline">
        <div className="grid gap-3 sm:grid-cols-2">
          <SelectField
            label={t("orders.pipeline.stage")}
            value={stage}
            onChange={(next) => {
              setSaved(false);
              setStage(next);
            }}
            options={options("stage", vocabulary.data?.opportunity_stages ?? [stage])}
            testId="pipeline-stage"
          />
          <Field
            label={t("orders.pipeline.estimatedValue")}
            type="number"
            min={0}
            step="0.01"
            dir="ltr"
            value={value}
            onChange={(event) => {
              setSaved(false);
              setValue(event.target.value);
            }}
            data-testid="pipeline-value"
          />
        </div>
        {saved && <Alert tone="success">{t("orders.pipeline.saved")}</Alert>}
        <ActionError error={pipeline.error} />
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3 max-sm:[&>*]:flex-1">
          <Button
            disabled={pipeline.isPending}
            onClick={() => pipeline.mutate()}
            data-testid="pipeline-save"
          >
            {t("orders.pipeline.save")}
          </Button>
          {data.customer_id && (
            <>
              <Link
                to={`/crm/quotations/new?customer=${data.customer_id}&opportunity=${data.id}`}
                className="ui-btn-secondary"
                data-testid="opportunity-new-quotation"
              >
                {t("orders.pipeline.createQuotation")}
              </Link>
              <Link
                to={`/crm/orders/new?customer=${data.customer_id}&opportunity=${data.id}`}
                className="ui-btn-secondary"
                data-testid="opportunity-new-order"
              >
                {t("orders.pipeline.createOrder")}
              </Link>
            </>
          )}
          {!losing && (
            <Button variant="danger" onClick={() => setLosing(true)} data-testid="opportunity-lose">
              {t("orders.pipeline.markLost")}
            </Button>
          )}
        </div>
        {losing && (
          <div
            className="space-y-3 rounded-card border border-danger/25 p-3"
            data-testid="lose-form"
          >
            <SelectField
              label={t("orders.pipeline.lostReason")}
              value={reason}
              onChange={setReason}
              empty={t("orders.pipeline.chooseReason")}
              options={options("lostReason", vocabulary.data?.lost_reasons ?? [])}
              testId="lose-reason"
            />
            <TextArea
              label={noteRequired ? t("orders.pipeline.noteRequired") : t("orders.pipeline.note")}
              value={note}
              onChange={setNote}
              maxLength={500}
              rows={2}
              required={noteRequired}
              testId="lose-note"
            />
            <ActionError error={lose.error} />
            <FormActions>
              <Button variant="secondary" onClick={() => setLosing(false)}>
                {t("common.cancel")}
              </Button>
              <Button
                variant="danger"
                disabled={!reason || (noteRequired && !note.trim()) || lose.isPending}
                onClick={() => lose.mutate()}
                data-testid="lose-save"
              >
                {t("orders.pipeline.markLost")}
              </Button>
            </FormActions>
          </div>
        )}
      </div>
    </Card>
  );
}
