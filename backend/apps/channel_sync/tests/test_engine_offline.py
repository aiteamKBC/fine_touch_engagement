"""Synchronisation engine (B040 / T028): canonical hashing, the mass-tombstone guard, read-only
source sessions (owner credentials refused for recurring sync), identity resolution (D3),
product matching helpers (D11) and the outbound customer outbox.

Offline: database cursors, connections and ORM queries are mocked. No query reaches any
database, and nothing connects to a channel database.
"""

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from uuid import UUID

from django.test import SimpleTestCase, override_settings

from apps.channel_mirror import spec as s
from apps.channel_sync import engine, identity, matcher, outbound, source_db

TABLE = s.Table(
    name="sample",
    source="sample",
    pk=s.BIGINT,
    columns=(s.Column("title", s.TEXT), s.Column("price", s.MONEY), s.Column("at", s.TS)),
)
CHANNEL = s.Channel(code="kent_wnl", schema="src_kent_wnl", model_prefix="Wnl", tables=(TABLE,))


class RowHashTests(SimpleTestCase):
    def test_hash_is_stable_and_sensitive_to_every_value(self):
        row = (1, "Vase", Decimal("10.50"), datetime(2026, 12, 1, tzinfo=UTC))
        self.assertEqual(engine.row_hash(TABLE, row), engine.row_hash(TABLE, tuple(row)))
        for changed in (
            (2, *row[1:]),
            (1, "Bowl", *row[2:]),
            (1, "Vase", Decimal("10.51"), row[3]),
            (*row[:3], datetime(2026, 12, 2, tzinfo=UTC)),
        ):
            with self.subTest(changed=changed):
                self.assertNotEqual(engine.row_hash(TABLE, row), engine.row_hash(TABLE, changed))

    def test_row_width_must_match_the_spec(self):
        with self.assertRaises(ValueError):
            engine.row_hash(TABLE, (1, "Vase"))

    def test_unsupported_values_are_refused_not_stringified(self):
        with self.assertRaises(TypeError):
            engine.row_hash(TABLE, (1, "Vase", object(), None))

    def test_canonical_forms(self):
        self.assertEqual(engine._canonical(Decimal("1.10")), "1.10")
        self.assertEqual(engine._canonical(date(2026, 1, 2)), "2026-01-02")
        uid = UUID("0190c0de-0000-7000-8000-000000000001")
        self.assertEqual(engine._canonical(uid), str(uid))

    def test_table_hash_ignores_row_order_but_not_content(self):
        pairs = [(1, "a"), (2, "b"), (3, "c")]
        self.assertEqual(engine.table_hash(pairs), engine.table_hash(reversed(pairs)))
        self.assertNotEqual(engine.table_hash(pairs), engine.table_hash(pairs[:2]))
        self.assertNotEqual(
            engine.table_hash(pairs), engine.table_hash([(1, "a"), (2, "b"), (3, "x")])
        )


class SqlBuilderTests(SimpleTestCase):
    def test_upsert_skips_unchanged_rows_and_revives_tombstones(self):
        sql = engine._upsert_sql(CHANNEL, TABLE, 2)
        self.assertIn('INSERT INTO "src_kent_wnl"."sample"', sql)
        self.assertIn("ON CONFLICT (id) DO UPDATE", sql)
        self.assertIn("WHERE m.sync_row_hash IS DISTINCT FROM EXCLUDED.sync_row_hash", sql)
        self.assertIn("OR m.sync_deleted_at IS NOT NULL", sql)
        self.assertEqual(sql.count("%s"), 2 * 6)  # id, 3 columns, hash, xid per row

    def test_source_select_reads_only_the_allow_listed_columns(self):
        self.assertEqual(
            engine.source_select(TABLE), 'SELECT "id", "title", "price", "at" FROM public."sample"'
        )

    def test_identifiers_are_quoted(self):
        self.assertEqual(engine._q('we"ird'), '"we""ird"')

    def test_unknown_channel_is_refused(self):
        with self.assertRaises(engine.DomainError):
            engine.channel_spec("other_shop")


class MassTombstoneGuardTests(SimpleTestCase):
    """The guard runs on the comparison plan, before any write (hardening 2026-12-16)."""

    def test_a_source_that_suddenly_lost_most_rows_is_refused(self):
        with self.assertRaises(engine.MassTombstoneRefused):
            engine.check_mass_tombstone(TABLE, live=100, missing=60, allow_mass=False)

    def test_ordinary_deletions_pass(self):
        engine.check_mass_tombstone(TABLE, live=100, missing=3, allow_mass=False)

    def test_small_tables_and_explicit_permission_pass_the_guard(self):
        engine.check_mass_tombstone(TABLE, live=6, missing=5, allow_mass=False)  # below minimum
        engine.check_mass_tombstone(TABLE, live=100, missing=90, allow_mass=True)

    def test_refusal_happens_before_any_mirror_write(self):
        session = SimpleNamespace(conn=None)
        with (
            mock.patch.object(engine, "read_table", return_value=[]),
            mock.patch.object(
                engine, "_mirror_state", return_value={str(i): ("h", False) for i in range(50)}
            ),
            mock.patch.object(engine, "apply_rows") as apply_rows,
            mock.patch.object(engine, "tombstone_keys") as tombstone,
            mock.patch.object(engine.Discrepancy.objects, "bulk_create") as evidence,
            self.assertRaises(engine.MassTombstoneRefused),
        ):
            engine.full_table(
                session, CHANNEL, None, TABLE, run=None, allow_mass=False, now=None, cause="x"
            )
        apply_rows.assert_not_called()
        tombstone.assert_not_called()
        evidence.assert_not_called()


class FakeConnection:
    def __init__(self, read_only="on", owner=False, installed=False):
        self.result = (read_only, 1234, installed, owner)
        self.rolled_back = self.closed = False
        self.statements = []

    @contextmanager
    def cursor(self):
        conn = self

        class Cursor:
            def execute(self, sql, params=None):
                conn.statements.append(sql)

            def fetchone(self):
                return conn.result if "current_setting" in conn.statements[-1] else (7,)

        yield Cursor()

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


@override_settings(
    FTEC_CHANNEL_SYNC_URLS={
        "kent_wnl": "postgresql://reader@example.invalid/db",
        "kent_fine_touch": "",
    },
    FTEC_CHANNEL_SNAPSHOT_URLS={"kent_fine_touch": "postgresql://owner@example.invalid/db"},
)
class SourceSessionTests(SimpleTestCase):
    def _open(self, conn, code="kent_wnl", **kwargs):
        with (
            mock.patch.object(source_db.psycopg, "connect", return_value=conn) as connect,
            source_db.open_snapshot(code, **kwargs) as session,
        ):
            pass
        return session, connect

    def test_session_is_read_only_and_always_rolled_back(self):
        conn = FakeConnection()
        session, connect = self._open(conn)
        self.assertIn("default_transaction_read_only=on", connect.call_args.kwargs["options"])
        self.assertTrue(conn.read_only)
        self.assertTrue(conn.rolled_back and conn.closed)
        self.assertEqual(session.horizon_xid, 1234)
        self.assertFalse(
            any(
                sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "CREATE"))
                for sql in conn.statements
            )
        )

    def test_a_writable_session_is_refused(self):
        conn = FakeConnection(read_only="off")
        with self.assertRaises(source_db.SourceNotReadOnly):
            self._open(conn)
        self.assertTrue(conn.rolled_back and conn.closed)

    def test_owner_credentials_are_refused_for_recurring_sync(self):
        conn = FakeConnection(owner=True)
        with self.assertRaises(source_db.OwnerCredentialsRefused):
            self._open(conn)

    def test_the_snapshot_url_is_used_only_for_the_explicit_one_time_snapshot(self):
        with self.assertRaises(source_db.SourceNotConfigured):
            source_db._url("kent_fine_touch", source_db.PURPOSE_SYNC, allow_owner_once=True)
        with self.assertRaises(source_db.SourceNotConfigured):
            source_db._url(
                "kent_fine_touch", source_db.PURPOSE_SNAPSHOT_ONCE, allow_owner_once=False
            )
        self.assertIn(
            "owner@",
            source_db._url(
                "kent_fine_touch", source_db.PURPOSE_SNAPSHOT_ONCE, allow_owner_once=True
            ),
        )

    def test_a_dedicated_reader_url_takes_precedence(self):
        url = source_db._url("kent_wnl", source_db.PURPOSE_SNAPSHOT_ONCE, allow_owner_once=True)
        self.assertIn("reader@", url)


class IdentityHelperTests(SimpleTestCase):
    def test_egyptian_mobile_numbers_are_normalised(self):
        for raw in ("01012345678", "1012345678", "201012345678", "٠١٠١٢٣٤٥٦٧٨", " 010 1234 5678 "):
            with self.subTest(raw=raw):
                self.assertEqual(identity.egyptian_phone(raw), "+201012345678")

    def test_uncertain_numbers_are_not_guessed(self):
        for raw in ("", None, "123", "0101234567", "01312345678", "02 2345 6789"):
            with self.subTest(raw=raw):
                self.assertIsNone(identity.egyptian_phone(raw))

    def test_name_conflicts(self):
        self.assertFalse(identity.names_conflict("Ahmed Ali", "ahmed hassan"))
        self.assertTrue(identity.names_conflict("Ahmed Ali", "Mona Samir"))
        self.assertFalse(identity.names_conflict("أحمد علي", "احمد"))  # hamza folded
        self.assertFalse(identity.names_conflict("Ahmed", "أحمد"))  # different scripts: unknown
        self.assertFalse(identity.names_conflict("", "Mona"))

    def test_no_test_classification_helper_remains(self):
        """B042 final decision: nothing classifies a record as a test automatically."""
        self.assertFalse(hasattr(identity, "has_test_signs"))
        self.assertFalse(hasattr(identity, "test_suspicion"))


def _identity(**extra):
    values = {
        "channel": "kent_fine_touch",
        "reference_type": "account",
        "external_id": "acc-1",
        "entity": "account",
        "name": "Sample Person",
        "phone_raw": "01012345678",
        "email_raw": "",
    }
    values.update(extra)
    return identity.Identity(**values)


class IdentityDecisionTests(SimpleTestCase):
    """D3 as revised by B042 (2026-12-28): link on a single active phone owner (a differently
    spelled name is evidence only); genuine conflicts go to review; no test classification."""

    OWNER = UUID("0190c0de-0000-7000-8000-0000000000aa")

    def _decide(self, ident, phone_owners=(), email_owners=(), customer=None):
        contact_qs = mock.Mock()
        contact_qs.filter.return_value.values_list.return_value = list(phone_owners)
        customer_qs = mock.Mock()
        customer_qs.filter.return_value.only.return_value.first.return_value = customer
        with (
            mock.patch.object(identity, "ContactPoint", SimpleNamespace(objects=contact_qs)),
            mock.patch.object(identity, "Customer", SimpleNamespace(objects=customer_qs)),
            mock.patch.object(identity, "_email_owners", return_value=set(email_owners)),
        ):
            return identity.decide(ident)

    def _customer(self, name="Sample Person", status="active"):
        return SimpleNamespace(status=status, full_name=name, organization_name="")

    def test_test_like_records_are_ordinary_records(self):
        """B042 §1: test words in names or e-mails change nothing."""
        ident = _identity(name="test user", email_raw="demo@example.com")
        decision = self._decide(ident, phone_owners=[self.OWNER], customer=self._customer())
        self.assertEqual((decision.action, decision.customer_id), ("link", self.OWNER))
        self.assertEqual(self._decide(_identity(name="test user")).action, "create")

    def test_differently_spelled_name_links_to_the_phone_owner(self):
        """B042 final decision: a name difference never creates a duplicate customer."""
        decision = self._decide(
            _identity(name="Sample Person"), [self.OWNER], customer=self._customer("Mona Samir")
        )
        self.assertEqual((decision.action, decision.customer_id), ("link", self.OWNER))
        self.assertIn("name_differs", decision.evidence)

    def test_single_owner_with_compatible_name_is_linked(self):
        decision = self._decide(_identity(), [self.OWNER], customer=self._customer("sample"))
        self.assertEqual((decision.action, decision.customer_id), ("link", self.OWNER))

    def test_unknown_phone_creates_a_customer(self):
        self.assertEqual(self._decide(_identity()).action, "create")

    def test_uncertain_cases_are_never_merged(self):
        cases = (
            ("multiple_candidates", dict(phone_owners=[self.OWNER, UUID(int=2)])),
            (
                "conflicting_evidence",
                dict(phone_owners=[self.OWNER], customer=self._customer(status="archived")),
            ),
            (
                "email_on_other_customer",
                dict(
                    phone_owners=[self.OWNER], email_owners=[UUID(int=3)], customer=self._customer()
                ),
            ),
            ("email_on_other_customer", dict(email_owners=[UUID(int=3)])),
        )
        for reason, kwargs in cases:
            with self.subTest(reason=reason):
                decision = self._decide(_identity(email_raw="a@example.com"), **kwargs)
                self.assertEqual((decision.action, decision.reason), ("review", reason))
                self.assertIsNone(decision.customer_id)

    def test_missing_or_invalid_phone_goes_to_review(self):
        self.assertEqual(self._decide(_identity(phone_raw="")).reason, "phone_missing")
        self.assertEqual(self._decide(_identity(phone_raw="12")).reason, "phone_invalid")

    def test_evidence_names_signals_never_values(self):
        decision = self._decide(_identity(email_raw="not-an-email"))
        self.assertIn("email_invalid", decision.evidence)
        self.assertNotIn("not-an-email", " ".join(decision.evidence))


class MatcherHelperTests(SimpleTestCase):
    def test_names_are_normalised_across_spelling_variants(self):
        self.assertEqual(matcher.norm("طقم  أكواب!"), matcher.norm("طقم اكواب"))
        self.assertEqual(matcher.norm("Gold VASE"), "gold vase")
        self.assertEqual(matcher.norm(None), "")

    def test_image_base_strips_cdn_suffixes(self):
        self.assertEqual(matcher.image_base("https://cdn.example/a/vase_ab12cd3.jpg?w=200"), "vase")
        self.assertEqual(matcher.image_base(None), "")


class OutboundTests(SimpleTestCase):
    def test_backoff_doubles_and_is_capped(self):
        self.assertEqual(outbound.backoff(1), timedelta(seconds=30))
        self.assertEqual(outbound.backoff(2), timedelta(seconds=60))
        self.assertEqual(outbound.backoff(20), outbound.BACKOFF_CAP)

    def test_channels_without_an_api_refuse_delivery(self):
        self.assertIsInstance(outbound.adapter_for("kent_wnl"), outbound.NotConfigured)
        with self.assertRaises(outbound.ChannelApiNotConfigured):
            outbound.adapter_for("kent_wnl").send(None)

    def test_commands_are_only_queued_inside_the_business_transaction(self):
        with self.assertRaises(outbound.DomainError) as error:
            outbound.queue_customer_command(
                target="kent_fine_touch", operation="customer.update", customer_id=None, payload={}
            )
        self.assertEqual(error.exception.code, "outbox_requires_transaction")
        with self.assertRaises(outbound.DomainError) as error:
            outbound.queue_customer_command(
                target="kent_fine_touch", operation="customer.delete", customer_id=None, payload={}
            )
        self.assertEqual(error.exception.code, "invalid_outbound_operation")
