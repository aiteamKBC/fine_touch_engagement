"""Synchronisation state between the central CRM and the sales channels, PostgreSQL schema `sync`
(B040 / T028 rev. 2026-12-15; design: Engineering/integration/central-crm-synchronization.md).

Inbound (channel → CRM): triggers on each channel database record every INSERT/UPDATE/DELETE
in a durable change-event table there (external installation, separately authorised). The CRM
worker copies new events into `InboundEvent` (idempotent on the channel's event id), fetches the
current source row for each changed key and applies it to the mirror. `Source.cursor_xid` is the
transaction-id horizon already consumed, so a restart resumes exactly where it stopped.
Outbound (CRM → channel): `OutboundCommand` rows written in the same transaction as the CRM
change, delivered through the channel team's API.

Only the synchronisation worker writes these tables (not yet implemented). No personal data:
events carry table names and keys, runs carry counts, conflicts carry hashes.
"""

import uuid

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from apps.channel_sync import vocabulary as v

SCHEMA = "sync"


def sync_table(name: str) -> str:
    return f'{SCHEMA}"."{name}'


class Source(models.Model):
    """Connection state of one sales channel (one row per `crm.source_system` sales channel)."""

    source_system = models.OneToOneField(
        "crm.SourceSystem",
        on_delete=models.PROTECT,
        primary_key=True,
        db_column="code",
        related_name="+",
    )
    enabled = models.BooleanField(db_default=False)
    capture_mode = models.CharField(max_length=20, db_default=v.CAPTURE_TRIGGER_OUTBOX)
    state = models.CharField(max_length=20, db_default=v.STATE_NOT_INSTALLED)
    mirror_schema = models.CharField(max_length=63)
    # Base URL for relative media paths of the channel (Kent WNL: to be supplied, E2).
    media_base_url = models.CharField(max_length=500, db_default="", blank=True)
    # Exclusive lower bound (xid8 as bigint) of the next change window: every channel
    # transaction below it has been consumed. Set from the snapshot's xmin by the initial load.
    cursor_xid = models.BigIntegerField(null=True, blank=True)
    snapshot_xmin = models.BigIntegerField(null=True, blank=True)
    snapshot_started_at = models.DateTimeField(null=True, blank=True)
    snapshot_completed_at = models.DateTimeField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_reconciled_at = models.DateTimeField(null=True, blank=True)
    paused_reason = models.CharField(max_length=200, db_default="", blank=True)
    # Failure detection (hardening 2026-12-16): consecutive failed cycles; at
    # PAUSE_AFTER_FAILURES (or at once for an integrity failure) the channel is paused.
    consecutive_failures = models.SmallIntegerField(db_default=0)
    last_failure_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=60, db_default="", blank=True)
    paused_at = models.DateTimeField(null=True, blank=True)
    # Change-capture and schema verification, repeated before every cycle (counts/names only).
    capture_status = models.CharField(max_length=30, db_default=v.CAPTURE_UNKNOWN)
    capture_verified_at = models.DateTimeField(null=True, blank=True)
    capture_detail = models.JSONField(db_default=models.Value({}, models.JSONField()))
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("source")
        default_permissions = ()
        ordering = ("source_system",)
        constraints = [
            models.CheckConstraint(
                condition=Q(capture_mode__in=v.CAPTURE_MODES), name="sync_source_capture_valid"
            ),
            models.CheckConstraint(
                condition=Q(state__in=v.SOURCE_STATES), name="sync_source_state_valid"
            ),
            models.CheckConstraint(
                condition=Q(mirror_schema__regex=r"^src_[a-z][a-z0-9_]{1,58}$"),
                name="sync_source_schema_format",
            ),
            # Live synchronisation needs a completed snapshot and its horizon.
            models.CheckConstraint(
                condition=~Q(state="live")
                | (Q(cursor_xid__isnull=False) & Q(snapshot_completed_at__isnull=False)),
                name="sync_source_live_has_cursor",
            ),
            models.CheckConstraint(
                condition=Q(capture_status__in=v.CAPTURE_STATUSES),
                name="sync_source_capture_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(consecutive_failures__gte=0), name="sync_source_failures_positive"
            ),
            # A paused channel always says why.
            models.CheckConstraint(
                condition=~Q(state="paused") | ~Q(paused_reason=""),
                name="sync_source_paused_has_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"sync source {self.pk}"


class TableState(models.Model):
    """Per mirrored table: snapshot and reconciliation results (counts and hashes only)."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="tables")
    source_table = models.CharField(max_length=63)
    mirror_table = models.CharField(max_length=63)
    enabled = models.BooleanField(db_default=True)
    rows_source = models.IntegerField(null=True, blank=True)
    rows_mirror = models.IntegerField(null=True, blank=True)
    hash_source = models.CharField(max_length=64, db_default="", blank=True)
    hash_mirror = models.CharField(max_length=64, db_default="", blank=True)
    reconcile_status = models.CharField(max_length=20, db_default="never")
    last_snapshot_at = models.DateTimeField(null=True, blank=True)
    last_reconciled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("table_state")
        default_permissions = ()
        ordering = ("source", "source_table")
        constraints = [
            models.CheckConstraint(
                condition=Q(reconcile_status__in=v.RECONCILE_STATUSES),
                name="sync_table_reconcile_valid",
            ),
            models.UniqueConstraint(fields=["source", "source_table"], name="sync_table_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.source_id}.{self.source_table}"


class Run(models.Model):
    """One worker cycle (snapshot, incremental window, reconciliation or outbound delivery)."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="runs")
    kind = models.CharField(max_length=20)
    status = models.CharField(max_length=20, db_default="running")
    started_at = models.DateTimeField(db_default=Now())
    finished_at = models.DateTimeField(null=True, blank=True)
    window_from_xid = models.BigIntegerField(null=True, blank=True)
    window_to_xid = models.BigIntegerField(null=True, blank=True)
    events_read = models.IntegerField(db_default=0)
    rows_inserted = models.IntegerField(db_default=0)
    rows_updated = models.IntegerField(db_default=0)
    rows_tombstoned = models.IntegerField(db_default=0)
    rows_unchanged = models.IntegerField(db_default=0)
    conflicts = models.IntegerField(db_default=0)
    error_code = models.CharField(max_length=60, db_default="", blank=True)
    worker_reference = models.CharField(max_length=100, db_default="", blank=True)
    # Per-table evidence: {table: {read, inserted, updated, unchanged, tombstoned,
    # discrepancies}} (hardening 2026-12-16). Counts only.
    table_counts = models.JSONField(db_default=models.Value({}, models.JSONField()))
    # Differences found by a full comparison before repairing them (see Discrepancy).
    discrepancies = models.IntegerField(db_default=0)
    # Latency of an incremental window: channel commit (event captured_at) → applied in the
    # CRM, in milliseconds. Both clocks are database server clocks.
    latency_p50_ms = models.IntegerField(null=True, blank=True)
    latency_p95_ms = models.IntegerField(null=True, blank=True)
    latency_max_ms = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = sync_table("run")
        default_permissions = ()
        ordering = ("-started_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=v.RUN_KINDS), name="sync_run_kind_valid"),
            models.CheckConstraint(
                condition=Q(status__in=v.RUN_STATUSES), name="sync_run_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status="running") & Q(finished_at__isnull=True))
                | (~Q(status="running") & Q(finished_at__isnull=False)),
                name="sync_run_finish_consistent",
            ),
            models.CheckConstraint(
                condition=Q(window_from_xid__isnull=True)
                | Q(window_to_xid__isnull=True)
                | Q(window_to_xid__gte=models.F("window_from_xid")),
                name="sync_run_window_order",
            ),
        ]
        indexes = [models.Index(fields=["source", "started_at"], name="sync_run_src_started_idx")]

    def __str__(self) -> str:
        return f"{self.kind} run {self.pk}"


class InboundEvent(models.Model):
    """A change event received from a channel's change-event table. Unique per (source, channel
    event id): receiving the same event twice is a no-op (idempotency). Applying an event means
    fetching the *current* source row for (`source_table`, `row_pk`), so events of one row may be
    applied in any order and repeatedly without changing the result."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="events")
    source_event_id = models.BigIntegerField()
    source_xid = models.BigIntegerField()
    source_table = models.CharField(max_length=63)
    operation = models.CharField(max_length=10)
    row_pk = models.CharField(max_length=200)
    # `crm:<outbound command UUID>` when the channel change came from a CRM command.
    origin = models.CharField(max_length=60, db_default="", blank=True)
    captured_at = models.DateTimeField()
    received_at = models.DateTimeField(db_default=Now())
    status = models.CharField(max_length=10, db_default=v.EVENT_PENDING)
    attempts = models.SmallIntegerField(db_default=0)
    applied_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=60, db_default="", blank=True)
    run = models.ForeignKey(
        Run, on_delete=models.PROTECT, null=True, blank=True, related_name="events"
    )

    class Meta:
        db_table = sync_table("inbound_event")
        default_permissions = ()
        ordering = ("source", "source_event_id")
        constraints = [
            models.CheckConstraint(
                condition=Q(operation__in=v.OPERATIONS), name="sync_event_operation_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.EVENT_STATUSES), name="sync_event_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(attempts__gte=0), name="sync_event_attempts_positive"
            ),
            # Event ids restart after a change-log reinstall; transaction ids do not (Y-04).
            models.UniqueConstraint(
                fields=["source", "source_event_id", "source_xid"], name="sync_event_unique_xid"
            ),
        ]
        indexes = [
            # Work queue: pending and failed events (recovery after downtime).
            models.Index(
                fields=["source", "status", "source_event_id"],
                condition=Q(status__in=v.EVENT_OPEN_STATUSES),
                name="sync_event_open_idx",
            ),
            models.Index(fields=["source", "source_table", "row_pk"], name="sync_event_row_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.source_id} event {self.source_event_id}"


class Conflict(models.Model):
    """A field where the channel and the CRM disagree under the ownership rules (D2). Hashes
    only; the values stay in the mirror and in the CRM record."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="conflicts")
    entity = models.CharField(max_length=40)
    source_pk = models.CharField(max_length=200)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    field_name = models.CharField(max_length=63)
    rule = models.CharField(max_length=60)
    crm_value_hash = models.CharField(max_length=64, db_default="", blank=True)
    source_value_hash = models.CharField(max_length=64, db_default="", blank=True)
    status = models.CharField(max_length=20, db_default=v.CONFLICT_OPEN)
    resolution = models.CharField(max_length=60, db_default="", blank=True)
    resolved_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    inbound_event = models.ForeignKey(
        InboundEvent, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    detected_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("conflict")
        default_permissions = ()
        ordering = ("detected_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=v.CONFLICT_STATUSES), name="sync_conflict_status_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.CONFLICT_OPEN) & Q(resolved_at__isnull=True))
                | (~Q(status=v.CONFLICT_OPEN) & Q(resolved_at__isnull=False)),
                name="sync_conflict_resolution_consistent",
            ),
            # Detection is repeated every cycle: one open conflict per observed channel value.
            models.UniqueConstraint(
                fields=["source", "entity", "source_pk", "field_name", "source_value_hash"],
                condition=Q(status=v.CONFLICT_OPEN),
                name="sync_conflict_one_open",
            ),
        ]
        indexes = [
            models.Index(
                fields=["source", "detected_at"],
                condition=Q(status=v.CONFLICT_OPEN),
                name="sync_conflict_open_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"conflict {self.pk}"


class OutboundCommand(models.Model):
    """A CRM change to deliver to a channel (transactional outbox). `id` is the idempotency key
    sent to the channel API and echoed back in the channel's change events (`origin`), which is
    how the worker recognises its own changes and never re-sends them (loop prevention)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    target = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="commands")
    operation = models.CharField(max_length=30)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    payload = models.JSONField(db_default=models.Value({}, models.JSONField()))
    # Mirror row hash the command was based on (optimistic concurrency against the channel).
    base_row_hash = models.CharField(max_length=64, db_default="", blank=True)
    status = models.CharField(max_length=20, db_default=v.OUTBOUND_PENDING)
    attempts = models.SmallIntegerField(db_default=0)
    next_attempt_at = models.DateTimeField(db_default=Now())
    last_error_code = models.CharField(max_length=60, db_default="", blank=True)
    response_reference = models.CharField(max_length=200, db_default="", blank=True)
    created_by_reference = models.CharField(max_length=200, db_default="", blank=True)
    created_at = models.DateTimeField(db_default=Now())
    sent_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("outbound_command")
        default_permissions = ()
        ordering = ("created_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(operation__in=v.OUTBOUND_OPERATIONS),
                name="sync_outbound_operation_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=v.OUTBOUND_STATUSES), name="sync_outbound_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(confirmed_at__isnull=True) | Q(status="confirmed"),
                name="sync_outbound_confirmed_consistent",
            ),
        ]
        indexes = [
            models.Index(
                fields=["target", "next_attempt_at"],
                condition=Q(status__in=(v.OUTBOUND_PENDING, "failed")),
                name="sync_outbound_due_idx",
            ),
            models.Index(fields=["customer", "created_at"], name="sync_outbound_cust_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.operation} → {self.target_id} ({self.pk})"


class Discrepancy(models.Model):
    """A difference between a channel row and its mirror found by a full comparison, recorded
    *before* the comparison repairs it (hardening 2026-12-16): repairs are never silent. Field
    names only, never values."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="discrepancies")
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="+")
    mirror_table = models.CharField(max_length=63)
    row_pk = models.CharField(max_length=200)
    kind = models.CharField(max_length=30)
    cause = models.CharField(max_length=20)
    field_names = models.JSONField(db_default=models.Value([], models.JSONField()))
    detected_at = models.DateTimeField(db_default=Now())
    # Set in the same transaction when the comparison applied the source state.
    repaired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = sync_table("discrepancy")
        default_permissions = ()
        ordering = ("-detected_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=v.DISCREPANCY_KINDS), name="sync_discrepancy_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(cause__in=v.DISCREPANCY_CAUSES), name="sync_discrepancy_cause_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["source", "detected_at"], name="sync_discrepancy_src_idx"),
            models.Index(fields=["run"], name="sync_discrepancy_run_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.source_id}.{self.mirror_table}"


class ValueHistory(models.Model):
    """Previous and new values of the financially relevant columns of a mirrored order, order
    line or payment, written whenever synchronisation changes them (auditable value history,
    hardening 2026-12-16). Amounts, statuses, currencies and their timestamps only; no contact
    data. Append-only."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="+")
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="+")
    mirror_table = models.CharField(max_length=63)
    row_pk = models.CharField(max_length=200)
    change = models.CharField(max_length=10)
    previous_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)
    # Channel transaction id of the change (incremental windows); NULL for a full comparison.
    source_xid = models.BigIntegerField(null=True, blank=True)
    recorded_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("value_history")
        default_permissions = ()
        ordering = ("-recorded_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(change__in=v.HISTORY_CHANGES), name="sync_history_change_valid"
            ),
        ]
        indexes = [
            models.Index(
                fields=["source", "mirror_table", "row_pk", "recorded_at"],
                name="sync_history_row_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.change} {self.source_id}.{self.mirror_table}"


class IdentityBaseline(models.Model):
    """Keyed hashes of the identity fields (name, phone, e-mail) of a channel identity as last
    observed for its active CRM link. A later difference means the channel changed the identity
    after it was linked: recorded as `sync.conflict` for staff, never applied automatically
    (C1, hardening 2026-12-16). Keyed hashes (HMAC) only, never values."""

    id = models.BigAutoField(primary_key=True)
    source = models.ForeignKey(Source, on_delete=models.PROTECT, related_name="+")
    reference_type = models.CharField(max_length=40)
    external_id = models.CharField(max_length=200)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    name_hash = models.CharField(max_length=64, db_default="", blank=True)
    phone_hash = models.CharField(max_length=64, db_default="", blank=True)
    email_hash = models.CharField(max_length=64, db_default="", blank=True)
    observed_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = sync_table("identity_baseline")
        default_permissions = ()
        ordering = ("source", "reference_type", "external_id")
        constraints = [
            models.UniqueConstraint(
                fields=["source", "reference_type", "external_id"],
                name="sync_baseline_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"baseline {self.source_id}:{self.reference_type}:{self.external_id}"
