/**
 * Messaging channels administration (Super Admins with channel management): the connected
 * Facebook pages, Instagram accounts and WhatsApp numbers, the health of the message intake
 * (with reprocessing of messages that could not be processed) and the approved WhatsApp message
 * templates. Access keys are never shown: only whether one is configured. Receiving and sending
 * stay off until switched on here, and sending also needs the organisation-wide switch. Channel
 * managers who also see every conversation handle the data deletion requests on their own tab.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, RotateCcw } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { SideDrawer, useUnsavedChanges } from "../../components/SideDrawer";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { Num } from "../../features/crm/components";
import {
  type ChannelAccount,
  createChannelAccount,
  createTemplate,
  fetchHealth,
  fetchTemplates,
  fetchWebhookEvents,
  MESSAGING_KEY,
  type MessageTemplate,
  reprocessEvent,
  updateChannelAccount,
  updateTemplate,
  useChannelAccounts,
} from "../../features/messaging/api";
import { DateTimeText, HealthBadge, useMessagingLabel } from "../../features/messaging/components";
import { usePrivacyAccess } from "../../features/messaging/privacy";
import { FormActions, SelectField, TextArea } from "../../features/orders/components";
import { formatNumber } from "../../lib/format";
import { DeletionRequestsSection } from "./DeletionRequestsSection";

const TABS = ["accounts", "health", "templates", "privacy"] as const;
type Tab = (typeof TABS)[number];
const PLATFORMS = ["facebook", "instagram", "whatsapp"];
const ACCOUNT_STATES = ["disabled", "active", "paused"];
const TEMPLATE_CATEGORIES = ["utility", "marketing", "authentication"];
const TEMPLATE_STATES = ["approved", "pending", "rejected", "paused", "disabled"];

export function MessagingAdminPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const privacy = usePrivacyAccess();
  const tabs = TABS.filter((key) => key !== "privacy" || privacy);
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && tabs.includes(raw) ? raw : "accounts";
  return (
    <div className="space-y-4" data-testid="messaging-admin">
      <PageHeader title={t("messaging.admin.title")} description={t("messaging.admin.subtitle")} />
      <div
        role="tablist"
        aria-label={t("messaging.admin.title")}
        className="flex gap-1 overflow-x-auto border-b border-line"
      >
        {tabs.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setParams(key === "accounts" ? {} : { tab: key }, { replace: true })}
            className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
              tab === key
                ? "border-walnut text-fg"
                : "border-transparent text-fg-muted hover:text-fg"
            }`}
            data-testid={`admin-tab-${key}`}
          >
            {t(`messaging.admin.tabs.${key}`)}
          </button>
        ))}
      </div>
      {tab === "accounts" && <Accounts />}
      {tab === "health" && <Health />}
      {tab === "templates" && <Templates />}
      {tab === "privacy" && <DeletionRequestsSection />}
    </div>
  );
}

function YesNo({ value }: { value: boolean }) {
  const { t } = useTranslation();
  return (
    <Badge tone={value ? "green" : "neutral"}>{value ? t("common.yes") : t("common.no")}</Badge>
  );
}

// --- channel accounts --------------------------------------------------------------------------
function Accounts() {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const accounts = useChannelAccounts();
  const [editing, setEditing] = useState<ChannelAccount | "new" | null>(null);
  return (
    <Card
      title={t("messaging.admin.accounts.title")}
      actions={
        <Button onClick={() => setEditing("new")} data-testid="account-add">
          <Plus aria-hidden className="size-4" />
          {t("messaging.admin.accounts.add")}
        </Button>
      }
    >
      <p className="ui-hint mb-3">{t("messaging.admin.accounts.hint")}</p>
      <ErrorAlert error={accounts.error} />
      {accounts.isPending && <Spinner />}
      {accounts.data && accounts.data.length === 0 && (
        <EmptyState>{t("messaging.admin.accounts.empty")}</EmptyState>
      )}
      {accounts.data && accounts.data.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="accounts-table">
            <thead>
              <tr>
                <th>{t("messaging.admin.accounts.name")}</th>
                <th>{t("messaging.admin.accounts.platform")}</th>
                <th>{t("messaging.admin.accounts.status")}</th>
                <th>{t("messaging.admin.accounts.receiving")}</th>
                <th>{t("messaging.admin.accounts.sending")}</th>
                <th>{t("messaging.admin.accounts.keyConfigured")}</th>
                <th>{t("messaging.admin.accounts.health")}</th>
                <th>{t("messaging.admin.accounts.lastEvent")}</th>
                <th>
                  <span className="sr-only">{t("team.col.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {accounts.data.map((account) => (
                <tr key={account.id} data-testid={`account-${account.id}`}>
                  <td className="font-medium">{account.display_name || "—"}</td>
                  <td>{label("platform", account.platform)}</td>
                  <td>{label("accountState", account.status)}</td>
                  <td>
                    <YesNo value={account.receive_enabled} />
                  </td>
                  <td>
                    <YesNo value={account.effective_sending ?? account.sending_enabled} />
                    {account.sending_enabled && account.effective_sending === false && (
                      <span className="mt-0.5 block text-xs text-fg-muted">
                        {t("messaging.admin.accounts.sendingHeld")}
                      </span>
                    )}
                  </td>
                  <td>
                    <YesNo value={account.token_configured} />
                  </td>
                  <td>
                    <HealthBadge state={account.health_state} />
                  </td>
                  <td>
                    <DateTimeText value={account.last_event_at} />
                  </td>
                  <td className="text-end">
                    <Button
                      variant="secondary"
                      className="!px-2 !py-1 text-xs"
                      onClick={() => setEditing(account)}
                      data-testid={`account-edit-${account.id}`}
                    >
                      <Pencil aria-hidden className="size-3.5" />
                      {t("messaging.admin.edit")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SideDrawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={
          editing === "new"
            ? t("messaging.admin.accounts.add")
            : t("messaging.admin.accounts.editTitle")
        }
        testId="account-drawer"
      >
        {editing !== null && (
          <AccountForm
            key={editing === "new" ? "new" : editing.id}
            account={editing === "new" ? null : editing}
            onDone={() => setEditing(null)}
          />
        )}
      </SideDrawer>
    </Card>
  );
}

function AccountForm({ account, onDone }: { account: ChannelAccount | null; onDone: () => void }) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const queryClient = useQueryClient();
  const [platform, setPlatform] = useState(account?.platform ?? "facebook");
  const [externalId, setExternalId] = useState(account?.external_id ?? "");
  const [businessId, setBusinessId] = useState(account?.business_account_id ?? "");
  const [name, setName] = useState(account?.display_name ?? "");
  const [status, setStatus] = useState(account?.status ?? "disabled");
  const [receive, setReceive] = useState(account?.receive_enabled ?? false);
  const [sending, setSending] = useState(account?.sending_enabled ?? false);
  const [credentialRef, setCredentialRef] = useState(account?.credential_ref ?? "");
  const dirty =
    account === null
      ? externalId !== "" || name !== ""
      : name !== account.display_name ||
        status !== account.status ||
        receive !== account.receive_enabled ||
        sending !== account.sending_enabled ||
        credentialRef !== account.credential_ref;
  const save = useMutation({
    mutationFn: () =>
      account === null
        ? createChannelAccount({
            platform,
            external_id: externalId.trim(),
            display_name: name.trim(),
            ...(businessId.trim() ? { business_account_id: businessId.trim() } : {}),
            ...(credentialRef.trim() ? { credential_ref: credentialRef.trim() } : {}),
          })
        : updateChannelAccount(account.id, {
            display_name: name.trim(),
            status,
            receive_enabled: receive,
            sending_enabled: sending,
            credential_ref: credentialRef.trim(),
            version: account.version,
          }),
    onSuccess: onDone,
    onSettled: () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
  });
  useUnsavedChanges(dirty && !save.isSuccess);
  const ready = name.trim() !== "" && (account !== null || externalId.trim() !== "");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready && !save.isPending) save.mutate();
  };
  return (
    <form className="space-y-3" onSubmit={submit} noValidate data-testid="account-form">
      {account === null ? (
        <>
          <SelectField
            label={t("messaging.admin.accounts.platform")}
            value={platform}
            onChange={setPlatform}
            options={PLATFORMS.map((code) => [code, label("platform", code)])}
          />
          <label className="block space-y-1">
            <span className="ui-label">{t("messaging.admin.accounts.externalId")}</span>
            <input
              className="ui-input w-full"
              dir="ltr"
              maxLength={64}
              value={externalId}
              onChange={(event) => setExternalId(event.target.value)}
              data-testid="account-external-id"
            />
          </label>
          {platform === "whatsapp" && (
            <label className="block space-y-1">
              <span className="ui-label">{t("messaging.admin.accounts.businessAccount")}</span>
              <input
                className="ui-input w-full"
                dir="ltr"
                maxLength={64}
                value={businessId}
                onChange={(event) => setBusinessId(event.target.value)}
              />
            </label>
          )}
        </>
      ) : (
        <p className="text-sm text-fg-muted">
          {label("platform", account.platform)} · <bdi dir="ltr">{account.external_id}</bdi>
        </p>
      )}
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.admin.accounts.name")}</span>
        <input
          className="ui-input w-full"
          maxLength={120}
          value={name}
          onChange={(event) => setName(event.target.value)}
          data-testid="account-name"
        />
      </label>
      {account !== null && (
        <>
          <SelectField
            label={t("messaging.admin.accounts.status")}
            value={status}
            onChange={setStatus}
            options={ACCOUNT_STATES.map((code) => [code, label("accountState", code)])}
            testId="account-status"
          />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={receive}
              onChange={(event) => setReceive(event.target.checked)}
              data-testid="account-receive"
            />
            {t("messaging.admin.accounts.receiveLabel")}
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={sending}
              onChange={(event) => setSending(event.target.checked)}
              data-testid="account-sending"
            />
            {t("messaging.admin.accounts.sendingLabel")}
          </label>
          <p className="ui-hint">{t("messaging.admin.accounts.sendingHint")}</p>
        </>
      )}
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.admin.accounts.keyReference")}</span>
        <input
          className="ui-input w-full"
          dir="ltr"
          maxLength={64}
          value={credentialRef}
          onChange={(event) => setCredentialRef(event.target.value)}
        />
        <span className="ui-hint block">{t("messaging.admin.accounts.keyReferenceHint")}</span>
      </label>
      {account !== null && (
        <p className="text-sm">
          {t("messaging.admin.accounts.keyConfigured")}: <YesNo value={account.token_configured} />
        </p>
      )}
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onDone}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!ready || save.isPending} data-testid="account-save">
          {save.isPending ? t("common.working") : t("messaging.admin.save")}
        </Button>
      </FormActions>
    </form>
  );
}

// --- integration health ------------------------------------------------------------------------
function Health() {
  const { t } = useTranslation();
  const lang = useLang();
  const label = useMessagingLabel();
  const queryClient = useQueryClient();
  const health = useQuery({
    queryKey: [...MESSAGING_KEY, "health"],
    queryFn: fetchHealth,
    refetchInterval: 60_000,
  });
  const events = useQuery({
    queryKey: [...MESSAGING_KEY, "events", "failed"],
    queryFn: () => fetchWebhookEvents({ status: "failed" }),
  });
  const reprocess = useMutation({
    mutationFn: reprocessEvent,
    onSettled: () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
  });
  const global = health.data?.global;
  const retention = (days: number | null) =>
    days === null
      ? "—"
      : days > 0
        ? t("messaging.admin.health.retentionDays", {
            count: days,
            value: formatNumber(days, lang),
          })
        : t("messaging.admin.health.retentionUndecided");
  return (
    <div className="space-y-4" data-testid="messaging-health">
      <ErrorAlert error={health.error} />
      {health.isPending && <Spinner />}
      {global && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <HealthCard
            label={t("messaging.admin.health.service")}
            value={label("serviceMode", global.provider)}
            good={global.provider === "meta"}
            testId="health-service"
          />
          <HealthCard
            label={t("messaging.admin.health.receiving")}
            value={global.webhooks_enabled ? t("messaging.admin.on") : t("messaging.admin.off")}
            good={global.webhooks_enabled}
          />
          <HealthCard
            label={t("messaging.admin.health.keys")}
            value={
              global.secrets_configured
                ? t("messaging.admin.health.configured")
                : t("messaging.admin.health.notConfigured")
            }
            good={global.secrets_configured}
          />
          <HealthCard
            label={t("messaging.admin.health.sending")}
            value={global.live_sending ? t("messaging.admin.on") : t("messaging.admin.off")}
            good={global.live_sending}
            testId="health-sending"
          />
          <HealthCard
            label={t("messaging.admin.health.assistance")}
            value={label("assistanceMode", global.ai_engine)}
            good={global.ai_engine !== "disabled"}
          />
          <HealthCard
            label={t("messaging.admin.health.automation")}
            value={
              global.automation_configured
                ? t("messaging.admin.health.configured")
                : t("messaging.admin.health.notConfigured")
            }
            good={global.automation_configured}
          />
        </div>
      )}
      {health.data && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3" data-testid="health-events">
          <HealthCard
            label={t("messaging.admin.health.events24h")}
            value={formatNumber(health.data.events.events_24h, lang)}
            good={health.data.events.events_24h > 0}
            testId="health-events-24h"
          />
          <HealthCard
            label={t("messaging.admin.health.failedEvents")}
            value={formatNumber(health.data.events.failed, lang)}
            good={health.data.events.failed === 0}
            testId="health-events-failed"
          />
          <HealthCard
            label={t("messaging.admin.health.pendingRetries")}
            value={formatNumber(health.data.events.pending_retries, lang)}
            good={health.data.events.pending_retries === 0}
            testId="health-events-retries"
          />
        </div>
      )}
      {global && (
        <Card title={t("messaging.admin.health.privacyTitle")}>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="health-privacy">
            <HealthCard
              label={t("messaging.admin.health.activation")}
              value={global.activation_approved ? t("common.yes") : t("common.no")}
              good={global.activation_approved}
              testId="health-activation"
            />
            <HealthCard
              label={t("messaging.admin.health.erasure")}
              value={global.erasure_enabled ? t("common.yes") : t("common.no")}
              good={global.erasure_enabled}
              testId="health-erasure"
            />
            <HealthCard
              label={t("messaging.admin.health.messageRetention")}
              value={retention(global.message_retention_days)}
              good={Boolean(global.message_retention_days)}
              testId="health-message-retention"
            />
            <HealthCard
              label={t("messaging.admin.health.payloadRetention")}
              value={retention(global.raw_payload_retention_days)}
              good={Boolean(global.raw_payload_retention_days)}
              testId="health-payload-retention"
            />
          </div>
        </Card>
      )}
      {health.data && (
        <Card title={t("messaging.admin.health.accountsTitle")}>
          {health.data.accounts.length === 0 ? (
            <p className="ui-hint">{t("messaging.admin.accounts.empty")}</p>
          ) : (
            <div className="ui-table-wrap">
              <table className="ui-table" data-testid="health-accounts">
                <thead>
                  <tr>
                    <th>{t("messaging.admin.accounts.name")}</th>
                    <th>{t("messaging.admin.accounts.health")}</th>
                    <th>{t("messaging.admin.accounts.lastEvent")}</th>
                    <th>{t("messaging.admin.health.sendFailures")}</th>
                    <th>{t("messaging.admin.health.leadsWaiting")}</th>
                  </tr>
                </thead>
                <tbody>
                  {health.data.accounts.map((row) => (
                    <tr key={row.id}>
                      <td className="font-medium">
                        {row.display_name || "—"}
                        <span className="block text-xs text-fg-muted">
                          {label("platform", row.platform)}
                        </span>
                      </td>
                      <td>
                        <HealthBadge state={row.health_state} />
                      </td>
                      <td>
                        <DateTimeText value={row.last_event_at} />
                      </td>
                      <td className={row.outbound_failed_24h > 0 ? "text-danger" : ""}>
                        <Num value={row.outbound_failed_24h} />
                      </td>
                      <td>
                        <Num value={row.leads_waiting} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      <Card title={t("messaging.admin.health.failedTitle")}>
        <p className="ui-hint mb-3">{t("messaging.admin.health.failedHint")}</p>
        <ErrorAlert error={events.error} />
        {events.isPending && <Spinner />}
        {events.data && events.data.results.length === 0 && (
          <p className="ui-hint" data-testid="failed-events-empty">
            {t("messaging.admin.health.noFailed")}
          </p>
        )}
        {events.data && events.data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="failed-events">
              <thead>
                <tr>
                  <th>{t("messaging.admin.health.receivedAt")}</th>
                  <th>{t("messaging.admin.health.source")}</th>
                  <th>{t("messaging.admin.health.attempts")}</th>
                  <th>{t("messaging.admin.health.problem")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {events.data.results.map((event) => (
                  <tr key={event.id} data-testid={`failed-event-${event.id}`}>
                    <td>
                      <DateTimeText value={event.received_at} />
                    </td>
                    <td>{label("eventSource", event.source)}</td>
                    <td>
                      <Num value={event.attempts} />
                    </td>
                    <td>
                      {t(`messaging.eventErrors.${event.last_error}`, {
                        defaultValue: t("messaging.eventErrors.generic"),
                      })}
                    </td>
                    <td className="text-end">
                      <Button
                        variant="secondary"
                        className="!px-2 !py-1 text-xs"
                        onClick={() => reprocess.mutate(event.id)}
                        disabled={reprocess.isPending}
                        data-testid={`reprocess-${event.id}`}
                      >
                        <RotateCcw aria-hidden className="size-3.5" />
                        {t("messaging.admin.health.reprocess")}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {reprocess.isSuccess && (
          <Alert tone="success">{t("messaging.admin.health.reprocessed")}</Alert>
        )}
        {reprocess.isError && <ErrorAlert error={reprocess.error} />}
      </Card>
    </div>
  );
}

function HealthCard({
  label,
  value,
  good,
  testId,
}: {
  label: string;
  value: string;
  good: boolean;
  testId?: string;
}) {
  return (
    <div
      className="rounded-card border border-line bg-surface p-3 shadow-card"
      data-testid={testId}
    >
      <p className="text-xs font-medium text-fg-muted">{label}</p>
      <p className="mt-1 flex items-center gap-1.5 text-sm font-semibold">
        <span
          aria-hidden
          className={`size-2 shrink-0 rounded-full ${good ? "bg-olive" : "bg-fg-muted/50"}`}
        />
        {value}
      </p>
    </div>
  );
}

// --- message templates -------------------------------------------------------------------------
function Templates() {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const templates = useQuery({
    queryKey: [...MESSAGING_KEY, "templates"],
    queryFn: fetchTemplates,
  });
  const [editing, setEditing] = useState<MessageTemplate | "new" | null>(null);
  return (
    <Card
      title={t("messaging.admin.templates.title")}
      actions={
        <Button onClick={() => setEditing("new")} data-testid="template-add">
          <Plus aria-hidden className="size-4" />
          {t("messaging.admin.templates.add")}
        </Button>
      }
    >
      <p className="ui-hint mb-3">{t("messaging.admin.templates.hint")}</p>
      <ErrorAlert error={templates.error} />
      {templates.isPending && <Spinner />}
      {templates.data && templates.data.length === 0 && (
        <EmptyState>{t("messaging.admin.templates.empty")}</EmptyState>
      )}
      {templates.data && templates.data.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="templates-table">
            <thead>
              <tr>
                <th>{t("messaging.admin.templates.name")}</th>
                <th>{t("messaging.admin.templates.account")}</th>
                <th>{t("messaging.admin.templates.language")}</th>
                <th>{t("messaging.admin.templates.category")}</th>
                <th>{t("messaging.admin.templates.status")}</th>
                <th>{t("messaging.admin.templates.parameters")}</th>
                <th>
                  <span className="sr-only">{t("team.col.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {templates.data.map((template) => (
                <tr key={template.id}>
                  <td className="font-medium">
                    <bdi dir="ltr">{template.name}</bdi>
                  </td>
                  <td>{template.channel_account?.display_name || "—"}</td>
                  <td>{template.language}</td>
                  <td>{label("templateCategory", template.category)}</td>
                  <td>{label("templateState", template.status)}</td>
                  <td>
                    <Num value={template.parameter_count} />
                  </td>
                  <td className="text-end">
                    <Button
                      variant="secondary"
                      className="!px-2 !py-1 text-xs"
                      onClick={() => setEditing(template)}
                    >
                      <Pencil aria-hidden className="size-3.5" />
                      {t("messaging.admin.edit")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SideDrawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={
          editing === "new"
            ? t("messaging.admin.templates.add")
            : t("messaging.admin.templates.editTitle")
        }
        testId="template-drawer"
      >
        {editing !== null && (
          <TemplateForm
            key={editing === "new" ? "new" : editing.id}
            template={editing === "new" ? null : editing}
            onDone={() => setEditing(null)}
          />
        )}
      </SideDrawer>
    </Card>
  );
}

function TemplateForm({
  template,
  onDone,
}: {
  template: MessageTemplate | null;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const queryClient = useQueryClient();
  const accounts = useChannelAccounts();
  const whatsapp = (accounts.data ?? []).filter((account) => account.platform === "whatsapp");
  const [accountId, setAccountId] = useState(template?.channel_account?.id ?? "");
  const [name, setName] = useState(template?.name ?? "");
  const [language, setLanguage] = useState(template?.language ?? "ar");
  const [category, setCategory] = useState(template?.category || "utility");
  const [status, setStatus] = useState(template?.status || "approved");
  const [preview, setPreview] = useState(template?.body_preview ?? "");
  const [count, setCount] = useState(String(template?.parameter_count ?? 0));
  const save = useMutation({
    mutationFn: () => {
      const parameterCount = Math.max(0, Number.parseInt(count, 10) || 0);
      return template === null
        ? createTemplate({
            channel_account_id: accountId,
            name: name.trim(),
            language: language.trim(),
            category,
            status,
            body_preview: preview,
            parameter_count: parameterCount,
          })
        : updateTemplate(template.id, {
            category,
            status,
            body_preview: preview,
            parameter_count: parameterCount,
            version: template.version,
          });
    },
    onSuccess: onDone,
    onSettled: () => queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
  });
  useUnsavedChanges(
    !save.isSuccess &&
      (template === null
        ? name !== "" || preview !== ""
        : preview !== template.body_preview || status !== template.status),
  );
  const ready =
    template !== null || (accountId !== "" && name.trim() !== "" && language.trim() !== "");
  return (
    <form
      className="space-y-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !save.isPending) save.mutate();
      }}
      data-testid="template-form"
    >
      {template === null ? (
        <>
          <SelectField
            label={t("messaging.admin.templates.account")}
            value={accountId}
            onChange={setAccountId}
            empty={t("messaging.admin.templates.chooseAccount")}
            options={whatsapp.map((account) => [account.id, account.display_name || "—"])}
          />
          <label className="block space-y-1">
            <span className="ui-label">{t("messaging.admin.templates.name")}</span>
            <input
              className="ui-input w-full"
              dir="ltr"
              maxLength={120}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label className="block space-y-1">
            <span className="ui-label">{t("messaging.admin.templates.language")}</span>
            <input
              className="ui-input w-full"
              dir="ltr"
              maxLength={10}
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
            />
          </label>
        </>
      ) : (
        <p className="text-sm text-fg-muted">
          <bdi dir="ltr">{template.name}</bdi> · {template.language}
        </p>
      )}
      <SelectField
        label={t("messaging.admin.templates.category")}
        value={category}
        onChange={setCategory}
        options={TEMPLATE_CATEGORIES.map((code) => [code, label("templateCategory", code)])}
      />
      <SelectField
        label={t("messaging.admin.templates.status")}
        value={status}
        onChange={setStatus}
        options={TEMPLATE_STATES.map((code) => [code, label("templateState", code)])}
      />
      <TextArea
        label={t("messaging.admin.templates.preview")}
        value={preview}
        onChange={setPreview}
        maxLength={1024}
        rows={4}
      />
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.admin.templates.parameters")}</span>
        <input
          type="number"
          min={0}
          max={20}
          className="ui-input w-24"
          value={count}
          onChange={(event) => setCount(event.target.value)}
        />
        <span className="ui-hint block">{t("messaging.admin.templates.parametersHint")}</span>
      </label>
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onDone}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!ready || save.isPending}>
          {t("messaging.admin.save")}
        </Button>
      </FormActions>
    </form>
  );
}
