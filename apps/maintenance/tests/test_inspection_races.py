from dataclasses import replace
from unittest import skipUnless
from unittest.mock import Mock

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance.asset_plan_applicability import Judgment, save_applicability
from apps.maintenance.asset_plan_inspections import TriggerChange as C, save_inspections
from apps.maintenance.asset_plan_readiness import _read_once, read_plan_readiness
from apps.maintenance.asset_plan_triggers import save_triggers
from apps.maintenance.models import AssetPlanVersion, InspectionBatch, InspectionCounter, InspectionEntry
from apps.maintenance.readiness_consistency import _checked_read, _coordinates
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests import test_asset_plan_selection as selection
from apps.maintenance.tests.catalog_fixtures import race, while_locked
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_readiness_races import interleave
from apps.maintenance.tests.test_trigger_rules import TIME


class InspectionReadTests(InspectionFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.applicable(self.o)

    def test_stale_inspection_number(self):
        fresh = _read_once(self.asset.pk)
        read = Mock(side_effect=[replace(fresh, inspection_number=1), fresh])
        result = _checked_read(self.asset.pk, read)
        self.assertEqual((read.call_count, result), (2, fresh))

    def test_keeps_changing(self):
        def changing(pk):
            result = _read_once(pk)
            n = result.inspection_number
            self.inspect_save(C(self.o, "save", dict(TIME, basis=f"核对{n}")), number=n)
            return result

        read = Mock(side_effect=changing)
        with self.assertRaises(ValidationError) as caught:
            _checked_read(self.asset.pk, read)
        self.assertEqual((caught.exception.code, read.call_count), ("readiness_changed", 2))

    def test_retry_diagnostic(self):
        def changing(pk):
            result = _read_once(pk)
            if not result.inspection_number:
                self.inspect_save(C(self.o, "save", TIME))
                return replace(result, inspection_number=None, state="无法核实")
            return result

        r = _checked_read(self.asset.pk, changing)
        self.assertEqual((r.inspection_number, r.rows[1].state), (1, "filled"))

    def test_same_number_different_tail(self):
        self.inspect_save(C(self.o, "save", TIME))
        before = _coordinates(self.asset.pk)
        InspectionEntry._writer.all().delete()
        InspectionBatch._writer.all().delete()
        InspectionCounter._writer.all().delete()
        self.inspect_save(C(self.o, "save", TIME))
        after = _coordinates(self.asset.pk)
        self.assertNotEqual(before, after)
        self.assertEqual(before.inspection_number, after.inspection_number)

    def test_read_only(self):
        self.inspect_save(C(self.o, "save", TIME))
        business_rows = selection.SelectionQueryTests.business_rows
        before = business_rows()
        with CaptureQueriesContext(connection) as queries:
            r = read_plan_readiness(self.asset.pk)
        sql = [q["sql"].strip().upper() for q in queries]
        self.assertTrue(all(s.startswith(("SELECT ", "BEGIN", "COMMIT", "SET TRANSACTION ")) for s in sql))
        self.assertFalse(any("FOR UPDATE" in s or "FOR NO KEY UPDATE" in s for s in sql))
        self.assertEqual(business_rows(), before)
        with self.assertNumQueries(0):
            self.assertEqual(r.rows[1].state, "filled")

    def test_bounded_queries(self):
        def create(code, choice):
            pk = self.make_asset(code).pk
            self.save(choice, asset_id=pk)
            version = AssetPlanVersion.objects.get(plan__asset_id=pk)
            ids = tuple(version.items.order_by("position").values_list("pk", flat=True))
            save_applicability(pk, draft_number=1, expected_number=0, actor=self.actor, reason="复核",
                               changes=tuple(Judgment(i, "applicable", "观察") for i in ids))
            return pk, ids

        def count(pk, ids, n):
            params = dict(TIME, basis=f"手册{n}")
            changes = [C(ids[0], "save", params)]
            if len(ids) > 1:
                changes.append(C(ids[1], "save", dict(params, rule="calendar", frequency="daily")))
            save_inspections(pk, draft_number=1, expected_number=n, expected_review_number=1, changes=tuple(changes),
                             actor=self.peer, change_reason="复核")
            with CaptureQueriesContext(connection) as queries:
                report = read_plan_readiness(pk)
            self.assertEqual(report.inspection_state, "已齐")
            return len(queries)

        small = create("small", replace(self.choice, item_ids=(self.daily,)))
        item = self.draft.items[1]
        second = replace(item, catalog_item_id=self.catalog_a.items.get(task_id="O-1").pk)
        choice = self.publish(replace(self.draft, items=(item, second)), self.daily, second.catalog_item_id)
        big = create("big", choice)
        baseline = count(*small, 0)
        more_rows = count(*big, 0)
        for n in range(1, 5):
            more_batches = count(*small, n)
        self.assertEqual((more_rows, more_batches), (baseline, baseline))


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent commits")
class InspectionRaceTests(InspectionFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.applicable(self.m, self.o)

    def write(self):
        return self.inspect_save(C(self.o, "save", TIME))

    def test_same_number(self):
        self.add_other()
        self.applicable(self.o, self.other_o)

        def attempt(pk, actor, number):
            data = dict(TIME, basis=f"依据{number}")
            if pk == self.other_o:
                data.update(rule="calendar", frequency="weekly")
            try:
                self.inspect_save(C(pk, "save", data), number=number, actor=actor)
            except ValidationError as exc:
                self.assertEqual(exc.params, {"draft_number": 2, "review_number": 1, "number": number + 1})
                return exc.code
            return "saved"

        for n in (0, 1):
            outcomes = race(lambda: attempt(self.o, self.actor, n), lambda: attempt(self.other_o, self.peer, n))
            self.assertCountEqual(outcomes, ["saved", "inspection_conflict"])
            self.assertEqual((InspectionBatch.objects.count(), InspectionEntry.objects.count()), (n + 1, n + 1))

    def test_different_roles(self):
        def maintenance():
            return save_triggers(self.asset.pk, draft_number=1, expected_number=0, expected_review_number=1,
                                 changes=(C(self.m, "save", TIME),), change_reason="维护", actor=self.actor)

        race(maintenance, self.write)
        fresh = read_plan_readiness(self.asset.pk)
        self.assertEqual((fresh.config_number, fresh.inspection_number), (1, 1))
        self.assertEqual(tuple(r.state for r in fresh.rows), ("filled", "filled"))
        self.assertEqual(fresh.state, "本阶段资料已齐")

    def loses(self, first, code="inspection_conflict"):
        with self.assertRaises(ValidationError) as caught:
            while_locked(first, self.write)
        self.assertEqual(caught.exception.code, code)
        self.assertFalse(InspectionBatch.objects.exists())

    def test_stale_writer(self):
        self.loses(lambda: self.applicable(self.m, expected=1))

    def test_draft_first(self):
        self.loses(lambda: self.save(self.both, expected_number=1))

    def test_replacement_first(self):
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        self.loses(lambda: self.resolve(2), code="inspection_stale_template")

    def test_snapshot(self):
        before = read_plan_readiness(self.asset.pk)
        during, fresh = interleave(self.asset.pk, self.write)
        self.assertEqual((during, fresh.inspection_number), (before, before.inspection_number + 1))
        self.assertEqual((during.rows[1].state, fresh.rows[1].state), ("empty", "filled"))

    def test_enclosing_transaction(self):
        with transaction.atomic():
            self.asset.refresh_from_db()
            during, fresh = interleave(self.asset.pk, self.write)
            self.assertEqual(during, fresh)
            self.assertEqual(during.inspection_number, 1)
