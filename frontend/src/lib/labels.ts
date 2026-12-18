import type { TFunction } from "i18next";

/**
 * Label for a value that has no translation (U-04). An unexpected status, stage or kind is shown
 * as "Unrecognised (value)", never as if it were a known business state and never as a bare
 * code. A missing value is shown as a dash.
 */
export function unrecognised(t: TFunction, value: string | null | undefined): string {
  return value ? t("common.unrecognised", { value }) : "—";
}
