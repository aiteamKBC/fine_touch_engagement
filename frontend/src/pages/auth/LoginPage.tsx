import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Navigate, useNavigate } from "react-router";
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

export function nextPathFor(state: SessionState): string {
  if (state.state === "mfa_required") return "/login/mfa";
  if (state.state === "mfa_enrollment_required") return "/login/mfa/setup";
  if (state.state === "authenticated" && state.user) return homePathFor(state.user);
  return "/login";
}

export function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const session = useSession();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "" },
  });

  const mutation = useMutation({
    mutationFn: (values: Values) => login(values.email, values.password),
    onSuccess: async (result) => {
      queryClient.setQueryData(SESSION_QUERY_KEY, result);
      await navigate(nextPathFor(result), { replace: true });
    },
    onError: () => form.resetField("password"),
  });

  if (session.isPending) return <Spinner />;
  if (session.data?.state === "authenticated" && session.data.user) {
    return <Navigate to={homePathFor(session.data.user)} replace />;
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
