import { useTranslation } from "react-i18next";

import { PageHeader } from "../components/ui";
import { HealthPanel } from "../features/health/HealthPanel";
import { TelephonyDiagnostics } from "../features/operations/TelephonyDiagnostics";
import { SyncMonitor } from "../features/sync/SyncMonitor";

/** System status: technical diagnostics for Super Admins (route guarded; backend enforces). */
export function HomePage() {
  const { t } = useTranslation();

  return (
    <div className="space-y-6">
      <PageHeader title={t("health.title")} description={t("health.subtitle")} />
      <HealthPanel />
      <TelephonyDiagnostics />
      <SyncMonitor />
    </div>
  );
}
