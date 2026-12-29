"""Call outcomes and lead capture (B036 / T023): offline regression tests.

The disposition rules are pure; the service is exercised with the ORM, the customer directory
and the lead module mocked, so no query reaches any database. Real-database flows are in
test_outcomes_db.py (tag `cloud`, BLOCKED without an isolated test database).
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.calls import dispositions as d
from apps.calls import lifecycle as lc
from apps.calls import services
from apps.calls.api import views
from apps.calls.api.serializers import caller_payload, outcome_payload
from apps.calls.permissions import HANDLE_CALLS
from apps.calls.tests.test_api_offline import AGENT_ID, CALL_ID, OTHER_ID, call_view, person
from apps.core.errors import Conflict, DomainError, NotFound
from apps.crm import vocabulary as crm_v
from apps.customer_directory import ports as directory_ports
from apps.customer_directory.ports import CallerIdentity, LeadRegistration
from apps.customer_directory.services import Identification, Registration
from apps.leads import services as leads_services
from apps.leads import vocabulary as leads_v

NUMBER = "+201000000000"
CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-00000000c001")
AGENT = person({"accounts.access_agent_workspace", HANDLE_CALLS})


# ---------------------------------------------------------------------------------------------
# Pure disposition rules
# ---------------------------------------------------------------------------------------------
class DispositionRuleTests(SimpleTestCase):
    def test_outcomes_are_business_results_not_telephony_states(self):
        self.assertEqual(len(d.OUTCOMES), 6)
        self.assertFalse(set(d.OUTCOMES) & set(lc.STATUSES))
        self.assertFalse(set(d.OUTCOMES) & set(lc.END_REASONS))

    def test_saving_outcomes_open_an_opportunity(self):
        for outcome, kind in (
            (d.INTERESTED, leads_v.KIND_PRODUCT_INTEREST),
            (d.WANTS_TO_ORDER, leads_v.KIND_ORDER_REQUEST),
            (d.FOLLOW_UP_REQUIRED, leads_v.KIND_ENQUIRY),
        ):
            with self.subTest(outcome=outcome):
                plan = d.plan_outcome(outcome, full_name="Sample Customer")
                self.assertTrue(plan.saves_customer)
                self.assertEqual(plan.opportunity_kind, kind)

    def test_only_wants_to_order_qualifies_and_never_to_a_purchase_stage(self):
        self.assertEqual(d.plan_outcome(d.WANTS_TO_ORDER).advance_to, crm_v.STAGE_PROSPECT)
        for outcome in d.OUTCOMES:
            self.assertNotIn(d.plan_outcome(outcome).advance_to, crm_v.PURCHASE_STAGES)

    def test_close_without_saving_creates_and_links_nothing(self):
        plan = d.plan_outcome(d.CLOSED_WITHOUT_SAVING, note="Wrong number")
        self.assertFalse(plan.saves_customer or plan.links_existing)
        self.assertIsNone(plan.opportunity_kind)

    def test_customer_details_refused_when_not_saving(self):
        for outcome in (d.CLOSED_WITHOUT_SAVING, d.GENERAL_ENQUIRY, d.NOT_INTERESTED):
            for field, value in (
                ("full_name", "Sample Customer"),
                ("interest_summary", "Sofas"),
                ("follow_up_due_at", datetime(2026, 12, 14, tzinfo=UTC)),
            ):
                with self.subTest(outcome=outcome, field=field), self.assertRaises(DomainError):
                    d.plan_outcome(outcome, **{field: value})

    def test_invalid_outcome_and_long_note(self):
        with self.assertRaises(DomainError):
            d.plan_outcome("completed")
        with self.assertRaises(DomainError):
            d.plan_outcome(d.GENERAL_ENQUIRY, note="x" * (d.NOTE_MAX_LENGTH + 1))

    def test_ringing_call_cannot_be_classified(self):
        plan = d.plan_outcome(d.CLOSED_WITHOUT_SAVING)
        with self.assertRaises(d.OutcomeNotAvailable):
            d.check_call(plan, status=lc.RINGING, remote_number=NUMBER)
        for status in d.CLASSIFIABLE_STATUSES:
            d.check_call(plan, status=status, remote_number=NUMBER)  # no error

    def test_saving_needs_the_callers_number(self):
        with self.assertRaises(DomainError) as raised:
            d.check_call(d.plan_outcome(d.INTERESTED), status=lc.COMPLETED, remote_number="")
        self.assertEqual(raised.exception.code, "number_required")


# ---------------------------------------------------------------------------------------------
# Service (ORM, CRM and leads mocked)
# ---------------------------------------------------------------------------------------------
def a_call(**extra):
    values = {
        "pk": CALL_ID,
        "agent_id": AGENT_ID,
        "direction": lc.INBOUND,
        "status": lc.COMPLETED,
        "leg": lc.LEG_CUSTOMER,
        "remote_number": NUMBER,
        "is_test": False,
        "follow_up_id": None,
        "save": mock.Mock(),
    }
    values.update(extra)
    return SimpleNamespace(**values)


REFERENCE = f"crm:{CUSTOMER_ID}"


def registered(created: bool) -> Registration:
    return Registration(
        directory_ports.REGISTERED, LeadRegistration(REFERENCE, created, CUSTOMER_ID)
    )


def identified() -> Identification:
    identity = CallerIdentity(
        REFERENCE, "Sample Customer", "individual", "lead", "active", "ar", CUSTOMER_ID
    )
    return Identification(directory_ports.IDENTIFIED, identity)


class RecordOutcomeServiceTests(SimpleTestCase):
    """The outcome service talks to customers only through the customer-directory boundary."""

    def setUp(self):
        self.call = a_call()
        patches = {
            "Call": mock.patch.object(services, "Call"),
            "CallOutcome": mock.patch.object(services, "CallOutcome"),
            "directory": mock.patch.object(services, "directory"),
            "leads_services": mock.patch.object(services, "leads_services"),
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "end_wrap_up": mock.patch.object(services, "_end_wrap_up_for"),
        }
        self.m = SimpleNamespace(**{name: p.start() for name, p in patches.items()})
        for p in patches.values():
            self.addCleanup(p.stop)
        owner_query = self.m.Call.objects.filter.return_value.values_list.return_value
        owner_query.first.return_value = AGENT_ID
        self.m.Call.objects.select_for_update.return_value.get.return_value = self.call
        self.m.CallOutcome.objects.filter.return_value.first.return_value = None
        self.m.CallOutcome.objects.create.side_effect = lambda **kw: SimpleNamespace(**kw)
        self.m.directory.identify_caller.return_value = Identification(directory_ports.UNIDENTIFIED)

    def record(self, outcome, agent=AGENT, **extra):
        return services.record_call_outcome(agent, CALL_ID, outcome=outcome, **extra)

    def test_another_agents_call_is_not_found(self):
        other = person({HANDLE_CALLS}, pk=OTHER_ID)
        with self.assertRaises(NotFound):
            self.record(d.CLOSED_WITHOUT_SAVING, agent=other)
        self.m.directory.register_lead.assert_not_called()
        self.m.CallOutcome.objects.create.assert_not_called()

    def test_close_without_saving_touches_no_customer(self):
        outcome, created = self.record(d.CLOSED_WITHOUT_SAVING, note="Wrong number")
        self.assertTrue(created)
        self.assertIsNone(outcome.customer_id)
        self.assertEqual((outcome.customer_reference, outcome.registration), ("", ""))
        self.assertFalse(outcome.customer_created)
        self.m.directory.register_lead.assert_not_called()
        self.m.directory.identify_caller.assert_not_called()
        self.m.directory.qualify.assert_not_called()
        self.m.leads_services.open_opportunity.assert_not_called()
        self.call.save.assert_not_called()  # the call record is preserved as it is

    def test_unknown_caller_saved_as_lead(self):
        self.m.directory.register_lead.return_value = registered(True)
        outcome, _ = self.record(
            d.INTERESTED, full_name="Sample Customer", interest_summary="Dining tables"
        )
        kwargs = self.m.directory.register_lead.call_args.kwargs
        self.assertEqual(kwargs["phone"], NUMBER)  # the call's own number, not agent input
        self.assertEqual(kwargs["idempotency_key"], f"call:{CALL_ID}:lead")
        self.assertFalse(kwargs["test_call"])
        self.assertEqual(
            (outcome.customer_reference, outcome.registration, outcome.customer_created),
            (REFERENCE, directory_ports.REGISTERED, True),
        )
        opportunity = self.m.leads_services.open_opportunity.call_args.kwargs
        self.assertEqual(opportunity["kind"], leads_v.KIND_PRODUCT_INTEREST)
        self.assertEqual(opportunity["source_channel"], leads_v.CHANNEL_INBOUND_CALL)
        self.assertEqual(opportunity["customer_reference"], REFERENCE)
        self.assertEqual(opportunity["contact_e164"], NUMBER)
        self.assertIs(opportunity["owner"], AGENT)
        self.assertIs(opportunity["origin_call"], self.call)
        self.m.directory.qualify.assert_not_called()  # interest is not a qualification

    def test_unavailable_directory_keeps_the_lead_pending(self):
        self.m.directory.register_lead.return_value = Registration(directory_ports.PENDING)
        outcome, _ = self.record(d.INTERESTED, full_name="Sample Customer")
        self.assertEqual(
            (outcome.customer_reference, outcome.registration, outcome.customer_created),
            ("", directory_ports.PENDING, False),
        )
        opportunity = self.m.leads_services.open_opportunity.call_args.kwargs
        self.assertEqual(opportunity["registration"], directory_ports.PENDING)
        self.assertIsNone(opportunity["customer_id"])

    def test_test_call_lead_stays_in_the_engagement_center(self):
        self.call.is_test = True
        self.m.directory.register_lead.return_value = Registration(
            directory_ports.NOT_REGISTERED_TEST
        )
        outcome, _ = self.record(d.INTERESTED, full_name="Sample Customer")
        self.assertTrue(self.m.directory.register_lead.call_args.kwargs["test_call"])
        self.assertEqual(outcome.registration, directory_ports.NOT_REGISTERED_TEST)
        self.assertTrue(self.m.leads_services.open_opportunity.call_args.kwargs["is_test"])

    def test_existing_customer_keeps_its_reference(self):
        self.m.directory.register_lead.return_value = registered(False)
        outcome, _ = self.record(d.FOLLOW_UP_REQUIRED)
        self.assertEqual((outcome.customer_reference, outcome.customer_created), (REFERENCE, False))

    def test_wants_to_order_qualifies_the_customer(self):
        self.m.directory.register_lead.return_value = registered(False)
        self.record(d.WANTS_TO_ORDER)
        args = self.m.directory.qualify.call_args
        self.assertEqual(args.args[0], REFERENCE)
        self.assertEqual(args.kwargs["stage"], crm_v.STAGE_PROSPECT)
        self.assertEqual(args.kwargs["reason"], "call_wants_to_order")

    def test_pending_registration_is_not_qualified(self):
        self.m.directory.register_lead.return_value = Registration(directory_ports.PENDING)
        self.record(d.WANTS_TO_ORDER)
        self.m.directory.qualify.assert_not_called()

    def test_general_enquiry_links_the_existing_owner_only(self):
        self.m.directory.identify_caller.return_value = identified()
        outcome, _ = self.record(d.GENERAL_ENQUIRY)
        self.assertEqual(outcome.customer_reference, REFERENCE)
        self.assertEqual(outcome.registration, "")
        self.m.directory.register_lead.assert_not_called()
        self.m.leads_services.open_opportunity.assert_not_called()

    def test_not_interested_from_unknown_caller_creates_nobody(self):
        outcome, _ = self.record(d.NOT_INTERESTED)
        self.assertIsNone(outcome.customer_id)
        self.m.directory.register_lead.assert_not_called()

    def test_follow_up_call_updates_the_existing_opportunity(self):
        follow_up_id = uuid.uuid4()
        self.call.follow_up_id = follow_up_id
        self.m.directory.register_lead.return_value = registered(False)
        self.record(d.FOLLOW_UP_REQUIRED)
        self.m.leads_services.update_follow_up_from_call.assert_called_once()
        self.assertEqual(
            self.m.leads_services.update_follow_up_from_call.call_args.args[0], follow_up_id
        )
        self.m.leads_services.open_opportunity.assert_not_called()

    def test_same_outcome_again_is_a_retry(self):
        existing = SimpleNamespace(outcome=d.INTERESTED)
        self.m.CallOutcome.objects.filter.return_value.first.return_value = existing
        self.assertEqual(self.record(d.INTERESTED), (existing, False))
        self.m.directory.register_lead.assert_not_called()
        self.m.CallOutcome.objects.create.assert_not_called()
        self.m.end_wrap_up.assert_not_called()

    def test_follow_up_time_is_validated_for_a_new_outcome(self):
        due = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
        self.m.directory.register_lead.return_value = registered(True)
        self.record(d.FOLLOW_UP_REQUIRED, follow_up_due_at=due)
        validate = self.m.leads_services.validate_follow_up_due
        validate.assert_called_once()
        self.assertEqual(validate.call_args.args[0], due)
        # The validated value is the one stored on the opportunity.
        stored = self.m.leads_services.open_opportunity.call_args.kwargs["follow_up_due_at"]
        self.assertIs(stored, validate.return_value)

    def test_a_retry_is_never_refused_for_a_follow_up_time_now_in_the_past(self):
        existing = SimpleNamespace(outcome=d.FOLLOW_UP_REQUIRED)
        self.m.CallOutcome.objects.filter.return_value.first.return_value = existing
        past = datetime(2020, 1, 1, tzinfo=UTC)
        self.assertEqual(
            self.record(d.FOLLOW_UP_REQUIRED, follow_up_due_at=past), (existing, False)
        )
        self.m.leads_services.validate_follow_up_due.assert_not_called()

    def test_a_different_outcome_is_refused(self):
        existing = SimpleNamespace(outcome=d.INTERESTED)
        self.m.CallOutcome.objects.filter.return_value.first.return_value = existing
        with self.assertRaises(Conflict) as raised:
            self.record(d.CLOSED_WITHOUT_SAVING)
        self.assertEqual(raised.exception.code, "outcome_already_recorded")

    def test_ringing_call_is_refused_before_any_directory_work(self):
        self.call.status = lc.RINGING
        with self.assertRaises(d.OutcomeNotAvailable):
            self.record(d.INTERESTED, full_name="Sample Customer")
        self.m.directory.register_lead.assert_not_called()

    def test_consultation_leg_cannot_be_classified(self):
        self.call.leg = lc.LEG_CONSULT
        with self.assertRaises(d.OutcomeNotAvailable):
            self.record(d.GENERAL_ENQUIRY)

    def test_rules_are_checked_before_the_database(self):
        with self.assertRaises(DomainError):
            self.record(d.CLOSED_WITHOUT_SAVING, full_name="Sample Customer")
        self.m.Call.objects.filter.assert_not_called()

    def test_saved_outcome_ends_after_call_work_when_configured(self):
        cfg = mock.Mock(wrap_up_ends_on_outcome=True)
        with mock.patch.object(services, "get_config", return_value=cfg):
            self.record(d.GENERAL_ENQUIRY)
        self.m.end_wrap_up.assert_called_once()
        self.m.end_wrap_up.reset_mock()
        cfg.wrap_up_ends_on_outcome = False
        self.m.CallOutcome.objects.filter.return_value.first.return_value = None
        with mock.patch.object(services, "get_config", return_value=cfg):
            self.record(d.GENERAL_ENQUIRY)
        self.m.end_wrap_up.assert_not_called()


# ---------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------
class OutcomeApiTests(SimpleTestCase):
    def test_routes_are_not_captured_by_the_action_route(self):
        from django.urls import resolve

        for name, suffix in (
            ("calls:agent-call-customer", "customer"),
            ("calls:agent-call-outcome", "outcome"),
        ):
            path = f"/api/v1/agent/calls/{CALL_ID}/{suffix}/"
            self.assertEqual(reverse(name, kwargs={"call_id": CALL_ID}), path)
            self.assertEqual(resolve(path).view_name, name)

    def test_anonymous_and_unauthorised_requests_are_refused(self):
        client = APIClient(enforce_csrf_checks=False)
        for name in ("calls:agent-call-customer", "calls:agent-call-outcome"):
            response = client.get(reverse(name, kwargs={"call_id": CALL_ID}))
            self.assertEqual(response.status_code, 403)
        no_perm = person({"accounts.access_agent_workspace"})
        for view_class, method in (
            (views.AgentCallCustomerView, "get"),
            (views.AgentCallOutcomeView, "get"),
            (views.AgentCallOutcomeView, "post"),
        ):
            response = call_view(view_class, no_perm, method, call_id=CALL_ID)
            self.assertEqual(response.status_code, 403, view_class.__name__)

    def test_another_agents_call_is_not_found(self):
        with mock.patch.object(views.selectors, "own_call", return_value=None) as own:
            for view_class in (views.AgentCallCustomerView, views.AgentCallOutcomeView):
                response = call_view(view_class, AGENT, "get", call_id=CALL_ID)
                self.assertEqual(response.status_code, 404)
        own.assert_called_with(CALL_ID, AGENT_ID)

    def test_unknown_caller_is_unidentified_and_nothing_is_created(self):
        with (
            mock.patch.object(views.selectors, "own_call", return_value=a_call()),
            mock.patch.object(
                views.directory,
                "identify_caller",
                return_value=Identification(directory_ports.UNIDENTIFIED),
            ) as ident,
        ):
            response = call_view(views.AgentCallCustomerView, AGENT, "get", call_id=CALL_ID)
        self.assertEqual(
            response.data,
            {"identified": False, "state": directory_ports.UNIDENTIFIED, "customer": None},
        )
        ident.assert_called_once_with(NUMBER, test_call=False)

    def test_test_call_never_consults_the_directory(self):
        from apps.customer_directory import services as directory_services

        with mock.patch.object(directory_services, "get_directory") as get_directory:
            result = directory_services.identify_caller(NUMBER, test_call=True)
        self.assertEqual(result.state, directory_ports.NOT_CHECKED_TEST)
        get_directory.assert_not_called()

    def test_identified_caller_payload_discloses_no_contact_data(self):
        body = caller_payload(identified())
        self.assertEqual(body["state"], directory_ports.IDENTIFIED)
        self.assertEqual(
            set(body["customer"]),
            {
                "reference",
                "display_name",
                "customer_type",
                "lifecycle_stage",
                "status",
                "preferred_language",
                "customer_id",
            },
        )

    def test_caller_links_only_to_one_active_local_customer(self):
        """B044: navigation to the customer only when the number resolved to one active record."""
        self.assertEqual(caller_payload(identified())["customer"]["customer_id"], str(CUSTOMER_ID))
        for status in ("archived", "merged"):
            identity = CallerIdentity(
                REFERENCE, "Sample", "individual", "lead", status, "ar", CUSTOMER_ID
            )
            body = caller_payload(Identification(directory_ports.IDENTIFIED, identity))
            self.assertIsNone(body["customer"]["customer_id"])
        # A directory without a local record (future adapter) never yields a guessed link.
        identity = CallerIdentity(REFERENCE, "Sample", "individual", "lead", "active", "ar", None)
        body = caller_payload(Identification(directory_ports.IDENTIFIED, identity))
        self.assertIsNone(body["customer"]["customer_id"])
        for state in (
            directory_ports.UNIDENTIFIED,
            directory_ports.UNAVAILABLE,
            directory_ports.NOT_CHECKED_TEST,
        ):
            self.assertIsNone(caller_payload(Identification(state))["customer"])

    def test_post_delegates_with_the_signed_in_agent(self):
        recorded = SimpleNamespace(
            pk=uuid.uuid4(),
            call_id=CALL_ID,
            outcome=d.CLOSED_WITHOUT_SAVING,
            customer_id=None,
            customer_reference="",
            registration="",
            customer_created=False,
            note="",
            recorded_at=datetime(2026, 12, 13, tzinfo=UTC),
        )
        with (
            mock.patch.object(
                views.services, "record_call_outcome", return_value=(recorded, True)
            ) as rec,
            mock.patch.object(views.leads_selectors, "opportunity_for_call", return_value=None),
        ):
            response = call_view(
                views.AgentCallOutcomeView,
                AGENT,
                "post",
                {"outcome": d.CLOSED_WITHOUT_SAVING},
                call_id=CALL_ID,
            )
        self.assertEqual(response.status_code, 201)
        self.assertIs(rec.call_args.args[0], AGENT)
        self.assertEqual(rec.call_args.kwargs["outcome"], d.CLOSED_WITHOUT_SAVING)
        self.assertEqual(response.data["outcome"]["customer_reference"], "")

    def test_invalid_outcome_is_rejected_by_validation(self):
        with mock.patch.object(views.services, "record_call_outcome") as rec:
            response = call_view(
                views.AgentCallOutcomeView, AGENT, "post", {"outcome": "completed"}, call_id=CALL_ID
            )
        self.assertEqual(response.status_code, 400)
        rec.assert_not_called()

    def test_outcome_payload(self):
        self.assertIsNone(outcome_payload(None))


# ---------------------------------------------------------------------------------------------
# Lead management service
# ---------------------------------------------------------------------------------------------
class OpportunityServiceTests(SimpleTestCase):
    def test_vocabulary_validation(self):
        for field, value in (("kind", "vip"), ("source_channel", "fax")):
            values = {"kind": leads_v.KIND_ENQUIRY, "source_channel": leads_v.CHANNEL_INBOUND_CALL}
            values[field] = value
            with self.subTest(field=field), self.assertRaises(DomainError):
                leads_services.open_opportunity(
                    customer_id=CUSTOMER_ID, owner=AGENT, created_by=AGENT, **values
                )
        with self.assertRaises(DomainError):
            leads_services.open_opportunity(
                customer_id=CUSTOMER_ID,
                kind=leads_v.KIND_ENQUIRY,
                source_channel=leads_v.CHANNEL_INBOUND_CALL,
                owner=AGENT,
                created_by=AGENT,
                interest_summary="x" * (leads_v.INTEREST_MAX_LENGTH + 1),
            )

    def test_one_opportunity_per_call(self):
        existing = SimpleNamespace(pk=uuid.uuid4())
        with (
            mock.patch.object(leads_services, "Opportunity") as model,
            # open_opportunity runs in its own (nested) transaction since 2026-12-18.
            mock.patch.object(leads_services.transaction, "atomic"),
        ):
            model.objects.filter.return_value.first.return_value = existing
            result = leads_services.open_opportunity(
                customer_id=CUSTOMER_ID,
                kind=leads_v.KIND_ENQUIRY,
                source_channel=leads_v.CHANNEL_INBOUND_CALL,
                owner=AGENT,
                created_by=AGENT,
                origin_call=a_call(),
            )
        self.assertIs(result, existing)
        model.return_value.save.assert_not_called()

    def test_won_is_reserved_for_order_confirmation(self):
        self.assertIn(leads_v.WON, leads_v.STATUSES)
        import inspect

        # `won` is set only from a native order of the Engagement Center, the authoritative order
        # system for direct sales (B041, BD-10 default): mark_won is the only place.
        source = inspect.getsource(leads_services)
        self.assertEqual(source.count("v.WON"), 1)
        self.assertIn("v.WON", inspect.getsource(leads_services.mark_won))
