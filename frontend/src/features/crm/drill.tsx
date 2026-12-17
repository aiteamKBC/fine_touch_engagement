/**
 * Drill-down navigation for the business dashboard side drawer.
 *
 * A dashboard figure opens a drawer listing exactly its records (`DrillTarget`); a record inside
 * the list opens on top of it (stack), and "back" returns to the list. Outside a drawer the same
 * `RecordLink` is an ordinary link to the record's page, so detail views work in both places.
 */
import { createContext, type ReactNode, useContext } from "react";
import { Link } from "react-router";

import type { Query } from "./api";

/** Which amount a sales drill totals: order value, amount still due, or money recorded as received. */
export type SalesDrillAmount = "net" | "receivable" | "collected";

export type DrillTarget =
  | { kind: "sales"; title: string; params: Query; amount?: SalesDrillAmount }
  | { kind: "payments"; title: string; params: Query }
  | { kind: "buyers"; title: string; params: Query }
  | { kind: "contacts"; title: string; params: Query }
  | { kind: "productSales"; title: string; params: Query }
  | { kind: "identityReviews"; title: string; params: Query }
  | { kind: "productReviews"; title: string; params: Query }
  | { kind: "quotes"; title: string; params: Query }
  | { kind: "sale"; key: string }
  | { kind: "customer"; id: string }
  | { kind: "product"; key: string }
  | { kind: "quote"; key: string };

export type RecordTarget = Extract<
  DrillTarget,
  { kind: "sale" | "customer" | "product" | "quote" }
>;

export interface DrillApi {
  open: (target: DrillTarget) => void;
  push: (target: DrillTarget) => void;
}

export const DrillContext = createContext<DrillApi | null>(null);

export function useDrill(): DrillApi | null {
  return useContext(DrillContext);
}

export function recordPath(target: RecordTarget | { kind: "identityReviews" }): string {
  switch (target.kind) {
    case "sale":
      return `/crm/sales/${encodeURIComponent(target.key)}`;
    case "customer":
      return `/crm/customers/${target.id}`;
    case "product":
      return `/crm/products/${encodeURIComponent(target.key)}`;
    case "quote":
      return `/crm/quotes/${encodeURIComponent(target.key)}`;
    case "identityReviews":
      return "/crm/review/identities";
  }
}

/** Opens a record inside the drawer when there is one, otherwise links to its page. */
export function RecordLink({
  to,
  children,
  className = "ui-link",
}: {
  to: RecordTarget;
  children: ReactNode;
  className?: string;
}) {
  const drill = useDrill();
  if (drill) {
    return (
      <button type="button" className={`${className} text-start`} onClick={() => drill.push(to)}>
        {children}
      </button>
    );
  }
  return (
    <Link to={recordPath(to)} className={className}>
      {children}
    </Link>
  );
}
