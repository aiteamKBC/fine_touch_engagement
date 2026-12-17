/** Frame for every business CRM screen: the global channel selector above the page. */
import { useIsFetching } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Outlet } from "react-router";

import { ChannelProvider, ChannelSelector } from "../../features/crm/channel";

export function CrmLayout() {
  const { t } = useTranslation();
  // Screens keep the previous figures on screen while a new channel or filter loads; mark them
  // as updating so they are never read as the figures of the new selection.
  const updating =
    useIsFetching({
      predicate: (query) => query.queryKey[0] === "crm" && query.queryKey[1] !== "channels",
    }) > 0;
  return (
    <ChannelProvider>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-end gap-3">
          {updating && (
            <span
              role="status"
              className="inline-flex items-center gap-1.5 text-xs text-fg-muted"
              data-testid="crm-updating"
            >
              <LoaderCircle aria-hidden className="size-3.5 animate-spin text-walnut" />
              {t("crm.updating")}
            </span>
          )}
          <span className="text-xs font-medium text-fg-muted">{t("crm.channel.label")}</span>
          <ChannelSelector />
        </div>
        <div
          aria-busy={updating}
          className={`transition-opacity ${updating ? "opacity-60" : "opacity-100"}`}
        >
          <Outlet />
        </div>
      </div>
    </ChannelProvider>
  );
}
