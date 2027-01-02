/**
 * Shared filters of the sales desk lists (orders, quotations, reservations, service cases):
 * the responsible employee (supervisors only; links from the team workload page carry
 * `responsible_id`) and status selects that keep a comma list from the address visible.
 */
import { useTranslation } from "react-i18next";

import { SelectFilter } from "../crm/components";
import { useStaff } from "./api";
import { useDeskPermissions } from "./components";

/** Whether the signed-in employee may filter the lists by another employee. */
export function useCanFilterPeople(): boolean {
  const perms = useDeskPermissions();
  return perms.supervise_work || perms.view_all;
}

/** The status options, plus the current value when it is a list not offered (an edited link). */
export function withCurrentStatus(
  current: string,
  options: [string, string][],
  fallbackLabel: string,
): [string, string][] {
  if (!current || options.some(([value]) => value === current)) return options;
  return [...options, [current, fallbackLabel]];
}

/** Value of the "Mine" choice in the combined filter (never an employee id). */
const MINE = "mine";

/**
 * Responsible employee (or case owner) filter: visible and removable for supervisors. One select
 * (2027-01-01 cleanup) offers "Everyone", "Mine" (when `mine` is given) and each employee; the
 * `mine=1` and `responsible_id` address parameters are unchanged, so existing links still work.
 */
export function ResponsibleFilter({
  value,
  onChange,
  people = "sales",
  label,
  mine,
  onMineChange,
}: {
  value: string;
  onChange: (value: string) => void;
  people?: "sales" | "cases";
  label?: string;
  /** Current `mine` parameter ("1" or ""); omit to offer no "Mine" choice. */
  mine?: string;
  /** Receives the new `mine` and responsible values together (one address update). */
  onMineChange?: (mine: string, responsible: string) => void;
}) {
  const { t } = useTranslation();
  const canFilter = useCanFilterPeople();
  const staff = useStaff(canFilter);
  if (!canFilter) return null;
  const list = staff.data?.[people] ?? [];
  const withMine = mine !== undefined && onMineChange !== undefined;
  const options: [string, string][] = [
    ["", t("orders.list.everyone")],
    ...(withMine ? [[MINE, t("orders.list.mine")] as [string, string]] : []),
    ...list.map((person): [string, string] => [person.id, person.full_name]),
  ];
  if (value && !list.some((person) => person.id === value)) {
    options.push([value, t("orders.list.selectedEmployee")]);
  }
  return (
    <SelectFilter
      label={label ?? t("orders.list.responsible")}
      value={withMine && mine === "1" && !value ? MINE : value}
      onChange={(next) => {
        if (!withMine) onChange(next);
        else if (next === MINE) onMineChange("1", "");
        else onMineChange("", next);
      }}
      options={options}
    />
  );
}
