/**
 * Record drawer navigation, used across the application (Engineering/integration/record-drawer.md).
 *
 * A figure or list opens a drawer listing exactly its records (`DrillTarget`); a record inside
 * the drawer opens on top of it (stack), and "back" returns to the record below. A `RecordLink`
 * — on a page or inside the drawer — is a real link to the record's own page (new tab, copy
 * link and deep links keep working) whose plain click opens the record in the drawer instead of
 * leaving the page. Records without a page of their own (payments, opportunities, audit events)
 * open in the drawer only.
 */
import { createContext, type MouseEvent, type ReactNode, useContext } from "react";
import { Link, useNavigate } from "react-router";

import type { AuditEvent } from "../users/api";
import type { Query } from "./api";

/** Which amount a sales drill totals: order value, amount still due, or money recorded as received. */
export type SalesDrillAmount = "net" | "receivable" | "collected";

/** Filters of an operations call list (one employee's calls in a period). */
export interface CallsDrillParams {
  agent?: string;
  date_from?: string;
  date_to?: string;
  include_test?: boolean;
}

export type DrillTarget =
  | { kind: "sales"; title: string; params: Query; amount?: SalesDrillAmount }
  | { kind: "payments"; title: string; params: Query }
  | { kind: "buyers"; title: string; params: Query }
  | { kind: "contacts"; title: string; params: Query }
  | { kind: "productSales"; title: string; params: Query }
  | { kind: "identityReviews"; title: string; params: Query }
  | { kind: "productReviews"; title: string; params: Query }
  | { kind: "quotes"; title: string; params: Query }
  | { kind: "calls"; title: string; params: CallsDrillParams }
  | { kind: "sale"; key: string }
  | { kind: "customer"; id: string }
  | { kind: "product"; key: string }
  | { kind: "quote"; key: string }
  | { kind: "payment"; key: string }
  | { kind: "opportunity"; id: string }
  /** An abandoned checkout (unified abandoned-checkout workspace; drawer only). */
  | { kind: "checkout"; key: string }
  /** Sales desk documents created in the CRM (their own pages stay available). */
  | { kind: "order"; id: string }
  | { kind: "quotation"; id: string }
  | { kind: "reservation"; id: string }
  | { kind: "case"; id: string }
  /** An imported order of a closed Shopify store (historical data). */
  | { kind: "shopifyOrder"; key: string }
  /** `own`: the agent's own call (agent API); `all`: any call (operations API, with reviews). */
  | { kind: "call"; id: string; scope: "own" | "all" }
  | { kind: "user"; id: string }
  | { kind: "audit"; event: AuditEvent };

export type RecordTarget = Extract<
  DrillTarget,
  {
    kind:
      | "sale"
      | "customer"
      | "product"
      | "quote"
      | "payment"
      | "opportunity"
      | "checkout"
      | "order"
      | "quotation"
      | "reservation"
      | "case"
      | "shopifyOrder"
      | "call"
      | "user"
      | "audit";
  }
>;

export interface DrillApi {
  /** Starts a new stack (from a page). */
  open: (target: DrillTarget) => void;
  /** Opens on top of the current record (from inside the drawer). */
  push: (target: DrillTarget) => void;
}

export const DrillContext = createContext<DrillApi | null>(null);

/** True inside the drawer's content: record links stack instead of starting over. */
export const InDrawerContext = createContext(false);

export function useDrill(): DrillApi | null {
  return useContext(DrillContext);
}

/** The record's own page, or null when it only exists inside the drawer. */
export function recordPath(target: RecordTarget | { kind: "identityReviews" }): string | null {
  switch (target.kind) {
    case "sale":
      return `/crm/sales/${encodeURIComponent(target.key)}`;
    case "customer":
      return `/crm/customers/${target.id}`;
    case "product":
      return `/crm/products/${encodeURIComponent(target.key)}`;
    case "quote":
      return `/crm/quotes/${encodeURIComponent(target.key)}`;
    case "order":
      return `/crm/orders/${target.id}`;
    case "quotation":
      return `/crm/quotations/${target.id}`;
    case "reservation":
      return `/crm/reservations/${target.id}`;
    case "case":
      return `/crm/cases/${target.id}`;
    case "shopifyOrder":
      return `/channels/shopify-history/orders/${encodeURIComponent(target.key)}`;
    case "call":
      return target.scope === "own"
        ? `/agent/calls/${target.id}`
        : `/operations/calls/${target.id}`;
    case "user":
      return `/admin/users/${target.id}`;
    case "identityReviews":
      return "/crm/review/identities";
    case "payment":
    case "opportunity":
    case "checkout":
    case "audit":
      return null;
  }
}

function plainClick(event: MouseEvent) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

/** Opens a record in the drawer (stacked inside it), keeping a real link on pages. */
export function RecordLink({
  to,
  children,
  className = "ui-link",
  testId,
  label,
}: {
  to: RecordTarget;
  children: ReactNode;
  className?: string;
  testId?: string;
  /** Accessible name when the visible text alone is ambiguous. */
  label?: string;
}) {
  const drill = useDrill();
  const inDrawer = useContext(InDrawerContext);
  const path = recordPath(to);
  // Records without a page of their own open in the drawer only (a button).
  if (drill && !path) {
    return (
      <button
        type="button"
        className={`${className} text-start`}
        data-testid={testId}
        aria-label={label}
        onClick={() => (inDrawer ? drill.push(to) : drill.open(to))}
      >
        {children}
      </button>
    );
  }
  if (!path) return <span className={className}>{children}</span>;
  return (
    <Link
      to={path}
      className={className}
      data-testid={testId}
      aria-label={label}
      onClick={(event) => {
        // A plain click stays in the application (drawer); Ctrl/⌘, Shift or middle click keep
        // the browser's behaviour (new tab or window) because this is a real link.
        if (!drill || !plainClick(event)) return;
        event.preventDefault();
        if (inDrawer) drill.push(to);
        else drill.open(to);
      }}
    >
      {children}
    </Link>
  );
}

/**
 * Shows a record reached by an action (a new revision, the order created from a quotation):
 * inside the drawer it opens on top of the current record (back returns to it); on a page it
 * goes to the record's own page as before.
 */
export function useOpenRecord(): (target: RecordTarget) => void {
  const drill = useDrill();
  const inDrawer = useContext(InDrawerContext);
  const navigate = useNavigate();
  return (target) => {
    if (drill && inDrawer) {
      drill.push(target);
      return;
    }
    const path = recordPath(target);
    if (path) void navigate(path);
    else drill?.open(target);
  };
}

/** True when rendered inside the record drawer. */
export function useInDrawer(): boolean {
  return useContext(InDrawerContext);
}
