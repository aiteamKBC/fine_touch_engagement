"""Database-backed regression tests for the defects found in the browser validation of
2026-12-29 (tag `cloud`; synthetic data; isolated, disposable database only).

- D1: assignment events in the timeline carry employee names, never only the raw user id.
- D7: a bare calendar date in `to` includes that whole day (reports showed today as empty).
- D9: template rows carry the account name.
- D13: the Lead Ads queue carries the campaign name known from imported ad insights.
- D14: the campaign total carries the currency shared by every campaign.
- Deletion-request list pages report `page` and `page_size`.
"""

from datetime import datetime, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.messaging import services
from apps.messaging import vocabulary as v
from apps.messaging.api.serializers import RangeQuery
from apps.messaging.models import (
    AdInsightDaily,
    LeadAdSubmission,
    MessageTemplate,
)
from apps.messaging.tests.db_support import SIMULATED, account, conversation_for, grant

API = "/api/v1/messaging"


@tag("cloud")
@override_settings(**SIMULATED)
class ValidationFixTests(TestCase):
    def setUp(self):
        self.admin = make_user("fix-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("fix-agent@example.com", AGENT)
        grant(self.agent, "messaging", "handle_conversations")
        self.page = account(v.FACEBOOK, "PAGE_FIX_1")
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_assignment_events_show_employee_names(self):
        conversation = conversation_for(self.page, "PSID_FIX_1")
        services.assign(self.admin, conversation.pk, user_id=self.agent.pk, reason="Synthetic")
        response = self.client.get(f"{API}/conversations/{conversation.pk}/timeline/")
        self.assertEqual(response.status_code, 200)
        events = [i for i in response.json()["items"] if i["type"] == "event"]
        assigned = next(i for i in events if i["kind"] == "assigned")
        self.assertEqual(assigned["to_name"], self.agent.full_name)
        self.assertEqual(assigned["from_name"], "")
        for item in events:
            if item["kind"] != "assigned":
                self.assertEqual(item["to_name"], "")

    def test_bare_end_date_includes_the_whole_day(self):
        data = RangeQuery(data={"from": "2026-12-29", "to": "2026-12-29"})
        data.is_valid(raise_exception=True)
        start = data.validated_data["date_from"]
        end = data.validated_data["date_to"]
        self.assertEqual(end - start, timedelta(days=1))
        exact = RangeQuery(data={"to": "2026-12-29T10:00:00+02:00"})
        exact.is_valid(raise_exception=True)
        self.assertEqual(
            exact.validated_data["date_to"],
            datetime.fromisoformat("2026-12-29T10:00:00+02:00"),
        )

    def test_today_is_counted_with_a_bare_end_date(self):
        conversation = conversation_for(self.page, "PSID_FIX_2", last_inbound_at=timezone.now())
        services.event(conversation, "opened")
        today = timezone.localdate().isoformat()
        response = self.client.get(f"{API}/analytics/overview/", {"from": today, "to": today})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["totals"]["opened"], 1)

    def test_template_rows_carry_the_account_name(self):
        wa = account(v.WHATSAPP, "PNID_FIX_1")
        MessageTemplate.objects.create(
            channel_account=wa, name="order_update", language="en", category="utility"
        )
        response = self.client.get(f"{API}/templates/")
        self.assertEqual(response.status_code, 200)
        row = response.json()["results"][0]
        self.assertEqual(row["channel_account"]["display_name"], wa.display_name)
        self.assertEqual(row["channel_account_id"], str(wa.pk))

    def test_lead_queue_and_campaign_totals(self):
        today = timezone.localdate()
        for offset, name in ((2, "Old name"), (0, "Winter bedroom sets")):
            AdInsightDaily.objects.create(
                day=today - timedelta(days=offset),
                campaign_id="CMP_FIX_1",
                campaign_name=name,
                ad_id=f"AD_FIX_{offset}",
                spend=Decimal("150.00"),
                currency="EGP",
            )
        LeadAdSubmission.objects.create(
            channel_account=self.page,
            leadgen_id="LG_FIX_1",
            campaign_id="CMP_FIX_1",
            status=v.L_AWAITING_ASSIGNMENT,
        )
        queue = self.client.get(f"{API}/lead-ads/")
        self.assertEqual(queue.status_code, 200)
        self.assertEqual(queue.json()["results"][0]["campaign_name"], "Winter bedroom sets")
        report = self.client.get(
            f"{API}/analytics/marketing/",
            {"from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat()},
        )
        self.assertEqual(report.status_code, 200)
        totals = report.json()["totals"]
        self.assertEqual(totals["currency"], "EGP")
        # Both days are inside the range, today included (D7).
        self.assertEqual(totals["spend"], "300.00")

    def test_deletion_request_list_reports_paging(self):
        response = self.client.get(f"{API}/privacy/deletion-requests/", {"page_size": 10})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["page"], body["page_size"]), (1, 10))
