import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { absoluteLink, type IssuedLink } from "../features/users/api";
import { formatDateTime } from "../lib/format";
import { isAppLanguage } from "../i18n";
import { Alert, Button } from "./ui";

/**
 * Shows a single-use link exactly once (B012 option C: manual delivery by the Super Admin).
 * The link is never stored by the frontend and cannot be retrieved again from the server.
 */
export function CopyLink({
  link,
  kind,
}: {
  link: IssuedLink;
  kind: "invitation" | "password_reset";
}) {
  const { t, i18n } = useTranslation();
  const [copied, setCopied] = useState(false);
  const url = absoluteLink(link.path);
  const lang = isAppLanguage(i18n.language) ? i18n.language : "ar";

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <Alert tone="warning">
      <div className="space-y-3">
        <p className="font-medium">{t(`links.${kind}.title`)}</p>
        <p>{t("links.onceOnly")}</p>
        <input
          readOnly
          dir="ltr"
          value={url}
          aria-label={t(`links.${kind}.title`)}
          onFocus={(event) => event.currentTarget.select()}
          className="ui-input font-mono text-xs"
        />
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" onClick={() => void copy()}>
            {copied ? (
              <Check aria-hidden className="size-4" />
            ) : (
              <Copy aria-hidden className="size-4" />
            )}
            {copied ? t("links.copied") : t("links.copy")}
          </Button>
          <span className="text-xs">
            {t("links.expires", { time: formatDateTime(link.expires_at, lang) })}
          </span>
        </div>
      </div>
    </Alert>
  );
}
