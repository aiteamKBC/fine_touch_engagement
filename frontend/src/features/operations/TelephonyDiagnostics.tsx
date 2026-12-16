/**
 * Telephony and call-routing diagnostics on the System status page (MFA-verified Super Admin;
 * enforced by the server). States and counts only: no credentials, numbers or customer records.
 */
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Badge, Card, ErrorAlert, Spinner } from "../../components/ui";
import { formatDuration } from "../calls/api";
import { PresenceBadge, useLang } from "../calls/components";
import { formatDateTime } from "../../lib/format";
import { DeviceStatusBadge } from "../media/AudioSetup";
import { detectSupport } from "../media/devices";
import { fetchDiagnostics } from "./api";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function timeOf(value: unknown, lang: "ar" | "en"): string {
  if (typeof value === "string") return formatDateTime(value, lang);
  if (value && typeof value === "object" && typeof (value as { at?: unknown }).at === "string") {
    return formatDateTime((value as { at: string }).at, lang);
  }
  return "—";
}

export function TelephonyDiagnostics() {
  const { t } = useTranslation();
  const lang = useLang();
  const diagnostics = useQuery({
    queryKey: ["calls", "diagnostics"],
    queryFn: fetchDiagnostics,
    refetchInterval: 15_000,
  });
  const browser = detectSupport();

  if (diagnostics.isPending) return <Spinner />;
  if (!diagnostics.data) return <ErrorAlert error={diagnostics.error} />;
  const d = diagnostics.data;
  const yes = (value: boolean) => (value ? t("common.yes") : t("common.no"));
  const tone = (state: string) =>
    state === "healthy" ? "green" : state === "unreachable" ? "red" : "amber";

  return (
    <div className="space-y-6" data-testid="telephony-diagnostics">
      <Card
        title={t("diagnostics.telephony")}
        actions={
          <Badge tone={tone(d.telephony.state)}>
            {t(`diagnostics.state.${d.telephony.state}`, { defaultValue: d.telephony.state })}
          </Badge>
        }
      >
        <dl className="ui-dl">
          <Row label={t("diagnostics.adapter")}>
            {d.telephony.is_test_adapter ? t("diagnostics.testAdapter") : d.telephony.adapter}
          </Row>
          <Row label={t("diagnostics.eventEndpoint")}>
            {yes(d.telephony.provider_events.endpoint_enabled)}
          </Row>
          <Row label={t("diagnostics.eventSecret")}>
            {yes(d.telephony.provider_events.secret_configured)}
          </Row>
          <Row label={t("diagnostics.eventsAccepted")}>
            {d.telephony.provider_events.counts.accepted ?? 0}
          </Row>
          <Row label={t("diagnostics.eventsRejected")}>
            {d.telephony.provider_events.counts.rejected ?? 0}
            {d.telephony.provider_events.last_rejection &&
              ` · ${d.telephony.provider_events.last_rejection.reason}`}
          </Row>
          <Row label={t("diagnostics.eventsDuplicate")}>
            {d.telephony.provider_events.counts.duplicate ?? 0}
          </Row>
          <Row label={t("diagnostics.providerErrors")}>
            {String(d.telephony.provider_errors.count ?? 0)}
          </Row>
          <Row label={t("diagnostics.events24h")}>
            {t("diagnostics.eventsSummary", {
              total: d.events_last_24h.total,
              provider: d.events_last_24h.from_provider,
              ignored: d.events_last_24h.not_applied,
            })}
          </Row>
        </dl>
      </Card>

      <Card title={t("diagnostics.routing")}>
        <dl className="ui-dl">
          <Row label={t("diagnostics.queued")}>{d.queue.queued}</Row>
          <Row label={t("diagnostics.ringing")}>{d.queue.ringing}</Row>
          <Row label={t("diagnostics.connected")}>{d.queue.connected}</Row>
          <Row label={t("diagnostics.linesInUse")}>
            {d.queue.lines_in_use} / {String(d.configuration.max_concurrent_calls ?? "—")}
          </Row>
          <Row label={t("diagnostics.oldestWait")}>
            {d.queue.oldest_wait_seconds === null
              ? "—"
              : formatDuration(d.queue.oldest_wait_seconds)}
          </Row>
          <Row label={t("diagnostics.openCallbacks")}>{d.queue.open_callbacks}</Row>
        </dl>
        <div className="ui-table-wrap mt-4">
          <table className="ui-table">
            <thead>
              <tr>
                <th>{t("operations.columns.agent")}</th>
                <th>{t("operations.columns.availability")}</th>
                <th>{t("operations.columns.devices")}</th>
                <th>{t("diagnostics.lastHeartbeat")}</th>
              </tr>
            </thead>
            <tbody>
              {d.agents.rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.full_name}</td>
                  <td>
                    <PresenceBadge state={row.state} />
                  </td>
                  <td>
                    <DeviceStatusBadge status={row.device_status} />
                  </td>
                  <td className="text-fg-muted">{timeOf(row.last_heartbeat_at, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title={t("diagnostics.platform")}>
        <dl className="ui-dl">
          <Row label={t("diagnostics.realtime")}>
            {d.realtime.channel_layer === "configured"
              ? t("diagnostics.realtimeOn")
              : t("diagnostics.realtimeOff")}
          </Row>
          <Row label={t("diagnostics.worker")}>
            {d.worker.broker_configured
              ? t("diagnostics.workerConfigured")
              : t("diagnostics.workerMissing")}
          </Row>
          <Row label={t("diagnostics.lastMaintenance")}>{timeOf(d.worker.last_run, lang)}</Row>
          <Row label={t("diagnostics.directory")}>{d.customer_directory.adapter}</Row>
          <Row label={t("diagnostics.recordingPolicy")}>
            {t(`diagnostics.policy.${d.recordings.capture_policy}`, {
              defaultValue: d.recordings.capture_policy,
            })}
          </Row>
          <Row label={t("diagnostics.recordingStorage")}>{d.recordings.storage}</Row>
          <Row label={t("diagnostics.transcription")}>{d.recordings.transcription_engine}</Row>
        </dl>
      </Card>

      <Card title={t("diagnostics.browser")}>
        <dl className="ui-dl">
          <Row label={t("diagnostics.secureContext")}>{yes(browser.secureContext)}</Row>
          <Row label={t("diagnostics.microphoneApi")}>{yes(browser.microphone)}</Row>
          <Row label={t("diagnostics.outputSelection")}>{yes(browser.outputSelection)}</Row>
          <Row label={t("diagnostics.audioProcessing")}>{yes(browser.audioProcessing)}</Row>
        </dl>
      </Card>

      <Card title={t("diagnostics.configuration")}>
        <dl className="ui-dl">
          {Object.entries(d.configuration).map(([key, value]) => (
            <Row key={key} label={t(`diagnostics.config.${key}`, { defaultValue: key })}>
              {typeof value === "boolean" ? yes(value) : String(value)}
            </Row>
          ))}
        </dl>
      </Card>
      <p className="ui-hint">
        {t("operations.updated", { time: formatDateTime(d.generated_at, lang) })}
      </p>
    </div>
  );
}
