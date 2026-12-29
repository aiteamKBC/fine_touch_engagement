/**
 * Presentational primitives. Visual identity comes from the design system in src/index.css
 * (Kent Fine Touch brand tokens and `ui-*` classes); logical utilities keep RTL and LTR correct.
 */
import {
  CircleAlert,
  CircleCheck,
  Eye,
  EyeOff,
  Inbox,
  Info,
  LoaderCircle,
  type LucideIcon,
  TriangleAlert,
} from "lucide-react";
import {
  type ButtonHTMLAttributes,
  forwardRef,
  type InputHTMLAttributes,
  type Ref,
  type ReactNode,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import { ApiError, UnexpectedResponseError } from "../../lib/http";

export function Card({
  title,
  children,
  actions,
}: {
  title?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <section className="ui-card">
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="ui-section-title">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

type Variant = "primary" | "secondary" | "danger";
const VARIANTS: Record<Variant, string> = {
  primary: "ui-btn-primary",
  secondary: "ui-btn-secondary",
  danger: "ui-btn-danger",
};

export function Button({
  variant = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; ref?: Ref<HTMLButtonElement> }) {
  return <button type="button" {...props} className={`${VARIANTS[variant]} ${className}`} />;
}

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  error?: string | string[];
  hint?: string;
}

/**
 * A labelled input. Password inputs get a Show / Hide control (owner request 2026-12-18): hidden
 * by default; toggling only changes the input type, so the typed value, validation and the
 * confirmation check are untouched, and nothing is stored or logged.
 */
export const Field = forwardRef<HTMLInputElement, FieldProps>(function Field(
  { label, error, hint, id, type, ...props },
  ref,
) {
  const { t } = useTranslation();
  const [revealed, setRevealed] = useState(false);
  const inputId = id ?? props.name;
  const errors = Array.isArray(error) ? error : error ? [error] : [];
  const isPassword = type === "password";
  const input = (
    <input
      ref={ref}
      id={inputId}
      aria-invalid={errors.length > 0 || undefined}
      aria-describedby={errors.length ? `${inputId}-error` : undefined}
      {...props}
      type={isPassword && revealed ? "text" : type}
      className={isPassword ? "ui-input pe-11" : "ui-input"}
    />
  );
  return (
    <div className="space-y-1">
      <label htmlFor={inputId} className="ui-label">
        {label}
      </label>
      {isPassword ? (
        <div className="relative">
          {input}
          <button
            type="button"
            onClick={() => setRevealed((value) => !value)}
            aria-label={revealed ? t("auth.hidePassword") : t("auth.showPassword")}
            aria-pressed={revealed}
            aria-controls={inputId}
            title={revealed ? t("auth.hidePassword") : t("auth.showPassword")}
            className="absolute inset-y-0 end-0 flex w-10 items-center justify-center rounded-control text-fg-muted hover:text-fg focus-visible:outline-gold"
          >
            {revealed ? (
              <EyeOff className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Eye className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>
      ) : (
        input
      )}
      {hint && !errors.length && <p className="ui-hint">{hint}</p>}
      {errors.length > 0 && (
        <ul id={`${inputId}-error`} className="text-xs text-danger">
          {errors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      )}
    </div>
  );
});

const ALERT_TONES = {
  error: {
    className: "border-danger/25 bg-danger/[0.05] text-danger",
    icon: CircleAlert,
  },
  info: { className: "border-line bg-surface-2/70 text-fg", icon: Info },
  success: { className: "border-olive/25 bg-olive-bg/70 text-olive", icon: CircleCheck },
  warning: { className: "border-gold/60 bg-gold-soft/30 text-walnut", icon: TriangleAlert },
} as const;

export function Alert({
  tone = "error",
  children,
}: {
  tone?: keyof typeof ALERT_TONES;
  children: ReactNode;
}) {
  const { className, icon: Icon } = ALERT_TONES[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`flex items-start gap-2.5 rounded-card border px-3.5 py-2.5 text-sm leading-relaxed ${className}`}
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

/** Maps API error codes to translated messages (backend text is the fallback). */
export function useErrorMessage() {
  const { t } = useTranslation();
  return (error: unknown): string => {
    if (error instanceof ApiError) {
      if (error.status === 429) return t("errors.throttled");
      return t(`errors.${error.code}`, { defaultValue: t("errors.generic") });
    }
    if (error instanceof UnexpectedResponseError) return t("errors.unexpected_response");
    return t("errors.network");
  };
}

export function ErrorAlert({ error }: { error: unknown }) {
  const message = useErrorMessage();
  if (!error) return null;
  return <Alert>{message(error)}</Alert>;
}

export function fieldErrors(error: unknown, name: string): string[] | undefined {
  return error instanceof ApiError ? error.fields[name] : undefined;
}

// Pills with a status dot: colour is never the only signal (the label is always present).
const BADGE_TONES = {
  neutral: { pill: "bg-surface-2 text-fg-muted", dot: "bg-fg-muted/60" },
  green: { pill: "bg-olive-bg text-olive", dot: "bg-olive" },
  amber: { pill: "bg-gold-soft/45 text-walnut", dot: "bg-gold" },
  red: { pill: "bg-danger/[0.08] text-danger", dot: "bg-danger" },
  sky: { pill: "bg-surface-3 text-walnut", dot: "bg-walnut/70" },
} as const;

export function Badge({
  tone = "neutral",
  children,
}: {
  tone?: keyof typeof BADGE_TONES;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${BADGE_TONES[tone].pill}`}
    >
      <span aria-hidden className={`size-1.5 rounded-full ${BADGE_TONES[tone].dot}`} />
      {children}
    </span>
  );
}

export function Spinner() {
  const { t } = useTranslation();
  return (
    <p role="status" className="flex items-center justify-center gap-2 py-8 text-sm text-fg-muted">
      <LoaderCircle aria-hidden className="size-4 animate-spin text-walnut" />
      {t("common.loading")}
    </p>
  );
}

/**
 * Page title, optional description and actions; the same rhythm on every page. On small screens
 * the actions wrap onto their own full-width row under the title; on wider screens they sit at
 * the end of the header. Pass the primary (filled) action last so it ends the row.
 */
export function PageHeader({
  title,
  description,
  actions,
  leading,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  leading?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
      <div className="flex min-w-0 items-start gap-3">
        {leading}
        <div className="min-w-0">
          <h1 className="ui-page-title">{title}</h1>
          {description && <p className="ui-page-subtitle">{description}</p>}
        </div>
      </div>
      {actions && (
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:justify-end">
          {actions}
        </div>
      )}
    </div>
  );
}

/** Initials of a person's name (presentational only). */
export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : parts;
  return letters
    .map((part) => Array.from(part ?? "")[0] ?? "")
    .join("")
    .toUpperCase();
}

export function Avatar({ name, size = "md" }: { name: string; size?: "sm" | "md" | "lg" }) {
  const sizes = { sm: "size-8 text-xs", md: "size-9 text-sm", lg: "size-12 text-base" };
  return (
    <span aria-hidden className={`ui-avatar ${sizes[size]}`}>
      {initials(name)}
    </span>
  );
}

export function EmptyState({
  icon: Icon = Inbox,
  children,
}: {
  icon?: LucideIcon;
  children: ReactNode;
}) {
  return (
    <div className="ui-empty">
      <span className="inline-flex size-11 items-center justify-center rounded-full bg-surface-2 text-walnut">
        <Icon aria-hidden className="size-5" />
      </span>
      <p>{children}</p>
    </div>
  );
}
