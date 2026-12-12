import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { Headset } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorAlert,
  Field,
  fieldErrors,
  PageHeader,
} from "../components/ui";
import { changePassword, regenerateRecoveryCodes, useSession } from "../features/auth/api";
import { isAppLanguage } from "../i18n";
import { formatDateTime } from "../lib/format";

const passwordSchema = z
  .object({
    current_password: z.string().min(1),
    new_password: z.string().min(12),
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"] });
type PasswordValues = z.infer<typeof passwordSchema>;

function AccountSummary() {
  const { t, i18n } = useTranslation();
  const user = useSession().data?.user;
  if (!user) return null;
  const lang = isAppLanguage(i18n.language) ? i18n.language : "ar";
  return (
    <Card title={t("account.details")}>
      <dl className="ui-dl">
        <div>
          <dt>{t("fields.fullName")}</dt>
          <dd>{user.full_name}</dd>
        </div>
        <div>
          <dt>{t("fields.email")}</dt>
          <dd dir="ltr" className="text-start">
            {user.email}
          </dd>
        </div>
        <div>
          <dt>{t("fields.role")}</dt>
          <dd>{t(`roles.${user.role ?? "none"}`)}</dd>
        </div>
        <div>
          <dt>{t("fields.mfa")}</dt>
          <dd>
            <Badge tone={user.mfa_enabled ? "green" : "neutral"}>
              {user.mfa_enabled ? t("mfa.enabled") : t("mfa.notEnabled")}
            </Badge>
          </dd>
        </div>
        <div>
          <dt>{t("fields.lastLogin")}</dt>
          <dd>{user.last_login ? formatDateTime(user.last_login, lang) : "—"}</dd>
        </div>
        <div>
          <dt>{t("fields.language")}</dt>
          <dd>{t(`language.${user.preferred_language}`)}</dd>
        </div>
      </dl>
    </Card>
  );
}

function ChangePasswordCard() {
  const { t } = useTranslation();
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    defaultValues: { current_password: "", new_password: "", confirm: "" },
  });
  const mutation = useMutation({
    mutationFn: (v: PasswordValues) => changePassword(v.current_password, v.new_password),
    onSuccess: () => form.reset(),
  });
  return (
    <Card title={t("account.changePassword")}>
      <form
        className="max-w-md space-y-5"
        noValidate
        onSubmit={form.handleSubmit((v) => mutation.mutate(v))}
      >
        {mutation.isSuccess && <Alert tone="success">{t("account.passwordChanged")}</Alert>}
        <ErrorAlert error={mutation.error} />
        <Field
          label={t("fields.currentPassword")}
          type="password"
          autoComplete="current-password"
          error={fieldErrors(mutation.error, "current_password")}
          {...form.register("current_password")}
        />
        <Field
          label={t("fields.newPassword")}
          type="password"
          autoComplete="new-password"
          hint={t("validation.passwordRules")}
          error={
            fieldErrors(mutation.error, "password") ??
            (form.formState.errors.new_password ? t("validation.passwordRules") : undefined)
          }
          {...form.register("new_password")}
        />
        <Field
          label={t("fields.confirmPassword")}
          type="password"
          autoComplete="new-password"
          error={form.formState.errors.confirm && t("validation.passwordMismatch")}
          {...form.register("confirm")}
        />
        <Button type="submit" disabled={mutation.isPending}>
          {t("account.changePassword")}
        </Button>
      </form>
    </Card>
  );
}

function RecoveryCodesCard() {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const mutation = useMutation({
    mutationFn: () => regenerateRecoveryCodes(code),
    onSettled: () => setCode(""),
  });
  return (
    <Card title={t("mfa.codesTitle")}>
      <form
        className="max-w-md space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          mutation.mutate();
        }}
      >
        <p className="text-sm text-fg-muted">{t("mfa.regenerateHelp")}</p>
        <ErrorAlert error={mutation.error} />
        {mutation.data && (
          <>
            <Alert tone="warning">{t("mfa.codesWarning")}</Alert>
            <ul dir="ltr" className="grid grid-cols-2 gap-2 font-mono text-sm">
              {mutation.data.recovery_codes.map((c) => (
                <li
                  key={c}
                  className="rounded-(--radius-control) border border-line bg-surface-2 px-2 py-1.5 text-center"
                >
                  {c}
                </li>
              ))}
            </ul>
          </>
        )}
        <Field
          label={t("mfa.code")}
          name="regen-code"
          dir="ltr"
          inputMode="numeric"
          value={code}
          onChange={(event) => setCode(event.target.value)}
        />
        <Button type="submit" variant="secondary" disabled={!code || mutation.isPending}>
          {t("mfa.regenerate")}
        </Button>
      </form>
    </Card>
  );
}

/** Account information, language (header switch) and password — for every role. */
export function AccountPage() {
  const { t } = useTranslation();
  const user = useSession().data?.user;
  return (
    <div className="space-y-6">
      <PageHeader title={t("nav.account")} description={t("account.subtitle")} />
      <AccountSummary />
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <ChangePasswordCard />
        {user?.mfa_enabled && <RecoveryCodesCard />}
      </div>
    </div>
  );
}

/** Agent workspace (Phase 2 scope: secure shell only; telephony arrives in Phase 3). */
export function AgentWorkspacePage() {
  const { t } = useTranslation();
  const user = useSession().data?.user;
  return (
    <div className="space-y-6">
      <PageHeader title={t("agent.title", { name: user?.full_name ?? "" })} />
      <Card>
        <div className="flex items-start gap-4 text-sm text-fg-muted">
          <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-full bg-surface-2 text-walnut">
            <Headset aria-hidden className="size-5" />
          </span>
          <p>{t("agent.intro")}</p>
        </div>
      </Card>
      <AccountSummary />
    </div>
  );
}
