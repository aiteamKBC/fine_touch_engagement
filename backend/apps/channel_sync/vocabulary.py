"""Synchronisation vocabularies (B040 / T028 rev. 2026-12-15, D4/D5: trigger-captured change
events with near-real-time workers and periodic reconciliation; design:
Engineering/integration/central-crm-synchronization.md)."""

# How a channel's changes are captured. `trigger_outbox`: database triggers on the channel write
# change events to a durable table in the same transaction (primary mechanism, D4).
# `snapshot_only`: full comparison only (fallback while triggers are not installed).
CAPTURE_TRIGGER_OUTBOX = "trigger_outbox"
CAPTURE_SNAPSHOT_ONLY = "snapshot_only"
CAPTURE_MODES = (CAPTURE_TRIGGER_OUTBOX, CAPTURE_SNAPSHOT_ONLY)

# Lifecycle of a channel connection. Nothing runs until the owner authorises the external
# installation and the initial load: both channels start `not_installed` and disabled.
STATE_NOT_INSTALLED = "not_installed"
SOURCE_STATES = (
    STATE_NOT_INSTALLED,
    "snapshot_pending",
    "snapshot_running",
    "live",
    "paused",
    "failed",
)

# Change events received from a channel (copied from its change-event table).
OPERATIONS = ("insert", "update", "delete", "truncate")
EVENT_PENDING = "pending"
EVENT_STATUSES = (EVENT_PENDING, "applied", "skipped", "failed")
EVENT_OPEN_STATUSES = (EVENT_PENDING, "failed")

RUN_KINDS = ("snapshot", "incremental", "reconcile", "outbound")
RUN_STATUSES = ("running", "succeeded", "failed", "partial")
RECONCILE_STATUSES = ("never", "matched", "drift", "failed")

CONFLICT_OPEN = "open"
CONFLICT_STATUSES = (CONFLICT_OPEN, "resolved", "dismissed")

# CRM → channel commands (selective two-way, D2). Written in the same CRM transaction as the
# change that causes them (transactional outbox); delivered by the worker through the channel
# team's API, never by writing to the channel database.
OUTBOUND_OPERATIONS = ("customer.create", "customer.update", "customer.invite")
OUTBOUND_PENDING = "pending"
OUTBOUND_STATUSES = (OUTBOUND_PENDING, "sending", "sent", "confirmed", "failed", "cancelled")

# Origin tag a channel writes when the change came from a CRM command (loop prevention):
# `crm:<outbound command UUID>`.
ORIGIN_CRM_PREFIX = "crm:"

# --- Hardening (owner prompt "Synchronization and Data Quality Hardening", 2026-12-16) -------
# Result of verifying a channel's change capture and schema before every cycle.
CAPTURE_UNKNOWN = "unknown"
CAPTURE_VERIFIED = "verified"
CAPTURE_STATUSES = (
    CAPTURE_UNKNOWN,
    CAPTURE_VERIFIED,
    "not_installed",  # no change log: snapshot/reconcile only, never live
    "triggers_missing",  # a mirrored table lacks an enabled capture trigger: changes could be lost
    "schema_incompatible",  # an allow-listed column is missing or has an incompatible type
)
# A channel stops after this many consecutive failed cycles (state `paused`); it resumes only by
# an explicit `channel_sync resume` after the cause is fixed. Integrity failures pause at once.
PAUSE_AFTER_FAILURES = 5
IMMEDIATE_PAUSE_ERRORS = (
    "capture_triggers_missing",
    "capture_schema_incompatible",
    "channel_capture_not_installed",
    "mass_tombstone_refused",
    "channel_owner_credentials_refused",
)

# Differences a full comparison found between a channel and its mirror *before* repairing them.
DISCREPANCY_KINDS = (
    "missing_in_mirror",  # row at the source, absent from the mirror
    "extra_in_mirror",  # live mirror row absent at the source
    "changed",  # same key, different allow-listed values
    "removed_but_present",  # tombstoned in the mirror, present at the source
)
# Why the difference existed: `unexplained` on a live channel means captured changes were lost
# (alert); `catch_up` = changes made while the channel was not live (expected once);
# `retention_gap` = the channel purged events before the CRM read them.
DISCREPANCY_CAUSES = ("unexplained", "catch_up", "retention_gap")

# Value history of financially relevant mirror rows (orders, order lines, payments).
HISTORY_CHANGES = ("insert", "update", "delete")

# Conflict rules recorded by identity change detection (values are never stored, only hashes).
CONFLICT_RULES = (
    "channel_name_changed",
    "channel_phone_changed",
    "channel_phone_on_other_customer",
    "channel_email_changed",
    "channel_email_on_other_customer",
    "source_record_deleted",
)
