"""Offline checks of the omnichannel pure modules (no database; SimpleTestCase).

Covers signatures and the subscription handshake, normalisation of every Meta fixture, the reply
policy matrix, delivery status monotonicity, text limits (bytes for Instagram), the routing
choice, adapters (disabled, simulated, Meta request building and refusals with the network
mocked), the assistant engines, automation signatures and replay window, registry refusals,
media states, lead field minimisation, analytics ratios, health classification, identity rule.
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.messaging import (
    analytics,
    assist,
    health,
    identity,
    leadads,
    media,
    parsing,
    policy,
    registry,
    routing,
    selectors,
    services,
    signatures,
)
from apps.messaging import vocabulary as v
from apps.messaging.adapters import meta
from apps.messaging.adapters.base import AccountRef, OutboundRequest
from apps.messaging.adapters.disabled import DisabledProvider
from apps.messaging.adapters.simulated import SimulatedProvider

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "meta"
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def events(name: str) -> list:
    return parsing.normalise(fixture(name))


# --- signatures ----------------------------------------------------------------------------------
class SignatureTests(SimpleTestCase):
    def test_meta_signature_round_trip(self):
        body = b'{"object":"page"}'
        header = signatures.sign("app-secret", body)
        self.assertTrue(header.startswith("sha256="))
        self.assertTrue(signatures.verify_meta_signature("app-secret", body, header))

    def test_meta_signature_rejects_tampering_and_missing(self):
        body = b'{"object":"page"}'
        header = signatures.sign("app-secret", body)
        self.assertFalse(signatures.verify_meta_signature("app-secret", body + b" ", header))
        self.assertFalse(signatures.verify_meta_signature("other", body, header))
        self.assertFalse(signatures.verify_meta_signature("app-secret", body, None))
        self.assertFalse(signatures.verify_meta_signature("app-secret", body, "sha1=abc"))
        self.assertFalse(signatures.verify_meta_signature("", body, header))

    def test_subscription_handshake(self):
        ok = {"hub.mode": "subscribe", "hub.verify_token": "tok", "hub.challenge": "12345"}
        self.assertEqual(signatures.verify_subscription(ok, "tok"), "12345")
        self.assertIsNone(signatures.verify_subscription({**ok, "hub.verify_token": "x"}, "tok"))
        self.assertIsNone(signatures.verify_subscription({**ok, "hub.mode": "other"}, "tok"))
        self.assertIsNone(signatures.verify_subscription(ok, ""))
        self.assertIsNone(signatures.verify_subscription({**ok, "hub.challenge": ""}, "tok"))

    def test_signed_request_round_trip_and_tamper(self):
        signed = signatures.make_signed_request(
            "sec", {"user_id": "U1", "algorithm": "HMAC-SHA256"}
        )
        self.assertEqual(signatures.parse_signed_request(signed, "sec")["user_id"], "U1")
        self.assertIsNone(signatures.parse_signed_request(signed, "other"))
        self.assertIsNone(signatures.parse_signed_request(signed + "x", "sec"))
        self.assertIsNone(signatures.parse_signed_request("garbage", "sec"))
        weird = signatures.make_signed_request("sec", {"user_id": "U1", "algorithm": "MD5"})
        self.assertIsNone(signatures.parse_signed_request(weird, "sec"))

    def test_reference_hash_hides_the_raw_id(self):
        ref = signatures.hash_reference("sec", "123456")
        self.assertEqual(len(ref), 64)
        self.assertNotIn("123456", ref)

    def test_automation_signature_and_replay_window(self):
        body = b'{"type":"handoff_requested"}'
        ts = 1_767_000_000
        sig = signatures.sign_automation("s", ts, body)
        self.assertIsNone(signatures.verify_automation("s", str(ts), sig, body, ts + 10))
        self.assertEqual(signatures.verify_automation("s", str(ts), sig, body, ts + 301), "stale")
        self.assertEqual(signatures.verify_automation("s", str(ts), sig, body, ts - 301), "stale")
        self.assertEqual(
            signatures.verify_automation("s", str(ts), sig, body + b"x", ts), "bad_signature"
        )
        self.assertEqual(signatures.verify_automation("s", None, sig, body, ts), "missing")
        self.assertEqual(signatures.verify_automation("s", "abc", sig, body, ts), "missing")
        self.assertEqual(signatures.verify_automation("", str(ts), sig, body, ts), "missing")


# --- parsing -------------------------------------------------------------------------------------
class MessengerParsingTests(SimpleTestCase):
    def test_text_message(self):
        (item,) = events("messenger_text")
        self.assertIsInstance(item, parsing.InboundMessage)
        self.assertEqual(item.platform, v.FACEBOOK)
        self.assertEqual(item.channel, v.MESSENGER)
        self.assertEqual(item.account_external_id, "PAGE_1001")
        self.assertEqual(item.scoped_id, "PSID_2001")
        self.assertEqual(item.provider_message_id, "m_text_0001")
        self.assertEqual(item.kind, v.K_TEXT)
        self.assertEqual(item.direction, v.INBOUND)
        self.assertEqual(item.occurred_at.year, 2025)  # milliseconds understood
        self.assertFalse(item.standby)

    def test_attachment_keeps_media_metadata_only(self):
        (item,) = events("messenger_attachment")
        self.assertEqual(item.kind, v.K_IMAGE)
        self.assertIsNotNone(item.media)
        self.assertEqual(item.body, "")

    def test_echo_is_outbound_to_the_recipient(self):
        (item,) = events("messenger_echo")
        self.assertEqual(item.direction, v.OUTBOUND)
        self.assertEqual(item.scoped_id, "PSID_2001")
        self.assertEqual(item.from_app_id, "555000111")

    def test_referral_event_and_message_referral(self):
        referral_event, message = events("messenger_referral")
        self.assertIsInstance(referral_event, parsing.ReferralEvent)
        self.assertEqual(referral_event.referral.ad_id, "AD_3001")
        self.assertEqual(referral_event.referral.headline, "Winter bedroom offer")
        self.assertEqual(referral_event.referral.post_id, "PAGE_1001_POST_7")
        self.assertTrue(referral_event.referral.is_ad)
        self.assertEqual(message.referral.ad_id, "AD_3001")

    def test_standby_messages_are_flagged(self):
        (item,) = events("messenger_standby")
        self.assertTrue(item.standby)
        self.assertEqual(item.scoped_id, "PSID_2003")

    def test_delivery_and_read_watermarks(self):
        delivered, read = events("messenger_delivery_read")
        self.assertEqual(delivered.status, v.DELIVERED)
        self.assertEqual(delivered.provider_message_id, "m_out_0100")
        self.assertEqual(read.status, v.READ)
        self.assertIsNotNone(read.watermark)
        self.assertEqual(read.provider_message_id, "")

    def test_thread_control(self):
        passed, taken = events("messenger_handover")
        self.assertIsInstance(passed, parsing.HandoverEvent)
        self.assertEqual(passed.action, "pass")
        self.assertEqual(passed.new_owner_app_id, "555000222")
        self.assertEqual(taken.action, "take")

    def test_reaction(self):
        (item,) = events("messenger_reaction")
        self.assertIsInstance(item, parsing.ReactionEvent)
        self.assertEqual(item.provider_message_id, "m_out_0100")
        self.assertEqual(item.emoji, "❤")


class CommentAndLeadParsingTests(SimpleTestCase):
    def test_feed_comments_on_an_ad_post_share_one_root(self):
        top, reply = events("feed_comment_ad_post")
        self.assertEqual(top.channel, v.FACEBOOK_COMMENT)
        self.assertEqual(top.verb, "add")
        self.assertEqual(top.root_id, "POST_7_COMMENT_1")
        self.assertEqual(reply.root_id, "POST_7_COMMENT_1")
        self.assertEqual(top.post_id, "PAGE_1001_POST_7")
        self.assertTrue(top.is_ad_post)
        self.assertFalse(top.from_business)
        self.assertEqual(top.from_name, "Sample Commenter")
        self.assertTrue(top.permalink.startswith("https://"))

    def test_leadgen(self):
        (item,) = events("leadgen")
        self.assertIsInstance(item, parsing.LeadgenEvent)
        self.assertEqual(item.leadgen_id, "LEAD_0000001")
        self.assertEqual(item.form_id, "FORM_9001")
        self.assertEqual(item.ad_id, "AD_3003")
        self.assertEqual(item.adset_id, "ADSET_3103")
        self.assertEqual(item.page_id, "PAGE_1001")


class InstagramParsingTests(SimpleTestCase):
    def test_dm(self):
        (item,) = events("instagram_dm")
        self.assertEqual(item.platform, v.INSTAGRAM)
        self.assertEqual(item.channel, v.INSTAGRAM_DM)
        self.assertEqual(item.scoped_id, "IGSID_6001")
        self.assertIn("الأبيض", item.body)

    def test_story_mention_and_story_reply(self):
        mention, reply = events("instagram_story_mention")
        self.assertEqual(mention.kind, v.K_STORY_MENTION)
        self.assertEqual(reply.kind, v.K_STORY_REPLY)
        self.assertEqual(reply.body, "Love it")

    def test_comment(self):
        (item,) = events("instagram_comment")
        self.assertEqual(item.channel, v.INSTAGRAM_COMMENT)
        self.assertEqual(item.root_id, "IG_COMMENT_1")
        self.assertEqual(item.username, "sample.user")
        self.assertEqual(item.post_id, "MEDIA_8001")
        self.assertFalse(item.is_ad_post)


class WhatsAppParsingTests(SimpleTestCase):
    def test_text_with_phone(self):
        (item,) = events("whatsapp_text")
        self.assertEqual(item.platform, v.WHATSAPP)
        self.assertEqual(item.account_external_id, "PNID_7101")
        self.assertEqual(item.scoped_id, "15550001111")
        self.assertEqual(item.phone, "+15550001111")
        self.assertEqual(item.display_name, "Sample Buyer")
        self.assertEqual(item.provider_message_id, "wamid.TEXT0001")

    def test_voice_note(self):
        (item,) = events("whatsapp_voice")
        self.assertEqual(item.kind, v.K_VOICE)
        self.assertEqual(item.media.provider_id, "MEDIA_AUDIO_1")
        self.assertTrue(item.media.mime.startswith("audio/ogg"))

    def test_image_with_caption(self):
        (item,) = events("whatsapp_image")
        self.assertEqual(item.kind, v.K_IMAGE)
        self.assertEqual(item.media.caption, "This model")

    def test_contact_without_wa_id_uses_the_business_scoped_id_and_no_phone(self):
        (item,) = events("whatsapp_bsuid")
        self.assertEqual(item.scoped_id, "EG.BSUID.000111")
        self.assertEqual(item.phone, "")
        self.assertEqual(item.username, "sample_username")

    def test_click_to_whatsapp_referral(self):
        (item,) = events("whatsapp_referral")
        self.assertEqual(item.referral.ctwa_clid, "CTWA_CLID_SYNTH_1")
        self.assertEqual(item.referral.ad_id, "AD_3002")
        self.assertEqual(item.referral.headline, "Sofa sale")
        self.assertTrue(item.referral.is_ad)

    def test_statuses_out_of_order(self):
        statuses = events("whatsapp_status_out_of_order")
        self.assertEqual([s.status for s in statuses], [v.READ, v.DELIVERED, v.SENT])
        current = v.SENT
        for status in statuses:
            if v.status_advances(current, status.status):
                current = status.status
        self.assertEqual(current, v.READ)

    def test_failed_status_keeps_error_code_and_title(self):
        (item,) = events("whatsapp_status_failed")
        self.assertEqual(item.status, v.FAILED)
        self.assertEqual(item.error_code, "131047")
        self.assertEqual(item.error_title, "Re-engagement message")


class ParsingEdgeTests(SimpleTestCase):
    def test_unknown_object_and_garbage(self):
        self.assertIsInstance(parsing.normalise({"object": "user"})[0], parsing.Unsupported)
        self.assertIsInstance(parsing.normalise([1, 2])[0], parsing.Unsupported)
        self.assertEqual(parsing.normalise({"object": "page", "entry": []}), [])

    def test_feed_edits_and_non_comments(self):
        payload = fixture("feed_comment_ad_post")
        payload["entry"][0]["changes"][0]["value"]["verb"] = "edited"
        self.assertEqual(parsing.normalise(payload)[0].verb, "edited")
        payload["entry"][0]["changes"][0]["value"]["item"] = "reaction"
        self.assertIsInstance(parsing.normalise(payload)[0], parsing.Unsupported)

    def test_timestamps(self):
        self.assertEqual(parsing._ts("1767000200").year, 2025)
        self.assertEqual(parsing._ts(1767000000000).year, 2025)
        self.assertEqual(parsing._ts("2026-12-29T10:00:00+00:00").day, 29)


# --- policy --------------------------------------------------------------------------------------
def conv(**over):
    base = {
        "channel": v.MESSENGER,
        "status": v.OPEN,
        "thread_owner": v.OWNER_CRM,
        "last_inbound_at": NOW - timedelta(hours=1),
        "window_basis": v.WINDOW_STANDARD,
        "sending_available": True,
    }
    base.update(over)
    return policy.PolicyInput(**base)


class PolicyMatrixTests(SimpleTestCase):
    def test_refusals_in_order(self):
        self.assertEqual(
            policy.evaluate(conv(sending_available=False), NOW)["reason"], v.R_SENDING_UNAVAILABLE
        )
        self.assertEqual(
            policy.evaluate(conv(thread_owner=v.OWNER_OTHER_APP), NOW)["reason"], v.R_OTHER_APP
        )
        self.assertEqual(policy.evaluate(conv(status=v.CLOSED), NOW)["reason"], v.R_CLOSED)
        self.assertEqual(policy.evaluate(conv(last_inbound_at=None), NOW)["reason"], v.R_NO_INBOUND)

    def test_messenger_inside_the_24_hour_window(self):
        result = policy.evaluate(conv(), NOW)
        self.assertTrue(result["can_reply"])
        self.assertEqual(result["modes"], [v.M_REPLY])
        self.assertEqual(result["window_ends_at"], NOW + timedelta(hours=23))
        self.assertEqual((result["max_length"], result["length_unit"]), (2000, v.CHARS))

    def test_messenger_after_24_hours_needs_the_approved_human_agent_tag(self):
        late = conv(last_inbound_at=NOW - timedelta(days=2))
        refused = policy.evaluate(late, NOW)
        self.assertFalse(refused["can_reply"])
        self.assertEqual(refused["reason"], v.R_HUMAN_AGENT_NOT_APPROVED)
        allowed = policy.evaluate(late, NOW, policy.PolicySettings(human_agent_tag_approved=True))
        self.assertEqual(allowed["modes"], [v.M_HUMAN_AGENT])

    def test_messenger_after_7_days_is_expired(self):
        old = conv(last_inbound_at=NOW - timedelta(days=8))
        result = policy.evaluate(old, NOW, policy.PolicySettings(human_agent_tag_approved=True))
        self.assertEqual(result["reason"], v.R_WINDOW_EXPIRED)

    def test_click_to_message_window_is_seven_days(self):
        result = policy.evaluate(
            conv(last_inbound_at=NOW - timedelta(days=3), window_basis=v.WINDOW_CLICK_TO_MESSAGE),
            NOW,
        )
        self.assertEqual(result["modes"], [v.M_REPLY])

    def test_instagram_limit_is_counted_in_bytes(self):
        result = policy.evaluate(conv(channel=v.INSTAGRAM_DM), NOW)
        self.assertEqual((result["max_length"], result["length_unit"]), (1000, v.BYTES))
        arabic = "ب" * 600  # 1200 bytes, 600 characters
        self.assertFalse(policy.text_fits(v.INSTAGRAM_DM, arabic))
        self.assertTrue(policy.text_fits(v.MESSENGER, arabic))
        c = conv(channel=v.INSTAGRAM_DM)
        self.assertEqual(
            policy.check_send(c, policy.evaluate(c, NOW), mode=v.M_REPLY, body=arabic),
            v.R_TEXT_TOO_LONG,
        )

    def test_whatsapp_inside_window_reply_and_template_with_consent(self):
        c = conv(channel=v.WHATSAPP_CHANNEL, consents=frozenset({v.P_ORDER_UPDATES}))
        result = policy.evaluate(c, NOW)
        self.assertEqual(result["modes"], [v.M_REPLY, v.M_TEMPLATE])
        self.assertEqual(result["max_length"], 4096)

    def test_whatsapp_outside_window_template_only(self):
        c = conv(
            channel=v.WHATSAPP_CHANNEL,
            last_inbound_at=NOW - timedelta(days=2),
            consents=frozenset({v.P_SERVICE}),
        )
        result = policy.evaluate(c, NOW)
        self.assertTrue(result["needs_template"])
        self.assertEqual(result["modes"], [v.M_TEMPLATE])
        self.assertEqual(result["reason"], v.R_TEMPLATE_REQUIRED)
        self.assertEqual(
            policy.check_send(c, result, mode=v.M_REPLY, body="hi"), v.R_TEMPLATE_REQUIRED
        )
        self.assertEqual(
            policy.check_send(c, result, mode=v.M_TEMPLATE, template_category=v.T_MARKETING),
            v.R_CONSENT_REQUIRED,
        )
        self.assertIsNone(
            policy.check_send(c, result, mode=v.M_TEMPLATE, template_category=v.T_UTILITY)
        )

    def test_whatsapp_outside_window_without_consent(self):
        c = conv(channel=v.WHATSAPP_CHANNEL, last_inbound_at=NOW - timedelta(days=2))
        result = policy.evaluate(c, NOW)
        self.assertFalse(result["can_reply"])
        self.assertEqual(result["reason"], v.R_CONSENT_REQUIRED)

    def test_marketing_template_needs_marketing_consent(self):
        c = conv(channel=v.WHATSAPP_CHANNEL, consents=frozenset({v.P_MARKETING}))
        result = policy.evaluate(c, NOW)
        self.assertIsNone(
            policy.check_send(c, result, mode=v.M_TEMPLATE, template_category=v.T_MARKETING)
        )
        self.assertEqual(
            policy.check_send(c, result, mode=v.M_TEMPLATE, template_category=v.T_UTILITY),
            v.R_CONSENT_REQUIRED,
        )

    def test_comments_public_reply_and_one_private_reply_within_seven_days(self):
        fresh = conv(channel=v.FACEBOOK_COMMENT, private_reply_target_at=NOW - timedelta(days=1))
        result = policy.evaluate(fresh, NOW)
        self.assertEqual(result["modes"], [v.M_COMMENT_REPLY, v.M_PRIVATE_REPLY])
        self.assertTrue(result["private_reply_available"])
        self.assertEqual(result["private_reply_deadline"], NOW + timedelta(days=6))
        self.assertEqual(result["max_length"], 8000)
        used = conv(
            channel=v.FACEBOOK_COMMENT,
            private_reply_target_at=NOW - timedelta(days=1),
            private_reply_used=True,
        )
        r = policy.evaluate(used, NOW)
        self.assertEqual(r["modes"], [v.M_COMMENT_REPLY])
        self.assertEqual(
            policy.check_send(used, r, mode=v.M_PRIVATE_REPLY, body="x"), v.R_PRIVATE_REPLY_USED
        )
        old = conv(channel=v.INSTAGRAM_COMMENT, private_reply_target_at=NOW - timedelta(days=8))
        r = policy.evaluate(old, NOW)
        self.assertEqual(
            policy.check_send(old, r, mode=v.M_PRIVATE_REPLY, body="x"), v.R_PRIVATE_REPLY_EXPIRED
        )

    def test_private_reply_uses_the_dm_limit(self):
        self.assertEqual(policy.text_limit(v.INSTAGRAM_COMMENT), (2200, v.CHARS))
        self.assertEqual(policy.text_limit(v.INSTAGRAM_COMMENT, v.M_PRIVATE_REPLY), (1000, v.BYTES))
        self.assertEqual(policy.text_limit(v.FACEBOOK_COMMENT, v.M_PRIVATE_REPLY), (2000, v.CHARS))

    def test_mode_not_offered_and_empty_body(self):
        c = conv()
        result = policy.evaluate(c, NOW)
        self.assertEqual(
            policy.check_send(c, result, mode=v.M_COMMENT_REPLY, body="x"), v.R_MODE_NOT_ALLOWED
        )
        self.assertEqual(policy.check_send(c, result, mode=v.M_REPLY, body="   "), policy.R_EMPTY)
        self.assertIsNone(policy.check_send(c, result, mode=v.M_REPLY, body="Hello"))


class StatusRankTests(SimpleTestCase):
    def test_status_never_moves_backwards(self):
        self.assertTrue(v.status_advances(v.QUEUED, v.SENT))
        self.assertTrue(v.status_advances(v.SENT, v.READ))
        self.assertFalse(v.status_advances(v.READ, v.DELIVERED))
        self.assertFalse(v.status_advances(v.DELIVERED, v.SENT))
        self.assertFalse(v.status_advances(v.SENT, v.SENT))

    def test_failed_is_terminal_and_ignored_after_delivery(self):
        self.assertTrue(v.status_advances(v.SENT, v.FAILED))
        self.assertFalse(v.status_advances(v.DELIVERED, v.FAILED))
        self.assertFalse(v.status_advances(v.FAILED, v.SENT))
        self.assertFalse(v.status_advances(v.FAILED, v.READ))


# --- routing -------------------------------------------------------------------------------------
class RoutingChoiceTests(SimpleTestCase):
    def c(self, uid, n, minutes_ago=None, online=True):
        last = None if minutes_ago is None else NOW - timedelta(minutes=minutes_ago)
        return routing.Candidate(user_id=uid, open_count=n, last_assigned_at=last, online=online)

    def test_previous_assignee_wins_while_below_the_ceiling(self):
        pool = [self.c("a", 1), self.c("b", 5)]
        self.assertEqual(routing.choose(pool, previous_assignee_id="b", max_open=25), "b")
        self.assertEqual(routing.choose(pool, previous_assignee_id="b", max_open=5), "a")

    def test_fewest_open_then_longest_since_last_assignment(self):
        pool = [self.c("a", 2, 5), self.c("b", 2, 60), self.c("c", 3, 600)]
        self.assertEqual(routing.choose(pool, max_open=25), "b")
        pool.append(self.c("d", 2, None))  # never assigned: first
        self.assertEqual(routing.choose(pool, max_open=25), "d")

    def test_offline_and_full_agents_are_skipped(self):
        pool = [self.c("a", 0, online=False), self.c("b", 25), self.c("c", 4)]
        self.assertEqual(routing.choose(pool, max_open=25), "c")
        self.assertIsNone(routing.choose([self.c("a", 0, online=False)], max_open=25))
        self.assertIsNone(routing.choose([], max_open=25))

    @override_settings(FTEC_MESSAGING_AUTO_ASSIGN=False)
    def test_auto_assign_off_assigns_nobody(self):
        with mock.patch.object(routing, "candidates") as candidates:
            self.assertIsNone(routing.pick_assignee("contact"))
            candidates.assert_not_called()


# --- adapters and registry -----------------------------------------------------------------------
ACCOUNT = AccountRef(
    platform=v.FACEBOOK, external_id="PAGE_1001", credential_ref="PAGE1", sending_enabled=True
)


class AdapterTests(SimpleTestCase):
    def test_disabled_refuses_everything(self):
        provider = DisabledProvider()
        self.assertFalse(provider.can_send(ACCOUNT))
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="x")
        self.assertEqual(provider.send(ACCOUNT, req).error_code, "sending_unavailable")
        self.assertFalse(provider.take_thread_control(ACCOUNT, "P").ok)
        self.assertFalse(provider.fetch_lead(ACCOUNT, "L").ok)

    def test_simulated_is_deterministic_and_offline(self):
        provider = SimulatedProvider()
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="hello")
        first, second = provider.send(ACCOUNT, req), provider.send(ACCOUNT, req)
        self.assertTrue(first.ok)
        self.assertEqual(first.provider_message_id, second.provider_message_id)
        wa = provider.send(
            ACCOUNT, OutboundRequest(channel="whatsapp", mode="reply", recipient="1", body="x")
        )
        self.assertTrue(wa.provider_message_id.startswith("wamid.SIM"))
        fail = provider.send(
            ACCOUNT, OutboundRequest(channel=v.MESSENGER, mode="reply", recipient="P", body="#fail")
        )
        self.assertFalse(fail.ok)
        self.assertFalse(fail.transient)
        transient = provider.send(
            ACCOUNT,
            OutboundRequest(channel=v.MESSENGER, mode="reply", recipient="P", body="#transient"),
        )
        self.assertTrue(transient.transient)
        lead = provider.fetch_lead(ACCOUNT, "L1")
        self.assertTrue(lead.ok)
        self.assertFalse(any(row["name"] == "phone_number" for row in lead.field_data))

    def test_simulated_refuses_an_account_without_sending(self):
        account = AccountRef(platform=v.FACEBOOK, external_id="X", sending_enabled=False)
        self.assertFalse(SimulatedProvider().can_send(account))
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="x")
        self.assertFalse(SimulatedProvider().send(account, req).ok)


class MetaAdapterTests(SimpleTestCase):
    def test_messenger_reply_and_human_agent_requests(self):
        url, body = meta.build_send(
            ACCOUNT,
            OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="PSID", body="Hi"),
        )
        self.assertEqual(url, "https://graph.facebook.com/v27.0/PAGE_1001/messages")
        self.assertEqual(body["messaging_type"], "RESPONSE")
        self.assertEqual(body["recipient"], {"id": "PSID"})
        _, tagged = meta.build_send(
            ACCOUNT,
            OutboundRequest(channel=v.MESSENGER, mode=v.M_HUMAN_AGENT, recipient="PSID", body="Hi"),
        )
        self.assertEqual((tagged["messaging_type"], tagged["tag"]), ("MESSAGE_TAG", "HUMAN_AGENT"))

    def test_comment_and_private_reply_requests(self):
        url, body = meta.build_send(
            ACCOUNT,
            OutboundRequest(
                channel=v.FACEBOOK_COMMENT, mode=v.M_COMMENT_REPLY, recipient="C_1", body="Thanks"
            ),
        )
        self.assertTrue(url.endswith("/C_1/comments"))
        self.assertEqual(body, {"message": "Thanks"})
        url, _ = meta.build_send(
            ACCOUNT,
            OutboundRequest(
                channel=v.INSTAGRAM_COMMENT, mode=v.M_COMMENT_REPLY, recipient="C_2", body="x"
            ),
        )
        self.assertTrue(url.endswith("/C_2/replies"))
        _, body = meta.build_send(
            ACCOUNT,
            OutboundRequest(
                channel=v.FACEBOOK_COMMENT, mode=v.M_PRIVATE_REPLY, recipient="C_1", body="DM"
            ),
        )
        self.assertEqual(body["recipient"], {"comment_id": "C_1"})

    def test_whatsapp_text_and_template_requests(self):
        wa = AccountRef(platform=v.WHATSAPP, external_id="PNID_7101", credential_ref="WA")
        url, body = meta.build_send(
            wa,
            OutboundRequest(
                channel="whatsapp",
                mode=v.M_REPLY,
                recipient="15550001111",
                recipient_phone="+15550001111",
                body="Hello",
                reply_to_provider_id="wamid.X",
            ),
        )
        self.assertTrue(url.endswith("/PNID_7101/messages"))
        self.assertEqual(body["to"], "15550001111")
        self.assertEqual(body["text"]["body"], "Hello")
        self.assertEqual(body["context"], {"message_id": "wamid.X"})
        _, body = meta.build_send(
            wa,
            OutboundRequest(
                channel="whatsapp",
                mode=v.M_TEMPLATE,
                recipient="BSUID",
                template_name="order_update",
                template_language="ar",
                template_params=("SO-1",),
            ),
        )
        self.assertEqual(body["recipient"], "BSUID")
        self.assertNotIn("to", body)
        self.assertEqual(body["template"]["language"], {"code": "ar"})
        self.assertEqual(body["template"]["components"][0]["parameters"][0]["text"], "SO-1")

    @override_settings(FTEC_META_GRAPH_VERSION="v99.0")
    def test_graph_version_setting(self):
        self.assertEqual(meta.graph_url("x"), "https://graph.facebook.com/v99.0/x")

    @override_settings(FTEC_MESSAGING_LIVE_SENDING=False)
    def test_refuses_without_live_sending_and_never_opens_a_connection(self):
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="x")
        with (
            mock.patch.dict("os.environ", {"FTEC_META_TOKEN_PAGE1": "tok"}),
            mock.patch("urllib.request.urlopen") as urlopen,
        ):
            result = meta.MetaProvider().send(ACCOUNT, req)
        self.assertEqual(result.error_code, "sending_unavailable")
        urlopen.assert_not_called()

    @override_settings(FTEC_MESSAGING_LIVE_SENDING=True)
    def test_refuses_without_account_flag_or_token(self):
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="x")
        off = AccountRef(
            platform=v.FACEBOOK, external_id="P", credential_ref="PAGE1", sending_enabled=False
        )
        with mock.patch("urllib.request.urlopen") as urlopen:
            self.assertFalse(meta.MetaProvider().send(off, req).ok)
            with mock.patch.dict("os.environ", {}, clear=True):
                self.assertFalse(meta.MetaProvider().send(ACCOUNT, req).ok)
        urlopen.assert_not_called()

    @override_settings(FTEC_MESSAGING_LIVE_SENDING=True)
    def test_sends_with_bearer_token_when_everything_is_enabled(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = b'{"recipient_id":"P","message_id":"m_live_1"}'
        req = OutboundRequest(channel=v.MESSENGER, mode=v.M_REPLY, recipient="P", body="x")
        with (
            mock.patch.dict("os.environ", {"FTEC_META_TOKEN_PAGE1": "tok"}),
            mock.patch("urllib.request.urlopen", return_value=response) as urlopen,
        ):
            result = meta.MetaProvider().send(ACCOUNT, req)
        self.assertTrue(result.ok)
        self.assertEqual(result.provider_message_id, "m_live_1")
        sent = urlopen.call_args[0][0]
        self.assertEqual(sent.get_header("Authorization"), "Bearer tok")

    @override_settings(FTEC_META_LEADS_RETRIEVAL_APPROVED=False)
    def test_lead_retrieval_needs_approval(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            result = meta.MetaProvider().fetch_lead(ACCOUNT, "L1")
        self.assertTrue(result.not_approved)
        urlopen.assert_not_called()

    def test_errors_are_classified(self):
        self.assertTrue(meta._error(500, {}).transient)
        self.assertTrue(meta._error(400, {"error": {"code": 613}}).transient)
        permanent = meta._error(400, {"error": {"code": 100, "message": "secret text"}})
        self.assertFalse(permanent.transient)
        self.assertEqual(permanent.error_code, "meta_100")
        self.assertNotIn("secret", permanent.error_title)

    def test_token_env_name(self):
        self.assertEqual(meta.token_env_name("page1"), "FTEC_META_TOKEN_PAGE1")
        self.assertFalse(meta.token_configured(""))


class RegistryTests(SimpleTestCase):
    def test_default_is_disabled(self):
        with override_settings(FTEC_MESSAGING_PROVIDER="disabled"):
            self.assertIsInstance(registry.get_provider(), DisabledProvider)
            self.assertFalse(registry.sending_available())

    def test_simulated_only_in_the_test_environment(self):
        for environment in ("production", "development", ""):
            with override_settings(
                FTEC_MESSAGING_PROVIDER="simulated", FTEC_ENVIRONMENT=environment
            ):
                with self.assertRaises(ImproperlyConfigured):
                    registry.get_provider()
                self.assertFalse(registry.sending_available())
        with override_settings(FTEC_MESSAGING_PROVIDER="simulated", FTEC_ENVIRONMENT="test"):
            self.assertIsInstance(registry.get_provider(), SimulatedProvider)
            self.assertTrue(registry.sending_available())

    def test_unknown_provider_refused_everywhere(self):
        with (
            override_settings(FTEC_MESSAGING_PROVIDER="carrier", FTEC_ENVIRONMENT="test"),
            self.assertRaises(ImproperlyConfigured),
        ):
            registry.get_provider()

    def test_meta_needs_live_sending(self):
        with override_settings(FTEC_MESSAGING_PROVIDER="meta", FTEC_MESSAGING_LIVE_SENDING=False):
            self.assertFalse(registry.sending_available())
        with override_settings(FTEC_MESSAGING_PROVIDER="meta", FTEC_MESSAGING_LIVE_SENDING=True):
            self.assertTrue(registry.sending_available())

    def test_account_must_be_active_to_send(self):
        account = SimpleNamespace(
            platform=v.FACEBOOK,
            external_id="P",
            credential_ref="",
            sending_enabled=True,
            status="disabled",
        )
        self.assertFalse(registry.account_ref(account).sending_enabled)
        account.status = "active"
        self.assertTrue(registry.account_ref(account).sending_enabled)


# --- assistant -----------------------------------------------------------------------------------
class AssistTests(SimpleTestCase):
    MESSAGES = [
        {"direction": "inbound", "body": "Hello"},
        {"direction": "outbound", "body": "Welcome"},
        {"direction": "inbound", "body": "بكام السرير؟"},
    ]

    def test_simulated_engine_is_deterministic(self):
        engine = assist.SimulatedEngine()
        summary = engine.run("summary", self.MESSAGES)
        self.assertEqual((summary["inbound_count"], summary["outbound_count"]), (2, 1))
        self.assertEqual(summary["last_customer_message"], "بكام السرير؟")
        self.assertEqual(engine.run("classification", self.MESSAGES)["intent"], "price")
        reply = engine.run("suggested_reply", self.MESSAGES)
        self.assertTrue(reply["en"] and reply["ar"])

    def test_classification_keywords(self):
        self.assertEqual(assist.classify("my order is late and broken")["intent"], "order_status")
        self.assertEqual(assist.classify("the table arrived broken")["sentiment"], "neg")
        self.assertEqual(assist.classify("متاح؟")["intent"], "availability")
        self.assertEqual(assist.classify("thanks!")["sentiment"], "pos")
        self.assertEqual(assist.classify("")["intent"], "other")

    def test_engines_by_environment(self):
        with override_settings(FTEC_MESSAGING_AI_ENGINE="disabled"):
            self.assertFalse(assist.engine_available())
            with self.assertRaises(assist.AiUnavailable):
                assist.get_engine().run("summary", [])
        for environment in ("production", "development"):
            with override_settings(
                FTEC_MESSAGING_AI_ENGINE="simulated", FTEC_ENVIRONMENT=environment
            ):
                with self.assertRaises(ImproperlyConfigured):
                    assist.get_engine()
                self.assertFalse(assist.engine_available())
        with override_settings(FTEC_MESSAGING_AI_ENGINE="simulated", FTEC_ENVIRONMENT="test"):
            self.assertTrue(assist.engine_available())


# --- other pure helpers --------------------------------------------------------------------------
class HelperTests(SimpleTestCase):
    def test_media_states(self):
        self.assertEqual(media.media_state_for(v.K_STORY_MENTION, True), v.MEDIA_NOT_STORED_POLICY)
        self.assertEqual(media.media_state_for(v.K_IMAGE, True), v.MEDIA_NOT_STORED)
        self.assertEqual(media.media_state_for(v.K_VOICE, True), v.MEDIA_NOT_STORED)
        self.assertEqual(media.media_state_for(v.K_TEXT, False), v.MEDIA_NONE)

    def test_lead_minimisation(self):
        kept = leadads.minimise(
            [
                {"name": "full_name", "values": ["Sample Lead"]},
                {"name": "phone_number", "values": ["+15550003333"]},
                {"name": "email", "values": ["lead@example.com"]},
                {"name": "date_of_birth", "values": ["1990-01-01"]},
                {"name": "gender", "values": ["x"]},
                {"name": "street_address", "values": ["1 Road"]},
                {"name": "which_room", "values": ["Bedroom"]},
            ]
        )
        self.assertEqual(kept["full_name"], "Sample Lead")
        self.assertEqual(kept["phone"], "+15550003333")
        self.assertEqual(kept["answers"], {"which_room": "Bedroom"})
        for dropped in ("date_of_birth", "gender", "street_address"):
            self.assertNotIn(dropped, json.dumps(kept))
        joined = leadads.minimise(
            [{"name": "first_name", "values": ["A"]}, {"name": "last_name", "values": ["B"]}]
        )
        self.assertEqual(joined, {"full_name": "A B"})

    def test_analytics_helpers(self):
        stats = analytics.summarise_seconds([60, 120, 1800], 900)
        self.assertEqual(stats["median_seconds"], 120)
        self.assertEqual(stats["avg_seconds"], 660)
        self.assertEqual(stats["within_target_pct"], 66.7)
        self.assertIsNone(analytics.summarise_seconds([], 900)["avg_seconds"])
        r = analytics.ratios(Decimal("1000"), 4, Decimal("5000"))
        self.assertEqual(
            (r["cost_per_lead"], r["return_on_spend"]), (Decimal("250.00"), Decimal("5.00"))
        )
        self.assertEqual(
            analytics.ratios(Decimal("0"), 0, Decimal("10")),
            {"cost_per_lead": None, "return_on_spend": None},
        )

    def test_health_classification(self):
        kw = {
            "status": "active",
            "receive_enabled": True,
            "last_error_at": None,
            "failed_last_hour": 0,
            "now": NOW,
        }
        self.assertEqual(health.health_state(last_event_at=None, **kw), "unknown")
        self.assertEqual(health.health_state(last_event_at=NOW - timedelta(hours=1), **kw), "ok")
        self.assertEqual(
            health.health_state(last_event_at=NOW - timedelta(hours=25), **kw), "stale"
        )
        self.assertEqual(
            health.health_state(last_event_at=NOW, **{**kw, "failed_last_hour": 5}), "failing"
        )
        self.assertEqual(
            health.health_state(
                last_event_at=NOW, **{**kw, "last_error_at": NOW - timedelta(minutes=5)}
            ),
            "failing",
        )
        paused = {**kw, "status": "paused"}
        self.assertEqual(health.health_state(last_event_at=NOW - timedelta(days=3), **paused), "ok")

    def test_identity_rule_links_only_a_single_whatsapp_phone_owner(self):
        self.assertEqual(
            identity.decide_auto_link(v.WHATSAPP, "+15550001111", ["c1"]), (v.LINKED, "c1")
        )
        self.assertEqual(
            identity.decide_auto_link(v.WHATSAPP, "+15550001111", ["c1", "c2"])[0], v.NEEDS_REVIEW
        )
        self.assertEqual(identity.decide_auto_link(v.WHATSAPP, "+15550001111", [])[0], v.UNLINKED)
        self.assertEqual(
            identity.decide_auto_link(v.FACEBOOK, "+15550001111", ["c1"])[0], v.UNLINKED
        )
        self.assertEqual(identity.decide_auto_link(v.WHATSAPP, "", ["c1"])[0], v.UNLINKED)

    def test_platform_identity_is_account_scoped(self):
        contact = SimpleNamespace(
            channel_account=SimpleNamespace(external_id="PAGE_1"), scoped_id="PSID_9"
        )
        self.assertEqual(identity.platform_identity(contact), "PAGE_1:PSID_9")

    def test_phone_mask_never_shows_the_whole_number(self):
        self.assertEqual(selectors.mask_phone("+15550001111"), "+15•••••1111")
        self.assertEqual(selectors.mask_phone(""), "")
        self.assertNotIn("555000", selectors.mask_phone("+15550001111"))

    def test_template_rendering_and_parameter_count(self):
        self.assertEqual(
            services.render_template("Order {{1}} ready {{2}}", ["SO-1", "today"]),
            "Order SO-1 ready today",
        )
        self.assertEqual(services.template_parameter_count("Hi {{1}}, {{3}}"), 3)
        self.assertEqual(services.template_parameter_count("No params"), 0)

    def test_channel_mapping(self):
        self.assertEqual(v.interaction_channel_of(v.MESSENGER), "facebook_messenger")
        self.assertEqual(v.interaction_channel_of(v.FACEBOOK_COMMENT), "facebook_comment")
        self.assertEqual(v.interaction_channel_of(v.INSTAGRAM_COMMENT), "instagram")
        self.assertEqual(v.platform_of(v.WHATSAPP_CHANNEL), v.WHATSAPP)

    def test_lead_channels_include_social_sources(self):
        from apps.leads import vocabulary as lv

        for code in ("facebook", "instagram", "meta_lead_ad", "whatsapp"):
            self.assertIn(code, lv.CHANNELS)

    def test_backoff_schedule(self):
        from apps.messaging import intake

        self.assertEqual(intake.backoff(1), timedelta(minutes=1))
        self.assertEqual(intake.backoff(5), timedelta(minutes=240))
        self.assertIsNone(intake.backoff(6))
