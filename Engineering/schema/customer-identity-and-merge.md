# Customer identity, merge and interactions (B042 / T030)

Status: 🟡 **prepared 2026-12-28, not applied** (revised the same day by the owner's final B042 corrections: merge reversal, historical settlement, UAT cleanup). Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge" ([B042](../../BRDs/B042-customer-identity-lifecycle-reconciliation-and-merge.md), [T030](../../TDR/T030-customer-identity-lifecycle-and-merge-architecture.md)). The SQL has not been executed anywhere (no isolated database). Applying it needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

| # | Migration | Content | Depends on |
|---|---|---|---|
| 1 | `crm.0010_customer_merge_and_purchase_evidence` | Kind `communication` and five seeded platforms; review reference type `platform_identity`; table `crm.customer_merge` with its append-only trigger; function `crm.merge_customers`; table `crm.customer_merge_reversal` (append-only) and function `crm.unmerge_customers`; `crm.tg_lifecycle_guard` allows only the verified merge-reversal stage return; `crm.record_channel_purchase` accepts `historical_import:` evidence (reason `historical_purchase`); contract **2.6.0** | `crm.0009` (native sales) |
| 1a | `crm.0012_platform_display_names` (owner decision "Platform naming" and approval, 2027-01-01; **applied to the central CRM database on 2027-01-01**) | Data only: `crm.source_system.name_ar` of `whatsapp`, `facebook` and `instagram` becomes `WhatsApp`, `Facebook`, `Instagram` (English in both languages), only where the original seeded label is still present. Codes, kinds, order, activity, `name_en`, relationships, permissions and the API unchanged. Reverse restores the seeded Arabic labels where this migration's value is still present. Tested forward, backward and re-applied on the isolated preview database | `crm.0011` |
| 2 | `business.0008_merge_and_interactions` | Table `business_customer_interaction` with its guard trigger; permission `business.merge_customers` granted to the Super Admin role only | `business.0007`, `crm.0010` |
| 3 | `business.0009_uat_cleanup_and_historical_settlement` | Tables `business_uat_cleanup` and `business_historical_settlement` with append-only guards; permission `business.uat_cleanup` granted to the Super Admin role only | `business.0008` |
| 4 | `unified.0006_merged_customer_read_through` | `unified.sale` and `unified.customer_360` map `customer_id` to the surviving customer; `is_test` of `unified.sale`, `unified.payment` and `unified.quote_request` means an active UAT cleanup row | `unified.0005`, `crm.0010`, `business.0009` |

Apply after the six native-sales migrations, in the order above. All four are additive. No historical, financial, website, mirror or synchronisation row is changed. The only modified existing objects are two CHECK constraints in `crm`, two function bodies (`crm.record_channel_purchase`, `crm.tg_lifecycle_guard`), `crm.contract_version()` and four view definitions.

## 1. `crm.customer_merge` (append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `source_customer_id` | uuid, FK `crm.customer` (PROTECT), index `crm_merge_source_idx` | The merged customer (a restored customer can be merged again later) |
| `target_customer_id` | uuid, FK `crm.customer` (PROTECT), indexed | The surviving customer |
| `reason` | text | Required (10–500 characters, checked by the function); CHECK not blank |
| `source_snapshot`, `target_snapshot` | jsonb | ID, type, status, stage, version, source system, contact and address counts, external references (system, type, identifier). No contact values |
| `moved` | jsonb | `contact_points`, `contact_points_already_on_survivor`, `addresses`, `external_references`, `earlier_merges_repointed`, `lifecycle_from`, `lifecycle_to`, and for the reversal `contact_pairs` (`from`, `to`, `primary`), `address_pairs` (`from`, `to`, `default`), `reference_pairs` and `repointed_ids` |
| `related` | jsonb | Relationship counts of both customers at merge time (see the preview) |
| `db_role`, `actor_reference`, `request_id` | text | Who and which request |
| `merged_at` | timestamptz | Default now() |

Constraints: `crm_merge_distinct_customers` (source ≠ target) and `crm_merge_reason_present`. Trigger `customer_merge_append_only` (BEFORE UPDATE OR DELETE → `crm.tg_forbid('merge_history_is_append_only')`).

## 2. `crm.merge_customers(p_source_id, p_target_id, p_source_version, p_target_version, p_reason, p_related, p_actor_reference, p_request_id) → uuid`
SECURITY DEFINER, `search_path` pinned, Engagement Center only (`crm._require_engagement_center`), `REVOKE ALL FROM PUBLIC`.
1. Validation: required values, `same_customer`, reason (`_clean_text`, ≤ 500, ≥ 10), `p_related` a JSON object.
2. Locks both customers in identifier order. `_lock_customer` refuses merged or inactive customers. Versions are checked (`CRM04 version_conflict`).
3. Contact points: locks the phone, retires the source contact (`removed`), inserts it on the target unless an active contact with the same kind and value exists. The copy is primary only when the target has no primary contact of that kind.
4. Addresses: retired on the source and copied (default only when the target has none).
5. External references: identity locked, `unlinked` on the source, new active link on the target.
6. Lifecycle forward only, to the later stage (`customer_merge`, evidence `merge:<source>`). Source status `merged`, `merged_into_id` = target. Customers previously merged into the source are re-pointed to the target.
7. Inserts the merge record and returns its ID.

The function contains no DELETE and no `customer_id` update. Historical sales, native orders, payments, refunds, quotations, reservations, service cases, notes, opportunities, call outcomes and interactions keep their original customer.

## 2b. Merge reversal
**`crm.customer_merge_reversal`** (append-only, trigger `customer_merge_reversal_append_only`): `id`, `merge_id` (one-to-one FK `crm.customer_merge`), `reason` (CHECK `crm_unmerge_reason_present`), `restored` (jsonb counts), `db_role`, `actor_reference`, `request_id`, `reversed_at`.

**`crm.unmerge_customers(p_merge_id, p_source_version, p_target_version, p_reason, p_actor_reference, p_request_id) → uuid`** (SECURITY DEFINER, Engagement Center only):
1. Refuses `merge_not_found`, `merge_already_reversed`, `merge_not_current` (source no longer merged into this target), `target_not_active`, `version_conflict`, a reason under 10 characters, and `contact_in_use` (a phone of the source is held by another active customer).
2. Sets the source `active` (clears `merged_into_id`).
3. For every recorded pair, retires the still-active copy on the target and inserts a fresh row on the source (contacts with their primary flag, addresses with their default flag, external references). Copies removed since the merge are not recreated.
4. Re-points back the customers the merge had re-pointed (`repointed_ids`).
5. Returns the target's stage to `lifecycle_from` only when the target's latest `crm.lifecycle_transition` is this merge's change (reason `merge_reversal`); `tg_lifecycle_guard` allows exactly that downgrade.
6. Inserts the reversal record. No DELETE, no `customer_id` update; the merge record is unchanged.

## 3. `business_customer_interaction` (append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `customer_id` | uuid, nullable, FK `crm.customer` | Null for a person known only by a platform identity |
| `channel` | varchar | phone, whatsapp, facebook_messenger, facebook_comment, instagram, website_chat, email, sms, in_person, other |
| `direction` | varchar | inbound, outbound |
| `platform_system`, `platform_identity` | varchar | Both or neither; the platform is a `communication` source system |
| `occurred_at` | timestamptz | |
| `summary` | text | ≤ 1,000 characters |
| `source_reference` | varchar | Unique per channel when not empty (idempotency) |
| `recorded_by_id` | FK user, nullable | |
| `created_at` | timestamptz | |

Constraints: valid channel and direction, platform pair, identifiable (a customer or a platform identity), unique (channel, source reference). Indexes: (customer, occurred_at) and (platform system, platform identity). Trigger `business_customer_interaction_guard`: no DELETE; the only allowed UPDATE sets `customer_id` from NULL to a value.

## 4. Read-through views (`unified.0006`)
`unified.sale` and `unified.customer_360` become `SELECT … coalesce(mc.merged_into_id, x.customer_id) AS customer_id … FROM (<0005 definition>) x LEFT JOIN crm.customer mc ON mc.id = x.customer_id AND mc.status = 'merged'`. Column names, order and types are unchanged, so dependent views and the finance module are unaffected.

## 4b. `business_historical_settlement` (business.0009, append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `batch_id` | uuid, indexed | One apply run |
| `sale_id` | uuid | `sales_history.sale.id` (checked by the service) |
| `sale_key` | varchar | `historical_import:<id>` (CHECK historical only) |
| `original_payment_status` | varchar | `not_paid` or `unknown` (CHECK): the imported status, kept unchanged on the sale |
| `amount` | numeric | CHECK > 0; the sale's net amount |
| `currency` | varchar(3) | As imported (none recorded today) |
| `approval_reference`, `reason` | varchar | Owner approval reference and reason, both required (CHECK) |
| `settled_by_id`, `settled_at` | FK user, timestamptz | |
| `voided_at`, `voided_by_id`, `void_reason` | | Voided time and user set together (CHECK) |

Partial unique `business_hset_one_active` (sale_id) WHERE `voided_at IS NULL`. Guard trigger: no DELETE; the only allowed UPDATE voids an active row. The finance module treats an eligible sale with an active row as confirmed and collected under basis `historical_settlement` (T030 §5.6). No payment, receipt or verification row is created.

## 4c. `business_uat_cleanup` (business.0009, append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `batch_id` | uuid, indexed | One cleanup |
| `record_kind` | varchar | `sale`, `quote_request`, `customer` (CHECK) |
| `record_key` | varchar | Sale key, quote key or customer ID; never `historical_import:` (CHECK `business_uat_not_historical`) |
| `reason` | varchar | 10–500 characters |
| `impact` | jsonb | Preview impact at cleanup time |
| `cleaned_by_id`, `cleaned_at` | FK user, timestamptz | |
| `restored_at`, `restored_by_id`, `restore_reason` | | Restored time and user set together (CHECK) |

Partial unique `business_uat_one_active` (record_kind, record_key) WHERE `restored_at IS NULL`. Guard trigger: no DELETE; the only allowed UPDATE restores an active row. `unified.0006` sets `is_test` from an active row (sale by sale key, payment by its sale key, quotation request by quote key).

## 5. Rollback
- `unified.0006` restores the 0005 view definitions (and the 0001 `unified.quote_request`).
- `business.0009` drops the guards and both tables and leaves the permission row; only before any settlement or cleanup was applied.
- `business.0008` drops the guard and the table (interactions would be lost) and leaves the permission row.
- `crm.0010` drops the function, the trigger and the table, removes the seeded platforms and restores the 0009 checks and function. **Only before any merge has been made**: a schema rollback does not undo merges. An incorrect merge is recovered with `crm.unmerge_customers` (preview, reason, audited), not by a database restore.

## 6. Verification
- Offline: `apps/business/tests/test_identity_lifecycle_merge_offline.py` and `test_b042_final_corrections_offline.py` (SQL content, guards, read-through, reversal, settlement, cleanup, permissions); `makemigrations --check` reports no change.
- Database: `apps/business/tests/test_identity_lifecycle_merge_db.py` (tag `cloud`) — **BLOCKED**, no isolated test database.
