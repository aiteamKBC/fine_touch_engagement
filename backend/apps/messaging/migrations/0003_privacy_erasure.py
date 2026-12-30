# ruff: noqa: E501
"""Erasure and retention without breaking append-only history (validation 2026-12-29).

PREPARED ONLY: not applied anywhere; applying needs separate owner approval (after 0002).

Problem resolved: messages, notes and AI suggestions are append-only and no row is ever deleted,
so neither a Meta data-deletion request nor a retention period could ever be honoured.

- Adds `redacted_at` to messages, notes and AI suggestions, `erased_at` to contacts, and handling
  columns to data-deletion requests.
- Triggers keep refusing every change, EXCEPT inside a transaction that set the transaction-local
  flag `messaging.redaction = 'on'` (only apps.messaging.privacy does, under its own permission,
  switch and audit), and then only for the content columns (message body, caption, template
  parameters, provider media id; note body; suggestion content) plus `redacted_at`, which must be
  set. Outside that flag `redacted_at` itself cannot be written. Rows are still never deleted.

Reverse restores the 0002 functions and triggers and removes the columns.
"""

import importlib

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

_m2 = importlib.import_module("apps.messaging.migrations.0002_integrity_and_seed")

MESSAGE_REDACTABLE = (
    "body",
    "media_caption",
    "template_params",
    "media_provider_id",
    "redacted_at",
)
NOTE_REDACTABLE = ("body", "redacted_at")
SUGGESTION_REDACTABLE = ("content", "redacted_at")
REDACTION_ON = "current_setting('messaging.redaction', true) = 'on'"

MESSAGE_GUARD = f"""
CREATE OR REPLACE FUNCTION messaging_message_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF {REDACTION_ON} THEN
    IF (to_jsonb(NEW) - {_m2._array(_m2.MESSAGE_MUTABLE + MESSAGE_REDACTABLE)}) IS DISTINCT FROM (to_jsonb(OLD) - {_m2._array(_m2.MESSAGE_MUTABLE + MESSAGE_REDACTABLE)}) THEN
      RAISE EXCEPTION 'messages are append-only' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.redacted_at IS NULL THEN
      RAISE EXCEPTION 'a redaction must record its time' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF (to_jsonb(NEW) - {_m2._array(_m2.MESSAGE_MUTABLE)}) IS DISTINCT FROM (to_jsonb(OLD) - {_m2._array(_m2.MESSAGE_MUTABLE)}) THEN
    RAISE EXCEPTION 'messages are append-only' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.provider_message_id <> '' AND NEW.provider_message_id IS DISTINCT FROM OLD.provider_message_id THEN
    RAISE EXCEPTION 'a provider message id is written once' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

# TG_ARGV lists the redactable columns of the table (none: strictly append-only).
APPEND_ONLY = f"""
CREATE OR REPLACE FUNCTION messaging_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_NARGS > 0 AND {REDACTION_ON}
     AND (to_jsonb(NEW) - TG_ARGV) IS NOT DISTINCT FROM (to_jsonb(OLD) - TG_ARGV)
     AND (to_jsonb(NEW) ->> 'redacted_at') IS NOT NULL THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION '% rows are append-only', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END
$$;
"""


def _trigger(table: str, columns: tuple[str, ...] = ()) -> list[str]:
    args = ", ".join(f"'{c}'" for c in columns)
    return [
        f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}",
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION messaging_append_only({args})",
    ]


FORWARD = [
    MESSAGE_GUARD,
    APPEND_ONLY,
    *_trigger("messaging_conversation_note", NOTE_REDACTABLE),
    *_trigger("messaging_ai_suggestion", SUGGESTION_REDACTABLE),
]
REVERSE = [
    _m2.MESSAGE_GUARD.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"),
    _m2.APPEND_ONLY.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"),
    *_trigger("messaging_conversation_note"),
    *_trigger("messaging_ai_suggestion"),
]


class Migration(migrations.Migration):
    dependencies = [
        ("messaging", "0002_integrity_and_seed"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="aisuggestion",
            name="redacted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="contact",
            name="erased_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="conversationnote",
            name="redacted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="datadeletionrequest",
            name="completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="datadeletionrequest",
            name="contacts_erased",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="datadeletionrequest",
            name="handled_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="message",
            name="redacted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
    ]
