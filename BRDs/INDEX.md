# BRD Index — Business and Product Requirements

Master index of Business Requirement Documents. IDs are permanent and never reused, even when a BRD is rejected or superseded.

**Statuses:** Draft · Open · Blocked · Approved · Implemented · Rejected · Superseded
**Priority:** P1 = blocks foundation or the next phase · P2 = blocks the auth/security/hosting phase · P3 = blocks the telephony/recording/AI phases · P4 = later.

Last index update: 2026-12-15

| ID | Title | Status | Priority | Dependencies | Related BRDs | Related TDRs | Last update | Document |
|---|---|---|---|---|---|---|---|---|
| B001 | Product vision and long-term capability catalogue | Approved | P1 | — | B008 | T001, T002 | 2026-12-12 | [B001](./B001-product-vision-and-long-term-capability-catalogue.md) |
| B002 | Initial roles: Super Admin and Agent; Supervisor as a future role | Approved | P1 | — | B011, B030 | T004, T005 | 2026-12-12 | [B002](./B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md) |
| B003 | Initial scale: three agents and one Super Admin, with future scalability | Approved | P1 | — | B019 | T002, T016 | 2026-12-12 | [B003](./B003-initial-scale-three-agents-and-one-super-admin-with-future-s.md) |
| B004 | Office-based and remote working | Approved | P1 | B018 | B014 | T011, T014 | 2026-12-12 | [B004](./B004-office-based-and-remote-working.md) |
| B005 | Browser-based calling without physical desk phones | Approved | P1 | B018 | B019, B020, B021 | T011 | 2026-12-12 | [B005](./B005-browser-based-calling-without-physical-desk-phones.md) |
| B006 | Arabic and English user interface with RTL support | Approved | P1 | — | B009 | T017 | 2026-12-12 | [B006](./B006-arabic-and-english-user-interface-with-rtl-support.md) |
| B007 | Independence from LMS V2 and KBC assets | Approved | P1 | — | — | T001, T006, T016 | 2026-12-12 | [B007](./B007-independence-from-lms-v2-and-kbc-assets.md) |
| B008 | Delivery phasing and Phase 2 MVP scope | Approved | P1 | B001 | B011, B018 | T002, T021 | 2026-12-12 | [B008](./B008-delivery-phasing-and-phase-2-mvp-scope.md) |
| B009 | Default UI language, locale and numeral style | Approved | P1 | B006 | — | T017 | 2026-12-12 | [B009](./B009-default-ui-language-locale-and-numeral-style.md) |
| B010 | Business time zone, working hours and holiday calendar | Implemented | P1 | — | B020, B023 | T006 | 2026-12-12 | [B010](./B010-business-time-zone-working-hours-and-holiday-calendar.md) |
| B011 | User account provisioning and onboarding | Implemented | P1 | B002 | B012, B013 | T004, T005 | 2026-12-12 | [B011](./B011-user-account-provisioning-and-onboarding.md) |
| B012 | Password reset and outbound email channel | Implemented | P2 | B011 | B032 | T004 | 2026-12-12 | [B012](./B012-password-reset-and-outbound-email-channel.md) |
| B013 | Session and login policy | Implemented | P2 | B011 | B014 | T004, T014 | 2026-12-12 | [B013](./B013-session-and-login-policy.md) |
| B014 | Remote access restrictions | Approved | P2 | B004, B016 | B013 | T014, T016 | 2026-12-12 | [B014](./B014-remote-access-restrictions.md) |
| B015 | Audit log scope, retention and access | Implemented | P2 | B002 | B025 | T006, T014 | 2026-12-12 | [B015](./B015-audit-log-scope-retention-and-access.md) |
| B016 | Hosting location, data residency and regulatory compliance | Open (blocks recording storage location and AI processing, T026) | P2 | — | B017, B024, B025, B026 | T012, T013, T016, T026 | 2026-12-14 | [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md) |
| B017 | Infrastructure budget and paid-service approval | Open | P2 | — | B016, B018, B026, B028 | T016 | 2026-12-12 | [B017](./B017-infrastructure-budget-and-paid-service-approval.md) |
| B018 | Telephony carrier and connectivity model (Orange) | Blocked | P2 | B016 | B004, B005, B019, B021 | T011 | 2026-12-12 | [B018](./B018-telephony-carrier-and-connectivity-model-orange.md) |
| B019 | Phone numbers, lines and concurrent-call capacity | Blocked (interim capacity default 3 simultaneous calls set by the owner 2026-12-14, configurable) | P3 | B018 | B003 | T011, T025 | 2026-12-14 | [B019](./B019-phone-numbers-lines-and-concurrent-call-capacity.md) |
| B020 | Inbound routing, queues and IVR design | Open (interim FIFO queue with longest-idle routing set by the owner 2026-12-14; IVR undecided) | P3 | B018, B010 | B022, B023 | T011, T025 | 2026-12-14 | [B020](./B020-inbound-routing-queues-and-ivr-design.md) |
| B021 | Outbound dialing modes and compliance | Open (interim preview dialling only set by the owner 2026-12-14; no bulk, predictive or campaign dialling) | P3 | B018 | B005 | T011, T025 | 2026-12-14 | [B021](./B021-outbound-dialing-modes-and-compliance.md) |
| B022 | Agent presence states and after-call work | Open (interim states plus 60 s after-call work set by the owner 2026-12-14) | P3 | — | B020 | T009, T021, T025 | 2026-12-14 | [B022](./B022-agent-presence-states-and-after-call-work.md) |
| B023 | Missed-call and callback policy | Open (interim missed-call history and automatic callbacks set by the owner 2026-12-14) | P3 | B020 | B029 | T010, T025 | 2026-12-14 | [B023](./B023-missed-call-and-callback-policy.md) |
| B024 | Call recording coverage and consent | Open (recording foundation built switched off, T026) | P2 | B016, B018 | B025, B026 | T012, T026 | 2026-12-14 | [B024](./B024-call-recording-coverage-and-consent.md) |
| B025 | Data retention and deletion periods | Open (no retention period applied to calls, recordings or evaluations yet) | P3 | B016 | B015, B024 | T006, T012, T026 | 2026-12-14 | [B025](./B025-data-retention-and-deletion-periods.md) |
| B026 | AI transcription, summaries and QA: processing location and consent | Open (processing jobs and QA scorecard built; no engine approved, scorecard v1 proposed, T026) | P3 | B016, B024 | B017 | T013, T026 | 2026-12-14 | [B026](./B026-ai-transcription-summaries-and-qa-processing-location-and-co.md) |
| B027 | Customer master data and CRM/order-system integration | Open (customer and sales ownership decided in B038; order-system integration open) | P3 | — | B029, B031, B035 | T002, T022, T025 | 2026-12-14 | [B027](./B027-customer-master-data-and-crm-order-system-integration.md) |
| B028 | WhatsApp channel scope and provider | Open | P4 | B017 | B029 | T002 | 2026-12-12 | [B028](./B028-whatsapp-channel-scope-and-provider.md) |
| B029 | Automated follow-ups and workflow engine (n8n) | Open | P4 | B027 | B023, B028, B032 | T010 | 2026-12-12 | [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md) |
| B030 | Supervisor role timing and permissions | Open | P4 | B002 | B015, B024 | T005 | 2026-12-12 | [B030](./B030-supervisor-role-timing-and-permissions.md) |
| B031 | Reporting KPIs and export requirements | Open | P4 | B022 | B027 | T008 | 2026-12-12 | [B031](./B031-reporting-kpis-and-export-requirements.md) |
| B032 | Notification channels | Open | P4 | B012 | B023, B028, B029 | T009, T010 | 2026-12-12 | [B032](./B032-notification-channels.md) |
| B033 | Business working hours and holiday calendar | Open | P3 | B010 | B020, B023 | T006 | 2026-12-12 | [B033](./B033-business-working-hours-and-holiday-calendar.md) |
| B034 | Cloud-first infrastructure and collaboration model | Approved | P1 | B007 | B003, B014, B016, B017, B024, B026 | T001, T006, T009, T010, T014, T015, T016, T018, T019 | 2026-12-12 | [B034](./B034-cloud-first-infrastructure-and-collaboration-model.md) |
| B035 | Shared customer master (CRM) for the Engagement Center and the e-commerce website | Approved, **revised by B038** (e-commerce is the customer master; the `crm` schema is kept as the interim local directory and no longer offered to the website) | P1 | B034, B007 | B015, B016, B025, B027, B028, B029, B031, B036 | T022, T023, T002, T003, T006, T020, T025 | 2026-12-14 | [B035](./B035-shared-customer-master-crm-for-engagement-center-and-e-commerce.md) |
| B036 | Guest-checkout customer identity, customer lifecycle and lead capture | Approved, **revised by B038** (lead capture goes through the customer-directory boundary, T025; website role on hold) | P1 | B035, B034 | B015, B016, B022, B025, B027, B028, B029, B031 | T023, T022, T021, T020, T003, T025 | 2026-12-14 | [B036](./B036-guest-checkout-identity-customer-lifecycle-and-lead-capture.md) |
| B037 | Historical customer and sales records: database and migration | **Superseded** by B038 (2026-12-14); its scope was reinstated by **B039** (2026-12-15), which governs the executed import | P1 | B035, B036, B034 | B015, B016, B025, B027, B031 | T024, T022, T023, T020 | 2026-12-14 | [B037](./B037-historical-customer-and-sales-records-migration.md) |

## Summary
- Approved: 14
- Blocked: 2
- Implemented: 5
- Open: 16
- Draft: 1
| B038 | E-commerce platform as the customer and sales system of record | Approved (2026-12-14); **partially superseded by B039** (2026-12-15) for historical customers and sales; directory boundary implemented (T025), e-commerce adapter awaits the e-commerce integration contract | P1 | B035, B036 | B027, B037, B031, B039 | T025, T022, T023, T024, T027 | 2026-12-15 | [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md) |
| B039 | Central CRM database and historical customer and sales import | Approved (2026-12-15); historical import implemented, executed and verified — Phase 1 complete (T027); target direction (unified data model, selective two-way synchronisation) recorded, details decided in Phase 2 | P1 | B035, B036, B034 | B015, B016, B025, B027, B031, B038 | T027, T024, T022, T023 | 2026-12-15 | [B039](./B039-central-crm-database-and-historical-customer-and-sales-import.md) |
| B040 | Unified multi-channel central CRM: customers, sales history and product catalogue | **Approved** (2026-12-15, owner prompt "Phase 3 — Central CRM Database Implementation"; decisions D1–D16 recorded); central CRM database **implemented** 2026-12-15 (T028, M1–M6, M9–M11); **CRM implemented 2026-12-15** (owner prompt "Integrated CRM Implementation": one-time read-only snapshot, identity resolution, product suggestions, synchronisation engine, business API and bilingual screens with the Global Channel Selector; verified); live synchronisation not started; channel-side capture prepared, installation awaits authorisation (E1, E7, E9); retention/privacy (D9) still open; hardened 2026-12-16 (migration `channel_sync.0002_hardening` prepared, not applied); **financial reporting rules approved and implemented 2026-12-16** (§15: Option A, B039; [checkpoint](../Engineering/integration/central-crm-financial-readiness-checkpoint.md)); **capture installed and channels live 2026-12-16** ([checkpoint](../Engineering/integration/central-crm-production-sync-checkpoint.md)); inbound NO-GO for unattended operation (no worker), two-way NO-GO; **dashboard rules approved and implemented 2026-12-16** (§15b G1–G6; lifecycle rule inactive, `crm.0008` prepared, not applied; [record](../Engineering/integration/business-dashboard.md)); **payment and collection workflow implemented on the CRM side 2026-12-17** (§15c P1–P6; staff actions unavailable until the website financial APIs exist; `business.0003` prepared, not applied; [record](../Engineering/integration/payment-collection-workflow.md)); **Customer 360 side drawer implemented 2026-12-17** ([record](../Engineering/integration/customer-360.md)); **unified record drawer implemented 2026-12-17** ([record](../Engineering/integration/record-drawer.md)) | P1 | B039, B036, B035 | B027, B031, B038, B016, B025, B017 | T028, T027, T022, T023 | 2026-12-15 | [B040](./B040-unified-central-crm-customers-sales-and-product-catalogue.md) |

See [DECISION_QUEUE.md](./DECISION_QUEUE.md) for the prioritised batches presented to the project owner, and [_TEMPLATE.md](./_TEMPLATE.md) for new BRDs. The next free ID is **B041**.
