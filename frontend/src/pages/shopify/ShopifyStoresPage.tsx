/**
 * Shopify stores administration (Super Admins with store management): the connected stores with
 * their status, switches and connection health, the add and edit forms, switching a store on,
 * pausing or disabling it, its webhooks and synchronisation switches, "import now" and
 * "reconcile now", the recent synchronisation runs, the received events (with reprocessing of
 * failed ones), the privacy requests sent by Shopify and the customer detail changes made in
 * Shopify that staff review (never applied automatically). Imports and reconciliations run in the
 * background: the store detail is polled only while a run is queued or running, and its progress
 * and outcome are shown. Access keys are never entered or shown
 * here: the form takes only the name of the reference the system administrator configured.
 * Every rule (activation approval, switches, availability) is decided by the server.
 */
import { useMutation } from "@tanstack/react-query";
import {
  Check,
  LoaderCircle,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Settings2,
  Store as StoreIcon,
  UserCheck,
} from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { useConfirm } from "../../components/ConfirmDialog";
import { SideDrawer, useUnsavedChanges } from "../../components/SideDrawer";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorAlert,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { Num, Pagination } from "../../features/crm/components";
import { DateTimeText } from "../../features/messaging/components";
import { FormActions, SelectField } from "../../features/orders/components";
import {
  activeRun,
  completePrivacyRequest,
  CREDENTIAL_REF_PATTERN,
  createStore,
  CURRENCY_PATTERN,
  EVENT_STATES,
  IDENTITY_CHANGE_STATES,
  type IdentityChangeOutcome,
  type Overview,
  PRIVACY_STATES,
  reprocessEvent,
  reviewIdentityChange,
  type RunKind,
  setStoreSwitches,
  SHOP_DOMAIN_PATTERN,
  startSync,
  type Store,
  STORE_REF_PATTERN,
  type SyncRun,
  type SwitchesInput,
  updateStore,
  useShopifyEvents,
  useShopifyIdentityChanges,
  useShopifyInvalidate,
  useShopifyOverview,
  useShopifyPrivacyRequests,
  useShopifyStore,
} from "../../features/shopify/api";
import {
  ShopifyErrorAlert,
  StoreHealthBadge,
  StoreStatusBadge,
  useShopifyLabel,
  useStoreName,
} from "../../features/shopify/components";
import { RecordLink } from "../../features/crm/drill";

const TABS = ["stores", "events", "privacy", "identity"] as const;
type Tab = (typeof TABS)[number];
const PAGE_SIZE = 25;

export function ShopifyStoresPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && TABS.includes(raw) ? raw : "stores";
  return (
    <div className="space-y-4" data-testid="shopify-admin">
      <PageHeader title={t("shopify.admin.title")} description={t("shopify.admin.subtitle")} />
      <div
        role="tablist"
        aria-label={t("shopify.admin.title")}
        className="flex gap-1 overflow-x-auto border-b border-line"
      >
        {TABS.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setParams(key === "stores" ? {} : { tab: key }, { replace: true })}
            className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
              tab === key
                ? "border-walnut text-fg"
                : "border-transparent text-fg-muted hover:text-fg"
            }`}
            data-testid={`shopify-tab-${key}`}
          >
            {t(`shopify.admin.tabs.${key}`)}
          </button>
        ))}
      </div>
      {tab === "stores" && <Stores />}
      {tab === "events" && <Events />}
      {tab === "privacy" && <PrivacyRequests />}
      {tab === "identity" && <IdentityChanges />}
    </div>
  );
}

function YesNo({ value, testId }: { value: boolean; testId?: string }) {
  const { t } = useTranslation();
  return (
    <span data-testid={testId}>
      <Badge tone={value ? "green" : "neutral"}>{value ? t("common.yes") : t("common.no")}</Badge>
    </span>
  );
}

/**
 * A recorded problem code in plain words: a processing problem, or the reason synchronisation was
 * not available (unknown codes get the general wording).
 */
function useProblem() {
  const { t } = useTranslation();
  return (code: string | null | undefined) =>
    code
      ? t(`shopify.problems.${code}`, {
          defaultValue: t(`shopify.syncReasons.${code}`, {
            defaultValue: t("shopify.problems.generic"),
          }),
        })
      : "—";
}

// --- stores ------------------------------------------------------------------------------------
function IntegrationNotice({ integration }: { integration: Overview["integration"] }) {
  const { t } = useTranslation();
  if (!integration.approved) {
    return (
      <Alert tone="warning">
        <span data-testid="shopify-not-approved">{t("shopify.integration.notApproved")}</span>
      </Alert>
    );
  }
  const notes = [
    ...(!integration.provider_live ? [t("shopify.integration.connectionOff")] : []),
    ...(!integration.webhooks_switch ? [t("shopify.integration.webhooksOff")] : []),
    ...(!integration.sync_switch ? [t("shopify.integration.syncOff")] : []),
  ];
  if (notes.length === 0) return null;
  return (
    <Alert tone="info">
      <ul className="space-y-0.5" data-testid="shopify-integration-notes">
        {notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </Alert>
  );
}

function Stores() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const storeName = useStoreName();
  const problem = useProblem();
  const overview = useShopifyOverview();
  const [editing, setEditing] = useState<Store | "new" | null>(null);
  const [managing, setManaging] = useState<string | null>(null);
  const stores = overview.data?.stores ?? [];
  const managed = stores.find((store) => store.id === managing) ?? null;
  return (
    <div className="space-y-4">
      {overview.data && <IntegrationNotice integration={overview.data.integration} />}
      <Card
        title={t("shopify.stores.title")}
        actions={
          <Button onClick={() => setEditing("new")} data-testid="store-add">
            <Plus aria-hidden className="size-4" />
            {t("shopify.stores.add")}
          </Button>
        }
      >
        <p className="ui-hint mb-3" data-testid="shopify-credentials-hint">
          {t("shopify.stores.credentialsHint")}
        </p>
        <ErrorAlert error={overview.error} />
        {overview.isPending && <Spinner />}
        {overview.data && stores.length === 0 && (
          <EmptyState icon={StoreIcon}>{t("shopify.stores.empty")}</EmptyState>
        )}
        {stores.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="stores-table">
              <thead>
                <tr>
                  <th>{t("shopify.stores.store")}</th>
                  <th>{t("shopify.stores.status")}</th>
                  <th>{t("shopify.stores.health")}</th>
                  <th>{t("shopify.stores.webhooks")}</th>
                  <th>{t("shopify.stores.sync")}</th>
                  <th>{t("shopify.stores.credentials")}</th>
                  <th>{t("shopify.stores.lastImport")}</th>
                  <th>{t("shopify.stores.lastReconcile")}</th>
                  <th>{t("shopify.stores.lastEvent")}</th>
                  <th>{t("shopify.stores.failedEvents")}</th>
                  <th>{t("shopify.stores.openPrivacy")}</th>
                  <th>{t("shopify.stores.openIdentityChanges")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {stores.map((store) => (
                  <tr key={store.id} data-testid={`store-${store.ref}`}>
                    <td className="font-medium">
                      {storeName(store)}
                      <bdi dir="ltr" className="block text-xs font-normal text-fg-muted">
                        {store.shop_domain}
                      </bdi>
                    </td>
                    <td>
                      <StoreStatusBadge status={store.status} />
                    </td>
                    <td>
                      <StoreHealthBadge health={store.health} />
                      {store.health_reasons.length > 0 && (
                        <ul
                          className="mt-1 space-y-0.5 text-xs text-fg-muted"
                          data-testid="store-health-reasons"
                        >
                          {store.health_reasons.map((reason) => (
                            <li key={reason}>{label("healthReasons", reason)}</li>
                          ))}
                        </ul>
                      )}
                      {store.last_error && (
                        <span className="mt-1 block text-xs text-danger">
                          {problem(store.last_error)}
                        </span>
                      )}
                    </td>
                    <td>
                      <YesNo value={store.webhooks_enabled} />
                    </td>
                    <td>
                      <YesNo value={store.sync_enabled} />
                    </td>
                    <td>
                      <YesNo value={store.credentials_configured} />
                    </td>
                    <td>
                      <DateTimeText value={store.last_import_at} />
                    </td>
                    <td>
                      <DateTimeText value={store.last_reconcile_at} />
                    </td>
                    <td>
                      <DateTimeText value={store.last_event_at} />
                    </td>
                    <td className={store.failed_events > 0 ? "text-danger" : ""}>
                      <Num value={store.failed_events} />
                    </td>
                    <td>
                      <Num value={store.open_privacy_requests} />
                    </td>
                    <td data-testid={`store-identity-changes-${store.ref}`}>
                      {store.open_identity_changes > 0 ? (
                        <Link
                          to={`/commerce/stores?tab=identity&store=${store.id}`}
                          className="font-medium text-walnut underline"
                        >
                          <Num value={store.open_identity_changes} />
                        </Link>
                      ) : (
                        <Num value={store.open_identity_changes} />
                      )}
                    </td>
                    <td className="text-end">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        <Button
                          variant="secondary"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => setManaging(store.id)}
                          data-testid={`store-manage-${store.ref}`}
                        >
                          <Settings2 aria-hidden className="size-3.5" />
                          {t("shopify.stores.manage")}
                        </Button>
                        <Button
                          variant="secondary"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => setEditing(store)}
                          data-testid={`store-edit-${store.ref}`}
                        >
                          <Pencil aria-hidden className="size-3.5" />
                          {t("shopify.stores.edit")}
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <SideDrawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? t("shopify.stores.add") : t("shopify.stores.editTitle")}
        testId="store-form-drawer"
      >
        {editing !== null && (
          <StoreForm
            key={editing === "new" ? "new" : editing.id}
            store={editing === "new" ? null : editing}
            onDone={() => setEditing(null)}
          />
        )}
      </SideDrawer>
      <SideDrawer
        open={managed !== null}
        onClose={() => setManaging(null)}
        title={managed ? storeName(managed) : t("shopify.stores.manage")}
        testId="store-manage-drawer"
      >
        {managed && overview.data && (
          <StoreManagement
            key={managed.id}
            store={managed}
            integration={overview.data.integration}
          />
        )}
      </SideDrawer>
    </div>
  );
}

// --- add and edit ------------------------------------------------------------------------------
type FormErrors = Partial<
  Record<"ref" | "shop_domain" | "name_ar" | "name_en" | "currency" | "credential_ref", string>
>;

function validate(
  values: Record<keyof FormErrors, string>,
  isNew: boolean,
  t: (key: string) => string,
): FormErrors {
  const errors: FormErrors = {};
  if (isNew && !STORE_REF_PATTERN.test(values.ref)) errors.ref = t("shopify.fieldErrors.ref");
  if (isNew && !SHOP_DOMAIN_PATTERN.test(values.shop_domain))
    errors.shop_domain = t("shopify.fieldErrors.shop_domain");
  if (!values.name_ar) errors.name_ar = t("shopify.fieldErrors.name_ar");
  if (!values.name_en) errors.name_en = t("shopify.fieldErrors.name_en");
  if (!CURRENCY_PATTERN.test(values.currency)) errors.currency = t("shopify.fieldErrors.currency");
  if (!CREDENTIAL_REF_PATTERN.test(values.credential_ref))
    errors.credential_ref = t("shopify.fieldErrors.credential_ref");
  return errors;
}

function TextInput({
  label,
  value,
  onChange,
  error,
  hint,
  maxLength,
  ltr,
  testId,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: string;
  maxLength: number;
  ltr?: boolean;
  testId: string;
}) {
  return (
    <label className="block space-y-1">
      <span className="ui-label">{label}</span>
      <input
        className="ui-input w-full"
        dir={ltr ? "ltr" : undefined}
        maxLength={maxLength}
        value={value}
        aria-invalid={error ? true : undefined}
        onChange={(event) => onChange(event.target.value)}
        data-testid={testId}
      />
      {hint && <span className="ui-hint block">{hint}</span>}
      {error && (
        <span className="block text-xs text-danger" data-testid={`${testId}-error`}>
          {error}
        </span>
      )}
    </label>
  );
}

function StoreForm({ store, onDone }: { store: Store | null; onDone: () => void }) {
  const { t } = useTranslation();
  const invalidate = useShopifyInvalidate();
  const [ref, setRef] = useState(store?.ref ?? "");
  const [domain, setDomain] = useState(store?.shop_domain ?? "");
  const [nameAr, setNameAr] = useState(store?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(store?.name_en ?? "");
  const [currency, setCurrency] = useState(store?.currency || "EGP");
  const [credentialRef, setCredentialRef] = useState(store?.credential_ref ?? "");
  const [submitted, setSubmitted] = useState(false);
  const values = {
    ref: ref.trim().toLowerCase(),
    shop_domain: domain.trim().toLowerCase(),
    name_ar: nameAr.trim(),
    name_en: nameEn.trim(),
    currency: currency.trim().toUpperCase(),
    credential_ref: credentialRef.trim().toUpperCase(),
  };
  const errors = validate(values, store === null, t);
  const dirty =
    store === null
      ? ref !== "" || domain !== "" || nameAr !== "" || nameEn !== "" || credentialRef !== ""
      : values.name_ar !== store.name_ar ||
        values.name_en !== store.name_en ||
        values.currency !== store.currency ||
        values.credential_ref !== store.credential_ref;
  const save = useMutation({
    mutationFn: () =>
      store === null
        ? createStore(values)
        : updateStore(store.id, {
            name_ar: values.name_ar,
            name_en: values.name_en,
            currency: values.currency,
            credential_ref: values.credential_ref,
          }),
    onSuccess: onDone,
    onSettled: invalidate,
  });
  useUnsavedChanges(dirty && !save.isSuccess);
  const shown = submitted ? errors : {};
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (Object.keys(errors).length === 0 && !save.isPending) save.mutate();
  };
  return (
    <form className="space-y-3" onSubmit={submit} noValidate data-testid="store-form">
      <Alert tone="info">{t("shopify.form.credentialsNotice")}</Alert>
      {store === null ? (
        <>
          <TextInput
            label={t("shopify.form.ref")}
            hint={t("shopify.form.refHint")}
            value={ref}
            onChange={setRef}
            error={shown.ref}
            maxLength={20}
            ltr
            testId="store-ref"
          />
          <TextInput
            label={t("shopify.form.domain")}
            hint={t("shopify.form.domainHint")}
            value={domain}
            onChange={setDomain}
            error={shown.shop_domain}
            maxLength={120}
            ltr
            testId="store-domain"
          />
        </>
      ) : (
        <p className="text-sm text-fg-muted">
          <bdi dir="ltr">{store.ref}</bdi> · <bdi dir="ltr">{store.shop_domain}</bdi>
        </p>
      )}
      <TextInput
        label={t("shopify.form.nameAr")}
        value={nameAr}
        onChange={setNameAr}
        error={shown.name_ar}
        maxLength={120}
        testId="store-name-ar"
      />
      <TextInput
        label={t("shopify.form.nameEn")}
        value={nameEn}
        onChange={setNameEn}
        error={shown.name_en}
        maxLength={120}
        testId="store-name-en"
      />
      <TextInput
        label={t("shopify.form.currency")}
        hint={t("shopify.form.currencyHint")}
        value={currency}
        onChange={setCurrency}
        error={shown.currency}
        maxLength={3}
        ltr
        testId="store-currency"
      />
      <TextInput
        label={t("shopify.form.credentialRef")}
        hint={t("shopify.form.credentialRefHint")}
        value={credentialRef}
        onChange={setCredentialRef}
        error={shown.credential_ref}
        maxLength={40}
        ltr
        testId="store-credential-ref"
      />
      {store !== null && (
        <p className="text-sm">
          {t("shopify.stores.credentials")}: <YesNo value={store.credentials_configured} />
        </p>
      )}
      <ShopifyErrorAlert error={save.error} />
      <FormActions>
        <Button variant="secondary" onClick={onDone}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={save.isPending} data-testid="store-save">
          {save.isPending ? t("common.working") : t("shopify.form.save")}
        </Button>
      </FormActions>
    </form>
  );
}

// --- switches, synchronisation and runs --------------------------------------------------------
type SwitchAction =
  "activate" | "pause" | "disable" | "webhooksOn" | "webhooksOff" | "syncOn" | "syncOff";

const SWITCH_INPUT: Record<SwitchAction, SwitchesInput> = {
  activate: { status: "active" },
  pause: { status: "paused" },
  disable: { status: "disabled" },
  webhooksOn: { webhooks_enabled: true },
  webhooksOff: { webhooks_enabled: false },
  syncOn: { sync_enabled: true },
  syncOff: { sync_enabled: false },
};

function StoreManagement({
  store,
  integration,
}: {
  store: Store;
  integration: Overview["integration"];
}) {
  const { t, i18n } = useTranslation();
  const label = useShopifyLabel();
  const problem = useProblem();
  const invalidate = useShopifyInvalidate();
  const [confirm, dialog] = useConfirm();
  const detail = useShopifyStore(store.id);
  const [done, setDone] = useState<string | null>(null);
  const [startedId, setStartedId] = useState<string | null>(null);
  const switches = useMutation({
    mutationFn: (action: SwitchAction) => setStoreSwitches(store.id, SWITCH_INPUT[action]),
    onSuccess: (_, action) => setDone(t(`shopify.manage.done.${action}`)),
    onSettled: invalidate,
  });
  const sync = useMutation({
    mutationFn: (kind: RunKind) => startSync(store.id, kind),
    onSuccess: (run, kind) => {
      setDone(t(`shopify.manage.done.${kind}`));
      setStartedId(run.id);
    },
    onSettled: invalidate,
  });
  const runs = detail.data?.runs ?? [];
  const running = activeRun(runs);
  const started = startedId ? (runs.find((run) => run.id === startedId) ?? null) : null;
  const finished =
    started && (started.status === "completed" || started.status === "failed") ? started : null;
  // When a background run ends, refresh the store list (last import, health, counts).
  const runningId = running?.id ?? null;
  const previousRunning = useRef(runningId);
  useEffect(() => {
    if (previousRunning.current && !runningId) void invalidate();
    previousRunning.current = runningId;
  }, [runningId, invalidate]);
  const busy = switches.isPending || sync.isPending;
  const closed = store.status === "closed";
  const ask = async (action: SwitchAction) => {
    setDone(null);
    setStartedId(null);
    switches.reset();
    sync.reset();
    const answer = await confirm({
      title: t(`shopify.confirm.${action}.title`),
      message: t(`shopify.confirm.${action}.message`),
      confirmLabel: t(`shopify.confirm.${action}.confirm`),
      tone: action === "disable" ? "danger" : "primary",
    });
    if (answer.confirmed) switches.mutate(action);
  };
  const askSync = async (kind: RunKind) => {
    setDone(null);
    setStartedId(null);
    switches.reset();
    sync.reset();
    const answer = await confirm({
      title: t(`shopify.confirm.${kind}.title`),
      message: t(`shopify.confirm.${kind}.message`),
      confirmLabel: t(`shopify.confirm.${kind}.confirm`),
    });
    if (answer.confirmed) sync.mutate(kind);
  };
  const action = (key: SwitchAction, testId: string) => (
    <Button
      variant={key === "disable" ? "danger" : "secondary"}
      onClick={() => void ask(key)}
      disabled={busy}
      data-testid={testId}
    >
      {t(`shopify.manage.${key}`)}
    </Button>
  );
  return (
    <div className="space-y-5" data-testid="store-management">
      {!integration.approved && (
        <Alert tone="warning">{t("shopify.integration.notApproved")}</Alert>
      )}
      <section className="space-y-2">
        <h3 className="ui-section-title">{t("shopify.manage.statusTitle")}</h3>
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <StoreStatusBadge status={store.status} />
          <StoreHealthBadge health={store.health} />
        </p>
        {store.status === "uninstalled" && (
          <p className="ui-hint">{t("shopify.manage.uninstalledHint")}</p>
        )}
        {closed && (
          <p className="ui-hint" data-testid="store-closed-hint">
            {t("shopify.manage.closedHint")}
          </p>
        )}
        {!closed && (
          <div className="flex flex-wrap gap-2">
            {store.status !== "active" && action("activate", "store-activate")}
            {store.status === "active" && action("pause", "store-pause")}
            {store.status !== "disabled" && action("disable", "store-disable")}
          </div>
        )}
      </section>
      {!closed && (
        <>
          <section className="space-y-2">
            <h3 className="ui-section-title">{t("shopify.manage.switchesTitle")}</h3>
            <p className="text-sm">
              {t("shopify.stores.webhooks")}: <YesNo value={store.webhooks_enabled} />
            </p>
            <p className="text-sm">
              {t("shopify.stores.sync")}: <YesNo value={store.sync_enabled} />
            </p>
            <div className="flex flex-wrap gap-2">
              {store.webhooks_enabled
                ? action("webhooksOff", "store-webhooks-off")
                : action("webhooksOn", "store-webhooks-on")}
              {store.sync_enabled
                ? action("syncOff", "store-sync-off")
                : action("syncOn", "store-sync-on")}
            </div>
            <p className="ui-hint">{t("shopify.manage.switchesHint")}</p>
          </section>
          <section className="space-y-2">
            <h3 className="ui-section-title">{t("shopify.manage.syncTitle")}</h3>
            <p className="ui-hint">{t("shopify.manage.syncHint")}</p>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                onClick={() => void askSync("initial_import")}
                disabled={busy || running !== null}
                data-testid="store-import"
              >
                <RefreshCw aria-hidden className="size-4" />
                {t("shopify.manage.importNow")}
              </Button>
              <Button
                variant="secondary"
                onClick={() => void askSync("reconcile")}
                disabled={busy || running !== null}
                data-testid="store-reconcile"
              >
                <RotateCcw aria-hidden className="size-4" />
                {t("shopify.manage.reconcileNow")}
              </Button>
            </div>
            {running && <RunProgress run={running} />}
          </section>
        </>
      )}
      {done && !finished && (
        <Alert tone="success">
          <span data-testid="store-action-done">{done}</span>
        </Alert>
      )}
      {finished?.status === "completed" && (
        <Alert tone="success">
          <span data-testid="store-sync-outcome">
            {t(`shopify.manage.outcome.completed.${finished.kind}`, {
              records: finished.records.toLocaleString(i18n.language),
            })}
          </span>
        </Alert>
      )}
      {finished?.status === "failed" && (
        <Alert tone="error">
          <span data-testid="store-sync-outcome">
            {t(`shopify.manage.outcome.failed.${finished.kind}`)} {problem(finished.error_code)}
          </span>
        </Alert>
      )}
      <ShopifyErrorAlert error={switches.error ?? sync.error} />
      <section className="space-y-2">
        <h3 className="ui-section-title">{t("shopify.runs.title")}</h3>
        <ErrorAlert error={detail.error} />
        {detail.isPending && <Spinner />}
        {detail.data && runs.length === 0 && <p className="ui-hint">{t("shopify.runs.empty")}</p>}
        {runs.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="store-runs">
              <thead>
                <tr>
                  <th>{t("shopify.runs.kind")}</th>
                  <th>{t("shopify.runs.status")}</th>
                  <th>{t("shopify.runs.started")}</th>
                  <th>{t("shopify.runs.finished")}</th>
                  <th>{t("shopify.runs.records")}</th>
                  <th>{t("shopify.runs.problem")}</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} data-testid={`run-${run.id}`}>
                    <td>{label("runKind", run.kind)}</td>
                    <td>
                      <Badge tone={RUN_TONES[run.status] ?? "neutral"}>
                        {label("runStatus", run.status)}
                      </Badge>
                    </td>
                    <td>
                      <DateTimeText value={run.started_at} />
                    </td>
                    <td>
                      <DateTimeText value={run.finished_at} />
                    </td>
                    <td>
                      <Num value={run.records} />
                    </td>
                    <td>{run.error_code ? problem(run.error_code) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {dialog}
    </div>
  );
}

const RUN_TONES: Record<string, "neutral" | "green" | "amber" | "red" | "sky"> = {
  queued: "sky",
  running: "amber",
  completed: "green",
  failed: "red",
};

/** Progress of the run waiting for, or running in, the background service. */
function RunProgress({ run }: { run: SyncRun }) {
  const { t, i18n } = useTranslation();
  const label = useShopifyLabel();
  const step =
    run.status === "queued"
      ? t("shopify.manage.progress.queued")
      : t(`shopify.manage.progress.${run.current_resource || "running"}`, {
          defaultValue: t("shopify.manage.progress.running"),
        });
  return (
    <div
      role="status"
      className="space-y-1 rounded-card border border-line bg-surface-2 px-3.5 py-2.5 text-sm"
      data-testid="store-sync-progress"
    >
      <p className="flex items-center gap-2 font-medium">
        <LoaderCircle aria-hidden className="size-4 animate-spin text-walnut" />
        <span>
          {label("runKind", run.kind)} · <span data-testid="store-sync-step">{step}</span>
        </span>
      </p>
      {run.status === "running" && (
        <p className="text-fg-muted" data-testid="store-sync-records">
          {t("shopify.manage.progress.records", {
            records: run.records.toLocaleString(i18n.language),
          })}
        </p>
      )}
      <p className="ui-hint">{t("shopify.manage.progress.busyHint")}</p>
    </div>
  );
}

// --- received events ---------------------------------------------------------------------------
function usePagedFilter(statusKey: string) {
  const [params, setParams] = useSearchParams();
  const status = params.get(statusKey) ?? "";
  const page = Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1);
  const write = (patch: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (!value || (key === "page" && value === "1")) next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  return {
    status,
    page,
    setStatus: (value: string) => write({ [statusKey]: value, page: "1" }),
    setPage: (value: number) => write({ page: String(value) }),
  };
}

function Events() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const problem = useProblem();
  const invalidate = useShopifyInvalidate();
  const [confirm, dialog] = useConfirm();
  const { status, page, setStatus, setPage } = usePagedFilter("status");
  const events = useShopifyEvents({ status, page, page_size: PAGE_SIZE });
  const reprocess = useMutation({
    mutationFn: reprocessEvent,
    onSettled: invalidate,
  });
  const ask = async (id: string) => {
    reprocess.reset();
    const answer = await confirm({
      title: t("shopify.events.confirmTitle"),
      message: t("shopify.events.confirmMessage"),
      confirmLabel: t("shopify.events.reprocess"),
    });
    if (answer.confirmed) reprocess.mutate(id);
  };
  const data = events.data;
  return (
    <Card title={t("shopify.events.title")}>
      <div className="space-y-3" data-testid="shopify-events">
        <p className="ui-hint">{t("shopify.events.hint")}</p>
        <div className="max-w-xs">
          <SelectField
            label={t("shopify.events.filter")}
            value={status}
            onChange={setStatus}
            empty={t("shopify.events.allStates")}
            options={EVENT_STATES.map((code) => [code, label("eventStatus", code)])}
            testId="events-filter"
          />
        </div>
        <ErrorAlert error={events.error} />
        {events.isPending && <Spinner />}
        {data && data.results.length === 0 && <EmptyState>{t("shopify.events.empty")}</EmptyState>}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="events-table">
              <thead>
                <tr>
                  <th>{t("shopify.events.received")}</th>
                  <th>{t("shopify.events.store")}</th>
                  <th>{t("shopify.events.topic")}</th>
                  <th>{t("shopify.events.status")}</th>
                  <th>{t("shopify.events.attempts")}</th>
                  <th>{t("shopify.events.problem")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((event) => (
                  <tr key={event.id} data-testid={`event-${event.id}`}>
                    <td>
                      <DateTimeText value={event.received_at} />
                    </td>
                    <td>
                      <bdi dir="ltr">{event.store_ref || "—"}</bdi>
                    </td>
                    <td>{label("topicGroups", event.topic.split("/")[0])}</td>
                    <td>
                      <Badge
                        tone={
                          event.status === "failed"
                            ? "red"
                            : event.status === "processed"
                              ? "green"
                              : "neutral"
                        }
                      >
                        {label("eventStatus", event.status)}
                      </Badge>
                    </td>
                    <td>
                      <Num value={event.attempts} />
                    </td>
                    <td>{event.last_error ? problem(event.last_error) : "—"}</td>
                    <td className="text-end">
                      {event.can_reprocess && (
                        <Button
                          variant="secondary"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => void ask(event.id)}
                          disabled={reprocess.isPending}
                          data-testid={`event-reprocess-${event.id}`}
                        >
                          <RotateCcw aria-hidden className="size-3.5" />
                          {t("shopify.events.reprocess")}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />
        )}
        {reprocess.isSuccess && <Alert tone="success">{t("shopify.events.reprocessed")}</Alert>}
        <ShopifyErrorAlert error={reprocess.error} />
      </div>
      {dialog}
    </Card>
  );
}

// --- privacy requests --------------------------------------------------------------------------
function PrivacyRequests() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const invalidate = useShopifyInvalidate();
  const [confirm, dialog] = useConfirm();
  const { status, page, setStatus, setPage } = usePagedFilter("status");
  const requests = useShopifyPrivacyRequests({ status, page, page_size: PAGE_SIZE });
  const complete = useMutation({
    mutationFn: completePrivacyRequest,
    onSettled: invalidate,
  });
  const ask = async (id: string) => {
    complete.reset();
    const answer = await confirm({
      title: t("shopify.privacy.confirmTitle"),
      message: t("shopify.privacy.confirmMessage"),
      confirmLabel: t("shopify.privacy.complete"),
    });
    if (answer.confirmed) complete.mutate(id);
  };
  const data = requests.data;
  return (
    <Card title={t("shopify.privacy.title")}>
      <div className="space-y-3" data-testid="shopify-privacy">
        <p className="ui-hint">{t("shopify.privacy.hint")}</p>
        <div className="max-w-xs">
          <SelectField
            label={t("shopify.privacy.filter")}
            value={status}
            onChange={setStatus}
            empty={t("shopify.privacy.allStates")}
            options={PRIVACY_STATES.map((code) => [code, label("privacyStatus", code)])}
            testId="privacy-filter"
          />
        </div>
        <ErrorAlert error={requests.error} />
        {requests.isPending && <Spinner />}
        {data && data.results.length === 0 && <EmptyState>{t("shopify.privacy.empty")}</EmptyState>}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="privacy-table">
              <thead>
                <tr>
                  <th>{t("shopify.privacy.received")}</th>
                  <th>{t("shopify.privacy.store")}</th>
                  <th>{t("shopify.privacy.kind")}</th>
                  <th>{t("shopify.privacy.status")}</th>
                  <th>{t("shopify.privacy.orders")}</th>
                  <th>{t("shopify.privacy.redacted")}</th>
                  <th>{t("shopify.privacy.completed")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((request) => (
                  <tr key={request.id} data-testid={`privacy-${request.id}`}>
                    <td>
                      <DateTimeText value={request.received_at} />
                    </td>
                    <td>
                      <bdi dir="ltr">{request.store_ref || "—"}</bdi>
                    </td>
                    <td>{label("privacyKind", request.kind)}</td>
                    <td>
                      <Badge tone={request.status === "completed" ? "green" : "amber"}>
                        {label("privacyStatus", request.status)}
                      </Badge>
                    </td>
                    <td>
                      <Num value={request.orders_requested} />
                    </td>
                    <td>
                      <Num value={request.redacted_records} />
                    </td>
                    <td>
                      <DateTimeText value={request.completed_at} />
                    </td>
                    <td className="text-end">
                      {request.status === "open" && (
                        <Button
                          variant="secondary"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => void ask(request.id)}
                          disabled={complete.isPending}
                          data-testid={`privacy-complete-${request.id}`}
                        >
                          {t("shopify.privacy.complete")}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && (
          <Pagination page={page} pageSize={PAGE_SIZE} count={data.count} onPage={setPage} />
        )}
        {complete.isSuccess && <Alert tone="success">{t("shopify.privacy.completedDone")}</Alert>}
        <ShopifyErrorAlert error={complete.error} />
      </div>
      {dialog}
    </Card>
  );
}

// --- customer detail changes to review ---------------------------------------------------------
function IdentityChanges() {
  const { t } = useTranslation();
  const label = useShopifyLabel();
  const storeName = useStoreName();
  const invalidate = useShopifyInvalidate();
  const [confirm, dialog] = useConfirm();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "open";
  const storeId = params.get("store") ?? "";
  const page = Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1);
  const write = (patch: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (!value || (key === "page" && value === "1") || (key === "status" && value === "open"))
            next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  const overview = useShopifyOverview();
  const changes = useShopifyIdentityChanges({
    status,
    store: storeId,
    page,
    page_size: PAGE_SIZE,
  });
  const review = useMutation({
    mutationFn: ({ id, outcome }: { id: string; outcome: IdentityChangeOutcome }) =>
      reviewIdentityChange(id, outcome),
    onSettled: invalidate,
  });
  const ask = async (id: string, outcome: IdentityChangeOutcome) => {
    review.reset();
    const answer = await confirm({
      title: t(`shopify.identity.confirm.${outcome}.title`),
      message: t(`shopify.identity.confirm.${outcome}.message`),
      confirmLabel: t(`shopify.identity.confirm.${outcome}.confirm`),
    });
    if (answer.confirmed) review.mutate({ id, outcome });
  };
  const data = changes.data;
  const stores = overview.data?.stores ?? [];
  return (
    <Card title={t("shopify.identity.title")}>
      <div className="space-y-3" data-testid="shopify-identity-changes">
        <p className="ui-hint" data-testid="identity-changes-hint">
          {t("shopify.identity.hint")}
        </p>
        <div className="grid max-w-xl gap-3 sm:grid-cols-2">
          <SelectField
            label={t("shopify.identity.filter")}
            value={status}
            onChange={(value) => write({ status: value, page: "1" })}
            options={IDENTITY_CHANGE_STATES.map((code) => [code, label("identityStatus", code)])}
            testId="identity-status-filter"
          />
          <SelectField
            label={t("shopify.identity.store")}
            value={storeId}
            onChange={(value) => write({ store: value, page: "1" })}
            empty={t("shopify.identity.allStores")}
            options={stores.map((store) => [store.id, storeName(store)])}
            testId="identity-store-filter"
          />
        </div>
        <ErrorAlert error={changes.error} />
        {changes.isPending && <Spinner />}
        {data && data.results.length === 0 && (
          <EmptyState>{t("shopify.identity.empty")}</EmptyState>
        )}
        {data && data.results.length > 0 && (
          <div className="ui-table-wrap">
            <table className="ui-table" data-testid="identity-changes-table">
              <thead>
                <tr>
                  <th>{t("shopify.identity.detected")}</th>
                  <th>{t("shopify.identity.store")}</th>
                  <th>{t("shopify.identity.customer")}</th>
                  <th>{t("shopify.identity.change")}</th>
                  <th>{t("shopify.identity.status")}</th>
                  <th>{t("shopify.identity.reviewed")}</th>
                  <th>
                    <span className="sr-only">{t("team.col.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((change) => (
                  <tr key={change.id} data-testid={`identity-change-${change.id}`}>
                    <td>
                      <DateTimeText value={change.detected_at} />
                    </td>
                    <td>
                      {storeName({
                        store_ref: change.store_ref,
                        name_ar: change.store_name_ar,
                        name_en: change.store_name_en,
                      })}
                    </td>
                    <td>
                      {change.customer_id ? (
                        <RecordLink
                          to={{ kind: "customer", id: change.customer_id }}
                          className="font-medium text-walnut underline"
                          testId={`identity-customer-${change.id}`}
                        >
                          {change.customer_name || t("shopify.identity.customer")}
                        </RecordLink>
                      ) : (
                        change.customer_name || "—"
                      )}
                    </td>
                    <td>{label("identityRule", change.rule)}</td>
                    <td>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <Badge tone={change.status === "reviewed" ? "green" : "amber"}>
                          {label("identityStatus", change.status)}
                        </Badge>
                        {change.outcome && (
                          <span className="text-xs text-fg-muted">
                            {label("identityOutcome", change.outcome)}
                          </span>
                        )}
                      </span>
                    </td>
                    <td>
                      <DateTimeText value={change.reviewed_at} />
                    </td>
                    <td className="text-end">
                      {change.status === "open" && (
                        <div className="flex flex-wrap justify-end gap-1.5">
                          <Button
                            variant="secondary"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => void ask(change.id, "crm_updated")}
                            disabled={review.isPending}
                            data-testid={`identity-updated-${change.id}`}
                          >
                            <UserCheck aria-hidden className="size-3.5" />
                            {t("shopify.identity.markUpdated")}
                          </Button>
                          <Button
                            variant="secondary"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => void ask(change.id, "no_change")}
                            disabled={review.isPending}
                            data-testid={`identity-keep-${change.id}`}
                          >
                            <Check aria-hidden className="size-3.5" />
                            {t("shopify.identity.keep")}
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && (
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            count={data.count}
            onPage={(value) => write({ page: String(value) })}
          />
        )}
        {review.isSuccess && (
          <Alert tone="success">
            <span data-testid="identity-reviewed">{t("shopify.identity.reviewedDone")}</span>
          </Alert>
        )}
        <ShopifyErrorAlert error={review.error} />
      </div>
      {dialog}
    </Card>
  );
}
