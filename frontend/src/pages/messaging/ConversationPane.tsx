/**
 * The open conversation: header (contact, channel, account, status, responsible employee, the
 * remaining reply time and who handles the thread), the timeline of messages, notes and events,
 * the composer, and the side panel. Every action goes through the messaging API, which applies
 * the platform rules and permissions; the screen only reflects its answer.
 */
import { useMutation } from "@tanstack/react-query";
import { Bot, EyeOff, ExternalLink, Megaphone, RotateCcw, StickyNote } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Badge, Button, ErrorAlert, Spinner } from "../../components/ui";
import { useNow } from "../../features/calls/components";
import {
  type ConversationDetail,
  retryMessage,
  takeOver,
  THREAD_CONTROL_CHANNELS,
  type TimelineItem,
  useConversation,
  useMessagingInvalidate,
  useTimeline,
} from "../../features/messaging/api";
import {
  ConversationStatusBadge,
  DateTimeText,
  DeliveryState,
  MessagingChannelBadge,
  useContactName,
  useDuration,
  useMessagingAccess,
  useMessagingLabel,
} from "../../features/messaging/components";
import { Composer } from "./Composer";
import { ConversationSidePanel } from "./ConversationSidePanel";

/** Refusal reasons under which the reply window is irrelevant (nothing can be sent anyway). */
const WINDOW_IRRELEVANT = [
  "sending_unavailable",
  "conversation_closed",
  "thread_owned_by_other_app",
];

export function ConversationPane({ conversationId }: { conversationId: string }) {
  const { t } = useTranslation();
  const conversation = useConversation(conversationId);
  const timeline = useTimeline(conversationId);
  if (conversation.isPending) return <Spinner />;
  if (conversation.error || !conversation.data)
    return (
      <div className="rounded-card border border-line bg-surface p-4 shadow-card">
        <ErrorAlert error={conversation.error} />
      </div>
    );
  const data = conversation.data;
  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_19rem]" data-testid="conversation-pane">
      <section
        aria-label={t("messaging.conversation.label")}
        className="flex min-w-0 flex-col rounded-card border border-line bg-surface shadow-card"
      >
        <ConversationHeader data={data} />
        <div
          className="max-h-[60vh] min-h-64 space-y-3 overflow-y-auto border-y border-line bg-surface-2/40 px-3 py-3"
          data-testid="conversation-timeline"
        >
          {timeline.hasNextPage && (
            <div className="text-center">
              <Button
                variant="secondary"
                onClick={() => void timeline.fetchNextPage()}
                disabled={timeline.isFetchingNextPage}
                data-testid="timeline-earlier"
              >
                {t("messaging.timeline.earlier")}
              </Button>
            </div>
          )}
          <ErrorAlert error={timeline.error} />
          {timeline.isPending && <Spinner />}
          {!timeline.isPending && timeline.items.length === 0 && (
            <p className="ui-hint text-center">{t("messaging.timeline.empty")}</p>
          )}
          {timeline.items.map((item) => (
            <TimelineEntry key={`${item.type}:${item.id}`} item={item} data={data} />
          ))}
        </div>
        <Composer conversation={data} items={timeline.items} />
      </section>
      <ConversationSidePanel conversation={data} notes={timeline.items} />
    </div>
  );
}

function ReplyWindow({ endsAt }: { endsAt: string | null }) {
  const { t } = useTranslation();
  const now = useNow(60_000);
  const duration = useDuration();
  if (!endsAt) return null;
  const left = (new Date(endsAt).getTime() - now) / 1000;
  return left > 0 ? (
    <Badge tone={left < 3600 ? "amber" : "green"}>
      {t("messaging.conversation.windowLeft", { time: duration(left) })}
    </Badge>
  ) : (
    <Badge tone="neutral">{t("messaging.conversation.windowClosed")}</Badge>
  );
}

function ConversationHeader({ data }: { data: ConversationDetail }) {
  const { t } = useTranslation();
  const contactName = useContactName();
  const label = useMessagingLabel();
  const access = useMessagingAccess();
  const invalidate = useMessagingInvalidate();
  const take = useMutation({ mutationFn: () => takeOver(data.id), onSettled: invalidate });
  const name = data.customer?.full_name || contactName(data);
  return (
    <header className="space-y-2 px-4 py-3" data-testid="conversation-header">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold text-fg" data-testid="conversation-name">
            {name}
          </h2>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-muted">
            <MessagingChannelBadge channel={data.channel} />
            {data.account?.display_name && <span>{data.account.display_name}</span>}
            {data.contact?.username && data.customer && (
              <bdi dir="ltr">@{data.contact.username}</bdi>
            )}
            {data.contact?.phone_masked && <bdi dir="ltr">{data.contact.phone_masked}</bdi>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <ConversationStatusBadge status={data.status} />
          {/* The window matters only where the account can send (validation 2026-12-29). */}
          {!WINDOW_IRRELEVANT.includes(data.policy.reason ?? "") && (
            <ReplyWindow endsAt={data.policy.window_ends_at ?? data.window_ends_at} />
          )}
        </div>
      </div>
      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
        <div className="flex gap-1.5">
          <dt className="text-fg-muted">{t("messaging.conversation.assignee")}</dt>
          <dd className="font-medium" data-testid="conversation-assignee">
            {data.assigned_to?.name || t("messaging.unassigned")}
          </dd>
        </div>
        {data.awaiting_reply && data.waiting_since && (
          <div className="flex gap-1.5">
            <dt className="text-fg-muted">{t("messaging.conversation.waitingSince")}</dt>
            <dd className={data.over_target ? "font-medium text-danger" : ""}>
              <DateTimeText value={data.waiting_since} />
            </dd>
          </div>
        )}
        {data.post_permalink && (
          <div>
            <a
              href={data.post_permalink}
              target="_blank"
              rel="noopener noreferrer"
              className="ui-link inline-flex items-center gap-1"
            >
              <ExternalLink aria-hidden className="size-3.5" />
              {t("messaging.conversation.viewPost")}
            </a>
          </div>
        )}
      </dl>
      {data.referral && (
        <p
          className="flex items-center gap-1.5 text-xs text-walnut"
          data-testid="conversation-referral"
        >
          <Megaphone aria-hidden className="size-3.5" />
          {t("messaging.conversation.fromAd", {
            source: label("attribution", data.referral.source),
          })}
          {data.referral.headline ? ` — ${data.referral.headline}` : ""}
        </p>
      )}
      {data.thread_owner === "other_app" && (
        <Alert tone="info">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5" data-testid="thread-owner-banner">
              <Bot aria-hidden className="size-4" />
              {t("messaging.conversation.automatedBanner")}
            </span>
            {!THREAD_CONTROL_CHANNELS.includes(data.channel) ? (
              <span className="text-xs" data-testid="thread-owner-no-takeover">
                {t("messaging.conversation.automatedNoTakeover")}
              </span>
            ) : (
              (access.handle || access.viewAll) &&
              data.status !== "closed" && (
                <Button
                  variant="secondary"
                  onClick={() => take.mutate()}
                  disabled={take.isPending}
                  data-testid="take-over"
                >
                  {t("messaging.actions.takeOver")}
                </Button>
              )
            )}
          </div>
          {take.isError && <ErrorAlert error={take.error} />}
        </Alert>
      )}
    </header>
  );
}

function TimelineEntry({ item, data }: { item: TimelineItem; data: ConversationDetail }) {
  if (item.type === "note") return <NoteEntry item={item} />;
  if (item.type === "event") return <EventEntry item={item} />;
  return <MessageEntry item={item} data={data} />;
}

function NoteEntry({ item }: { item: TimelineItem }) {
  const { t } = useTranslation();
  return (
    <div
      className="mx-auto max-w-[85%] rounded-card border border-gold/50 bg-gold-soft/20 px-3 py-2 text-sm"
      data-testid={`timeline-note-${item.id}`}
    >
      <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-walnut">
        <StickyNote aria-hidden className="size-3.5" />
        {t("messaging.timeline.note", { name: item.author?.name || "—" })}
        <span className="font-normal text-fg-muted">
          · <DateTimeText value={item.at} />
        </span>
      </p>
      {item.redacted ? (
        <RedactedContent id={item.id} />
      ) : (
        <p className="whitespace-pre-wrap">{item.body}</p>
      )}
    </div>
  );
}

/** Content removed at the customer's request or under the retention policy (dates are kept). */
function RedactedContent({ id }: { id: string }) {
  const { t } = useTranslation();
  return (
    <p
      className="flex items-center gap-1.5 rounded-control border border-dashed border-line bg-surface-2/60 px-2 py-1 text-xs text-fg-muted italic"
      data-testid={`redacted-${id}`}
    >
      <EyeOff aria-hidden className="size-3.5 shrink-0" />
      {t("messaging.timeline.redacted")}
    </p>
  );
}

function EventEntry({ item }: { item: TimelineItem }) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const duration = useDuration();
  // Only translated statuses and employee names are shown: stored values such as user ids or
  // owner codes never reach the screen (validation 2026-12-29).
  const shown = (raw: string, name: string) =>
    item.kind === "status_changed" ? (raw ? label("status", raw) : "—") : name || "—";
  // System reasons are codes; reasons typed by an employee are shown as written.
  const reason = item.reason
    ? t(`messaging.eventReasons.${item.reason}`, { defaultValue: item.reason })
    : "";
  return (
    <p className="text-center text-xs text-fg-muted" data-testid={`timeline-event-${item.id}`}>
      {t(`messaging.events.${item.kind}`, {
        defaultValue: t("messaging.events.other"),
        actor: item.actor?.name || t("messaging.timeline.system"),
        from: shown(item.from_value, item.from_name),
        to: shown(item.to_value, item.to_name),
      })}
      {item.kind === "first_response" && item.seconds !== null
        ? ` (${duration(item.seconds)})`
        : ""}
      {reason ? ` — ${reason}` : ""} · <DateTimeText value={item.at} />
    </p>
  );
}

function MessageEntry({ item, data }: { item: TimelineItem; data: ConversationDetail }) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const access = useMessagingAccess();
  const invalidate = useMessagingInvalidate();
  const retry = useMutation({ mutationFn: () => retryMessage(item.id), onSettled: invalidate });
  const outbound = item.direction === "outbound";
  const hasMedia = !item.redacted && item.media_state !== "" && item.media_state !== "none";
  const showMode = outbound && Boolean(item.mode) && item.mode !== "reply";
  // Each fact once (validation 2026-12-29: "Private message · Private message",
  // "Approved template · Template message" and a repeated image caption).
  const showKind =
    item.kind !== "" &&
    item.kind !== "text" &&
    item.kind !== "comment" &&
    !(showMode && item.mode === "template" && item.kind === "template");
  const showPrivate = item.private_reply && !(showMode && item.mode === "private_reply");
  const caption = item.media_caption && item.media_caption !== item.body ? item.media_caption : "";
  return (
    <div
      className={`flex ${outbound ? "justify-end" : "justify-start"}`}
      data-testid={`timeline-message-${item.id}`}
    >
      <div
        className={`max-w-[85%] space-y-1 rounded-card border px-3 py-2 text-sm ${
          outbound ? "border-walnut/20 bg-surface-3" : "border-line bg-surface"
        }`}
      >
        <p className="flex flex-wrap items-center gap-x-1.5 text-xs text-fg-muted">
          <span className="font-medium text-fg">
            {outbound
              ? item.automation
                ? t("messaging.timeline.automated")
                : item.sender?.name || t("messaging.timeline.business")
              : data.customer?.full_name ||
                data.contact?.display_name ||
                t("messaging.timeline.customer")}
          </span>
          {showMode && <span>· {label("modes", item.mode)}</span>}
          {showPrivate && <span>· {t("messaging.timeline.privateReply")}</span>}
          {showKind && <span>· {label("kinds", item.kind)}</span>}
          <span>
            · <DateTimeText value={item.at} />
          </span>
        </p>
        {item.redacted ? (
          <RedactedContent id={item.id} />
        ) : (
          item.body && <p className="break-words whitespace-pre-wrap">{item.body}</p>
        )}
        {hasMedia && (
          <p
            className="rounded-control border border-dashed border-line px-2 py-1 text-xs text-fg-muted"
            data-testid="media-placeholder"
          >
            {t(`messaging.media.${item.media_state}`, {
              defaultValue: t("messaging.media.not_stored"),
            })}
            {caption ? ` — ${caption}` : ""}
          </p>
        )}
        {item.observed_in_standby && (
          <p className="text-xs text-fg-muted">{t("messaging.timeline.observed")}</p>
        )}
        {outbound && (
          <div className="flex flex-wrap items-center justify-end gap-2">
            <DeliveryState status={item.delivery_status} error={item.error_code} />
            {item.delivery_status === "failed" &&
              !item.automation &&
              (access.handle || access.viewAll) && (
                <Button
                  variant="secondary"
                  className="!px-2 !py-0.5 text-xs"
                  onClick={() => retry.mutate()}
                  disabled={retry.isPending}
                  data-testid={`retry-${item.id}`}
                >
                  <RotateCcw aria-hidden className="size-3.5" />
                  {t("messaging.timeline.retry")}
                </Button>
              )}
          </div>
        )}
        {retry.isError && <ErrorAlert error={retry.error} />}
      </div>
    </div>
  );
}
