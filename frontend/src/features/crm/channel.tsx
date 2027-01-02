/**
 * Global source selection for the business CRM screens (B040 D2; owner decision 2026-12-18,
 * "Financial Source Separation"): all sources, all websites together, one website, or the
 * historical data only. The choice is a view filter only: the backend applies it to every query
 * and validates the value (`websites` and `historical` are scope values of the same parameter).
 */
import { useQuery } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { SearchableSelect, type SelectOption } from "../../components/SearchableSelect";
import { fetchChannels, type Channel } from "./api";

export const ALL_CHANNELS = "all";
export const ALL_WEBSITES = "websites";
export const HISTORICAL_ONLY = "historical";
/** Orders created by employees in the Engagement Center (no website channel). */
export const DIRECT_ONLY = "direct";
const SCOPES = [ALL_CHANNELS, ALL_WEBSITES, DIRECT_ONLY, HISTORICAL_ONLY];
const STORAGE_KEY = "ftec.crm.channel";

interface ChannelState {
  channel: string;
  setChannel: (value: string) => void;
  channels: Channel[];
  channelName: (code: string | null | undefined) => string;
}

const ChannelContext = createContext<ChannelState | null>(null);

function readStored(): string {
  try {
    return window.localStorage.getItem(STORAGE_KEY) ?? ALL_CHANNELS;
  } catch {
    return ALL_CHANNELS;
  }
}

/**
 * One channel selection for the whole application (mounted by the app layout), so CRM pages and
 * records opened in the drawer from any page share it. `enabled`: the viewer has business access
 * (others never load the channel list).
 */
export function ChannelProvider({
  children,
  enabled = true,
}: {
  children: ReactNode;
  enabled?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [stored, setStored] = useState(readStored);
  const query = useQuery({
    queryKey: ["crm", "channels"],
    queryFn: fetchChannels,
    staleTime: 3_600_000,
    enabled,
  });
  const channels = useMemo(() => query.data?.channels ?? [], [query.data]);
  // A stored channel that no longer exists falls back to all sources.
  const channel =
    SCOPES.includes(stored) || channels.length === 0 || channels.some((c) => c.code === stored)
      ? stored
      : ALL_CHANNELS;

  const setChannel = useCallback((value: string) => {
    setStored(value);
    try {
      window.localStorage.setItem(STORAGE_KEY, value);
    } catch {
      // Private browsing: the choice lasts for this page only.
    }
  }, []);

  const channelName = useCallback(
    (code: string | null | undefined) => {
      if (!code || code === HISTORICAL_ONLY) return t("crm.source.historical");
      if (code === ALL_WEBSITES) return t("crm.channel.websites");
      if (code === DIRECT_ONLY) return t("crm.channel.direct");
      if (code === ALL_CHANNELS) return t("crm.channel.all");
      const found = channels.find((c) => c.code === code);
      if (!found) return t(`crm.source.${code}`, { defaultValue: code });
      return i18n.language === "en" ? found.name_en : found.name_ar;
    },
    [channels, i18n.language, t],
  );

  const value = useMemo(
    () => ({ channel, setChannel, channels, channelName }),
    [channel, setChannel, channels, channelName],
  );
  return <ChannelContext.Provider value={value}>{children}</ChannelContext.Provider>;
}

export function useChannel(): ChannelState {
  const state = useContext(ChannelContext);
  if (!state) throw new Error("useChannel must be used inside ChannelProvider");
  return state;
}

/** Every choice of the selector, in order: the scopes around the active channels (dynamic). */
export function useChannelOptions(): SelectOption[] {
  const { channels, channelName } = useChannel();
  return [
    ALL_CHANNELS,
    ALL_WEBSITES,
    ...channels.map((c) => c.code),
    DIRECT_ONLY,
    HISTORICAL_ONLY,
  ].map((code) => ({ value: code, label: channelName(code) }));
}

/**
 * Compact searchable dropdown: All sources, All online stores, each active channel (Kent WNL,
 * Kent Fine Touch, Shopify – Historical …), Direct sales, Historical sales. One shared control,
 * so it stays narrow as sources are added (owner prompt "Unified Reports and Global Data Source
 * Selector", 2027-01-01; it replaced the horizontal button bar).
 */
export function ChannelSelector() {
  const { t } = useTranslation();
  const { channel, setChannel } = useChannel();
  return (
    <SearchableSelect
      label={t("crm.channel.label")}
      value={channel}
      options={useChannelOptions()}
      onChange={setChannel}
      searchLabel={t("crm.channel.search")}
      noResults={t("crm.channel.noResults")}
      testId="channel-selector"
    />
  );
}
