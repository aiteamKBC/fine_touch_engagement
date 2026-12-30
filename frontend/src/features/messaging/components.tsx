/**
 * Shared presentation of the unified inbox: permission flags, channel and status badges, the
 * plain-language reason a reply is not possible, the text counter (characters, or bytes where the
 * platform counts bytes) and the Customer 360 conversations section. No business rules here: the
 * server decides what may be sent, by whom and when.
 */
import { useQuery } from "@tanstack/react-query";
import {
  Camera,
  Check,
  CheckCheck,
  CircleAlert,
  Clock,
  MessageCircle,
  MessageSquare,
  MessagesSquare,
} from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Badge, ErrorAlert, Spinner } from "../../components/ui";
import { formatDateTime, formatNumber } from "../../lib/format";
import { unrecognised } from "../../lib/labels";
import { useSession } from "../auth/api";
import { useLang } from "../calls/components";
import {
  fetchMessagingStaff,
  type ConversationRow,
  type TextLimit,
  useCustomerConversations,
  useMessagingVocabulary,
} from "./api";

// --- permissions -------------------------------------------------------------------------------
/** Permission codenames of the unified inbox (the backend enforces each one). */
export const MESSAGING_PERM = {
  handle: "messaging.handle_conversations",
  viewAll: "messaging.view_all_conversations",
  assign: "messaging.assign_conversations",
  manageChannels: "messaging.manage_channels",
  viewMarketing: "messaging.view_marketing",
} as const;

/** Who may open the inbox. */
export const INBOX_READERS = [MESSAGING_PERM.handle, MESSAGING_PERM.viewAll];

export interface MessagingAccess {
  inbox: boolean;
  handle: boolean;
  viewAll: boolean;
  assign: boolean;
  manageChannels: boolean;
  viewMarketing: boolean;
}

/** The signed-in employee's messaging permissions (from the session's permission list). */
export function useMessagingAccess(): MessagingAccess {
  const permissions = useSession().data?.user?.permissions ?? [];
  const has = (permission: string) => permissions.includes(permission);
  return {
    inbox: INBOX_READERS.some(has),
    handle: has(MESSAGING_PERM.handle),
    viewAll: has(MESSAGING_PERM.viewAll),
    assign: has(MESSAGING_PERM.assign),
    manageChannels: has(MESSAGING_PERM.manageChannels),
    viewMarketing: has(MESSAGING_PERM.viewMarketing),
  };
}

/**
 * Employees offered when assigning or transferring work: the operations list for those who
 * supervise operations, otherwise the sales desk list. The server checks the chosen employee.
 */
export function useAssignableStaff(enabled = true) {
  return useQuery({
    queryKey: ["messaging", "staff"],
    queryFn: fetchMessagingStaff,
    enabled,
    staleTime: 300_000,
  });
}

// --- labels ------------------------------------------------------------------------------------
type Tone = "neutral" | "green" | "amber" | "red" | "sky";

/** Translated label of a messaging code (an unknown code is shown as unrecognised). */
/** The server stores "[kind]" as the preview of a message without text (language-neutral);
 * show the translated kind instead (validation 2026-12-29). */
export function useMessagePreview() {
  const label = useMessagingLabel();
  return (preview: string | null | undefined) => {
    const kind = /^\[([a-z_]+)\]$/.exec(preview ?? "")?.[1];
    return kind ? label("kinds", kind) : (preview ?? "");
  };
}

export function useMessagingLabel() {
  const { t } = useTranslation();
  return (group: string, code: string | null | undefined) =>
    code ? t(`messaging.${group}.${code}`, { defaultValue: unrecognised(t, code) }) : "—";
}

const CHANNEL_ICONS: Record<string, typeof MessageCircle> = {
  messenger: MessageSquare,
  facebook_comment: MessageSquare,
  instagram_dm: Camera,
  instagram_comment: Camera,
  whatsapp: MessageCircle,
};

export function MessagingChannelBadge({ channel }: { channel: string }) {
  const label = useMessagingLabel();
  const Icon = CHANNEL_ICONS[channel] ?? MessagesSquare;
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full bg-surface-2 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-walnut"
      data-testid="messaging-channel"
    >
      <Icon aria-hidden className="size-3.5" />
      {label("channel", channel)}
    </span>
  );
}

const STATUS_TONES: Record<string, Tone> = { open: "green", pending: "amber", closed: "neutral" };

export function ConversationStatusBadge({ status }: { status: string }) {
  const label = useMessagingLabel();
  return <Badge tone={STATUS_TONES[status] ?? "neutral"}>{label("status", status)}</Badge>;
}

const HEALTH_TONES: Record<string, Tone> = {
  ok: "green",
  stale: "amber",
  failing: "red",
  unknown: "neutral",
};

export function HealthBadge({ state }: { state: string }) {
  const label = useMessagingLabel();
  return <Badge tone={HEALTH_TONES[state] ?? "neutral"}>{label("health", state)}</Badge>;
}

/** The contact's name as the platform gives it (name, then user name, then masked phone). */
export function useContactName() {
  const { t } = useTranslation();
  return (row: Pick<ConversationRow, "contact">) =>
    row.contact?.display_name ||
    (row.contact?.username ? `@${row.contact.username}` : "") ||
    row.contact?.phone_masked ||
    t("messaging.contact.unknown");
}

/** Why a reply cannot be sent, in plain business language (every policy reason code). */
export function useReasonText() {
  const { t } = useTranslation();
  return (reason: string | null | undefined) =>
    reason
      ? t(`messaging.reasons.${reason}`, { defaultValue: t("messaging.reasons.unknown") })
      : "";
}

export function DateTimeText({ value }: { value: string | null | undefined }) {
  const lang = useLang();
  return (
    <span className="whitespace-nowrap tabular-nums">
      {value ? formatDateTime(value, lang) : "—"}
    </span>
  );
}

/** "3 h 20 min", "12 min" or "45 s" (a duration in seconds, Western digits). */
export function useDuration() {
  const { t } = useTranslation();
  const lang = useLang();
  return (seconds: number | null | undefined) => {
    if (seconds === null || seconds === undefined) return "—";
    const total = Math.max(0, Math.round(seconds));
    if (total < 60) return t("messaging.duration.seconds", { value: formatNumber(total, lang) });
    const minutes = Math.floor(total / 60);
    if (minutes < 60)
      return t("messaging.duration.minutes", { value: formatNumber(minutes, lang) });
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    if (hours < 48)
      return t("messaging.duration.hoursMinutes", {
        hours: formatNumber(hours, lang),
        minutes: formatNumber(rest, lang),
      });
    return t("messaging.duration.days", { value: formatNumber(Math.floor(hours / 24), lang) });
  };
}

export function Percent({ value }: { value: number | null | undefined }) {
  const lang = useLang();
  if (value === null || value === undefined) return <span className="text-fg-muted">—</span>;
  return (
    <span className="tabular-nums">{`${formatNumber(Math.round(value * 10) / 10, lang)}%`}</span>
  );
}

// --- text counter ------------------------------------------------------------------------------
const encoder = new TextEncoder();

/** Length of a text as the platform counts it: characters (code points) or UTF-8 bytes. */
export function measureText(value: string, unit: TextLimit["unit"]): number {
  return unit === "bytes" ? encoder.encode(value).length : Array.from(value).length;
}

export function TextCounter({ value, limit }: { value: string; limit: TextLimit | null }) {
  const { t } = useTranslation();
  const lang = useLang();
  if (!limit) return null;
  const used = measureText(value, limit.unit);
  const over = used > limit.max;
  return (
    <span
      className={`text-xs tabular-nums ${over ? "font-semibold text-danger" : "text-fg-muted"}`}
      data-testid="composer-counter"
      aria-live="polite"
    >
      {t(
        limit.unit === "bytes" ? "messaging.composer.counterBytes" : "messaging.composer.counter",
        {
          used: formatNumber(used, lang),
          max: formatNumber(limit.max, lang),
        },
      )}
    </span>
  );
}

// --- delivery state ----------------------------------------------------------------------------
export function DeliveryState({ status, error }: { status: string; error?: string }) {
  const label = useMessagingLabel();
  const { t } = useTranslation();
  if (!status) return null;
  const icon =
    status === "failed" ? (
      <CircleAlert aria-hidden className="size-3.5 text-danger" />
    ) : status === "read" ? (
      <CheckCheck aria-hidden className="size-3.5 text-olive" />
    ) : status === "delivered" ? (
      <CheckCheck aria-hidden className="size-3.5" />
    ) : status === "sent" ? (
      <Check aria-hidden className="size-3.5" />
    ) : (
      <Clock aria-hidden className="size-3.5" />
    );
  return (
    <span
      className={`inline-flex items-center gap-1 text-xs ${status === "failed" ? "text-danger" : "text-fg-muted"}`}
      data-testid="delivery-state"
    >
      {icon}
      {label("delivery", status)}
      {status === "failed" && error
        ? ` · ${t(`messaging.sendErrors.${error}`, { defaultValue: t("messaging.sendErrors.generic") })}`
        : null}
    </span>
  );
}

// --- Customer 360: conversations ---------------------------------------------------------------
export function CustomerConversations({ customerId }: { customerId: string }) {
  const { t } = useTranslation();
  const query = useCustomerConversations(customerId);
  const preview = useMessagePreview();
  return (
    <section data-testid="customer-conversations">
      <h4 className="mb-3 text-sm font-semibold text-fg">{t("messaging.customer360.title")}</h4>
      <p className="ui-hint mb-3">{t("messaging.customer360.hint")}</p>
      <ErrorAlert error={query.error} />
      {query.isPending && <Spinner />}
      {query.data && query.data.results.length === 0 && (
        <p className="ui-hint" data-testid="customer-no-conversations">
          {t("messaging.customer360.empty")}
        </p>
      )}
      {query.data && query.data.results.length > 0 && (
        <div className="ui-table-wrap">
          <table className="ui-table" data-testid="customer-conversations-table">
            <thead>
              <tr>
                <th>{t("messaging.columns.lastMessage")}</th>
                <th>{t("messaging.columns.channel")}</th>
                <th>{t("messaging.columns.status")}</th>
                <th>{t("messaging.columns.assignee")}</th>
              </tr>
            </thead>
            <tbody>
              {query.data.results.map((row) => (
                <tr key={row.id}>
                  <td>
                    <Link
                      to={`/inbox/${row.id}`}
                      className="ui-link"
                      data-testid={`customer-conversation-${row.id}`}
                    >
                      <DateTimeText value={row.last_message_at} />
                    </Link>
                    {row.last_message_preview && (
                      <span className="mt-0.5 block max-w-md truncate text-xs text-fg-muted">
                        {preview(row.last_message_preview)}
                      </span>
                    )}
                  </td>
                  <td>
                    <MessagingChannelBadge channel={row.channel} />
                  </td>
                  <td>
                    <ConversationStatusBadge status={row.status} />
                  </td>
                  <td>{row.assigned_to?.name || t("messaging.unassigned")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {query.data && query.data.count_hidden > 0 && (
        <p className="ui-hint mt-2" data-testid="customer-conversations-hidden">
          {t("messaging.customer360.hidden", { count: query.data.count_hidden })}
        </p>
      )}
    </section>
  );
}

/** A small labelled value in the side panel. */
export function PanelFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-fg-muted">{label}</dt>
      <dd className="text-sm break-words text-fg">{children}</dd>
    </div>
  );
}

/** Whether the AI assistance is available (from the vocabulary; off until the server says so). */
export function useAiAvailable(enabled = true): boolean {
  return useMessagingVocabulary(enabled).data?.ai_available === true;
}
