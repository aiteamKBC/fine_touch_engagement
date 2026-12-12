import { CircleAlert, CircleCheck, LoaderCircle, RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { AppLanguage } from "../../i18n";
import { formatDateTime } from "../../lib/format";
import { useHealth } from "./api";

function StateBadge({ ok, label }: { ok: boolean; label: string }) {
  const Icon = ok ? CircleCheck : CircleAlert;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-(--radius-control) border px-2 py-0.5 text-sm font-medium ${
        ok ? "border-olive/30 bg-olive-bg text-olive" : "border-gold bg-gold-soft/40 text-walnut"
      }`}
    >
      <Icon aria-hidden className="size-4" />
      {label}
    </span>
  );
}

export function HealthPanel() {
  const { t, i18n } = useTranslation();
  const language = i18n.language as AppLanguage;
  const { data, isPending, isError, refetch, isFetching } = useHealth();

  return (
    <section aria-labelledby="health-title" className="ui-card">
      <div className="flex items-center justify-between gap-4">
        <h2 id="health-title" className="ui-section-title">
          {t("health.services")}
        </h2>
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="ui-btn-secondary"
        >
          <RefreshCw aria-hidden className={`size-4 ${isFetching ? "animate-spin" : ""}`} />
          {t("health.retry")}
        </button>
      </div>

      {isPending && (
        <p className="mt-4 flex items-center gap-2 text-fg-muted" role="status">
          <LoaderCircle aria-hidden className="size-4 animate-spin" />
          {t("health.checking")}
        </p>
      )}

      {isError && (
        <p className="mt-4" role="alert">
          <StateBadge ok={false} label={t("health.unreachable")} />
        </p>
      )}

      {data && (
        <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-sm">
          <dt className="text-fg-muted">{t("health.backend")}</dt>
          <dd>
            <StateBadge ok={data.status === "ok"} label={t(`health.state.${data.status}`)} />
          </dd>
          <dt className="text-fg-muted">{t("health.database")}</dt>
          <dd>
            <StateBadge
              ok={data.checks.database === "ok"}
              label={t(`health.state.${data.checks.database}`)}
            />
          </dd>
          <dt className="text-fg-muted">{t("health.redis")}</dt>
          <dd>
            <StateBadge
              ok={data.checks.redis === "ok"}
              label={t(`health.state.${data.checks.redis}`)}
            />
          </dd>
          <dt className="text-fg-muted">{t("health.version")}</dt>
          <dd className="font-mono" dir="ltr">
            {data.version}
          </dd>
          <dt className="text-fg-muted">{t("health.serverTime")}</dt>
          <dd data-testid="server-time" className="tabular-nums">
            {formatDateTime(data.time, language)}
          </dd>
        </dl>
      )}
    </section>
  );
}
