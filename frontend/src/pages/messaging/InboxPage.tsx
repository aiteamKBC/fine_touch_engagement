/**
 * Unified inbox (omnichannel CRM): Facebook Messenger and comments, Instagram messages and
 * comments, and WhatsApp in one place. Three panes: the conversation list (tabs by permission,
 * channel chips, search and "awaiting reply", all kept in the address), the open conversation
 * (header, timeline, composer) and the side panel (customer, actions, linked documents, notes).
 *
 * Live hints on the "conversations" topic refresh the screen sooner; a 30-second refresh always
 * runs underneath, so a missing live channel never leaves the inbox stale.
 */
import { ArrowLeft, ArrowRight, Inbox as InboxIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useParams } from "react-router";

import { Badge, EmptyState, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useLiveUpdates } from "../../features/calls/live";
import {
  CHANNELS,
  type ConversationRow,
  INBOX_VIEWS,
  type InboxView,
  MESSAGING_KEY,
  useConversations,
  useMessagingVocabulary,
} from "../../features/messaging/api";
import {
  DateTimeText,
  MessagingChannelBadge,
  useContactName,
  useMessagePreview,
  useMessagingAccess,
} from "../../features/messaging/components";
import { Pagination, SearchBox } from "../../features/crm/components";
import { pageFrom, useUrlState } from "../../lib/urlState";
import { ConversationPane } from "./ConversationPane";

const PAGE_SIZE = 25;
const LIVE_TARGET = { queryKey: MESSAGING_KEY, topics: ["conversations"] };

const DEFAULTS = { view: "mine", channel: "", q: "", awaiting: "", page: "1" };

export function InboxPage() {
  const { t, i18n } = useTranslation();
  const { conversationId } = useParams();
  const location = useLocation();
  const access = useMessagingAccess();
  const vocabulary = useMessagingVocabulary();
  const viewAll = access.viewAll || vocabulary.data?.can_view_all === true;
  // Tabs by permission: agents see their own conversations; supervisors see the team's.
  const views: InboxView[] = INBOX_VIEWS.filter(
    (view) => viewAll || view === "mine" || view === "closed",
  );
  const { values, update } = useUrlState(DEFAULTS, (raw) => ({
    ...raw,
    view: (views as string[]).includes(raw.view) ? raw.view : (views[0] ?? "mine"),
    channel: (CHANNELS as readonly string[]).includes(raw.channel) ? raw.channel : "",
    awaiting: raw.awaiting === "1" ? "1" : "",
  }));
  const view = values.view as InboxView;
  const page = pageFrom(values.page);
  const list = useConversations({
    view,
    channel: values.channel || undefined,
    q: values.q || undefined,
    awaiting: values.awaiting === "1",
    page,
    page_size: PAGE_SIZE,
  });
  useLiveUpdates(true, LIVE_TARGET);
  const Back = i18n.dir() === "rtl" ? ArrowRight : ArrowLeft;
  const listSearch = location.search;

  return (
    <div className="space-y-4" data-testid="inbox">
      <PageHeader title={t("messaging.inbox.title")} description={t("messaging.inbox.subtitle")} />
      <div className="grid gap-3 lg:grid-cols-[19rem_minmax(0,1fr)] 2xl:grid-cols-[21rem_minmax(0,1fr)]">
        <section
          aria-label={t("messaging.inbox.listLabel")}
          className={`${conversationId ? "max-lg:hidden" : ""} min-w-0 space-y-3 rounded-card border border-line bg-surface p-3 shadow-card`}
          data-testid="inbox-list-pane"
        >
          <div
            role="tablist"
            aria-label={t("messaging.inbox.listLabel")}
            className="flex gap-1 overflow-x-auto border-b border-line"
          >
            {views.map((key) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={view === key}
                className={`-mb-px shrink-0 border-b-2 px-2.5 py-1.5 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
                  view === key
                    ? "border-walnut text-fg"
                    : "border-transparent text-fg-muted hover:text-fg"
                }`}
                onClick={() => update({ view: key, page: "1" })}
                data-testid={`inbox-tab-${key}`}
              >
                {t(`messaging.views.${key}`)}
              </button>
            ))}
          </div>
          <div
            className="flex flex-wrap gap-1.5"
            role="group"
            aria-label={t("messaging.inbox.channelFilter")}
          >
            {["", ...CHANNELS].map((code) => {
              const active = values.channel === code;
              return (
                <button
                  key={code || "all"}
                  type="button"
                  aria-pressed={active}
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-gold ${
                    active
                      ? "border-walnut bg-walnut text-on-primary"
                      : "border-line bg-surface text-fg-muted hover:text-fg"
                  }`}
                  onClick={() => update({ channel: code, page: "1" })}
                  data-testid={`inbox-chip-${code || "all"}`}
                >
                  {code ? t(`messaging.channel.${code}`) : t("common.all")}
                </button>
              );
            })}
          </div>
          <SearchBox
            label={t("messaging.inbox.search")}
            value={values.q}
            onChange={(q) => update({ q, page: "1" })}
          />
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={values.awaiting === "1"}
              onChange={(event) => update({ awaiting: event.target.checked ? "1" : "", page: "1" })}
              data-testid="inbox-awaiting"
            />
            {t("messaging.inbox.awaitingOnly")}
          </label>
          <ErrorAlert error={list.error} />
          {list.isPending ? (
            <Spinner />
          ) : list.data && list.data.results.length === 0 ? (
            <EmptyState icon={InboxIcon}>{t("messaging.inbox.empty")}</EmptyState>
          ) : (
            <ul className="-mx-1 divide-y divide-line" data-testid="inbox-list">
              {list.data?.results.map((row) => (
                <ConversationListItem
                  key={row.id}
                  row={row}
                  active={row.id === conversationId}
                  search={listSearch}
                  showAssignee={view !== "mine"}
                />
              ))}
            </ul>
          )}
          {list.data && (
            <Pagination
              page={page}
              pageSize={list.data.page_size || PAGE_SIZE}
              count={list.data.count}
              onPage={(next) => update({ page: String(next) })}
            />
          )}
        </section>

        <div className={`${conversationId ? "" : "max-lg:hidden"} min-w-0`}>
          {conversationId ? (
            <div className="space-y-2">
              <Link
                to={`/inbox${listSearch}`}
                className="ui-link inline-flex items-center gap-1 text-sm lg:hidden"
                data-testid="inbox-back"
              >
                <Back aria-hidden className="size-4" />
                {t("messaging.inbox.backToList")}
              </Link>
              <ConversationPane key={conversationId} conversationId={conversationId} />
            </div>
          ) : (
            <div className="rounded-card border border-line bg-surface p-6 shadow-card">
              <EmptyState icon={InboxIcon}>{t("messaging.inbox.choose")}</EmptyState>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ConversationListItem({
  row,
  active,
  search,
  showAssignee,
}: {
  row: ConversationRow;
  active: boolean;
  search: string;
  showAssignee: boolean;
}) {
  const { t } = useTranslation();
  const contactName = useContactName();
  const preview = useMessagePreview();
  return (
    <li>
      <Link
        to={`/inbox/${row.id}${search}`}
        aria-current={active ? "page" : undefined}
        className={`block rounded-control px-2 py-2 focus-visible:outline-2 focus-visible:outline-gold ${
          active ? "bg-surface-2" : "hover:bg-surface-2/60"
        }`}
        data-testid={`inbox-row-${row.id}`}
      >
        <span className="flex items-start justify-between gap-2">
          <span className="min-w-0 truncate text-sm font-semibold text-fg">
            {row.customer?.full_name || contactName(row)}
          </span>
          <span className="shrink-0 text-[0.6875rem] text-fg-muted">
            <DateTimeText value={row.last_message_at} />
          </span>
        </span>
        <span className="mt-0.5 block truncate text-xs text-fg-muted">
          {preview(row.last_message_preview) || t("messaging.inbox.noPreview")}
        </span>
        <span className="mt-1 flex flex-wrap items-center gap-1.5">
          <MessagingChannelBadge channel={row.channel} />
          {row.awaiting_reply && (
            <Badge tone={row.over_target ? "red" : "amber"}>
              {row.over_target ? t("messaging.inbox.overTarget") : t("messaging.inbox.awaiting")}
            </Badge>
          )}
          {row.thread_owner === "other_app" && (
            <Badge tone="sky">{t("messaging.inbox.automated")}</Badge>
          )}
          {showAssignee && (
            <span className="text-xs text-fg-muted">
              {row.assigned_to?.name || t("messaging.unassigned")}
            </span>
          )}
        </span>
      </Link>
    </li>
  );
}
