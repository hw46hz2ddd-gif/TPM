"""Commit on an independent connection while the reader is inside its batch."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from threading import Event
from unittest import skipUnless
from unittest.mock import patch

from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import legacy_preflight as service
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.legacy_preflight import preflight_legacy_plans
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.test_legacy_drafts import LegacyFixture, OPERATOR
from apps.maintenance.tests.test_legacy_rows import ROW
from apps.maintenance.tests.test_trigger_rules import TIME


class BatchRaces(LegacyFixture):
    def setUp(self):
        super().setUp()
        self.b = self.make_asset("B")
        self.catalog_id = self.catalog_a.pk
        self.rows = (ROW, replace(ROW, asset_code="B", row_number=3), replace(OPERATOR, row_number=4),
                     replace(ROW, asset_code="X", row_number=5))

    def report(self):
        return preflight_legacy_plans(catalog_id=self.catalog_id, rows=self.rows)

    def interleave(self, write, *, changes=True):
        before = self.report()
        selected = Event()

        def writer():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                    cursor.execute("SET statement_timeout = '10s'")
                if not selected.wait(10):
                    raise AssertionError("No batch SELECT")
                write()
            finally:
                connections.close_all()

        def pause(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if read.call_count and not selected.is_set() and sql.lstrip().upper().startswith("SELECT "):
                selected.set()
                future.result(timeout=20)
            return result

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(writer)
            try:
                with (transaction.atomic() if self.outer else nullcontext(),
                      patch.object(service, "read_batch", wraps=service.read_batch) as read,
                      CaptureQueriesContext(connection) as queries, connection.execute_wrapper(pause)):
                    during = self.report()
                self.assertTrue(selected.is_set())
            finally:
                selected.set()
            future.result(timeout=20)
        fresh = self.report()
        self.assertEqual(during, fresh if self.outer else before)
        self.assertEqual(read.call_count, 2 if self.outer else 1)
        statements = [q["sql"].upper() for q in queries]
        setup = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        if self.outer:
            self.assertFalse(any("SET TRANSACTION" in s for s in statements))
        else:
            self.assertLess(statements.index(setup), next(i for i, s in enumerate(statements) if s.startswith("SELECT")))
        if changes:
            self.assertNotEqual(before, fresh)
        return before, fresh

    def test_change_code(self):
        def rename():
            self.asset.asset_code = "C"
            self.asset.save()
        _, fresh = self.interleave(rename)
        self.assertEqual([g.asset.id for g in fresh.groups], [self.b.pk])

    def test_new_code(self):
        before, fresh = self.interleave(lambda: self.make_asset("X"))
        self.assertEqual((len(before.unassigned), len(fresh.unassigned)), (1, 0))

    def test_first_draft(self):
        _, fresh = self.interleave(lambda: self.save(self.both, asset_id=self.b.pk))
        self.assertEqual(fresh.groups[1].header.draft_number, 1)

    def test_review(self):
        self.interleave(lambda: self.applicable(self.o))

    def test_configuration(self):
        self.applicable(self.m)
        self.interleave(lambda: self.configure(self.m))

    def test_inspection(self):
        self.applicable(self.o)
        self.interleave(lambda: self.inspect_save(TriggerChange(self.o, "save", TIME)))

    def test_exemption(self):
        self.review(Judgment(self.m, "excluded", "不需要"))
        self.interleave(self.exempt)

    def test_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.interleave(lambda: self.resolve(2))

    def test_resubmission(self):
        catalog = self.catalog(("001", "读数"), ("002", "补充"))
        self.catalog_id = catalog.pk
        self.decide(self.start(catalog), passed=False)
        before, fresh = self.interleave(lambda: self.start(catalog, 1), changes=False)
        self.assertEqual((before.approved, fresh.approved), (None, None))

    def test_business_approval(self):
        catalog = self.catalog(("001", "读数"), ("002", "补充"))
        self.catalog_id = catalog.pk
        review = self.start(catalog)
        self.decide(review)
        _, fresh = self.interleave(lambda: self.decide(review, "business"))
        self.assertEqual(fresh.groups[0].rows[0].draft.state, "目录版本待核")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class SnapshotTests(BatchRaces, TransactionTestCase):
    outer = False


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class OuterTransactionTests(BatchRaces, TransactionTestCase):
    outer = True

    def test_manual_transaction(self):
        connection.set_autocommit(False)
        try:
            with CaptureQueriesContext(connection) as queries:
                self.report()
            self.assertFalse(connection.get_autocommit())
            self.assertTrue(all(q["sql"].upper().startswith("SELECT ") for q in queries))
        finally:
            connection.rollback()
            connection.set_autocommit(True)
