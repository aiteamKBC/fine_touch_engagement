<!-- Published 2026-12-29 from the validation run (owner prompt "B045–B048 — Final Validation & Release Readiness"). See omnichannel-validation-report.md. -->
# DB-01..DB-85 scenario map (isolated PostgreSQL 18.7, container ftec-omni-validate)

Last full run: `.local/omni_validate/sub_full2.log` (`test apps.messaging`, isolated_settings):
Ran 251, OK, 0 expected failures (the two former expected failures DB-34 and DB-60 were fixed and pass), 0 failures,
0 errors, 0 skipped (final run `.local/omni_validate/msg_all2.log`). Offline suite (`config.settings.test --exclude-tag=cloud`): 137 OK.

Files: S = `test_scenarios_db.py` (existing 19), I = `test_scenarios_db_full_intake.py`,
P = `test_scenarios_db_full_policy.py`, L = `test_scenarios_db_full_sales.py`
(all under backend/apps/messaging/tests/, every class `@tag("cloud")`).

Status: PASS = executed and passed in the last run. PASS* = passed, asserting the implemented
behaviour where it deviates from the documented expectation (business-rule question, owner decision OC-16).

| ID | Test(s) | Status | Note |
|---|---|---|---|
| DB-01 | S `InboundToReplyJourneyTests.test_inbound_assign_reply_status`; I `InboundPerChannelTests.test_db_01_messenger_text_full_record` | PASS | interaction `messaging:<id>:1`, empty summary, contact unlinked, routed |
| DB-02 | I `test_db_02_messenger_attachment_metadata_only`, `test_db_02_whatsapp_image_keeps_mime_and_provider_id` | PASS | Messenger fixture has only a URL, so mime/provider id are empty; WhatsApp keeps them |
| DB-03 | I `EchoTests.test_db_03_db_79_other_apps_echo_recorded_once` | PASS | |
| DB-04 | I `test_db_04_comment_on_organic_post` | PASS | fixture with `promotion_status` removed |
| DB-05 | S `test_ad_comment_and_private_reply_once`; I `test_db_05_comment_on_known_ad_post_carries_ad_ids` | PASS | failed first (no ad/campaign ids): fixed in attribution.py |
| DB-06 | I `test_db_06_instagram_dm` | PASS | |
| DB-07 | S `test_story_media_is_never_stored` | PASS | media storage can only be `disabled` (env_choice), policy state is unconditional |
| DB-08 | I `test_db_08_instagram_comment_one_conversation_per_root` | PASS | |
| DB-09 | I `test_db_09_whatsapp_text` | PASS | |
| DB-10 | I `test_db_10_whatsapp_voice_and_image` | PASS | |
| DB-11 | I `test_db_11_whatsapp_user_without_wa_id` | PASS | |
| DB-12 | S `test_unknown_account_is_ignored_and_kept`; I `test_db_12_receive_disabled_account_is_ignored` | PASS | |
| DB-13 | S `test_repeated_webhook_creates_nothing_new`; I `IntakeEndpointTests.test_db_13_identical_signed_body_twice` | PASS | signed POST through the endpoint |
| DB-14 | I `test_db_14_same_message_id_in_two_bodies` | PASS | |
| DB-15 | S `test_out_of_order_statuses_end_at_read`; I `test_db_15_messenger_watermarks_never_lower_the_status` | PASS | |
| DB-16 | I `test_db_16_failed_status_and_retry_rights`, `test_db_16_sender_may_retry_own_message` | PASS | |
| DB-17 | S `IntegrityTests` (4 tests); I `test_db_17_links_consent_and_suggestions_are_append_only` | PASS | |
| DB-18 | I `test_db_18_reopen_of_a_closed_conversation` | PASS | |
| DB-19 | S `test_inbound_assign_reply_status` | PASS | |
| DB-20 | P `test_db_20_window_expired_and_tag_not_approved` | PASS* | `reply` at 30 h is refused `human_agent_tag_not_approved`, not `window_expired` (business-rule question) |
| DB-21 | P `test_db_21_human_agent_tag_approved` | PASS | `reply` at 3 days with tag approved: `mode_not_allowed` |
| DB-22 | P `test_db_22_whatsapp_template_and_consent` | PASS* | with no consent at all, `reply` is refused `consent_required`, not `template_required`; after consent `template_required`; rest as documented |
| DB-23 | S `test_ad_comment_and_private_reply_once` | PASS | |
| DB-24 | P `test_db_24_private_reply_expired` | PASS | |
| DB-25 | P `test_db_25_text_limits_per_channel` | PASS | Instagram DM 500 Arabic letters accepted, 501 refused (bytes) |
| DB-26 | P `test_db_26_sending_unavailable` | PASS | provider disabled; meta with live sending off; account sending off |
| DB-27 | S `test_replies_are_idempotent_per_request_key` | PASS | |
| DB-28 | S `test_single_phone_owner_is_linked_automatically` | PASS | |
| DB-29 | P `test_db_29_archived_phone_owner_is_not_linked`, `test_db_29_several_owners_go_to_review` | PASS* | two active owners of one phone cannot exist (crm_contact_phone_unique), so the review rule is exercised through a mocked matcher result; an archived owner gives `unlinked`, not `needs_review` (business-rule question) |
| DB-30 | S `test_facebook_identity_is_never_matched_automatically` | PASS | |
| DB-31 | P `test_db_31_staff_link_attaches_earlier_interactions` | PASS | |
| DB-32 | P `test_db_32_relink_rules` | PASS | incl. API 403 |
| DB-33 | S `test_create_customer_refuses_an_owned_phone`; P `test_db_33_api_returns_existing_owner` | PASS | API 409 with `existing_customer_id` |
| DB-34 | P `test_db_34_create_customer_from_conversation`; `test_db_34_repeated_request_key_returns_the_same_customer` | PASS | defect D fixed 2026-12-29 (a repeated request key returned 409 `already_linked`) |
| DB-35 | P `test_db_35_previous_assignee_wins` | PASS | |
| DB-36 | P `test_db_36_fewest_open_then_longest_since_last_assignment` | PASS | |
| DB-37 | P `test_db_37_capacity_and_offline_leave_it_unassigned` | PASS | 25 open conversations |
| DB-38 | P `test_db_38_auto_assign_off` | PASS | |
| DB-39 | P `test_db_39_standby_thread_owned_by_another_app`, `test_db_39_handover_events_on_existing_threads` | PASS | failed first (standby did not mark `other_app`): fixed in intake.py |
| DB-40 | P `test_db_40_transfer_reason_and_version` | PASS | |
| DB-41 | S `test_handover_moves_conversations`; P `test_db_41_handover_moves_open_and_pending_only` | PASS | |
| DB-42 | P `test_db_42_work_views_match_inbox_filters` | PASS | |
| DB-43 | S `test_lead_from_conversation`; L `test_db_43_db_85_lead_is_idempotent_and_audited_without_content` | PASS | |
| DB-44 | L `test_db_44_lead_for_an_unlinked_contact` | PASS | |
| DB-45 | L `test_db_45_service_case_from_a_linked_conversation` | PASS | |
| DB-46 | S `test_workspace_outcome_links_the_conversation`; L `test_db_46_order_outcome_links_and_rolls_back_together` | PASS | |
| DB-47 | L `test_db_47_inaccessible_conversation_is_refused` | PASS | |
| DB-48 | L `test_db_48_outcomes_change_no_lifecycle_payment_or_delivery` | PASS | |
| DB-49 | L `test_db_49_retrieval_not_approved_then_retried` | PASS | Meta adapter with mocked `_call` (no network) |
| DB-50 | S `test_lead_ad_becomes_an_opportunity`; L `test_db_50_single_phone_owner_and_follow_up_target` | PASS | |
| DB-51 | L `test_db_51_db_81_waiting_lead_and_assignment_permissions` | PASS | |
| DB-52 | L `test_db_52_duplicate_leadgen_id` | PASS | |
| DB-53 | L `test_db_53_click_to_message_referrals` | PASS | failed first (two attributions for one Messenger ad click): fixed in attribution.py |
| DB-54 | L `test_db_54_conversion_report_basis` | PASS | website sales are structurally excluded (only `orders.Order` is read); no website-sale row was created |
| DB-55 | L `test_db_55_marketing_needs_view_marketing` | PASS | |
| DB-56 | S `test_analytics_counts`; L `test_db_56_overview_employees_and_my_stats` | PASS | |
| DB-57 | L `test_db_57_assistant_disabled` | PASS | |
| DB-58 | L `test_db_58_assistant_simulated_sends_nothing` | PASS | |
| DB-59 | L `test_db_59_automation_closed_without_secret` | PASS | |
| DB-60 | L `test_db_60_db_62_signature_replay_and_bot_message`; `test_db_60_response_reports_the_processed_status` | PASS | defect E fixed 2026-12-29 (the response reported `received`) |
| DB-61 | L `test_db_61_handoff_requested` | PASS | |
| DB-62 | L `test_db_60_db_62_signature_replay_and_bot_message` | PASS | |
| DB-63 | L `test_db_63_outbox_only_when_configured` | PASS | delivery (network) not exercised |
| DB-64 | I `test_db_64_disabled_or_missing_secrets_answer_404` | PASS | relies on the test-environment exemption of the activation gate |
| DB-65 | I `test_db_65_verification_handshake` | PASS | |
| DB-66 | I `test_db_66_signature_size_and_json_checks` | PASS | |
| DB-67 | I `test_db_67_retry_with_backoff_then_terminal_failure` | PASS | |
| DB-68 | I `test_db_68_reprocess_failed_event` | PASS | |
| DB-69 | I `test_db_69_health_states_and_token_yes_no` | PASS | per-account unknown/stale/failing verified; defect F fixed 2026-12-29 (failed events are now counted for their own account only) |
| DB-70 | `test_privacy_db.DeletionRequestTests` (callback, forged signature, public status, review/completion, erasure linked to a request); `ActivationGateDbTests` | PASS | |
| DB-71 | `test_privacy_db.RetentionTests` (0 keeps everything; period redacts closed conversations) | PASS | message-content retention added with `messaging.0003` |
| DB-72 | L `test_db_72_agent_visibility` | PASS | |
| DB-73 | L `test_db_73_super_admin_sees_and_acts_on_everything` | PASS | |
| DB-74 | L `test_db_74_channel_administration` | PASS | |
| DB-75 | L `test_db_75_audit_metadata_has_no_content` | PASS | |
| DB-76 | L `test_db_76_simulated_components_refused_outside_test` | PASS | start-up system checks `messaging.E001`/`E002` added 2026-12-29 (`test_activation_offline.StartupCheckTests`); first-use refusal also verified |
| DB-77 | L `test_db_77_before_migration_nothing_breaks` | PASS | `messaging_conversation` renamed inside the test transaction (DDL rolled back) |
| DB-78 | I `test_db_78_own_echo_skipped` | PASS | |
| DB-79 | I `test_db_03_db_79_other_apps_echo_recorded_once` | PASS | |
| DB-80 | L `test_db_80_social_lead_source_guard` | PASS | "before" = table hidden in the transaction |
| DB-81 | L `test_db_51_db_81_waiting_lead_and_assignment_permissions` | PASS | |
| DB-82 | P `test_db_82_staff_list` | PASS | |
| DB-83 | P `test_db_83_super_admins_are_not_routed` | PASS | |
| DB-84 | P `test_db_84_work_transfer_count` (after); L `test_db_77_before_migration_nothing_breaks` (before = 0) | PASS | |
| DB-85 | L `test_db_43_db_85_lead_is_idempotent_and_audited_without_content` | PASS | |
