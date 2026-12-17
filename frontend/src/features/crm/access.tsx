/** Error state that tells a refused request (permission denied) apart from other failures. */
import { Lock } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmptyState, ErrorAlert } from "../../components/ui";
import { ApiError } from "../../lib/http";

export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403;
}

export function AccessError({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  if (isForbidden(error)) {
    return (
      <div data-testid="permission-denied">
        <EmptyState icon={Lock}>{t("crm.drill.forbidden")}</EmptyState>
      </div>
    );
  }
  return <ErrorAlert error={error} />;
}
