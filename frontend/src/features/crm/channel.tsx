/**
 * Global sales-channel selection for the business CRM screens (B040 D2). The choice is a view
 * filter only: the backend applies it to every query and validates the value.
 */
import { useQuery } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { fetchChannels, type Channel } from "./api";

export const ALL_CHANNELS = "all";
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
  // A stored channel that no longer exists falls back to all channels.
  const channel =
    stored === ALL_CHANNELS || channels.length === 0 || channels.some((c) => c.code === stored)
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
      if (!code) return t("crm.source.historical");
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

/** Segmented control: All channels, Kent WNL, Kent Fine Touch. */
export function ChannelSelector() {
  const { t } = useTranslation();
  const { channel, setChannel, channels, channelName } = useChannel();
  const options = [ALL_CHANNELS, ...channels.map((c) => c.code)];
  return (
    <div
      role="radiogroup"
      aria-label={t("crm.channel.label")}
      className="inline-flex flex-wrap gap-1 rounded-control border border-line bg-surface p-1 shadow-card"
      data-testid="channel-selector"
    >
      {options.map((code) => {
        const active = code === channel;
        return (
          <button
            key={code}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => setChannel(code)}
            className={`rounded-control px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-gold ${
              active
                ? "bg-primary text-on-primary shadow-control"
                : "text-fg-muted hover:bg-surface-2 hover:text-fg"
            }`}
          >
            {code === ALL_CHANNELS ? t("crm.channel.all") : channelName(code)}
          </button>
        );
      })}
    </div>
  );
}
