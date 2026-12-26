/**
 * Page state kept in the address bar (2026-12-18): filters, date ranges and pages survive a
 * reload, a shared link, opening a new tab, and "back" from another page.
 *
 * Values are strings (booleans as "1"); only values that differ from the defaults are written,
 * and the address is replaced rather than pushed, so changing a filter never fills the browser
 * history. Unknown values (an edited link) are offered to `sanitize` before use.
 */
import { useState } from "react";
import { useSearchParams } from "react-router";

export function useUrlState<F extends Record<string, string>>(
  defaults: F,
  sanitize?: (values: F) => F,
) {
  const [params, setParams] = useSearchParams();
  const [initial] = useState(defaults);
  const raw = Object.fromEntries(
    Object.entries(initial).map(([key, fallback]) => [key, params.get(key) ?? fallback]),
  ) as F;
  const values = sanitize ? sanitize(raw) : raw;
  const update = (patch: Partial<F>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (value === undefined || value === initial[key] || value === "") next.delete(key);
          else next.set(key, String(value));
        }
        return next;
      },
      { replace: true },
    );
  return { values, update };
}

/** A positive page number from the address (1 when missing or invalid). */
export function pageFrom(value: string): number {
  const page = Number.parseInt(value, 10);
  return Number.isInteger(page) && page > 0 ? page : 1;
}

/** "YYYY-MM-DD" or "" (an edited link never sends an invalid date). */
export function dateOrEmpty(value: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : "";
}
