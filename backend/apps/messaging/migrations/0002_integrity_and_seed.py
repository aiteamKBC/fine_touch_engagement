# ruff: noqa: E501, S608
"""Database integrity and permission seed of omnichannel conversations (B045-B048 / T033-T036).

PREPARED ONLY (2026-12-29): not applied anywhere; applying needs separate owner approval.

- No row of the module is ever deleted (trigger).
- Notes, conversation events, links, consent records and AI suggestions are append-only.
- Messages: append-only except the delivery, media, error and attempt columns; the provider
  message ID may be written once (from '' to a value), never changed afterwards.
- Webhook events: identity columns (source, object type, dedupe key, received time) never
  change; processing columns and the payload (blanked by the retention purge) may.
- Seed (role permissions): Agent -> handle_conversations; Super Admin -> all five.

Reverse removes the triggers, functions and permission grants. Nothing else is changed.
"""

from django.db import migrations

TABLES = (
    "messaging_channel_account",
    "messaging_webhook_event",
    "messaging_contact",
    "messaging_attribution",
    "messaging_conversation",
    "messaging_message_template",
    "messaging_message",
    "messaging_conversation_note",
    "messaging_conversation_event",
    "messaging_conversation_link",
    "messaging_consent_record",
    "messaging_lead_ad_submission",
    "messaging_ad_insight_daily",
    "messaging_ai_suggestion",
    "messaging_automation_delivery",
    "messaging_data_deletion_request",
)
APPEND_ONLY_TABLES = (
    "messaging_conversation_note",
    "messaging_conversation_event",
    "messaging_conversation_link",
    "messaging_consent_record",
    "messaging_ai_suggestion",
)
# Columns of a message that may change after insertion.
MESSAGE_MUTABLE = (
    "delivery_status",
    "delivery_updated_at",
    "error_code",
    "error_title",
    "attempts",
    "media_state",
    "media_mime",
    "media_provider_id",
    "media_size",
    "media_caption",
    "provider_message_id",
)
EVENT_MUTABLE = (
    "payload",
    "status",
    "attempts",
    "next_attempt_at",
    "last_error",
    "processed_at",
    "item_count",
)


def _array(columns) -> str:
    return "ARRAY[" + ", ".join(f"'{c}'" for c in columns) + "]::text[]"


FORBID_DELETE = """
CREATE FUNCTION messaging_forbid_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% rows are never deleted', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END
$$;
"""

APPEND_ONLY = """
CREATE FUNCTION messaging_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% rows are append-only', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END
$$;
"""

MESSAGE_GUARD = f"""
CREATE FUNCTION messaging_message_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - {_array(MESSAGE_MUTABLE)}) IS DISTINCT FROM (to_jsonb(OLD) - {_array(MESSAGE_MUTABLE)}) THEN
    RAISE EXCEPTION 'messages are append-only' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.provider_message_id <> '' AND NEW.provider_message_id IS DISTINCT FROM OLD.provider_message_id THEN
    RAISE EXCEPTION 'a provider message id is written once' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

EVENT_GUARD = f"""
CREATE FUNCTION messaging_webhook_event_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - {_array(EVENT_MUTABLE)}) IS DISTINCT FROM (to_jsonb(OLD) - {_array(EVENT_MUTABLE)}) THEN
    RAISE EXCEPTION 'webhook event identity cannot change' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

FUNCTIONS = (
    "messaging_forbid_delete",
    "messaging_append_only",
    "messaging_message_guard",
    "messaging_webhook_event_guard",
)


def _forward_sql() -> list[str]:
    statements = [FORBID_DELETE, APPEND_ONLY, MESSAGE_GUARD, EVENT_GUARD]
    for table in TABLES:
        statements.append(
            f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION messaging_forbid_delete()"
        )
    for table in APPEND_ONLY_TABLES:
        statements.append(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION messaging_append_only()"
        )
    statements.append(
        "CREATE TRIGGER messaging_message_update_guard BEFORE UPDATE ON messaging_message "
        "FOR EACH ROW EXECUTE FUNCTION messaging_message_guard()"
    )
    statements.append(
        "CREATE TRIGGER messaging_webhook_event_update_guard BEFORE UPDATE ON messaging_webhook_event "
        "FOR EACH ROW EXECUTE FUNCTION messaging_webhook_event_guard()"
    )
    return statements


def _reverse_sql() -> list[str]:
    statements = []
    for table in TABLES:
        for suffix in ("no_delete", "append_only", "update_guard"):
            statements.append(f"DROP TRIGGER IF EXISTS {table}_{suffix} ON {table}")
    statements += [f"DROP FUNCTION IF EXISTS {name}()" for name in FUNCTIONS]
    return statements


ROLE_PERMISSIONS = {
    "agent": ["handle_conversations"],
    "super_admin": [
        "view_all_conversations",
        "handle_conversations",
        "assign_conversations",
        "manage_channels",
        "view_marketing",
    ],
}


def seed(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    app_config = apps.get_app_config("messaging")
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for role, codenames in ROLE_PERMISSIONS.items():
        group = Group.objects.filter(name=role).first()
        if group is None:  # roles are seeded by accounts.0003; never created here
            continue
        for codename in codenames:
            group.permissions.add(
                Permission.objects.get(content_type__app_label="messaging", codename=codename)
            )


def unseed(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    permissions = Permission.objects.filter(content_type__app_label="messaging")
    for group in Group.objects.filter(name__in=ROLE_PERMISSIONS):
        group.permissions.remove(*permissions)


class Migration(migrations.Migration):
    dependencies = [
        ("messaging", "0001_initial"),
        ("accounts", "0003_seed_roles"),
    ]

    operations = [
        migrations.RunSQL(sql=_forward_sql(), reverse_sql=_reverse_sql()),
        migrations.RunPython(seed, unseed),
    ]
