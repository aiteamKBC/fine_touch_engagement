# ruff: noqa: E501, S608
"""Database integrity, document numbers and seed data of native sales (B041 / T029).

- No row of the module is ever deleted (trigger), except lines of a document that is still
  editable (draft quotation, open reservation, confirmed order), which an edit replaces; the edit
  is recorded in the order history and the audit log.
- Orders: identity columns never change; status changes follow the transition table.
- Quotations: identity columns never change; status changes follow the transition table.
- Order events and case activities are append-only.
- Payments: append-only except the verification columns (written once) and the void columns
  (written once). Refunds: identity columns never change; status only moves forward.
- Document numbers: one sequence per document type (gaps are possible, duplicates are not).
- Seed: crm.channel_status_map rows for source `engagement_center` (unified statuses of native
  orders and payments, apps.orders.vocabulary) and the role permissions (owner prompt "Complete
  Business Capability Implementation", 2026-12-27; BD-8/BD-9 defaults): Agent → manage_orders,
  record_payments, manage_cases; Super Admin → every orders permission.

Reverse removes the triggers, functions, sequences, seeded status rows and permission grants.
Nothing else is changed: no website, mirror, crm customer or historical record.
"""

from django.db import migrations

from apps.orders import vocabulary as v


def _transitions_sql(transitions: dict) -> str:
    pairs = [f"('{a}','{b}')" for a, targets in transitions.items() for b in targets]
    return ", ".join(pairs)


FORBID_DELETE = """
CREATE FUNCTION orders_forbid_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% rows are never deleted', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END
$$;
"""

APPEND_ONLY = """
CREATE FUNCTION orders_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% rows are append-only', TG_TABLE_NAME USING ERRCODE = 'check_violation';
END
$$;
"""

LINE_GUARD = """
CREATE FUNCTION orders_line_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  v_editable boolean;
  v_row record;
BEGIN
  IF TG_OP = 'DELETE' THEN v_row := OLD; ELSE v_row := NEW; END IF;
  IF TG_TABLE_NAME = 'orders_order_line' THEN
    SELECT o.status = 'confirmed' INTO v_editable FROM orders_order o WHERE o.id = v_row.order_id;
  ELSIF TG_TABLE_NAME = 'orders_quotation_line' THEN
    SELECT q.status = 'draft' INTO v_editable FROM orders_quotation q WHERE q.id = v_row.quotation_id;
  ELSE
    SELECT r.status IN ('inquiry', 'requested', 'confirmed') INTO v_editable
      FROM orders_reservation r WHERE r.id = v_row.reservation_id;
  END IF;
  IF NOT coalesce(v_editable, false) THEN
    RAISE EXCEPTION 'lines of a % that is no longer editable cannot change', TG_TABLE_NAME
      USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END
$$;
"""

ORDER_GUARD = f"""
CREATE FUNCTION orders_order_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.number IS DISTINCT FROM OLD.number OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
     OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
     OR NEW.request_key IS DISTINCT FROM OLD.request_key OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR (OLD.quotation_id IS NOT NULL AND NEW.quotation_id IS DISTINCT FROM OLD.quotation_id)
     OR (OLD.reservation_id IS NOT NULL AND NEW.reservation_id IS DISTINCT FROM OLD.reservation_id) THEN
    RAISE EXCEPTION 'order identity cannot change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT EXISTS (
       SELECT 1 FROM (VALUES {_transitions_sql(v.ORDER_TRANSITIONS)}) t(a, b)
        WHERE t.a = OLD.status AND t.b = NEW.status) THEN
    RAISE EXCEPTION 'order status cannot change from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status <> 'confirmed' AND (NEW.subtotal IS DISTINCT FROM OLD.subtotal
     OR NEW.discount_total IS DISTINCT FROM OLD.discount_total
     OR NEW.delivery_charge IS DISTINCT FROM OLD.delivery_charge OR NEW.total IS DISTINCT FROM OLD.total) THEN
    RAISE EXCEPTION 'order amounts change only before preparation starts' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

QUOTATION_GUARD = f"""
CREATE FUNCTION orders_quotation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.number IS DISTINCT FROM OLD.number OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
     OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id OR NEW.revision IS DISTINCT FROM OLD.revision
     OR NEW.revises_id IS DISTINCT FROM OLD.revises_id
     OR NEW.request_key IS DISTINCT FROM OLD.request_key OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'quotation identity cannot change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT EXISTS (
       SELECT 1 FROM (VALUES {_transitions_sql(v.QUOTATION_TRANSITIONS)}) t(a, b)
        WHERE t.a = OLD.status AND t.b = NEW.status) THEN
    RAISE EXCEPTION 'quotation status cannot change from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status <> 'draft' AND (NEW.subtotal IS DISTINCT FROM OLD.subtotal
     OR NEW.discount_total IS DISTINCT FROM OLD.discount_total
     OR NEW.delivery_charge IS DISTINCT FROM OLD.delivery_charge OR NEW.total IS DISTINCT FROM OLD.total) THEN
    RAISE EXCEPTION 'a sent quotation is revised, never edited' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

RESERVATION_GUARD = f"""
CREATE FUNCTION orders_reservation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.number IS DISTINCT FROM OLD.number OR NEW.customer_id IS DISTINCT FROM OLD.customer_id
     OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
     OR NEW.request_key IS DISTINCT FROM OLD.request_key OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'reservation identity cannot change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT EXISTS (
       SELECT 1 FROM (VALUES {_transitions_sql(v.RESERVATION_TRANSITIONS)}) t(a, b)
        WHERE t.a = OLD.status AND t.b = NEW.status) THEN
    RAISE EXCEPTION 'reservation status cannot change from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

PAYMENT_GUARD = """
CREATE FUNCTION orders_payment_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.order_id IS DISTINCT FROM OLD.order_id OR NEW.amount IS DISTINCT FROM OLD.amount
     OR NEW.currency IS DISTINCT FROM OLD.currency OR NEW.method IS DISTINCT FROM OLD.method
     OR NEW.received_at IS DISTINCT FROM OLD.received_at OR NEW.reference IS DISTINCT FROM OLD.reference
     OR NEW.note IS DISTINCT FROM OLD.note OR NEW.recorded_by_id IS DISTINCT FROM OLD.recorded_by_id
     OR NEW.recorded_at IS DISTINCT FROM OLD.recorded_at OR NEW.request_key IS DISTINCT FROM OLD.request_key
     OR NEW.replaces_id IS DISTINCT FROM OLD.replaces_id
     OR (OLD.verified_at IS NOT NULL AND (NEW.verified_at IS DISTINCT FROM OLD.verified_at
         OR NEW.verified_by_id IS DISTINCT FROM OLD.verified_by_id
         OR NEW.verification_note IS DISTINCT FROM OLD.verification_note))
     OR (OLD.voided_at IS NOT NULL AND (NEW.voided_at IS DISTINCT FROM OLD.voided_at
         OR NEW.voided_by_id IS DISTINCT FROM OLD.voided_by_id
         OR NEW.void_reason IS DISTINCT FROM OLD.void_reason))
     OR (OLD.voided_at IS NOT NULL AND OLD.verified_at IS NULL AND NEW.verified_at IS NOT NULL) THEN
    RAISE EXCEPTION 'payments are append-only' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

REFUND_GUARD = f"""
CREATE FUNCTION orders_refund_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.order_id IS DISTINCT FROM OLD.order_id OR NEW.amount IS DISTINCT FROM OLD.amount
     OR NEW.currency IS DISTINCT FROM OLD.currency OR NEW.method IS DISTINCT FROM OLD.method
     OR NEW.reason IS DISTINCT FROM OLD.reason OR NEW.requested_by_id IS DISTINCT FROM OLD.requested_by_id
     OR NEW.requested_at IS DISTINCT FROM OLD.requested_at OR NEW.request_key IS DISTINCT FROM OLD.request_key THEN
    RAISE EXCEPTION 'refund identity cannot change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status IS DISTINCT FROM OLD.status AND NOT EXISTS (
       SELECT 1 FROM (VALUES {_transitions_sql(v.REFUND_TRANSITIONS)}) t(a, b)
        WHERE t.a = OLD.status AND t.b = NEW.status) THEN
    RAISE EXCEPTION 'refund status cannot change from % to %', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status IN ('completed', 'cancelled') THEN
    RAISE EXCEPTION 'a completed or cancelled refund is final' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
"""

TABLES = (
    "orders_quotation",
    "orders_quotation_line",
    "orders_reservation",
    "orders_reservation_line",
    "orders_order",
    "orders_order_line",
    "orders_order_event",
    "orders_payment",
    "orders_refund",
    "orders_service_case",
    "orders_case_activity",
)
LINE_TABLES = ("orders_quotation_line", "orders_reservation_line", "orders_order_line")
SEQUENCES = ("orders_quotation_number", "orders_reservation_number", "orders_order_number", "orders_case_number")


def _forward_sql() -> list[str]:
    statements = [FORBID_DELETE, APPEND_ONLY, LINE_GUARD, ORDER_GUARD, QUOTATION_GUARD,
                  RESERVATION_GUARD, PAYMENT_GUARD, REFUND_GUARD]
    for table in TABLES:
        if table in LINE_TABLES:
            statements.append(
                f"CREATE TRIGGER {table}_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION orders_line_guard()"
            )
        else:
            statements.append(
                f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION orders_forbid_delete()"
            )
    for table in ("orders_order_event", "orders_case_activity"):
        statements.append(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION orders_append_only()"
        )
    for table, function in (
        ("orders_order", "orders_order_guard"),
        ("orders_quotation", "orders_quotation_guard"),
        ("orders_reservation", "orders_reservation_guard"),
        ("orders_payment", "orders_payment_guard"),
        ("orders_refund", "orders_refund_guard"),
    ):
        statements.append(
            f"CREATE TRIGGER {table}_update_guard BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )
    statements += [f"CREATE SEQUENCE {name} START 1" for name in SEQUENCES]
    return statements


def _reverse_sql() -> list[str]:
    statements = []
    for table in TABLES:
        for suffix in ("guard", "no_delete", "append_only", "update_guard"):
            statements.append(f"DROP TRIGGER IF EXISTS {table}_{suffix} ON {table}")
    for function in ("orders_forbid_delete", "orders_append_only", "orders_line_guard",
                     "orders_order_guard", "orders_quotation_guard", "orders_reservation_guard",
                     "orders_payment_guard", "orders_refund_guard"):
        statements.append(f"DROP FUNCTION IF EXISTS {function}()")
    statements += [f"DROP SEQUENCE IF EXISTS {name}" for name in SEQUENCES]
    return statements


STATUS_ROWS = (
    [("order", value, unified, confirmed) for value, (unified, confirmed) in v.ORDER_STATUS_MAP.items()]
    + [("payment", value, unified, None) for value, unified in v.PAYMENT_STATUS_MAP.items()]
    + [("payment", f"refund_{value}", unified, None) for value, unified in v.REFUND_STATUS_MAP.items()]
)
STATUS_NOTE = "Native Engagement Center sales (B041, 2026-12-27)"

ROLE_PERMISSIONS = {
    "agent": ["manage_orders", "record_payments", "manage_cases"],
    "super_admin": [
        "view_orders",
        "manage_orders",
        "override_price",
        "apply_discount",
        "cancel_orders",
        "record_payments",
        "verify_payments",
        "manage_refunds",
        "manage_cases",
        "supervise_work",
    ],
}


def seed(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    with schema_editor.connection.cursor() as cursor:
        for domain, value, unified, confirmed in STATUS_ROWS:
            cursor.execute(
                """INSERT INTO crm.channel_status_map
                     (source_system, domain, source_value, unified_value, counts_as_confirmed_sale, note)
                   SELECT %s, %s, %s, %s, %s, %s
                    WHERE NOT EXISTS (SELECT 1 FROM crm.channel_status_map m
                                       WHERE m.source_system = %s AND m.domain = %s AND m.source_value = %s)""",
                [v.SOURCE, domain, value, unified, confirmed, STATUS_NOTE, v.SOURCE, domain, value],
            )

    app_config = apps.get_app_config("orders")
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
                Permission.objects.get(content_type__app_label="orders", codename=codename)
            )


def unseed(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    permissions = Permission.objects.filter(content_type__app_label="orders")
    for group in Group.objects.filter(name__in=ROLE_PERMISSIONS):
        group.permissions.remove(*permissions)
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM crm.channel_status_map WHERE source_system = %s AND note = %s",
            [v.SOURCE, STATUS_NOTE],
        )


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0001_initial"),
        ("accounts", "0003_seed_roles"),
        ("crm", "0008_channel_purchase_lifecycle"),
    ]

    operations = [
        migrations.RunSQL(sql=_forward_sql(), reverse_sql=_reverse_sql()),
        migrations.RunPython(seed, unseed),
    ]
