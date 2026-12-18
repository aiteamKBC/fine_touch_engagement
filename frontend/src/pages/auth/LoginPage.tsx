import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Navigate, useLocation, useNavigate } from "react-router";
import { z } from "zod";

import { Alert, Button, Card, ErrorAlert, Field, Spinner } from "../../components/ui";
import {
  homePathFor,
  login,
  SESSION_QUERY_KEY,
  type SessionState,
  useSession,
} from "../../features/auth/api";

const schema = z.object({
  email: z.email(),
  password: z.string().min(1),
});
type Values = z.infer<typeof schema>;

/**
 * An internal page to return to after sign-in (U-02), or null. Only same-application paths are
 * accepted: no scheme, no protocol-relative "//" and no sign-in or link pages, so the value can
 * never redirect outside the application. Permission is still checked by the page guard and the
 * backend after navigation.
 */
export function safeReturnPath(value: unknown): string | null {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return null;
  // Control characters are stripped by browsers ("/\t/host" would become "//host").
  // eslint-disable-next-line no-control-regex
  if (value.includes("\\") || /[\u0000-\u001f\u007f]/.test(value)) return null;
  if (/^\/(login|activate|reset-password)(\/|\?|#|$)/.test(value)) return null;
  return value.length <= 2000 ? value : null;
}

export function nextPathFor(state: SessionState, returnTo?: string | null): string {
  if (state.state === "mfa_required") return "/login/mfa";
  if (state.state === "mfa_enrollment_required") return "/login/mfa/setup";
  if (state.state === "authenticated" && state.user) return returnTo ?? homePathFor(state.user);
  return "/login";
}

/** The return path carried in the router state through the sign-in steps. */
export function useReturnPath(): string | null {
  const location = useLocation();
  return safeReturnPath((location.state as { from?: unknown } | null)?.from);
}

export function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const session = useSession();
  const returnTo = useReturnPath();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  const mutation = useMutation({
    mutationFn: (values: Values) => login(values.email, values.password),
    onSuccess: async (result) => {
      queryClient.setQueryData(SESSION_QUERY_KEY, result);
      await navigate(nextPathFor(result, returnTo), {
        replace: true,
        state: returnTo ? { from: returnTo } : undefined,
      });
    },
    onError: () => form.resetField("password"),
  });

  if (session.isPending) return <Spinner />;
  if (session.data?.state === "authenticated" && session.data.user) {
    return <Navigate to={returnTo ?? homePathFor(session.data.user)} replace />;
  }

  return (
    <div className="mx-auto max-w-md space-y-6">
      <h1 className="ui-page-title">{t("auth.signInTitle")}</h1>
      <Card>
        <form
          className="space-y-4"
          noValidate
          onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
        >
          <ErrorAlert error={mutation.error} />
          <Field
            label={t("fields.email")}
            type="email"
            autoComplete="username"
            dir="ltr"
            error={form.formState.errors.email && t("validation.email")}
            {...form.register("email")}
          />
          <Field
            label={t("fields.password")}
            type="password"
            autoComplete="current-password"
            error={form.formState.errors.password && t("validation.required")}
            {...form.register("password")}
          />
          <Button type="submit" className="w-full" disabled={mutation.isPending}>
            {mutation.isPending ? t("common.working") : t("auth.signIn")}
          </Button>
        </form>
      </Card>
      <Alert tone="info">{t("auth.forgotPassword")}</Alert>
    </div>
  );
}
