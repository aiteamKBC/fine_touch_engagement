/**
 * Digital Channels (business view): the channel overview and one page per platform (WhatsApp,
 * Facebook, Instagram). They show whether an account is connected, the conversations the user may
 * see, and the way into the unified inbox, advertising and leads, and the historical data of the
 * former online store. Nothing is invented: a platform without a connected account says so, and
 * connection settings stay in System administration (channels administration).
 */
import {
  Archive,
  ChevronRight,
  MessageSquare,
  Camera,
  type LucideIcon,
  Megaphone,
  MessageCircle,
  MessagesSquare,
  Share2,
} from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useParams } from "react-router";

import { Badge, Card, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { DateText, MetricCard, Money, Num, useCan } from "../../features/crm/components";
import {
  type ChannelStatus,
  PLATFORMS,
  type Platform,
  useChannelStatus,
} from "../../features/messaging/api";
import {
  INBOX_READERS,
  MESSAGING_PERM,
  MessagingChannelBadge,
} from "../../features/messaging/components";
import { SHOPIFY_PERM } from "../../features/shopify/api";
import { useHistoryOverview, useHistoryStores } from "../../features/shopify/history";

const ICONS: Record<Platform, LucideIcon> = {
  whatsapp: MessageCircle,
  facebook: MessageSquare,
  instagram: Camera,
};

const STATE_TONES: Record<string, "green" | "amber" | "neutral"> = {
  connected: "green",
  not_active: "amber",
  not_connected: "neutral",
};

function StateBadge({ state }: { state: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={STATE_TONES[state] ?? "neutral"}>
      {t(`channels.state.${state}`, { defaultValue: state })}
    </Badge>
  );
}

function useAccess() {
  const can = useCan();
  return {
    status:
      INBOX_READERS.some(can) ||
      can(MESSAGING_PERM.manageChannels) ||
      can(MESSAGING_PERM.viewMarketing),
    inbox: INBOX_READERS.some(can),
    viewAll: can(MESSAGING_PERM.viewAll),
    marketing: can(MESSAGING_PERM.viewMarketing),
    manage: can(MESSAGING_PERM.manageChannels),
    history: can(SHOPIFY_PERM.viewReports),
  };
}

function inboxLink(channel: string, all: boolean) {
  return all ? `/inbox?view=all&channel=${channel}` : `/inbox?channel=${channel}`;
}

// --- overview -----------------------------------------------------------------------------------
export function ChannelOverviewPage() {
  const { t } = useTranslation();
  const access = useAccess();
  const status = useChannelStatus(access.status);
  const rows = new Map((status.data?.platforms ?? []).map((row) => [row.platform, row]));
  return (
    <div className="space-y-4" data-testid="channel-overview">
      <PageHeader
        title={t("channels.overview.title")}
        description={t("channels.overview.subtitle")}
      />
      {access.status && <ErrorAlert error={status.error} />}
      {access.status && status.isPending && <Spinner />}
      {access.status && status.data && (
        <div className="grid gap-3 md:grid-cols-3">
          {PLATFORMS.map((platform) => (
            <PlatformCard key={platform} platform={platform} row={rows.get(platform)} />
          ))}
        </div>
      )}
      <div className="grid gap-3 md:grid-cols-3">
        {access.inbox && (
          <ShortcutCard
            to="/inbox"
            icon={MessagesSquare}
            title={t("channels.nav.inbox")}
            text={t("channels.overview.inboxText")}
            testId="channel-shortcut-inbox"
          />
        )}
        {access.viewAll && (
          <ShortcutCard
            to="/crm/social-dashboard"
            icon={Share2}
            title={t("channels.overview.performance")}
            text={t("channels.overview.performanceText")}
            testId="channel-shortcut-performance"
          />
        )}
        {access.marketing && (
          <ShortcutCard
            to="/crm/marketing"
            icon={Megaphone}
            title={t("channels.nav.advertising")}
            text={t("channels.overview.advertisingText")}
            testId="channel-shortcut-advertising"
          />
        )}
      </div>
      {access.history && <HistorySummary />}
    </div>
  );
}

function PlatformCard({ platform, row }: { platform: Platform; row?: ChannelStatus }) {
  const { t } = useTranslation();
  const Icon = ICONS[platform];
  const state = row?.state ?? "not_connected";
  return (
    <Link
      to={`/channels/${platform}`}
      className="group block rounded-card border border-line bg-surface p-4 shadow-card transition hover:border-gold/60 focus-visible:outline-2 focus-visible:outline-gold"
      data-testid={`channel-card-${platform}`}
    >
      <span className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 font-semibold">
          <Icon aria-hidden className="size-5 text-gold" />
          {t(`channels.platform.${platform}`)}
        </span>
        <StateBadge state={state} />
      </span>
      {row?.conversations && (state === "connected" || row.conversations.total > 0) ? (
        <span className="mt-3 grid grid-cols-3 gap-2 text-sm">
          <Figure label={t("channels.figures.open")} value={row.conversations.open} />
          <Figure label={t("channels.figures.awaiting")} value={row.conversations.awaiting_reply} />
          <Figure label={t("channels.figures.total")} value={row.conversations.total} />
        </span>
      ) : null}
      <span className="mt-3 block text-xs text-fg-muted">
        {state === "connected"
          ? t("channels.overview.connectedText")
          : t("channels.overview.notConnectedText")}
      </span>
    </Link>
  );
}

function Figure({ label, value }: { label: string; value: number }) {
  return (
    <span className="block">
      <span className="block text-xs text-fg-muted">{label}</span>
      <span className="block text-lg font-semibold tabular-nums">
        <Num value={value} />
      </span>
    </span>
  );
}

function ShortcutCard({
  to,
  icon: Icon,
  title,
  text,
  testId,
}: {
  to: string;
  icon: LucideIcon;
  title: string;
  text: string;
  testId?: string;
}) {
  return (
    <Link
      to={to}
      className="group flex h-full flex-col rounded-card border border-line bg-surface p-4 shadow-card transition hover:border-gold/60 focus-visible:outline-2 focus-visible:outline-gold"
      data-testid={testId}
    >
      <span className="flex items-center gap-2 font-semibold">
        <Icon aria-hidden className="size-5 text-gold" />
        {title}
      </span>
      <span className="mt-1 text-sm text-fg-muted">{text}</span>
      <ChevronRight aria-hidden className="mt-auto size-4 self-end text-walnut rtl:rotate-180" />
    </Link>
  );
}

function HistorySummary() {
  const { t } = useTranslation();
  const stores = useHistoryStores();
  const hasHistory = (stores.data?.stores.length ?? 0) > 0;
  const overview = useHistoryOverview({}, hasHistory);
  const totals = overview.data?.totals;
  return (
    <Card title={t("channels.nav.shopifyHistory")}>
      <ErrorAlert error={stores.error ?? overview.error} />
      {stores.data && !hasHistory && <p className="ui-hint">{t("shopifyHistory.noData")}</p>}
      {totals && (
        <div
          className="grid grid-cols-2 gap-3 md:grid-cols-4"
          data-testid="channel-history-summary"
        >
          <MetricCard
            label={t("shopifyHistory.overview.recognisedSales")}
            value={<Money value={totals.recognised_value} currency={totals.currency || "EGP"} />}
            detail={t("shopifyHistory.overview.ordersCount", { count: totals.recognised_sales })}
          />
          <MetricCard
            label={t("shopifyHistory.overview.totalOrders")}
            value={<Num value={totals.orders} />}
          />
          <MetricCard
            label={t("shopifyHistory.overview.customers")}
            value={<Num value={totals.store_customers} />}
          />
          <MetricCard
            label={t("shopifyHistory.overview.outstanding")}
            value={<Money value={totals.outstanding_value} currency={totals.currency || "EGP"} />}
          />
        </div>
      )}
      {hasHistory && (
        <Link
          to="/channels/shopify-history"
          className="ui-link mt-3 inline-flex items-center gap-1 text-sm"
        >
          <Archive aria-hidden className="size-4" />
          {t("channels.overview.openHistory")}
        </Link>
      )}
    </Card>
  );
}

// --- one platform -------------------------------------------------------------------------------
export function ChannelPlatformPage() {
  const { t } = useTranslation();
  const { platform = "" } = useParams();
  const access = useAccess();
  const status = useChannelStatus(access.status);
  if (!(PLATFORMS as readonly string[]).includes(platform)) {
    return <Navigate to="/channels" replace />;
  }
  const code = platform as Platform;
  const row = status.data?.platforms.find((item) => item.platform === code);
  const state = row?.state ?? "not_connected";
  const Icon = ICONS[code];
  const social = code !== "whatsapp";
  return (
    <div className="space-y-4" data-testid={`channel-page-${code}`}>
      <PageHeader
        title={t(`channels.platform.${code}`)}
        description={t(`channels.platformText.${code}`)}
      />
      <ErrorAlert error={status.error} />
      {status.isPending && <Spinner />}
      {status.data && (
        <>
          <Card>
            <div className="flex flex-wrap items-center gap-3">
              <Icon aria-hidden className="size-6 text-gold" />
              <span className="font-semibold">{t("channels.connection")}</span>
              <StateBadge state={state} />
              {/* Not connected: the sentence below already says nothing is sent or received. */}
              {row && state === "connected" && (
                <span className="text-sm text-fg-muted">
                  {row.sending_available
                    ? t("channels.replies.available")
                    : t("channels.replies.unavailable")}
                </span>
              )}
            </div>
            <p className="ui-hint mt-2" data-testid="channel-connection-text">
              {state === "connected" ? t("channels.connectedLong") : t("channels.notConnectedLong")}
            </p>
            {access.manage && (
              <Link
                to="/operations/messaging"
                className="ui-link mt-2 inline-flex items-center gap-1 text-sm"
              >
                {t("channels.manageConnection")}
                <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
              </Link>
            )}
          </Card>
          {row?.conversations && (state === "connected" || row.conversations.total > 0) && (
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <MetricCard
                label={t("channels.figures.open")}
                value={<Num value={row.conversations.open} />}
              />
              <MetricCard
                label={t("channels.figures.awaiting")}
                value={<Num value={row.conversations.awaiting_reply} />}
              />
              <MetricCard
                label={t("channels.figures.total")}
                value={<Num value={row.conversations.total} />}
              />
              <MetricCard
                label={t("channels.figures.lastMessage")}
                value={<DateText value={row.conversations.last_message_at} />}
              />
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            {access.inbox && (
              <Card title={t("channels.conversationsTitle")}>
                <p className="ui-hint mb-3">{t("channels.conversationsText")}</p>
                <ul className="space-y-2">
                  {(row?.channels ?? []).map((channel) => (
                    <li key={channel}>
                      <Link
                        to={inboxLink(channel, access.viewAll)}
                        className="inline-flex items-center gap-2 text-sm"
                        data-testid={`channel-inbox-${channel}`}
                      >
                        <MessagingChannelBadge channel={channel} />
                        <span className="ui-link">{t("channels.openInInbox")}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
            {social && access.marketing && (
              <Card title={t("channels.nav.advertising")}>
                <p className="ui-hint mb-3">{t("channels.advertisingText")}</p>
                <Link
                  to="/crm/marketing"
                  className="ui-link inline-flex items-center gap-1 text-sm"
                >
                  {t("channels.openAdvertising")}
                  <ChevronRight aria-hidden className="size-3.5 rtl:rotate-180" />
                </Link>
              </Card>
            )}
          </div>
        </>
      )}
      {/* Only where figures are shown. */}
      {row?.conversations && (state === "connected" || row.conversations.total > 0) && (
        <PlatformFootnote />
      )}
    </div>
  );
}

function PlatformFootnote(): ReactNode {
  const { t } = useTranslation();
  return <p className="ui-hint">{t("channels.footnote")}</p>;
}
