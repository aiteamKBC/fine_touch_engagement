import { useMutation, useQueryClient } from "@tanstack/react-query";
import { KeyRound, LogIn, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useNavigate } from "react-router";

import { Alert, Button, Card, ErrorAlert, Field, Spinner } from "../../components/ui";
import {
  confirmMfaEnrollment,
  homePathFor,
  logout,
  SESSION_QUERY_KEY,
  startMfaEnrollment,
  useSession,
  verifyMfa,
} from "../../features/auth/api";
import { ApiError } from "../../lib/http";
import { nextPathFor, useReturnPath } from "./LoginPage";

function useStepGuard(expected: "mfa_required" | "mfa_enrollment_required") {
  const session = useSession();
  if (session.isPending) return <Spinner />;
  const state = session.data;
  if (!state || state.state !== expected) {
    if (state?.state === "authenticated" && state.user)
      return <Navigate to={homePathFor(state.user)} replace />;
    return <Navigate to="/login" replace />;
  }
  return null;
}

/**
 * Leave the second sign-in step and start again, possibly with another account (owner request
 * 2026-12-18). The pending sign-in is ended on the server (the session is flushed), so nothing of
 * it can carry over to the next attempt; MFA itself is unchanged.
 */
export function SwitchAccountButton() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: logout,
    onSettled: async () => {
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== SESSION_QUERY_KEY[0] });
      queryClient.setQueryData(SESSION_QUERY_KEY, { state: "anonymous", user: null });
      await navigate("/login", { replace: true });
    },
  });
  return (
    <Button
      variant="secondary"
      className="w-full"
      disabled={mutation.isPending}
      onClick={() => mutation.mutate()}
      data-testid="switch-account"
    >
      <LogIn aria-hidden className="size-4" />
      {t("auth.useDifferentAccount")}
    </Button>
  );
}

/** Sign-in step 2 for enrolled Super Admins: authenticator code or recovery code. */
export function MfaVerifyPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [useRecovery, setUseRecovery] = useState(false);
  const [value, setValue] = useState("");
  const guard = useStepGuard("mfa_required");
  const returnTo = useReturnPath();

  const mutation = useMutation({
    mutationFn: () => verifyMfa(useRecovery ? { recovery_code: value } : { code: value }),
    onSuccess: async (result) => {
      queryClient.setQueryData(SESSION_QUERY_KEY, result);
      await navigate(nextPathFor(result, returnTo), { replace: true });
    },
    onError: async (error) => {
      setValue("");
      if (error instanceof ApiError && error.code === "login_step_expired") {
        await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
      }
    },
  });

  if (guard) return guard;
  return (
    <div className="mx-auto max-w-md space-y-6">
      <h1 className="ui-page-title flex items-center gap-2">
        <ShieldCheck aria-hidden className="size-6 text-gold" />
        {t("mfa.verifyTitle")}
      </h1>
      <Card>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            mutation.mutate();
          }}
        >
          <p className="text-sm text-fg-muted">
            {useRecovery ? t("mfa.recoveryHelp") : t("mfa.verifyHelp")}
          </p>
          <ErrorAlert error={mutation.error} />
          <Field
            label={useRecovery ? t("mfa.recoveryCode") : t("mfa.code")}
            name="code"
            dir="ltr"
            autoComplete="one-time-code"
            inputMode={useRecovery ? "text" : "numeric"}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
          />
          <Button type="submit" className="w-full" disabled={mutation.isPending || !value}>
            {t("mfa.verify")}
          </Button>
          <button
            type="button"
            className="text-sm ui-link"
            onClick={() => {
              setUseRecovery(!useRecovery);
              setValue("");
            }}
          >
            {useRecovery ? t("mfa.useAuthenticator") : t("mfa.useRecovery")}
          </button>
        </form>
      </Card>
      <SwitchAccountButton />
    </div>
  );
}

/** Mandatory first-time MFA setup for Super Admins (B014 option C). */
export function MfaSetupPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [code, setCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [nextPath, setNextPath] = useState("/");
  const guard = useStepGuard("mfa_enrollment_required");
  const returnTo = useReturnPath();

  const start = useMutation({ mutationFn: startMfaEnrollment });
  const confirm = useMutation({
    mutationFn: () => confirmMfaEnrollment(code),
    onSuccess: (result) => {
      setRecoveryCodes(result.recovery_codes);
      setNextPath(nextPathFor(result, returnTo));
      // The session is updated only after the codes have been acknowledged.
    },
    onError: () => setCode(""),
  });

  if (recoveryCodes) {
    return (
      <RecoveryCodesNotice
        codes={recoveryCodes}
        onDone={async () => {
          await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
          await navigate(nextPath, { replace: true });
        }}
      />
    );
  }
  if (guard) return guard;

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <h1 className="ui-page-title flex items-center gap-2">
        <ShieldCheck aria-hidden className="size-6 text-gold" />
        {t("mfa.setupTitle")}
      </h1>
      <Alert tone="info">{t("mfa.setupRequired")}</Alert>
      <Card>
        <ol className="list-decimal space-y-4 ps-5 text-sm text-fg">
          <li>{t("mfa.step1")}</li>
          <li className="space-y-3">
            <p>{t("mfa.step2")}</p>
            {!start.data ? (
              <Button onClick={() => start.mutate()} disabled={start.isPending}>
                <KeyRound aria-hidden className="size-4" />
                {t("mfa.showKey")}
              </Button>
            ) : (
              <div className="space-y-2">
                {/* Rendered on our server (no third-party QR service); shown as an image, so
                    the SVG cannot run script. */}
                <img
                  src={`data:image/svg+xml;base64,${window.btoa(start.data.qr_svg)}`}
                  alt={t("mfa.qrAlt")}
                  data-testid="mfa-qr"
                  className="size-48 rounded-(--radius-card) border border-line bg-surface p-2"
                />
                <p className="text-xs text-fg-muted">{t("mfa.keyLabel")}</p>
                <code
                  dir="ltr"
                  data-testid="mfa-secret"
                  className="block rounded-(--radius-control) border border-line bg-surface-2 px-3 py-2 font-mono text-base tracking-widest break-all text-fg"
                >
                  {start.data.secret.replace(/(.{4})/g, "$1 ").trim()}
                </code>
                <a href={start.data.provisioning_uri} className="text-sm ui-link">
                  {t("mfa.openInApp")}
                </a>
              </div>
            )}
            <ErrorAlert error={start.error} />
          </li>
          <li>
            <form
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                confirm.mutate();
              }}
            >
              <p>{t("mfa.step3")}</p>
              <ErrorAlert error={confirm.error} />
              <Field
                label={t("mfa.code")}
                name="code"
                dir="ltr"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(event) => setCode(event.target.value)}
              />
              <Button type="submit" disabled={!start.data || !code || confirm.isPending}>
                {t("mfa.confirm")}
              </Button>
            </form>
          </li>
        </ol>
      </Card>
      <SwitchAccountButton />
    </div>
  );
}

export function RecoveryCodesNotice({
  codes,
  onDone,
}: {
  codes: string[];
  onDone: () => void | Promise<void>;
}) {
  const { t } = useTranslation();
  const [saved, setSaved] = useState(false);
  return (
    <div className="mx-auto max-w-lg space-y-6">
      <h1 className="ui-page-title">{t("mfa.codesTitle")}</h1>
      <Alert tone="warning">{t("mfa.codesWarning")}</Alert>
      <Card>
        <ul
          dir="ltr"
          data-testid="recovery-codes"
          className="grid grid-cols-2 gap-2 font-mono text-sm"
        >
          {codes.map((code) => (
            <li
              key={code}
              className="rounded-(--radius-control) border border-line bg-surface-2 px-2 py-1.5 text-center"
            >
              {code}
            </li>
          ))}
        </ul>
        <label className="mt-4 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={saved}
            onChange={(event) => setSaved(event.target.checked)}
          />
          {t("mfa.codesSaved")}
        </label>
        <Button className="mt-4" disabled={!saved} onClick={() => void onDone()}>
          {t("common.continue")}
        </Button>
      </Card>
    </div>
  );
}
