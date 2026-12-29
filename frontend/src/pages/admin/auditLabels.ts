/**
 * Shared labels of the audit log (B044): an action without a translation is shown as readable
 * words ("business.customer_archived" → "Business customer archived"), never as a raw code, and
 * each outcome has its own tone (denied is amber, a failure red).
 */
import type { TFunction } from "i18next";

/** Readable label for a recorded code or detail key ("failed_attempts" → "Failed attempts"). */
export function humanise(key: string): string {
  const text = key.replace(/[_.]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function auditActionLabel(t: TFunction, action: string): string {
  return t(`audit.actions.${action}`, { defaultValue: humanise(action) });
}

export const OUTCOME_TONES: Record<string, "green" | "amber" | "red" | "neutral"> = {
  success: "green",
  denied: "amber",
  failure: "red",
};
