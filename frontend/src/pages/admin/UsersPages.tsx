/** Super Admin user management (B011, T005). Every action is authorised by the backend. */
import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ScrollText, Search, UserPlus, Users } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useUrlState } from "../../lib/urlState";
import { useConfirm } from "../../components/ConfirmDialog";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";
import { z } from "zod";

import { CopyLink } from "../../components/CopyLink";
import { useUnsavedChanges } from "../../components/SideDrawer";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  Field,
  fieldErrors,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { type Role, useSession } from "../../features/auth/api";
import { RecordLink, useDrill } from "../../features/crm/drill";
import {
  type AccountStatus,
  type AuditEvent,
  changeRole,
  createUser,
  getUser,
  type IssuedLink,
  listUsers,
  type ManagedUserDetail,
  revokeInvitation,
  runUserAction,
  type UserAction,
  userAudit,
  type UserFilters,
} from "../../features/users/api";
import { isAppLanguage } from "../../i18n";
import { BUSINESS_TIME_ZONE, formatDateTime } from "../../lib/format";
import { WorkHandoverCard } from "../crm/WorkHandover";
import { unrecognised } from "../../lib/labels";
import { auditActionLabel, OUTCOME_TONES } from "./auditLabels";

const STATUS_TONE: Record<AccountStatus, "green" | "sky" | "amber" | "red"> = {
  active: "green",
  invited: "sky",
  invitation_expired: "amber",
  suspended: "red",
};

export function StatusBadge({ status }: { status: AccountStatus }) {
  const { t } = useTranslation();
  return (
    <Badge tone={STATUS_TONE[status] ?? "neutral"}>
      {t(`status.${status}`, { defaultValue: unrecognised(t, status) })}
    </Badge>
  );
}

/** Outcome of an audit event: success green, denied amber, failure red (B044). */
export function OutcomeBadge({ outcome }: { outcome: string }) {
  const { t } = useTranslation();
  return (
    <Badge tone={OUTCOME_TONES[outcome] ?? "neutral"}>
      {t(`audit.outcomes.${outcome}`, { defaultValue: unrecognised(t, outcome) })}
    </Badge>
  );
}

function useLang() {
  const { i18n } = useTranslation();
  return isAppLanguage(i18n.language) ? i18n.language : "ar";
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  children: ReactNode;
}) {
  return (
    <label className="space-y-1.5 max-sm:w-full">
      <span className="ui-label">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="ui-select"
      >
        {children}
      </select>
    </label>
  );
}

export function UsersPage() {
  const { t } = useTranslation();
  const lang = useLang();
  // Kept in the address (filters and the page cursor): reload, share and "back" keep the list.
  const { values, update: write } = useUrlState({ search: "", role: "", status: "", cursor: "" });
  const filters = {
    search: values.search,
    role: values.role,
    status: values.status,
  } as UserFilters;
  const cursor = values.cursor || null;
  const setCursor = (next: string | null) => write({ cursor: next ?? "" });
  const users = useQuery({
    queryKey: ["users", filters, cursor],
    queryFn: () => listUsers(filters, cursor),
    placeholderData: keepPreviousData,
  });
  const update = (patch: Partial<UserFilters>) => write({ ...patch, cursor: "" });

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("users.title")}
        description={t("users.subtitle")}
        actions={
          <Link to="/admin/users/new" className="ui-btn-primary">
            <UserPlus aria-hidden className="size-4" />
            {t("users.create")}
          </Link>
        }
      />
      <Card>
        <div className="mb-5 flex flex-wrap items-end gap-3">
          <label className="min-w-60 flex-1 space-y-1.5">
            <span className="ui-label">{t("users.search")}</span>
            <span className="relative block">
              <Search
                aria-hidden
                className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-fg-muted"
              />
              <input
                type="search"
                value={filters.search}
                onChange={(event) => update({ search: event.target.value })}
                className="ui-input ps-9"
              />
            </span>
          </label>
          <Select
            label={t("fields.role")}
            value={filters.role ?? ""}
            onChange={(v) => update({ role: v as Role | "" })}
          >
            <option value="">{t("common.all")}</option>
            <option value="super_admin">{t("roles.super_admin")}</option>
            <option value="agent">{t("roles.agent")}</option>
          </Select>
          <Select
            label={t("fields.status")}
            value={filters.status ?? ""}
            onChange={(v) => update({ status: v as AccountStatus | "" })}
          >
            <option value="">{t("common.all")}</option>
            {(["active", "invited", "invitation_expired", "suspended"] as const).map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </Select>
        </div>
        <ErrorAlert error={users.error} />
        {users.isPending ? (
          <Spinner />
        ) : (
          <div>
            <div className="ui-table-wrap">
              <table className="ui-table">
                <thead>
                  <tr>
                    <th>{t("fields.fullName")}</th>
                    <th>{t("fields.email")}</th>
                    <th>{t("fields.role")}</th>
                    <th>{t("fields.status")}</th>
                    <th>{t("fields.lastLogin")}</th>
                  </tr>
                </thead>
                <tbody>
                  {users.data?.results.map((user) => (
                    <tr key={user.id}>
                      <td>
                        <span className="flex items-center gap-3">
                          <Avatar name={user.full_name} size="sm" />
                          <RecordLink
                            to={{ kind: "user", id: user.id }}
                            className="font-medium whitespace-nowrap text-fg hover:text-walnut hover:underline hover:decoration-gold hover:underline-offset-4"
                            testId="user-open"
                          >
                            {user.full_name}
                          </RecordLink>
                          {user.locked && <Badge tone="red">{t("users.locked")}</Badge>}
                        </span>
                      </td>
                      <td dir="ltr" className="text-fg-muted">
                        <span className="block text-start">{user.email}</span>
                      </td>
                      <td>{t(`roles.${user.role ?? "none"}`)}</td>
                      <td>
                        <StatusBadge status={user.status} />
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">
                        {user.last_login ? formatDateTime(user.last_login, lang) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {users.data?.results.length === 0 && (
                <EmptyState icon={Users}>{t("users.empty")}</EmptyState>
              )}
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <Button
                variant="secondary"
                disabled={!users.data?.previous}
                onClick={() => setCursor(users.data?.previous ?? null)}
              >
                {t("common.previous")}
              </Button>
              <Button
                variant="secondary"
                disabled={!users.data?.next}
                onClick={() => setCursor(users.data?.next ?? null)}
              >
                {t("common.next")}
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

const createSchema = z.object({
  full_name: z.string().trim().min(1).max(150),
  email: z.email(),
  role: z.enum(["super_admin", "agent"]),
  preferred_language: z.enum(["ar", "en"]),
});
type CreateValues = z.infer<typeof createSchema>;

export function UserCreatePage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const form = useForm<CreateValues>({
    resolver: zodResolver(createSchema),
    defaultValues: { full_name: "", email: "", role: "agent", preferred_language: "ar" },
  });
  const mutation = useMutation({
    mutationFn: createUser,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });

  if (mutation.data) {
    const { user, invitation } = mutation.data;
    return (
      <div className="space-y-6">
        <h1 className="ui-page-title">{t("users.created", { name: user.full_name })}</h1>
        <CopyLink link={invitation} kind="invitation" />
        <div className="flex gap-5">
          <Link to={`/admin/users/${user.id}`} className="ui-link">
            {t("users.openAccount")}
          </Link>
          <Link to="/admin/users" className="ui-link">
            {t("users.backToList")}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader title={t("users.create")} description={t("users.createSubtitle")} />
      <Card>
        <form
          className="max-w-xl space-y-5"
          noValidate
          onSubmit={form.handleSubmit((v) => mutation.mutate(v))}
        >
          <ErrorAlert error={mutation.error} />
          <Field
            label={t("fields.fullName")}
            error={form.formState.errors.full_name && t("validation.required")}
            {...form.register("full_name")}
          />
          <Field
            label={t("fields.email")}
            type="email"
            dir="ltr"
            error={
              fieldErrors(mutation.error, "email") ??
              (form.formState.errors.email && t("validation.email"))
            }
            {...form.register("email")}
          />
          <label className="block space-y-1.5">
            <span className="ui-label">{t("fields.role")}</span>
            <select {...form.register("role")} className="ui-select">
              <option value="agent">{t("roles.agent")}</option>
              <option value="super_admin">{t("roles.super_admin")}</option>
            </select>
          </label>
          <label className="block space-y-1.5">
            <span className="ui-label">{t("fields.language")}</span>
            <select {...form.register("preferred_language")} className="ui-select">
              <option value="ar">{t("language.ar")}</option>
              <option value="en">{t("language.en")}</option>
            </select>
          </label>
          <Alert tone="info">{t("users.createHelp")}</Alert>
          <Button type="submit" disabled={mutation.isPending}>
            {t("users.createSubmit")}
          </Button>
        </form>
      </Card>
    </div>
  );
}

interface ActionDef {
  action: UserAction;
  label: string;
  confirm?: string;
  variant?: "primary" | "secondary" | "danger";
  visible: (u: ManagedUserDetail) => boolean;
}

export function UserDetailPage() {
  const { userId = "" } = useParams();
  return <UserDetailView userId={userId} />;
}

/** First day of the current business month (employee activity link). */
function monthStart(): string {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: BUSINESS_TIME_ZONE }).format(
    new Date(),
  );
  return `${today.slice(0, 8)}01`;
}

/**
 * Employee details and the supported administration actions: the employee page, or the record
 * drawer (layout "drawer"). An unapplied role choice counts as an unsaved change there.
 */
export function UserDetailView({
  userId,
  layout = "page",
}: {
  userId: string;
  layout?: "page" | "drawer";
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const navigate = useNavigate();
  const drill = useDrill();
  const queryClient = useQueryClient();
  const me = useSession().data?.user;
  // Translated, right-to-left aware confirmations (replace the browser's window.confirm).
  const [confirm, confirmDialog] = useConfirm();
  const [link, setLink] = useState<{
    link: IssuedLink;
    kind: "invitation" | "password_reset";
  } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [nextRole, setNextRole] = useState<Role | "">("");

  const user = useQuery({ queryKey: ["user", userId], queryFn: () => getUser(userId) });
  const audit = useQuery({
    queryKey: ["user", userId, "audit"],
    queryFn: () => userAudit(userId),
    enabled: Boolean(me?.permissions.includes("audit.view_auditevent")),
  });

  const refresh = async (data: ManagedUserDetail) => {
    queryClient.setQueryData(["user", userId], data);
    await queryClient.invalidateQueries({ queryKey: ["users"] });
    await queryClient.invalidateQueries({ queryKey: ["user", userId, "audit"] });
  };

  const action = useMutation({
    mutationFn: (a: UserAction) => runUserAction(userId, a),
    onSuccess: async (result, a) => {
      await refresh(result.user);
      if (result.invitation) setLink({ link: result.invitation, kind: "invitation" });
      else if (result.password_reset)
        setLink({ link: result.password_reset, kind: "password_reset" });
      else setNotice(t(`users.done.${a}`));
    },
  });
  const revoke = useMutation({
    mutationFn: () => revokeInvitation(userId),
    onSuccess: async (result) => {
      await refresh(result.user);
      setLink(null);
      setNotice(t("users.done.invitationRevoked"));
    },
  });
  const role = useMutation({
    mutationFn: (r: Role) => changeRole(userId, r),
    onSuccess: async (result) => {
      await refresh(result.user);
      setNextRole("");
      setNotice(t("users.done.role"));
    },
  });
  useUnsavedChanges(Boolean(nextRole && nextRole !== user.data?.role));
  const canCalls = Boolean(me?.permissions.includes("calls.view_operations"));

  if (user.isPending) return <Spinner />;
  if (user.isError) {
    return (
      <div className="space-y-4">
        <ErrorAlert error={user.error} />
        {layout === "page" && (
          <Button variant="secondary" onClick={() => void navigate("/admin/users")}>
            {t("users.backToList")}
          </Button>
        )}
      </div>
    );
  }
  const u = user.data;
  const isSelf = me?.id === u.id;
  const neverActivated = u.status === "invited" || u.status === "invitation_expired";

  const actions: ActionDef[] = [
    { action: "invitation", label: t("users.actions.reissue"), visible: () => neverActivated },
    {
      action: "password-reset",
      label: t("users.actions.passwordReset"),
      visible: (x) => x.status === "active" && !x.privileged,
    },
    { action: "unlock", label: t("users.actions.unlock"), visible: (x) => x.locked },
    {
      action: "sessions/revoke",
      label: t("users.actions.revokeSessions"),
      confirm: t("users.confirm.revokeSessions"),
      visible: (x) => x.has_active_session && !isSelf,
    },
    {
      action: "mfa/reset",
      label: t("users.actions.resetMfa"),
      confirm: t("users.confirm.resetMfa"),
      variant: "danger",
      visible: (x) => x.mfa_enabled && !isSelf && !x.privileged,
    },
    {
      action: "suspend",
      label: t("users.actions.suspend"),
      confirm: t("users.confirm.suspend"),
      variant: "danger",
      visible: (x) => x.status !== "suspended" && !isSelf,
    },
    {
      action: "reactivate",
      label: t("users.actions.reactivate"),
      visible: (x) => x.status === "suspended",
    },
  ];

  const busy = action.isPending || revoke.isPending || role.isPending;
  const run = (def: ActionDef) => {
    setNotice(null);
    setLink(null);
    if (def.confirm) {
      void confirm({
        title: def.label,
        message: def.confirm,
        confirmLabel: def.label,
        tone: def.variant === "danger" ? "danger" : "primary",
      }).then((answer) => {
        if (answer.confirmed) action.mutate(def.action);
      });
      return;
    }
    action.mutate(def.action);
  };

  return (
    <div className="space-y-6" data-testid="user-detail">
      {layout === "page" ? (
        <PageHeader
          leading={<Avatar name={u.full_name} size="lg" />}
          title={u.full_name}
          description={
            <span className="flex flex-wrap items-center gap-2">
              <span dir="ltr">{u.email}</span>
              <StatusBadge status={u.status} />
              {u.locked && <Badge tone="red">{t("users.locked")}</Badge>}
            </span>
          }
        />
      ) : (
        <div className="flex items-center gap-3">
          <Avatar name={u.full_name} size="lg" />
          <div className="min-w-0 space-y-1">
            <h3 className="text-base font-semibold text-fg">{u.full_name}</h3>
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <span dir="ltr" className="text-fg-muted">
                {u.email}
              </span>
              <StatusBadge status={u.status} />
              {u.locked && <Badge tone="red">{t("users.locked")}</Badge>}
            </p>
          </div>
        </div>
      )}
      {notice && <Alert tone="success">{notice}</Alert>}
      {link && <CopyLink link={link.link} kind={link.kind} />}
      {u.privileged && !isSelf && <Alert tone="info">{t("users.privilegedRecovery")}</Alert>}
      <ErrorAlert error={action.error ?? revoke.error ?? role.error} />

      <Card title={t("account.details")}>
        <dl className="ui-dl">
          <Detail label={t("fields.email")}>
            <span dir="ltr">{u.email}</span>
          </Detail>
          <Detail label={t("fields.role")}>{t(`roles.${u.role ?? "none"}`)}</Detail>
          <Detail label={t("fields.mfa")}>
            {u.mfa_enabled ? t("mfa.enabled") : t("mfa.notEnabled")}
          </Detail>
          <Detail label={t("fields.lastLogin")}>
            {u.last_login ? formatDateTime(u.last_login, lang) : "—"}
          </Detail>
          <Detail label={t("users.createdAt")}>{formatDateTime(u.date_joined, lang)}</Detail>
          <Detail label={t("users.session")}>
            {u.session
              ? t("users.sessionActive", { time: formatDateTime(u.session.last_seen_at, lang) })
              : "—"}
          </Detail>
          {u.invitation && (
            <Detail label={t("users.invitationExpires")}>
              {formatDateTime(u.invitation.expires_at, lang)}
            </Detail>
          )}
          {u.locked_until && u.locked && (
            <Detail label={t("users.lockedUntil")}>{formatDateTime(u.locked_until, lang)}</Detail>
          )}
        </dl>
      </Card>

      <Card title={t("users.actionsTitle")}>
        <div className="flex flex-wrap gap-2.5">
          {actions
            .filter((def) => def.visible(u))
            .map((def) => (
              <Button
                key={def.action}
                variant={def.variant ?? "secondary"}
                disabled={busy}
                onClick={() => run(def)}
              >
                {def.label}
              </Button>
            ))}
          {u.invitation && (
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => {
                void confirm({
                  title: t("users.actions.revokeInvitation"),
                  message: t("users.confirm.revokeInvitation"),
                  confirmLabel: t("users.actions.revokeInvitation"),
                  tone: "danger",
                }).then((answer) => {
                  if (answer.confirmed) revoke.mutate();
                });
              }}
            >
              {t("users.actions.revokeInvitation")}
            </Button>
          )}
        </div>
        {!isSelf && u.role && (
          <div className="mt-6 flex flex-wrap items-end gap-3 border-t border-line pt-5">
            <label className="space-y-1.5 max-sm:w-full">
              <span className="ui-label">{t("users.changeRole")}</span>
              <select
                value={nextRole || u.role}
                onChange={(event) => setNextRole(event.target.value as Role)}
                className="ui-select"
              >
                <option value="agent">{t("roles.agent")}</option>
                <option value="super_admin">{t("roles.super_admin")}</option>
              </select>
            </label>
            <Button
              variant="secondary"
              disabled={busy || !nextRole || nextRole === u.role}
              onClick={() => {
                if (!nextRole || nextRole === u.role) return;
                void confirm({
                  title: t("users.applyRole"),
                  message: t("users.confirm.role"),
                  confirmLabel: t("users.applyRole"),
                }).then((answer) => {
                  if (answer.confirmed) role.mutate(nextRole);
                });
              }}
            >
              {t("users.applyRole")}
            </Button>
          </div>
        )}
        {isSelf && <p className="mt-4 text-sm text-fg-muted">{t("users.selfNote")}</p>}
      </Card>

      {!isSelf && u.role === "agent" && <WorkHandoverCard userId={u.id} />}

      {canCalls && u.role === "agent" && drill && (
        <Card title={t("users.activity")}>
          <p className="ui-hint mb-3">{t("users.activityHint")}</p>
          <Button
            variant="secondary"
            onClick={() =>
              drill.push({
                kind: "calls",
                title: t("performance.callsTitle", { name: u.full_name }),
                params: {
                  agent: u.id,
                  date_from: monthStart(),
                  date_to: new Intl.DateTimeFormat("en-CA", {
                    timeZone: BUSINESS_TIME_ZONE,
                  }).format(new Date()),
                  include_test: false,
                },
              })
            }
          >
            {t("users.callsThisMonth")}
          </Button>
        </Card>
      )}

      {audit.data && (
        <Card title={t("audit.forUser")}>
          <AuditTable events={audit.data.results} />
        </Card>
      )}
      {confirmDialog}
    </div>
  );
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function AuditTable({ events }: { events: AuditEvent[] }) {
  const { t } = useTranslation();
  const lang = useLang();
  if (events.length === 0) return <EmptyState icon={ScrollText}>{t("audit.empty")}</EmptyState>;
  return (
    <div className="ui-table-wrap">
      <table className="ui-table">
        <thead>
          <tr>
            <th>{t("audit.time")}</th>
            <th>{t("audit.action")}</th>
            <th>{t("audit.actor")}</th>
            <th>{t("audit.outcome")}</th>
          </tr>
        </thead>
        <tbody>
          {events.map((event) => (
            <tr key={event.id}>
              <td className="whitespace-nowrap text-fg-muted">
                {formatDateTime(event.occurred_at, lang)}
              </td>
              <td>
                <RecordLink to={{ kind: "audit", event }} testId="audit-open">
                  {auditActionLabel(t, event.action)}
                </RecordLink>
              </td>
              <td dir="ltr" className="text-fg-muted">
                <span className="block text-start">
                  {event.actor?.email ?? t(`audit.actorType.${event.actor_type}`)}
                </span>
              </td>
              <td>
                <OutcomeBadge outcome={event.outcome} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
