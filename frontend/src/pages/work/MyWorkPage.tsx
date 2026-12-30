/**
 * My work (B044 / T032 §6): the landing page. It lists what needs the signed-in employee's
 * attention, built only from existing records (no separate task list). Each section appears only
 * when the employee's permissions allow the work, and every count opens the matching filtered
 * list. Telephone call items appear only when a telephone service is connected.
 */
import { ArrowRight, MessageSquarePlus } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Badge, Card, ErrorAlert, PageHeader, Spinner } from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { useMyStats } from "../../features/messaging/api";
import { useDuration } from "../../features/messaging/components";
import { useMyWork, type MyWork } from "../../features/work/api";

type Tone = "urgent" | "attention" | "normal";

type Item = { key: string; label: string; count: number; to: string; tone?: Tone };

/** A compact count tile: the number leads, the label stays fully readable (never clipped). */
function WorkTile({ item }: { item: Item }) {
  const tone = item.count > 0 ? (item.tone ?? "normal") : "normal";
  const accent =
    item.count === 0
      ? "text-fg-muted"
      : tone === "urgent"
        ? "text-danger"
        : tone === "attention"
          ? "text-walnut"
          : "text-fg";
  const frame =
    tone === "urgent"
      ? "border-danger/35 bg-danger/[0.04]"
      : tone === "attention"
        ? "border-gold/60 bg-gold-soft/15"
        : "border-line bg-surface";
  return (
    <Link
      to={item.to}
      className={`group flex min-h-[4.5rem] flex-col justify-between gap-1 rounded-control border px-3 py-2 transition-colors hover:border-walnut hover:bg-surface-2/60 focus-visible:outline-2 focus-visible:outline-gold ${frame}`}
      data-testid={`work-${item.key}`}
    >
      <span className="flex items-center justify-between gap-2">
        <span className={`text-2xl leading-none font-semibold tabular-nums ${accent}`}>
          {item.count}
        </span>
        <ArrowRight
          aria-hidden
          className="size-4 shrink-0 text-fg-muted group-hover:text-fg rtl:rotate-180"
        />
      </span>
      <span
        className={`text-xs leading-snug font-medium ${item.count > 0 ? "text-fg" : "text-fg-muted"}`}
      >
        {item.label}
      </span>
    </Link>
  );
}

/** Items in a section that are overdue or need action now (urgent tone with a count). */
function needsAction(items: Item[]) {
  return items.reduce((sum, item) => sum + (item.tone === "urgent" ? item.count : 0), 0);
}

function Section({
  title,
  hint,
  items,
  footer,
}: {
  title: string;
  hint?: ReactNode;
  items: Item[];
  footer?: ReactNode;
}) {
  const { t } = useTranslation();
  if (items.length === 0) return null;
  const urgent = needsAction(items);
  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
          <h2 className="ui-section-title">{title}</h2>
          {hint && <p className="ui-hint">{hint}</p>}
        </div>
        {urgent > 0 && <Badge tone="red">{t("myWork.needsAction", { count: urgent })}</Badge>}
      </div>
      <div className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-6">
        {items.map((item) => (
          <WorkTile key={item.key} item={item} />
        ))}
      </div>
      {footer}
    </Card>
  );
}

/** Total of the items that need action now (shown in the summary line). */
function urgentTotal(data: MyWork) {
  return (
    (data.follow_ups?.overdue ?? 0) +
    (data.sales?.quotations.past ?? 0) +
    (data.sales?.reservations.past ?? 0) +
    (data.sales?.orders.delivery_overdue ?? 0) +
    (data.cases?.overdue ?? 0) +
    (data.conversations?.over_target ?? 0)
  );
}

export function MyWorkPage() {
  const { t } = useTranslation();
  const session = useSession();
  const user = session.data?.user;
  const perms = user?.permissions ?? [];
  const work = useMyWork();
  const data = work.data;
  const canSell = perms.includes("orders.manage_orders");

  const handlesConversations = perms.includes("messaging.handle_conversations");
  const sections: {
    key: string;
    title: string;
    hint?: string;
    items: Item[];
    footer?: ReactNode;
  }[] = [];
  if (data) {
    if (data.conversations) {
      const c = data.conversations;
      sections.push({
        key: "conversations",
        title: t("myWork.conversations.title"),
        hint: t("myWork.conversations.hint"),
        items: [
          {
            key: "conversations-over-target",
            label: t("myWork.conversations.overTarget"),
            count: c.over_target,
            to: "/inbox?awaiting=1",
            tone: "urgent",
          },
          {
            key: "conversations-awaiting",
            label: t("myWork.conversations.awaiting"),
            count: c.awaiting_reply,
            to: "/inbox?awaiting=1",
            tone: "attention",
          },
          {
            key: "conversations-open",
            label: t("myWork.conversations.open"),
            count: c.open,
            to: "/inbox",
          },
        ],
        footer: handlesConversations ? <MyConversationStats /> : undefined,
      });
    }
    const telephonyOn = data.telephony?.configured === true;
    if (data.follow_ups) {
      sections.push({
        key: "follow-ups",
        title: t("myWork.followUps.title"),
        items: [
          {
            key: "follow-ups-overdue",
            label: t("myWork.followUps.overdue"),
            count: data.follow_ups.overdue,
            to: "/agent#follow-ups",
            tone: "urgent",
          },
          {
            key: "follow-ups-today",
            label: t("myWork.followUps.today"),
            count: data.follow_ups.today,
            to: "/agent#follow-ups",
            tone: "attention",
          },
          {
            key: "follow-ups-upcoming",
            label: t("myWork.followUps.upcoming"),
            count: data.follow_ups.upcoming,
            to: "/agent#follow-ups",
          },
          ...(telephonyOn && data.callbacks
            ? [
                {
                  key: "callbacks",
                  label: t("myWork.followUps.callbacks"),
                  count: data.callbacks.open,
                  to: "/agent#callbacks",
                  tone: "attention" as const,
                },
              ]
            : []),
        ],
      });
    }
    if (data.sales) {
      const s = data.sales;
      sections.push({
        key: "sales",
        title: t("myWork.sales.title"),
        hint: t("myWork.sales.hint"),
        items: [
          {
            key: "quotations-past",
            label: t("myWork.sales.quotationsPast"),
            count: s.quotations.past,
            to: "/crm/quotations?mine=1&validity=past",
            tone: "urgent",
          },
          {
            key: "quotations-expiring",
            label: t("myWork.sales.quotationsExpiring"),
            count: s.quotations.expiring,
            to: "/crm/quotations?mine=1&validity=expiring",
            tone: "attention",
          },
          {
            key: "quotations-accepted",
            label: t("myWork.sales.quotationsAccepted"),
            count: s.quotations.accepted,
            to: "/crm/quotations?mine=1&status=accepted",
            tone: "attention",
          },
          {
            key: "quotations-open",
            label: t("myWork.sales.quotationsOpen"),
            count: s.quotations.open,
            to: "/crm/quotations?mine=1&status=draft,sent",
          },
          {
            key: "reservations-past",
            label: t("myWork.sales.reservationsPast"),
            count: s.reservations.past,
            to: "/crm/reservations?mine=1&validity=past",
            tone: "urgent",
          },
          {
            key: "reservations-expiring",
            label: t("myWork.sales.reservationsExpiring"),
            count: s.reservations.expiring,
            to: "/crm/reservations?mine=1&validity=expiring",
            tone: "attention",
          },
          {
            key: "reservations-active",
            label: t("myWork.sales.reservationsActive"),
            count: s.reservations.active,
            to: "/crm/reservations?mine=1&status=inquiry,requested,confirmed",
          },
          {
            key: "orders-overdue",
            label: t("myWork.sales.deliveryOverdue"),
            count: s.orders.delivery_overdue,
            to: "/crm/orders?mine=1&delivery=overdue",
            tone: "urgent",
          },
          {
            key: "orders-today",
            label: t("myWork.sales.deliveryToday"),
            count: s.orders.delivery_today,
            to: "/crm/orders?mine=1&delivery=today",
            tone: "attention",
          },
          {
            key: "orders-exceptions",
            label: t("myWork.sales.deliveryExceptions"),
            count: s.orders.delivery_exceptions,
            to: "/crm/orders?mine=1&delivery=exceptions",
            tone: "urgent",
          },
          {
            key: "orders-awaiting",
            label: t("myWork.sales.awaitingFulfilment"),
            count: s.orders.awaiting_fulfilment,
            to: "/crm/orders?mine=1&awaiting=1&sort=delivery",
          },
        ],
      });
    }
    if (data.payments && !data.finance?.native_payments) {
      sections.push({
        key: "payments",
        title: t("myWork.payments.title"),
        hint: t("myWork.payments.hint"),
        items: [
          {
            key: "payments-recorded",
            label: t("myWork.payments.recorded"),
            count: data.payments.recorded_awaiting_verification,
            to: "/finance/verify",
          },
        ],
      });
    }
    if (data.cases) {
      sections.push({
        key: "cases",
        title: t("myWork.cases.title"),
        items: [
          {
            key: "cases-overdue",
            label: t("myWork.cases.overdue"),
            count: data.cases.overdue,
            to: "/crm/cases?mine=1&overdue=1",
            tone: "urgent",
          },
          {
            key: "cases-urgent",
            label: t("myWork.cases.urgent"),
            count: data.cases.urgent,
            to: "/crm/cases?mine=1&priority=high,urgent&status=open,in_progress,waiting_customer",
            tone: "attention",
          },
          {
            key: "cases-unresolved",
            label: t("myWork.cases.unresolved"),
            count: data.cases.unresolved,
            to: "/crm/cases?mine=1&status=open,in_progress,waiting_customer",
          },
        ],
      });
    }
    if (data.finance) {
      const f = data.finance;
      const items: Item[] = [];
      if (f.native_payments !== undefined)
        items.push({
          key: "finance-native",
          label: t("myWork.finance.native"),
          count: f.native_payments,
          to: "/finance/verify",
          tone: "attention",
        });
      if (f.website_payments !== undefined)
        items.push({
          key: "finance-website",
          label: t("myWork.finance.website"),
          count: f.website_payments,
          to: "/finance/verify?tab=website",
          tone: "attention",
        });
      if (f.refunds !== undefined)
        items.push({
          key: "finance-refunds",
          label: t("myWork.finance.refunds"),
          count: f.refunds,
          to: "/finance/verify?tab=refunds",
          tone: "attention",
        });
      sections.push({
        key: "finance",
        title: t("myWork.finance.title"),
        hint: f.native_payments_own
          ? t("myWork.finance.ownHint", { count: f.native_payments_own })
          : undefined,
        items,
      });
    }
    if (data.review) {
      const r = data.review;
      const items: Item[] = [];
      if (r.identity_reviews !== undefined)
        items.push({
          key: "review-identities",
          label: t("myWork.review.identities"),
          count: r.identity_reviews,
          to: "/crm/review/identities",
          tone: "attention",
        });
      if (r.product_suggestions !== undefined)
        items.push({
          key: "review-products",
          label: t("myWork.review.products"),
          count: r.product_suggestions,
          to: "/crm/review/products",
        });
      if (r.quote_requests_open !== undefined)
        items.push({
          key: "review-quotes",
          label: t("myWork.review.quoteRequests"),
          count: r.quote_requests_open,
          to: "/crm/quotes?open_only=true",
          tone: "attention",
        });
      sections.push({ key: "review", title: t("myWork.review.title"), items });
    }
    if (data.team) {
      const tm = data.team;
      sections.push({
        key: "team",
        title: t("myWork.team.title"),
        hint: t("myWork.team.hint"),
        items: [
          {
            key: "team-follow-ups",
            label: t("myWork.team.followUpsOverdue"),
            count: tm.follow_ups_overdue ?? 0,
            to: "/management/team?tab=follow-ups",
            tone: "urgent",
          },
          {
            key: "team-quotations-past",
            label: t("myWork.team.quotationsPast"),
            count: tm.quotations_past_validity ?? 0,
            to: "/crm/quotations?validity=past",
            tone: "attention",
          },
          {
            key: "team-delivery-exceptions",
            label: t("myWork.team.deliveryExceptions"),
            count: tm.delivery_exceptions ?? 0,
            to: "/crm/orders?delivery=exceptions",
            tone: "urgent",
          },
          {
            key: "team-orders",
            label: t("myWork.team.ordersAwaiting"),
            count: tm.orders_awaiting_fulfilment ?? 0,
            to: "/crm/orders?awaiting=1&sort=delivery",
          },
          {
            key: "team-cases-overdue",
            label: t("myWork.team.casesOverdue"),
            count: tm.overdue_cases ?? 0,
            to: "/crm/cases?overdue=1",
            tone: "urgent",
          },
          {
            key: "team-workload",
            label: t("myWork.team.casesUnresolved"),
            count: tm.unresolved_cases ?? 0,
            to: "/management/team",
          },
        ],
      });
    }
  }

  const urgent = data ? urgentTotal(data) : 0;
  // Attention first: sections holding overdue work move to the top (their order is otherwise kept).
  const ordered = [
    ...sections.filter((section) => needsAction(section.items) > 0),
    ...sections.filter((section) => needsAction(section.items) === 0),
  ];
  return (
    <div className="space-y-4" data-testid="my-work">
      <PageHeader
        title={t("myWork.title")}
        description={
          data
            ? urgent > 0
              ? t("myWork.summaryUrgent", { count: urgent })
              : t("myWork.summaryClear")
            : t("myWork.subtitle")
        }
        actions={
          canSell ? (
            <Link
              to="/crm/workspace"
              className="ui-btn-primary"
              data-testid="work-new-conversation"
            >
              <MessageSquarePlus aria-hidden className="size-4" />
              {t("myWork.newConversation")}
            </Link>
          ) : undefined
        }
      />
      <ErrorAlert error={work.error} />
      {work.isPending ? (
        <Spinner />
      ) : sections.length === 0 ? (
        <Card>
          <p className="text-sm text-fg-muted">{t("myWork.nothing")}</p>
        </Card>
      ) : (
        ordered.map((section) => (
          <Section
            key={section.key}
            title={section.title}
            hint={section.hint}
            items={section.items}
            footer={section.footer}
          />
        ))
      )}
    </div>
  );
}

/** The employee's own reply figures (server's default period; shown only when available). */
function MyConversationStats() {
  const { t } = useTranslation();
  const duration = useDuration();
  const stats = useMyStats({});
  if (!stats.data) return null;
  const pct = stats.data.within_target_pct;
  return (
    <p className="ui-hint mt-2.5" data-testid="my-conversation-stats">
      {t("myWork.conversations.stats", {
        replied: stats.data.replied_conversations,
        response: duration(stats.data.avg_first_response_seconds),
        within: pct === null ? "—" : `${Math.round(pct)}%`,
      })}
    </p>
  );
}
