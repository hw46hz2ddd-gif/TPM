from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from unittest import skipUnless
from uuid import UUID

from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance.asset_maintenance_exemption import save_exemption
from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange, save_triggers
from apps.maintenance.models import AssetPlanVersion
from apps.maintenance.readiness_results import ReadinessReport
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests import test_asset_plan_selection as selection
from apps.maintenance.tests.test_trigger_rules import TIME
from apps.maintenance.tests.test_trigger_writes import WriteFixture


def interleave(
    asset_id: UUID, write: Callable[[], object]
) -> tuple[ReadinessReport, ReadinessReport]:
    """Pause the reader after its first SELECT until an independent writer commits."""
    selected = Event()

    def writer():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SET statement_timeout = '10s'")
            if not selected.wait(10):
                raise AssertionError("Reader never reached its first SELECT")
            write()
        finally:
            connections.close_all()

    def pause(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if not selected.is_set() and sql.lstrip().upper().startswith("SELECT "):
            selected.set()
            future.result(timeout=20)
        return result

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(writer)
        try:
            with connection.execute_wrapper(pause):
                during = read_plan_readiness(asset_id)
            if not selected.is_set():
                raise AssertionError("Reader did not issue a SELECT")
        finally:
            selected.set()
        future.result(timeout=20)
    return during, read_plan_readiness(asset_id)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class ConcurrentReadTests(WriteFixture, TransactionTestCase):
    def check_commit(self, write, asset=None):
        pk = (asset or self.asset).pk
        before = read_plan_readiness(pk)
        during, fresh = interleave(pk, write)
        self.assertEqual(during, before)
        self.assertNotEqual(before, fresh)
        self.assertEqual(fresh, read_plan_readiness(pk))
        return fresh

    def test_repeatable_read(self):
        r = self.check_commit(lambda: self.save(self.both, expected_number=1))
        self.assertEqual((r.draft_number, r.review_number), (2, 0))

    def test_new_selection_during_first_read(self):
        other = self.make_asset("new")
        r = self.check_commit(lambda: self.save(self.both, asset_id=other.pk), other)
        self.assertEqual(r.draft_number, 1)

    def test_review(self):
        r = self.check_commit(lambda: self.applicable(self.o, expected=1))
        self.assertEqual((r.review_number, r.operator), (2, "判断已齐"))

    def test_configuration(self):
        r = self.check_commit(self.write)
        self.assertEqual((r.config_number, r.rows[0].state), (1, "partial"))

    def test_exemption(self):
        self.review(Judgment(self.m, "excluded", "无部件"), expected_number=1)
        r = self.check_commit(lambda: save_exemption(
            self.asset.pk, draft_number=1, expected_number=0, expected_review_number=2,
            action="record", actor=self.peer, reason="仅需点检", reference="X", change_reason="复核",
        ))
        self.assertEqual((r.exemption_number, r.maintenance), (1, "已齐"))

    def test_replacement(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        r = self.check_commit(lambda: self.resolve(2))
        self.assertEqual(r.state, "须重选")

    def test_outer_read_committed_retries(self):
        def rename():
            self.asset.name = "新设备名"
            self.asset.save()

        with transaction.atomic():
            self.asset.refresh_from_db()
            with CaptureQueriesContext(connection) as queries:
                during, fresh = interleave(self.asset.pk, rename)
            self.assertEqual(during, fresh)
            self.assertEqual(during.asset.name, "新设备名")
            self.assertFalse(any("SET TRANSACTION" in q["sql"] for q in queries))

    def test_manual_transaction_keeps_ownership(self):
        connection.set_autocommit(False)
        try:
            self.asset.refresh_from_db()
            read_plan_readiness(self.asset.pk)
            self.assertFalse(connection.get_autocommit())
        finally:
            connection.rollback()
            connection.set_autocommit(True)


class ReadOnlyTests(WriteFixture, TransactionTestCase):
    def test_write_visible_next_read(self):
        before = read_plan_readiness(self.asset.pk)
        self.write()
        fresh = read_plan_readiness(self.asset.pk)
        self.assertNotEqual(before, fresh)
        self.assertEqual(fresh.config_number, 1)
        self.assertEqual(fresh, read_plan_readiness(self.asset.pk))

    def test_no_business_writes(self):
        business_rows = selection.SelectionQueryTests.business_rows
        before_rows = business_rows()
        r = read_plan_readiness(self.asset.pk)
        self.assertEqual(business_rows(), before_rows)
        with self.assertNumQueries(0):
            self.assertIn("仅核对本阶段资料", repr(r))

    def test_no_row_locks(self):
        with CaptureQueriesContext(connection) as queries:
            read_plan_readiness(self.asset.pk)
        sql = [q["sql"].strip().upper() for q in queries]
        self.assertIn("BEGIN", sql)
        self.assertIn("COMMIT", sql)
        self.assertTrue(all(s.startswith(("SELECT ", "BEGIN", "COMMIT", "SET TRANSACTION ")) for s in sql))
        self.assertFalse(any("FOR UPDATE" in s or "FOR NO KEY UPDATE" in s for s in sql))
        if connection.vendor == "postgresql":
            self.assertIn("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY", sql)

    def test_query_growth(self):
        def count(pk):
            with CaptureQueriesContext(connection) as queries:
                report = read_plan_readiness(pk)
            self.assertEqual(report.state, "本阶段资料已齐")
            return len(queries)

        def create(code, choice):
            asset = self.make_asset(code)
            self.save(choice, asset_id=asset.pk)
            version = AssetPlanVersion.objects.get(plan__asset=asset)
            ids = tuple(version.items.values_list("pk", flat=True))
            save_applicability(asset.pk, draft_number=1, expected_number=0, actor=self.actor,
                               reason="复核", changes=tuple(Judgment(pk, "applicable", "手册") for pk in ids))
            return asset.pk, ids

        def configure(asset_id, ids, number):
            changes = tuple(TriggerChange(pk, "save", dict(TIME, basis=f"手册{number}")) for pk in ids)
            save_triggers(asset_id, draft_number=1, expected_number=number, expected_review_number=1,
                          actor=self.actor, change_reason="新依据", changes=changes)

        small, one = create("small", self.choice)
        configure(small, one, 0)
        baseline = count(small)
        item = self.draft.items[0]
        items = (item, replace(item, catalog_item_id=self.catalog_a.items.get(task_id="M-1").pk))
        large = self.publish(replace(self.draft, items=items), *(i.catalog_item_id for i in items))
        big, many = create("big", large)
        configure(big, many, 0)
        more_items = count(big)
        for number in range(1, 5):
            configure(small, one, number)
        more_history = count(small)
        self.assertEqual((more_items, more_history), (baseline, baseline))
