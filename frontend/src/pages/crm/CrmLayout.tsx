/**
 * Frame for every business CRM screen. The global channel selector is shown only on screens whose
 * figures and lists it actually filters (B044 §11); on the others (sales documents, cases, the
 * sales workspace, forms) it would suggest a filter that does not apply.
 */
import { useIsFetching } from "@tanstack/react-query";
import { LoaderCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Outlet, useLocation } from "react-router";

import { ChannelSelector } from "../../features/crm/channel";

const CHANNEL_SCOPED = [
  /^\/crm\/?$/,
  /^\/crm\/customers\/?$/,
  /^\/crm\/customers\/(?!new\/?$)[^/]+\/?$/,
  /^\/crm\/(products|catalogue|sales|payments|reports|quotes|opportunities)(\/.*)?$/,
  /^\/crm\/review\/(identities|products|test-records)\/?$/,
];

/** Whether the channel selector filters the screen at this address. */
export function isChannelScoped(pathname: string): boolean {
  return CHANNEL_SCOPED.some((pattern) => pattern.test(pathname));
}

export function CrmLayout() {
  const { t } = useTranslation();
  const scoped = isChannelScoped(useLocation().pathname);
  // Screens keep the previous figures on screen while a new channel or filter loads; mark them
  // as updating so they are never read as the figures of the new selection.
  const updating =
    useIsFetching({
      predicate: (query) => query.queryKey[0] === "crm" && query.queryKey[1] !== "channels",
    }) > 0;
  // The channel selection itself is provided by the app layout (shared with the record drawer).
  return (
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
        {scoped && (
          <>
            <span className="text-xs font-medium text-fg-muted">{t("crm.channel.label")}</span>
            <ChannelSelector />
          </>
        )}
      </div>
      <div
        aria-busy={updating}
        className={`transition-opacity ${updating ? "opacity-60" : "opacity-100"}`}
      >
        <Outlet />
      </div>
    </div>
  );
}
