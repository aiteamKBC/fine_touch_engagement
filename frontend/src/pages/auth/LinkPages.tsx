/**
 * Pages opened from single-use links: account activation (B011) and password recovery.
 * The token is read from the URL fragment, removed from the address bar immediately, and sent
 * only in POST bodies.
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { z } from "zod";

import { Alert, Button, Card, ErrorAlert, Field, fieldErrors, Spinner } from "../../components/ui";
import {
  acceptInvitation,
  completePasswordReset,
  inspectInvitation,
  inspectPasswordReset,
  tokenFromHash,
} from "../../features/auth/api";
import { ApiError } from "../../lib/http";

const passwordSchema = z
  .object({ password: z.string().min(12), confirm: z.string() })
  .refine((values) => values.password === values.confirm, { path: ["confirm"] });
type PasswordValues = z.infer<typeof passwordSchema>;

function useLinkToken(): string {
  const [token] = useState(() => {
    const value = tokenFromHash(window.location.hash);
    if (value) window.history.replaceState(null, "", window.location.pathname);
    return value;
  });
  return token;
}

interface LinkPageProps {
  kind: "activate" | "reset";
  inspect: (token: string) => Promise<{ email: string; full_name: string }>;
  submit: (token: string, password: string) => Promise<{ email: string }>;
}

function LinkPasswordPage({ kind, inspect, submit }: LinkPageProps) {
  const { t } = useTranslation();
  const token = useLinkToken();
  const holder = useQuery({
    queryKey: ["link", kind, token],
    queryFn: () => inspect(token),
    enabled: Boolean(token),
    retry: false,
    staleTime: Infinity,
  });
  const form = useForm<PasswordValues>({
    resolver: zodResolver(passwordSchema),
    defaultValues: { password: "", confirm: "" },
  });
  const mutation = useMutation({
    mutationFn: (values: PasswordValues) => submit(token, values.password),
  });

  const title = t(`links.${kind}.pageTitle`);
  if (mutation.isSuccess) {
    return (
      <div className="mx-auto max-w-md space-y-6">
        <h1 className="ui-page-title">{title}</h1>
        <Alert tone="success">{t(`links.${kind}.done`)}</Alert>
        <Link to="/login" className="ui-link">
          {t("auth.goToSignIn")}
        </Link>
      </div>
    );
  }
  // "Invalid link" only when the server says so. Any other failure (network, rate limit,
  // security check) shows its own message, so a valid link is never reported as invalid.
  const invalid =
    !token ||
    (holder.isError && holder.error instanceof ApiError && holder.error.code === "invalid_link");
  if (invalid || holder.isError) {
    return (
      <div className="mx-auto max-w-md space-y-6">
        <h1 className="ui-page-title">{title}</h1>
        {invalid ? <Alert>{t("errors.invalid_link")}</Alert> : <ErrorAlert error={holder.error} />}
      </div>
    );
  }
  if (holder.isPending) return <Spinner />;

  return (
    <div className="mx-auto max-w-md space-y-6">
      <h1 className="ui-page-title">{title}</h1>
      <p className="text-sm text-fg-muted">
        {t(`links.${kind}.intro`, { name: holder.data.full_name })}{" "}
        <span dir="ltr" className="font-medium">
          {holder.data.email}
        </span>
      </p>
      <Card>
        <form
          className="space-y-4"
          noValidate
          onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
        >
          <ErrorAlert error={mutation.error} />
          <Field
            label={t("fields.newPassword")}
            type="password"
            autoComplete="new-password"
            hint={t("validation.passwordRules")}
            error={
              fieldErrors(mutation.error, "password") ??
              (form.formState.errors.password ? t("validation.passwordRules") : undefined)
            }
            {...form.register("password")}
          />
          <Field
            label={t("fields.confirmPassword")}
            type="password"
            autoComplete="new-password"
            error={form.formState.errors.confirm && t("validation.passwordMismatch")}
            {...form.register("confirm")}
          />
          <Button type="submit" className="w-full" disabled={mutation.isPending}>
            {t(`links.${kind}.submit`)}
          </Button>
        </form>
      </Card>
    </div>
  );
}

export function ActivatePage() {
  return <LinkPasswordPage kind="activate" inspect={inspectInvitation} submit={acceptInvitation} />;
}

export function ResetPasswordPage() {
  return (
    <LinkPasswordPage kind="reset" inspect={inspectPasswordReset} submit={completePasswordReset} />
  );
}
