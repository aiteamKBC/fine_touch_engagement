/** Call operations (B044): the six call-management screens share one menu entry and this tab
 * strip, instead of six separate menu items. Routes are unchanged (bookmarks keep working). */
import { useTranslation } from "react-i18next";
import { NavLink } from "react-router";

const TABS: [to: string, labelKey: string, end?: boolean][] = [
  ["/operations", "nav.operations", true],
  ["/operations/calls", "nav.callHistory"],
  ["/operations/performance", "nav.performance"],
  ["/operations/quality", "nav.quality"],
  ["/operations/recordings", "nav.recordings"],
];

export function OperationsTabs() {
  const { t } = useTranslation();
  return (
    <nav
      aria-label={t("nav.callOperations")}
      className="mb-3 flex gap-1 overflow-x-auto border-b border-line"
      data-testid="operations-tabs"
    >
      {TABS.map(([to, label, end]) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            `-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
              isActive ? "border-walnut text-fg" : "border-transparent text-fg-muted hover:text-fg"
            }`
          }
        >
          {t(label)}
        </NavLink>
      ))}
    </nav>
  );
}
