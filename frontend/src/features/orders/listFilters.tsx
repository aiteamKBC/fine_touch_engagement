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

/** Responsible employee (or case owner) filter: visible and removable for supervisors. */
export function ResponsibleFilter({
  value,
  onChange,
  people = "sales",
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  people?: "sales" | "cases";
  label?: string;
}) {
  const { t } = useTranslation();
  const canFilter = useCanFilterPeople();
  const staff = useStaff(canFilter);
  if (!canFilter) return null;
  const list = staff.data?.[people] ?? [];
  const options: [string, string][] = [
    ["", t("orders.list.everyone")],
    ...list.map((person): [string, string] => [person.id, person.full_name]),
  ];
  if (value && !list.some((person) => person.id === value)) {
    options.push([value, t("orders.list.selectedEmployee")]);
  }
  return (
    <SelectFilter
      label={label ?? t("orders.list.responsibleEmployee")}
      value={value}
      onChange={onChange}
      options={options}
    />
  );
}
