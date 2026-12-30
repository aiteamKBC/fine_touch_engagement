/**
 * Reply composer. It offers only the reply types the server's reply policy allows for this
 * conversation (free reply, the extended customer-support reply, an approved WhatsApp template,
 * a public comment reply or one private message to a commenter), counts the text the way the
 * platform does (characters, or UTF-8 bytes for Instagram messages) and explains in plain
 * language why sending is not possible. Products and AI suggestions are only inserted into the
 * text for the employee to edit; nothing is ever sent automatically. The server checks again.
 */
import { useMutation, useQuery } from "@tanstack/react-query";
import { Package, Send, Sparkles } from "lucide-react";
import { type FormEvent, useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, ErrorAlert } from "../../components/ui";
import { useLang } from "../../features/calls/components";
import { fetchProducts } from "../../features/crm/api";
import { useBilingual, useCan } from "../../features/crm/components";
import {
  COMMENT_CHANNELS,
  type ConversationDetail,
  limitFor,
  PLATFORM_OF,
  POLICY_REASONS,
  requestAssist,
  sendMessage,
  suggestionText,
  type TextLimit,
  type TimelineItem,
  useMessagingInvalidate,
  useMessagingVocabulary,
} from "../../features/messaging/api";
import {
  measureText,
  TextCounter,
  useMessagingAccess,
  useMessagingLabel,
  useReasonText,
} from "../../features/messaging/components";
import { newRequestKey } from "../../features/orders/api";
import { ApiError } from "../../lib/http";
import { formatMoney } from "../../lib/format";

/** The direct-message channel whose limit applies to a private reply on this platform. */
function privateReplyChannel(channel: string): string {
  return PLATFORM_OF[channel] === "instagram" ? "instagram_dm" : "messenger";
}

function fillTemplate(preview: string, params: string[]): string {
  return preview.replace(/\{\{(\d+)\}\}/g, (match, index: string) => {
    const value = params[Number(index) - 1];
    return value ? value : match;
  });
}

export function Composer({
  conversation,
  items,
}: {
  conversation: ConversationDetail;
  items: TimelineItem[];
}) {
  const { t } = useTranslation();
  const lang = useLang();
  const label = useMessagingLabel();
  const reasonText = useReasonText();
  const access = useMessagingAccess();
  const can = useCan();
  const vocabulary = useMessagingVocabulary();
  const invalidate = useMessagingInvalidate();
  const policy = conversation.policy;
  const isComment = COMMENT_CHANNELS.includes(conversation.channel);

  const modes = [...policy.modes];
  if (policy.private_reply_available && isComment && !modes.includes("private_reply"))
    modes.push("private_reply");
  const [chosenMode, setChosenMode] = useState("");
  const mode = modes.includes(chosenMode) ? chosenMode : (modes[0] ?? "");
  const [body, setBody] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [params, setParams] = useState<string[]>([]);
  const [requestKey, setRequestKey] = useState(newRequestKey);
  const [replyToChosen, setReplyToChosen] = useState<string | null>(null);
  const [showProducts, setShowProducts] = useState(false);
  const bodyId = useId();
  // When the composer was opened: enough to tell an expired private reply from a used one.
  const [openedAt] = useState(() => Date.now());

  // Comment threads: the reply targets a comment (the latest one from the customer by default).
  const inboundComments = items.filter(
    (item) => item.type === "message" && item.direction === "inbound",
  );
  const replyTo =
    inboundComments.find((item) => item.id === replyToChosen) ??
    inboundComments[inboundComments.length - 1] ??
    null;

  const blocked =
    modes.length === 0 ||
    (!policy.can_reply && !policy.needs_template && !policy.private_reply_available);
  const blockedReason = blocked ? (policy.reason ?? "sending_unavailable") : null;

  const limit: TextLimit | null =
    mode === "private_reply"
      ? limitFor(privateReplyChannel(conversation.channel), vocabulary.data)
      : mode === "comment_reply"
        ? limitFor(conversation.channel, vocabulary.data)
        : policy.max_length && policy.length_unit
          ? { max: policy.max_length, unit: policy.length_unit }
          : limitFor(conversation.channel, vocabulary.data);
  const tooLong = limit !== null && measureText(body, limit.unit) > limit.max;
  const template = conversation.templates.find((item) => item.id === templateId) ?? null;
  const templateMode = mode === "template";
  const paramsReady =
    template !== null &&
    Array.from({ length: template.parameter_count }, (_, i) => params[i]?.trim() ?? "").every(
      Boolean,
    );
  const ready = templateMode ? paramsReady : body.trim() !== "" && !tooLong;
  const canAct = access.handle || access.viewAll;

  const send = useMutation({
    mutationFn: () =>
      sendMessage(conversation.id, {
        request_key: requestKey,
        mode,
        ...(templateMode
          ? {
              template_id: templateId,
              template_params: params.slice(0, template?.parameter_count ?? 0).map((p) => p.trim()),
            }
          : { body: body.trim() }),
        ...(isComment && replyTo ? { reply_to_id: replyTo.id } : {}),
      }),
    onSuccess: () => {
      setBody("");
      setParams([]);
      setTemplateId("");
      setRequestKey(newRequestKey());
    },
    onSettled: invalidate,
  });
  const assist = useMutation({
    mutationFn: () => requestAssist(conversation.id, "suggested_reply"),
    onSuccess: (suggestion) => {
      const suggested = suggestionText(suggestion.content, lang);
      if (suggested)
        setBody((current) => (current.trim() ? `${current}\n${suggested}` : suggested));
    },
  });

  // A new conversation state (another reply type allowed) keeps the typed text but not the key.
  useEffect(() => {
    send.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode]);

  if (!canAct) return null;

  const sendRefusal =
    send.error instanceof ApiError &&
    send.error.status === 409 &&
    (POLICY_REASONS as readonly string[]).includes(send.error.code)
      ? send.error.code
      : null;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (ready && !blocked && !send.isPending) send.mutate();
  };

  if (blocked) {
    return (
      <div className="px-4 py-3" data-testid="composer">
        <Alert tone="info">
          <span data-testid="composer-disabled-reason">{reasonText(blockedReason)}</span>
        </Alert>
      </div>
    );
  }

  return (
    <form className="space-y-2 px-4 py-3" onSubmit={submit} noValidate data-testid="composer">
      {policy.reason && (
        <p className="ui-hint" data-testid="composer-policy-note">
          {reasonText(policy.reason)}
        </p>
      )}
      {modes.length > 1 && (
        <div
          role="radiogroup"
          aria-label={t("messaging.composer.mode")}
          className="flex flex-wrap gap-1.5"
        >
          {modes.map((code) => (
            <button
              key={code}
              type="button"
              role="radio"
              aria-checked={mode === code}
              onClick={() => setChosenMode(code)}
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-gold ${
                mode === code
                  ? "border-walnut bg-walnut text-on-primary"
                  : "border-line bg-surface text-fg-muted hover:text-fg"
              }`}
              data-testid={`composer-mode-${code}`}
            >
              {label("modes", code)}
            </button>
          ))}
        </div>
      )}
      {modes.length === 1 && mode !== "reply" && (
        <p className="text-xs font-medium text-walnut" data-testid="composer-single-mode">
          {label("modes", mode)}
        </p>
      )}
      {isComment && replyTo && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
          <span>{t("messaging.composer.replyingTo")}</span>
          {inboundComments.length > 1 ? (
            <select
              className="ui-select max-w-full py-0.5 text-xs"
              value={replyTo.id}
              onChange={(event) => setReplyToChosen(event.target.value)}
              aria-label={t("messaging.composer.replyingTo")}
              data-testid="composer-reply-to"
            >
              {inboundComments.map((item) => (
                <option key={item.id} value={item.id}>
                  {(item.body || label("kinds", item.kind)).slice(0, 60)}
                </option>
              ))}
            </select>
          ) : (
            <span className="truncate text-fg">{replyTo.body.slice(0, 80)}</span>
          )}
        </div>
      )}
      {mode === "private_reply" && policy.private_reply_deadline && (
        <p className="ui-hint" data-testid="private-reply-hint">
          {t("messaging.composer.privateReplyHint")}
        </p>
      )}
      {/* Explain why the private message option is missing (validation 2026-12-29). */}
      {isComment && !policy.private_reply_available && policy.private_reply_deadline && (
        <p className="ui-hint" data-testid="private-reply-unavailable">
          {reasonText(
            new Date(policy.private_reply_deadline).getTime() < openedAt
              ? "private_reply_expired"
              : "private_reply_used",
          )}
        </p>
      )}

      {templateMode ? (
        <TemplatePicker
          conversation={conversation}
          templateId={templateId}
          onTemplate={(id) => {
            setTemplateId(id);
            setParams([]);
          }}
          params={params}
          onParams={setParams}
        />
      ) : (
        <div className="space-y-1">
          <label htmlFor={bodyId} className="sr-only">
            {t("messaging.composer.message")}
          </label>
          <textarea
            id={bodyId}
            className="ui-input w-full"
            rows={3}
            value={body}
            placeholder={t("messaging.composer.placeholder")}
            aria-invalid={tooLong || undefined}
            onChange={(event) => setBody(event.target.value)}
            data-testid="composer-body"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {can("business.view_catalogue") && (
                <Button
                  variant="secondary"
                  className="!px-2 !py-1 text-xs"
                  aria-expanded={showProducts}
                  onClick={() => setShowProducts((value) => !value)}
                  data-testid="composer-insert-product"
                >
                  <Package aria-hidden className="size-3.5" />
                  {t("messaging.composer.insertProduct")}
                </Button>
              )}
              {vocabulary.data?.ai_available && (
                <Button
                  variant="secondary"
                  className="!px-2 !py-1 text-xs"
                  onClick={() => assist.mutate()}
                  disabled={assist.isPending}
                  data-testid="composer-insert-suggestion"
                >
                  <Sparkles aria-hidden className="size-3.5" />
                  {t("messaging.composer.insertSuggestion")}
                </Button>
              )}
            </div>
            <TextCounter value={body} limit={limit} />
          </div>
          {showProducts && (
            <ProductInsert
              onInsert={(line) => {
                setBody((current) => (current.trim() ? `${current}\n${line}` : line));
                setShowProducts(false);
              }}
            />
          )}
          {tooLong && (
            <p className="text-xs text-danger" data-testid="composer-too-long">
              {reasonText("text_too_long")}
            </p>
          )}
          {assist.isError && <ErrorAlert error={assist.error} />}
        </div>
      )}

      {sendRefusal ? (
        <Alert tone="warning">
          <span data-testid="composer-refusal">{reasonText(sendRefusal)}</span>
        </Alert>
      ) : (
        send.isError && <ErrorAlert error={send.error} />
      )}
      <div className="flex justify-end">
        <Button type="submit" disabled={!ready || send.isPending} data-testid="composer-send">
          <Send aria-hidden className="size-4 rtl:-scale-x-100" />
          {send.isPending ? t("common.working") : t("messaging.composer.send")}
        </Button>
      </div>
    </form>
  );
}

function TemplatePicker({
  conversation,
  templateId,
  onTemplate,
  params,
  onParams,
}: {
  conversation: ConversationDetail;
  templateId: string;
  onTemplate: (id: string) => void;
  params: string[];
  onParams: (params: string[]) => void;
}) {
  const { t } = useTranslation();
  const label = useMessagingLabel();
  const selectId = useId();
  const template = conversation.templates.find((item) => item.id === templateId) ?? null;
  if (conversation.templates.length === 0) {
    return (
      <p className="ui-hint" data-testid="template-none">
        {t("messaging.composer.noTemplates")}
      </p>
    );
  }
  return (
    <div className="space-y-2" data-testid="template-picker">
      <div className="space-y-1">
        <label htmlFor={selectId} className="ui-label">
          {t("messaging.composer.template")}
        </label>
        <select
          id={selectId}
          className="ui-select w-full"
          value={templateId}
          onChange={(event) => onTemplate(event.target.value)}
          data-testid="template-select"
        >
          <option value="">{t("messaging.composer.chooseTemplate")}</option>
          {conversation.templates.map((item) => (
            <option key={item.id} value={item.id}>
              {`${item.name} (${label("templateCategory", item.category)} · ${item.language})`}
            </option>
          ))}
        </select>
      </div>
      {template && (
        <>
          {Array.from({ length: template.parameter_count }, (_, index) => (
            <label key={index} className="block space-y-1">
              <span className="ui-label">
                {t("messaging.composer.parameter", { number: index + 1 })}
              </span>
              <input
                className="ui-input w-full"
                maxLength={500}
                value={params[index] ?? ""}
                onChange={(event) => {
                  const next = [...params];
                  next[index] = event.target.value;
                  onParams(next);
                }}
                data-testid={`template-param-${index + 1}`}
              />
            </label>
          ))}
          <div
            className="rounded-control border border-line bg-surface-2/60 px-3 py-2 text-sm whitespace-pre-wrap"
            data-testid="template-preview"
          >
            {fillTemplate(template.body_preview, params)}
          </div>
        </>
      )}
    </div>
  );
}

/** Catalogue search that inserts "Product — price" into the message (text only, no media). */
function ProductInsert({ onInsert }: { onInsert: (line: string) => void }) {
  const { t } = useTranslation();
  const lang = useLang();
  const name = useBilingual();
  const [term, setTerm] = useState("");
  const [query, setQuery] = useState("");
  const inputId = useId();
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(term.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [term]);
  const results = useQuery({
    queryKey: ["messaging", "product-search", query],
    queryFn: () => fetchProducts({ q: query, page_size: 6 }),
    enabled: query.length >= 2,
  });
  return (
    <div className="space-y-2 rounded-card border border-line p-2" data-testid="product-insert">
      <label htmlFor={inputId} className="ui-label">
        {t("messaging.composer.searchProduct")}
      </label>
      <input
        id={inputId}
        type="search"
        className="ui-input w-full"
        maxLength={100}
        value={term}
        onChange={(event) => setTerm(event.target.value)}
        data-testid="product-insert-search"
      />
      <ErrorAlert error={results.error} />
      {results.data && results.data.results.length === 0 && (
        <p className="ui-hint">{t("messaging.composer.noProducts")}</p>
      )}
      {results.data && results.data.results.length > 0 && (
        <ul className="divide-y divide-line rounded-control border border-line">
          {results.data.results.map((row) => {
            const title = name(row.name_ar, row.name_en) || row.product_code || "";
            const price =
              row.price_on_request || row.price_min === null
                ? t("messaging.composer.priceOnRequest")
                : row.price_max !== null && row.price_max !== row.price_min
                  ? t("messaging.composer.priceRange", {
                      from: formatMoney(row.price_min, lang, row.price_currency),
                      to: formatMoney(row.price_max, lang, row.price_currency),
                    })
                  : formatMoney(row.price_min, lang, row.price_currency);
            return (
              <li key={`${row.channel_code}:${row.product_key}`}>
                <button
                  type="button"
                  className="flex w-full justify-between gap-2 px-2 py-1.5 text-start text-sm hover:bg-surface-2"
                  onClick={() => onInsert(`${title} — ${price}`)}
                  data-testid="product-insert-option"
                >
                  <span>{title}</span>
                  <span className="text-fg-muted">{price}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
