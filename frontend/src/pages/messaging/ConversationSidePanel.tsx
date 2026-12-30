/**
 * Side panel of a conversation: Customer (linked customer, suggested matches, search and the
 * create-customer form, which offers linking when the phone number already has an owner),
 * Actions (Sales Workspace handoff, enquiry, service case, consent, assignment, status, thread
 * control, summary), Links (documents created from the conversation) and Notes (internal), with
 * the erasure of the person's conversation data at the bottom for privacy handlers.
 * Each action calls the messaging API; the server applies the permissions and rules.
 */
import { useMutation } from "@tanstack/react-query";
import { Handshake, Link2, Sparkles, UserPlus } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate } from "react-router";

import { Alert, Badge, Button, ErrorAlert, fieldErrors } from "../../components/ui";
import { useSession } from "../../features/auth/api";
import { useLang } from "../../features/calls/components";
import { useCan } from "../../features/crm/components";
import { RecordLink } from "../../features/crm/drill";
import {
  addNote,
  assignConversation,
  changeStatus,
  type ConversationDetail,
  createCaseFromConversation,
  createCustomerFromConversation,
  type CreateCustomerResult,
  linkCustomer,
  logLead,
  PLATFORM_OF,
  recordConsent,
  release,
  THREAD_CONTROL_CHANNELS,
  requestAssist,
  suggestionText,
  type TimelineItem,
  transferConversation,
  useMessagingInvalidate,
  useMessagingVocabulary,
} from "../../features/messaging/api";
import {
  DateTimeText,
  PanelFact,
  useAssignableStaff,
  useMessagingAccess,
  useMessagingLabel,
} from "../../features/messaging/components";
import { newRequestKey, useVocabulary } from "../../features/orders/api";
import {
  CASE_READERS,
  CustomerPicker,
  FormActions,
  ORDER_PERM,
  type PickedCustomer,
  SelectField,
  TextArea,
  useLabel,
} from "../../features/orders/components";
import { fromBusinessInput } from "../../lib/format";
import { EraseContactAction } from "./EraseContactAction";

const TABS = ["customer", "actions", "links", "notes"] as const;
type Tab = (typeof TABS)[number];

const OPPORTUNITY_KINDS = ["enquiry", "product_interest", "order_request", "quote_request"];
const CASE_CATEGORIES = [
  "inquiry",
  "complaint",
  "damaged_product",
  "wrong_product",
  "delivery_issue",
  "after_sales",
  "other",
];
const CASE_PRIORITIES = ["low", "normal", "high", "urgent"];

export function ConversationSidePanel({
  conversation,
  notes,
}: {
  conversation: ConversationDetail;
  notes: TimelineItem[];
}) {
  const { t } = useTranslation();
  const [tab, setTab] = useState<Tab>("customer");
  return (
    <aside
      aria-label={t("messaging.panel.label")}
      className="min-w-0 rounded-card border border-line bg-surface p-3 shadow-card"
      data-testid="conversation-panel"
    >
      <div role="tablist" className="mb-3 flex gap-1 overflow-x-auto border-b border-line">
        {TABS.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={`-mb-px shrink-0 border-b-2 px-2 py-1.5 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-gold ${
              tab === key
                ? "border-walnut text-fg"
                : "border-transparent text-fg-muted hover:text-fg"
            }`}
            data-testid={`panel-tab-${key}`}
          >
            {t(`messaging.panel.tabs.${key}`)}
            {key === "links" && conversation.links.length > 0 && ` (${conversation.links.length})`}
          </button>
        ))}
      </div>
      {tab === "customer" && <CustomerTab conversation={conversation} />}
      {tab === "actions" && <ActionsTab conversation={conversation} />}
      {tab === "links" && <LinksTab conversation={conversation} />}
      {tab === "notes" && <NotesTab conversation={conversation} items={notes} />}
      <EraseContactAction conversation={conversation} />
    </aside>
  );
}

// --- customer ----------------------------------------------------------------------------------
function CustomerTab({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const can = useCan();
  const access = useMessagingAccess();
  const label = useMessagingLabel();
  const [relinking, setRelinking] = useState(false);
  const customer = conversation.customer;
  const canAct = access.handle || access.viewAll;
  return (
    <div className="space-y-4" data-testid="panel-customer">
      {customer ? (
        <div className="space-y-2">
          <dl className="grid gap-2">
            <PanelFact label={t("messaging.panel.customer")}>
              <span className="font-medium" data-testid="linked-customer">
                {customer.full_name || t("crm.customers.unnamed")}
              </span>
            </PanelFact>
            <PanelFact label={t("messaging.panel.identity")}>
              {label("identity", conversation.identity_state)}
            </PanelFact>
          </dl>
          {can("business.view_customers") && (
            <Link
              to={`/crm/customers/${customer.id}`}
              className="ui-link text-sm"
              data-testid="open-customer-360"
            >
              {t("messaging.panel.openCustomer")}
            </Link>
          )}
          {access.viewAll && !relinking && (
            <div>
              <Button variant="secondary" onClick={() => setRelinking(true)}>
                {t("messaging.panel.relink")}
              </Button>
            </div>
          )}
          {relinking && (
            <LinkExisting
              conversation={conversation}
              requireReason
              onDone={() => setRelinking(false)}
            />
          )}
        </div>
      ) : (
        <>
          {conversation.identity_state === "needs_review" && (
            <Alert tone="warning">{t("messaging.panel.needsReview")}</Alert>
          )}
          <p className="ui-hint">{t("messaging.panel.notLinked")}</p>
          {canAct && conversation.candidates.length > 0 && (
            <Candidates conversation={conversation} />
          )}
          {canAct && can("business.view_customers") && <LinkExisting conversation={conversation} />}
          {canAct && <CreateCustomer conversation={conversation} />}
        </>
      )}
    </div>
  );
}

function Candidates({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const link = useMutation({
    mutationFn: (customerId: string) =>
      linkCustomer(conversation.id, { customer_id: customerId, version: conversation.version }),
    onSettled: invalidate,
  });
  return (
    <section className="space-y-2" data-testid="panel-candidates">
      <h3 className="text-sm font-semibold">{t("messaging.panel.candidates")}</h3>
      <ul className="divide-y divide-line rounded-control border border-line">
        {conversation.candidates.map((candidate) => (
          <li
            key={candidate.customer_id}
            className="flex items-center justify-between gap-2 px-2 py-1.5 text-sm"
          >
            <span className="min-w-0">
              <span className="block truncate font-medium">
                {candidate.full_name || t("crm.customers.unnamed")}
              </span>
              <span className="text-xs text-fg-muted">
                {t(`messaging.candidateReason.${candidate.reason}`, {
                  defaultValue: t("messaging.candidateReason.other"),
                })}
              </span>
            </span>
            <Button
              variant="secondary"
              className="!px-2 !py-1 text-xs"
              onClick={() => link.mutate(candidate.customer_id)}
              disabled={link.isPending}
              data-testid={`link-candidate-${candidate.customer_id}`}
            >
              <Link2 aria-hidden className="size-3.5" />
              {t("messaging.panel.link")}
            </Button>
          </li>
        ))}
      </ul>
      {link.isError && <ErrorAlert error={link.error} />}
    </section>
  );
}

function LinkExisting({
  conversation,
  requireReason = false,
  onDone,
}: {
  conversation: ConversationDetail;
  requireReason?: boolean;
  onDone?: () => void;
}) {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const [picked, setPicked] = useState<PickedCustomer | null>(null);
  const [reason, setReason] = useState("");
  const link = useMutation({
    mutationFn: () =>
      linkCustomer(conversation.id, {
        customer_id: picked?.id ?? "",
        ...(reason.trim() ? { reason: reason.trim() } : {}),
        version: conversation.version,
      }),
    onSuccess: () => onDone?.(),
    onSettled: invalidate,
  });
  const ready = picked !== null && (!requireReason || reason.trim() !== "");
  return (
    <section className="space-y-2" data-testid="panel-link-existing">
      <h3 className="text-sm font-semibold">{t("messaging.panel.searchExisting")}</h3>
      <CustomerPicker value={picked} onChange={setPicked} />
      {requireReason && (
        <label className="block space-y-1">
          <span className="ui-label">{t("messaging.panel.relinkReason")}</span>
          <input
            className="ui-input w-full"
            maxLength={500}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            data-testid="relink-reason"
          />
        </label>
      )}
      {link.isError && <ErrorAlert error={link.error} />}
      <FormActions>
        {onDone && (
          <Button variant="secondary" onClick={onDone}>
            {t("common.cancel")}
          </Button>
        )}
        <Button
          onClick={() => link.mutate()}
          disabled={!ready || link.isPending}
          data-testid="link-existing"
        >
          {t("messaging.panel.linkChosen")}
        </Button>
      </FormActions>
    </section>
  );
}

function CreateCustomer({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const [open, setOpen] = useState(false);
  const [fullName, setFullName] = useState(conversation.contact?.display_name ?? "");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [requestKey] = useState(newRequestKey);
  const [result, setResult] = useState<CreateCustomerResult | null>(null);
  const create = useMutation({
    mutationFn: () =>
      createCustomerFromConversation(conversation.id, {
        request_key: requestKey,
        full_name: fullName.trim(),
        ...(phone.trim() ? { phone: phone.trim() } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
      }),
    onSuccess: (answer) => {
      setResult(answer);
      if (answer.kind === "created") void invalidate();
    },
  });
  const linkOwner = useMutation({
    mutationFn: (customerId: string) =>
      linkCustomer(conversation.id, { customer_id: customerId, version: conversation.version }),
    onSettled: invalidate,
  });
  if (!open) {
    return (
      <Button variant="secondary" onClick={() => setOpen(true)} data-testid="create-customer-open">
        <UserPlus aria-hidden className="size-4" />
        {t("messaging.panel.createCustomer")}
      </Button>
    );
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (fullName.trim() && !create.isPending) {
      setResult(null);
      create.mutate();
    }
  };
  const conflict = result?.kind === "phone_has_owner" ? result : null;
  return (
    <form
      className="space-y-2 rounded-card border border-line bg-surface-2/40 p-3"
      onSubmit={submit}
      noValidate
      data-testid="create-customer-form"
    >
      <h3 className="text-sm font-semibold">{t("messaging.panel.createCustomer")}</h3>
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.panel.fullName")}</span>
        <input
          className="ui-input w-full"
          maxLength={200}
          value={fullName}
          onChange={(event) => setFullName(event.target.value)}
          data-testid="create-customer-name"
        />
      </label>
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.panel.phone")}</span>
        <input
          className="ui-input w-full"
          dir="ltr"
          inputMode="tel"
          maxLength={32}
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
          data-testid="create-customer-phone"
        />
        {fieldErrors(create.error, "phone")?.map((code) => (
          <span key={code} className="block text-xs text-danger">
            {t(`errors.${code}`, { defaultValue: t("errors.invalid_value") })}
          </span>
        ))}
      </label>
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.panel.email")}</span>
        <input
          className="ui-input w-full"
          dir="ltr"
          type="email"
          maxLength={254}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      {conflict && (
        <Alert tone="warning">
          <div className="space-y-2" data-testid="phone-has-owner">
            <p>{t("messaging.panel.phoneHasOwner")}</p>
            {conflict.existing_customer_id && (
              <div className="flex flex-wrap gap-2">
                <Button
                  onClick={() => linkOwner.mutate(conflict.existing_customer_id ?? "")}
                  disabled={linkOwner.isPending}
                  data-testid="link-phone-owner"
                >
                  <Link2 aria-hidden className="size-4" />
                  {t("messaging.panel.linkOwner")}
                </Button>
                <Link
                  to={`/crm/customers/${conflict.existing_customer_id}`}
                  className="ui-link self-center text-sm"
                >
                  {t("messaging.panel.viewOwner")}
                </Link>
              </div>
            )}
          </div>
        </Alert>
      )}
      {result?.kind === "created" && (
        <Alert tone="success">{t("messaging.panel.customerCreated")}</Alert>
      )}
      {create.isError && <ErrorAlert error={create.error} />}
      {linkOwner.isError && <ErrorAlert error={linkOwner.error} />}
      <FormActions>
        <Button variant="secondary" onClick={() => setOpen(false)}>
          {t("common.cancel")}
        </Button>
        <Button
          type="submit"
          disabled={!fullName.trim() || create.isPending}
          data-testid="create-customer-submit"
        >
          {create.isPending ? t("common.working") : t("messaging.panel.createSubmit")}
        </Button>
      </FormActions>
    </form>
  );
}

// --- actions -----------------------------------------------------------------------------------
type ActionKey = "lead" | "case" | "consent" | "assign" | "transfer" | null;

function ActionGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-xs font-semibold tracking-wide text-fg-muted uppercase rtl:tracking-normal">
        {title}
      </h3>
      <div className="flex flex-wrap gap-2">{children}</div>
    </section>
  );
}

function ActionsTab({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const can = useCan();
  const access = useMessagingAccess();
  const vocabulary = useMessagingVocabulary();
  const invalidate = useMessagingInvalidate();
  const me = useSession().data?.user?.id ?? "";
  const [open, setOpen] = useState<ActionKey>(null);
  const status = useMutation({
    mutationFn: (next: string) =>
      changeStatus(conversation.id, { status: next, version: conversation.version }),
    onSettled: invalidate,
  });
  const giveBack = useMutation({
    mutationFn: () => release(conversation.id),
    onSettled: invalidate,
  });
  const canAct = access.handle || access.viewAll;
  const isAssignee = conversation.assigned_to?.id === me;
  const canAssign = access.assign || vocabulary.data?.can_assign === true;
  const workspace =
    can("business.view_customers") && (can("calls.handle_calls") || can(ORDER_PERM.manage));
  const platform = PLATFORM_OF[conversation.channel] ?? "";
  const workspaceLink = `/crm/workspace?${new URLSearchParams({
    ...(conversation.customer ? { customer: conversation.customer.id } : {}),
    ...(platform ? { channel: platform } : {}),
    conversation: conversation.id,
  }).toString()}`;
  const toggle = (key: ActionKey) => setOpen((current) => (current === key ? null : key));
  const closed = conversation.status === "closed";

  return (
    <div className="space-y-4" data-testid="panel-actions">
      {workspace && (
        <Link to={workspaceLink} className="ui-btn-primary w-full" data-testid="open-workspace">
          <Handshake aria-hidden className="size-4" />
          {t("messaging.actions.openWorkspace")}
        </Link>
      )}
      {canAct && (
        <ActionGroup title={t("messaging.actions.salesService")}>
          <Button variant="secondary" onClick={() => toggle("lead")} data-testid="action-lead">
            {t("messaging.actions.logLead")}
          </Button>
          {can(ORDER_PERM.manageCases) && conversation.customer && (
            <Button variant="secondary" onClick={() => toggle("case")} data-testid="action-case">
              {t("messaging.actions.createCase")}
            </Button>
          )}
          <Button
            variant="secondary"
            onClick={() => toggle("consent")}
            data-testid="action-consent"
          >
            {t("messaging.actions.consent")}
          </Button>
        </ActionGroup>
      )}
      {open === "lead" && <LeadForm conversation={conversation} onClose={() => setOpen(null)} />}
      {open === "case" && <CaseForm conversation={conversation} onClose={() => setOpen(null)} />}
      {open === "consent" && (
        <ConsentForm conversation={conversation} onClose={() => setOpen(null)} />
      )}

      {(canAssign || isAssignee) && (
        <ActionGroup title={t("messaging.actions.responsibility")}>
          {canAssign && (
            <Button
              variant="secondary"
              onClick={() => toggle("assign")}
              data-testid="action-assign"
            >
              {t("messaging.actions.assign")}
            </Button>
          )}
          {(isAssignee || canAssign) && conversation.assigned_to && (
            <Button
              variant="secondary"
              onClick={() => toggle("transfer")}
              data-testid="action-transfer"
            >
              {t("messaging.actions.transfer")}
            </Button>
          )}
        </ActionGroup>
      )}
      {open === "assign" && (
        <AssignForm conversation={conversation} mode="assign" onClose={() => setOpen(null)} />
      )}
      {open === "transfer" && (
        <AssignForm conversation={conversation} mode="transfer" onClose={() => setOpen(null)} />
      )}

      {canAct && (
        <ActionGroup title={t("messaging.actions.conversation")}>
          {closed ? (
            <Button
              variant="secondary"
              onClick={() => status.mutate("open")}
              disabled={status.isPending}
              data-testid="action-reopen"
            >
              {t("messaging.actions.reopen")}
            </Button>
          ) : (
            <>
              {conversation.status !== "pending" && (
                <Button
                  variant="secondary"
                  onClick={() => status.mutate("pending")}
                  disabled={status.isPending}
                  data-testid="action-pending"
                >
                  {t("messaging.actions.markPending")}
                </Button>
              )}
              <Button
                variant="secondary"
                onClick={() => status.mutate("closed")}
                disabled={status.isPending}
                data-testid="action-close"
              >
                {t("messaging.actions.close")}
              </Button>
            </>
          )}
          {THREAD_CONTROL_CHANNELS.includes(conversation.channel) &&
            conversation.thread_owner === "crm" &&
            !closed && (
              <Button
                variant="secondary"
                onClick={() => giveBack.mutate()}
                disabled={giveBack.isPending}
                data-testid="action-release"
              >
                {t("messaging.actions.release")}
              </Button>
            )}
        </ActionGroup>
      )}
      {status.isError && <ErrorAlert error={status.error} />}
      {giveBack.isError && <ErrorAlert error={giveBack.error} />}
      {canAct && vocabulary.data?.ai_available && <SummaryAction conversation={conversation} />}
    </div>
  );
}

function SummaryAction({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const lang = useLang();
  const label = useMessagingLabel();
  const summary = useMutation({ mutationFn: () => requestAssist(conversation.id, "summary") });
  const classify = useMutation({
    mutationFn: () => requestAssist(conversation.id, "classification"),
  });
  const classification =
    classify.data && typeof classify.data.content === "object" && classify.data.content
      ? (classify.data.content as Record<string, unknown>)
      : null;
  return (
    <section className="space-y-2" data-testid="panel-assist">
      <h3 className="text-xs font-semibold tracking-wide text-fg-muted uppercase rtl:tracking-normal">
        {t("messaging.actions.assistance")}
      </h3>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => summary.mutate()} disabled={summary.isPending}>
          <Sparkles aria-hidden className="size-4" />
          {t("messaging.actions.summarise")}
        </Button>
        <Button variant="secondary" onClick={() => classify.mutate()} disabled={classify.isPending}>
          {t("messaging.actions.classify")}
        </Button>
      </div>
      {summary.data && (
        <p className="rounded-control bg-surface-2 px-2 py-1.5 text-sm whitespace-pre-wrap">
          {suggestionText(summary.data.content, lang) || "—"}
        </p>
      )}
      {classification && (
        <p className="flex flex-wrap gap-1.5 text-sm">
          {typeof classification.intent === "string" && (
            <Badge tone="sky">{label("intent", classification.intent)}</Badge>
          )}
          {typeof classification.sentiment === "string" && (
            <Badge>{label("sentiment", classification.sentiment)}</Badge>
          )}
        </p>
      )}
      <p className="ui-hint">{t("messaging.actions.assistanceHint")}</p>
      {summary.isError && <ErrorAlert error={summary.error} />}
      {classify.isError && <ErrorAlert error={classify.error} />}
    </section>
  );
}

function FormFrame({
  onSubmit,
  testId,
  children,
}: {
  onSubmit: (event: FormEvent) => void;
  testId: string;
  children: ReactNode;
}) {
  return (
    <form
      className="space-y-2 rounded-card border border-line bg-surface-2/40 p-3"
      onSubmit={onSubmit}
      noValidate
      data-testid={testId}
    >
      {children}
    </form>
  );
}

function LeadForm({
  conversation,
  onClose,
}: {
  conversation: ConversationDetail;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const [kind, setKind] = useState("enquiry");
  const [summary, setSummary] = useState("");
  const [due, setDue] = useState("");
  const [requestKey] = useState(newRequestKey);
  const save = useMutation({
    mutationFn: () =>
      logLead(conversation.id, {
        request_key: requestKey,
        kind,
        interest_summary: summary.trim(),
        follow_up_due_at: due ? fromBusinessInput(due) : null,
      }),
    onSettled: invalidate,
  });
  return (
    <FormFrame
      testId="lead-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (summary.trim() && !save.isPending) save.mutate();
      }}
    >
      <SelectField
        label={t("messaging.actions.leadKind")}
        value={kind}
        onChange={setKind}
        options={OPPORTUNITY_KINDS.map((code) => [code, t(`crm.opportunityKind.${code}`)])}
      />
      <TextArea
        label={t("messaging.actions.interest")}
        value={summary}
        onChange={setSummary}
        maxLength={1000}
        testId="lead-summary"
      />
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.actions.followUpAt")}</span>
        <input
          type="datetime-local"
          className="ui-input"
          value={due}
          onChange={(event) => setDue(event.target.value)}
        />
      </label>
      {save.isSuccess && <Alert tone="success">{t("messaging.actions.leadSaved")}</Alert>}
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!summary.trim() || save.isPending || save.isSuccess}>
          {t("messaging.actions.saveLead")}
        </Button>
      </FormActions>
    </FormFrame>
  );
}

function CaseForm({
  conversation,
  onClose,
}: {
  conversation: ConversationDetail;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const label = useLabel();
  const invalidate = useMessagingInvalidate();
  const can = useCan();
  const vocabulary = useVocabulary(CASE_READERS.some(can));
  const [category, setCategory] = useState("inquiry");
  const [priority, setPriority] = useState("normal");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [requestKey] = useState(newRequestKey);
  const save = useMutation({
    mutationFn: () =>
      createCaseFromConversation(conversation.id, {
        request_key: requestKey,
        category,
        priority,
        subject: subject.trim(),
        description: description.trim(),
      }),
    onSettled: invalidate,
  });
  return (
    <FormFrame
      testId="case-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (subject.trim() && !save.isPending) save.mutate();
      }}
    >
      <SelectField
        label={t("messaging.actions.caseCategory")}
        value={category}
        onChange={setCategory}
        options={(vocabulary.data?.case_categories ?? CASE_CATEGORIES).map((code) => [
          code,
          label("caseCategory", code),
        ])}
      />
      <SelectField
        label={t("messaging.actions.casePriority")}
        value={priority}
        onChange={setPriority}
        options={(vocabulary.data?.case_priorities ?? CASE_PRIORITIES).map((code) => [
          code,
          label("casePriority", code),
        ])}
      />
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.actions.caseSubject")}</span>
        <input
          className="ui-input w-full"
          maxLength={200}
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
          data-testid="case-subject"
        />
      </label>
      <TextArea
        label={t("messaging.actions.caseDescription")}
        value={description}
        onChange={setDescription}
        maxLength={2000}
      />
      {save.isSuccess && (
        <Alert tone="success">
          {t("messaging.actions.caseSaved")}{" "}
          <Link to={`/crm/cases/${save.data.case_id}`} className="ui-link">
            {t("messaging.actions.openCase")}
          </Link>
        </Alert>
      )}
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!subject.trim() || save.isPending || save.isSuccess}>
          {t("messaging.actions.saveCase")}
        </Button>
      </FormActions>
    </FormFrame>
  );
}

function ConsentForm({
  conversation,
  onClose,
}: {
  conversation: ConversationDetail;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const vocabulary = useMessagingVocabulary();
  const invalidate = useMessagingInvalidate();
  const purposes = vocabulary.data?.consent_purposes ?? [
    "service_messages",
    "order_updates",
    "marketing",
  ];
  const [purpose, setPurpose] = useState(purposes[0] ?? "service_messages");
  const [state, setState] = useState("granted");
  const [evidence, setEvidence] = useState("");
  const save = useMutation({
    mutationFn: () => recordConsent(conversation.id, { purpose, state, evidence: evidence.trim() }),
    onSettled: invalidate,
  });
  return (
    <FormFrame
      testId="consent-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (evidence.trim() && !save.isPending) save.mutate();
      }}
    >
      {conversation.consent.length > 0 && (
        <ul className="space-y-1 text-sm" data-testid="consent-current">
          {conversation.consent.map((item) => (
            <li key={item.purpose} className="flex flex-wrap items-center gap-2">
              <span>{label("consentPurpose", item.purpose)}</span>
              <Badge tone={item.state === "granted" ? "green" : "neutral"}>
                {label("consentState", item.state)}
              </Badge>
              <span className="text-xs text-fg-muted">
                <DateTimeText value={item.recorded_at} />
              </span>
            </li>
          ))}
        </ul>
      )}
      <SelectField
        label={t("messaging.actions.consentPurpose")}
        value={purpose}
        onChange={setPurpose}
        options={purposes.map((code) => [code, label("consentPurpose", code)])}
      />
      <SelectField
        label={t("messaging.actions.consentState")}
        value={state}
        onChange={setState}
        options={["granted", "withdrawn"].map((code) => [code, label("consentState", code)])}
      />
      <label className="block space-y-1">
        <span className="ui-label">{t("messaging.actions.consentEvidence")}</span>
        <input
          className="ui-input w-full"
          maxLength={500}
          value={evidence}
          onChange={(event) => setEvidence(event.target.value)}
          data-testid="consent-evidence"
        />
      </label>
      {save.isSuccess && <Alert tone="success">{t("messaging.actions.consentSaved")}</Alert>}
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!evidence.trim() || save.isPending}>
          {t("messaging.actions.saveConsent")}
        </Button>
      </FormActions>
    </FormFrame>
  );
}

function AssignForm({
  conversation,
  mode,
  onClose,
}: {
  conversation: ConversationDetail;
  mode: "assign" | "transfer";
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const invalidate = useMessagingInvalidate();
  const staff = useAssignableStaff();
  const access = useMessagingAccess();
  const me = useSession().data?.user?.id;
  const navigate = useNavigate();
  const location = useLocation();
  const [userId, setUserId] = useState("");
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () =>
      mode === "assign"
        ? assignConversation(conversation.id, {
            user_id: userId === "none" ? null : userId,
            ...(reason.trim() ? { reason: reason.trim() } : {}),
            version: conversation.version,
          })
        : transferConversation(conversation.id, {
            user_id: userId,
            reason: reason.trim(),
            version: conversation.version,
          }),
    onSuccess: () => {
      onClose();
      // An employee who only sees their own conversations loses this one when handing it to
      // someone else: return to the list instead of keeping a stale, actionable copy.
      if (!access.viewAll && userId !== me)
        void navigate({ pathname: "/inbox", search: location.search });
    },
    onSettled: invalidate,
  });
  const people = (staff.data ?? []).filter((person) => person.id !== conversation.assigned_to?.id);
  const ready = userId !== "" && (mode === "assign" || reason.trim() !== "");
  return (
    <FormFrame
      testId={`${mode}-form`}
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !save.isPending) save.mutate();
      }}
    >
      <SelectField
        label={t("messaging.actions.employee")}
        value={userId}
        onChange={setUserId}
        empty={t("supervision.chooseEmployee")}
        options={[
          ...(mode === "assign" && conversation.assigned_to
            ? ([["none", t("messaging.actions.unassign")]] as [string, string][])
            : []),
          ...people.map((person): [string, string] => [person.id, person.name]),
        ]}
        testId={`${mode}-employee`}
      />
      <label className="block space-y-1">
        <span className="ui-label">
          {mode === "transfer"
            ? t("messaging.actions.reasonRequired")
            : t("supervision.reasonOptional")}
        </span>
        <input
          className="ui-input w-full"
          maxLength={500}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          data-testid={`${mode}-reason`}
        />
      </label>
      {save.isError && <ErrorAlert error={save.error} />}
      <FormActions>
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" disabled={!ready || save.isPending} data-testid={`${mode}-submit`}>
          {mode === "assign" ? t("messaging.actions.assign") : t("messaging.actions.transfer")}
        </Button>
      </FormActions>
    </FormFrame>
  );
}

// --- links and notes ---------------------------------------------------------------------------
function LinksTab({ conversation }: { conversation: ConversationDetail }) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  // Enquiry records open only for those who may view them (business.view_quotes, B041); for
  // others the entry is plain text rather than a drawer that ends in "no permission"
  // (validation 2026-12-29).
  const canOpenEnquiry = useCan()("business.view_quotes");
  if (conversation.links.length === 0)
    return <p className="ui-hint">{t("messaging.panel.noLinks")}</p>;
  const path = (kind: string, id: string) =>
    kind === "quotation"
      ? `/crm/quotations/${id}`
      : kind === "reservation"
        ? `/crm/reservations/${id}`
        : kind === "order"
          ? `/crm/orders/${id}`
          : kind === "case"
            ? `/crm/cases/${id}`
            : null;
  return (
    <ul className="divide-y divide-line" data-testid="panel-links">
      {conversation.links.map((link) => {
        const text = link.label || label("linkKind", link.kind);
        const to = path(link.kind, link.object_id);
        return (
          <li key={`${link.kind}:${link.object_id}`} className="py-1.5 text-sm">
            <span className="block text-xs text-fg-muted">{label("linkKind", link.kind)}</span>
            {link.kind === "opportunity" && canOpenEnquiry ? (
              <RecordLink to={{ kind: "opportunity", id: link.object_id }}>{text}</RecordLink>
            ) : to ? (
              <Link to={to} className="ui-link">
                {text}
              </Link>
            ) : (
              text
            )}
            {link.created_at && (
              <span className="ms-2 text-xs text-fg-muted">
                <DateTimeText value={link.created_at} />
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function NotesTab({
  conversation,
  items,
}: {
  conversation: ConversationDetail;
  items: TimelineItem[];
}) {
  const { t } = useTranslation();
  const access = useMessagingAccess();
  const invalidate = useMessagingInvalidate();
  const [body, setBody] = useState("");
  const save = useMutation({
    mutationFn: () => addNote(conversation.id, body.trim()),
    onSuccess: () => setBody(""),
    onSettled: invalidate,
  });
  const notes = items.filter((item) => item.type === "note").reverse();
  return (
    <div className="space-y-3" data-testid="panel-notes">
      {(access.handle || access.viewAll) && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (body.trim() && !save.isPending) save.mutate();
          }}
          noValidate
        >
          <TextArea
            label={t("messaging.panel.addNote")}
            value={body}
            onChange={setBody}
            maxLength={2000}
            testId="note-body"
          />
          <p className="ui-hint">{t("messaging.panel.noteHint")}</p>
          {save.isError && <ErrorAlert error={save.error} />}
          <FormActions>
            <Button type="submit" disabled={!body.trim() || save.isPending} data-testid="note-save">
              {t("messaging.panel.saveNote")}
            </Button>
          </FormActions>
        </form>
      )}
      {notes.length === 0 ? (
        <p className="ui-hint">{t("messaging.panel.noNotes")}</p>
      ) : (
        <ul className="space-y-2">
          {notes.map((note) => (
            <li key={note.id} className="rounded-control bg-surface-2/60 px-2 py-1.5 text-sm">
              <p className="text-xs text-fg-muted">
                {note.author?.name || "—"} · <DateTimeText value={note.at} />
              </p>
              {note.redacted ? (
                <p
                  className="text-xs text-fg-muted italic"
                  data-testid={`panel-note-redacted-${note.id}`}
                >
                  {t("messaging.timeline.redacted")}
                </p>
              ) : (
                <p className="whitespace-pre-wrap">{note.body}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
