from dataclasses import asdict, fields, is_dataclass
from uuid import uuid4

from django.db import connection
from django.db.models import Model, QuerySet
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance import asset_plan_simulation as simulation
from apps.maintenance.asset_plan_activation_gaps import GapReport, read_plan_activation_gaps as read
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import (
    AssetPlan, AssetPlanVersion, ExemptionCounter, ExemptionRecord, InspectionBatch, InspectionCounter,
    PlanReviewCounter, PlanReviewDecision, PlanReviewRound, TriggerBatch, TriggerCounter,
)
from apps.maintenance.simulation_chain import RoundKey
from apps.maintenance.tests.simulation_fixtures import P100Fixture, SHIFT, SimulationFixture
from apps.workorders.models import WorkOrder


class ReadOnly:
    def assert_frozen(self, value):
        self.assertNotIsInstance(value, (dict, list, set, Model, QuerySet, RoundKey))
        if is_dataclass(value):
            self.assertTrue(value.__dataclass_params__.frozen)
            forbidden = {"approved", "executable", "can_activate", "expected", "edit_round", "can_dispatch"}
            for field in fields(value):
                self.assertNotIn(field.name, forbidden)
                self.assert_frozen(getattr(value, field.name))
        elif isinstance(value, tuple):
            for child in value:
                self.assert_frozen(child)

    def counts(self):
        return tuple(m.objects.count() for m in (
            AssetPlan, AssetPlanVersion, ExemptionCounter, ExemptionRecord, InspectionBatch, InspectionCounter,
            PlanReviewCounter, PlanReviewDecision, PlanReviewRound, TriggerBatch, TriggerCounter, WorkOrder,
        ))

    def check_read(self, pk):
        before = self.counts()
        with CaptureQueriesContext(connection) as queries:
            first, second = read(pk), read(pk)
        self.assertIsInstance(first, GapReport)
        self.assertEqual(before, self.counts())
        self.assertGreater(len(queries), 0)
        for query in queries:
            sql = query["sql"].strip().upper()
            self.assertTrue(sql.startswith("SELECT "), sql)
            self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")
        with self.assertNumQueries(0):
            self.assert_frozen(first)
            self.assertEqual(asdict(first), asdict(second))
            self.assertIn("未批准、未生效、不可派工", first.scope)
            self.assertTrue(all("尚未核验" in condition for condition in first.formal))
            self.assertEqual(len(first.formal), 4)
        return first


class P100Tests(ReadOnly, P100Fixture, TestCase):
    def test_p100(self):
        prepared, _, _, _ = self.checked_p100()
        self.assertIsNotNone(prepared.expected)
        pk = self.asset.pk
        r = self.check_read(pk)
        h = r.current.header
        self.assertEqual((h.asset.asset_code, h.draft_number, h.review_number, h.config_number, h.inspection_number,
                          h.exemption_number, r.simulation.number, r.simulation.state),
                         ("P-100", 3, 5, 2, 5, 0, 2, "模拟核对完成"))
        self.assertEqual((r.current.state, r.current.counts), ("外部依据待核", (0, 4, 2)))
        self.assertEqual([(g.task_id, g.code) for g in r.current.gaps], [
            ("M01", "calendar"), ("O01", "calendar"), ("O01", "schedule"), ("O01", "overnight")])
        self.assertEqual([dict(g.values)["calendar"] for g in r.current.gaps[:2]], ["C1", "C1"])
        self.assertEqual(dict(r.current.gaps[0].values)["frequency"], "monthly")
        for g in r.current.gaps[2:]:
            self.assertEqual((dict(g.values)["shift"], dict(g.values)["shift_basis"]), ("A", "班末"))
        self.assertEqual(r.comparison.message, "无业务字段变化")

        def revise(n, basis):
            values = dict(SHIFT, basis="点检3", shift_basis=basis)
            self.inspect_save(C(self.o, "save", values), number=n, review=5, expected_round=2)
            return read(pk)

        revised = revise(5, "交接后")
        self.assertEqual(revised.current.counts, (0, 4, 2))
        change, = revised.comparison.business.changes
        self.assertEqual((change.key, change.path, change.old.value, change.new.value), ("o01", "shift_basis", "班末", "交接后"))
        batch = next(d for d in revised.comparison.provenance if d.path == "inspection_number")
        self.assertEqual((batch.old.value, batch.new.value), (5, 6))
        restored = revise(6, "班末")
        self.assertEqual(restored.comparison.message, "无业务字段变化")
        self.assertIn("simulation_unchanged", simulation.prepare_plan_review(pk).blockers)


class BoundaryTests(ReadOnly, SimulationFixture, TestCase):
    def test_device_input_and_excluded(self):
        self.assertEqual(self.error_code(read, uuid4()), "asset_not_found")
        for kwarg in ("draft_number", "snapshot", "verified", "proof"):
            with self.assertRaises(TypeError):
                read(self.asset.pk, **{kwarg: True})
        missing = self.check_read(self.make_asset("B").pk)
        self.assertEqual(missing.current.state, "尚未建稿")
        self.assertFalse(missing.comparison.business.changes)
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        excluded = self.check_read(self.asset.pk)
        self.assertEqual((excluded.current.state, excluded.simulation.state), ("本稿未发现资料缺口", "未模拟送审"))

    def test_read_does_not_unlock_or_repair(self):
        self.ready()
        pk = self.asset.pk
        row = self.seed_round()
        self.assertEqual(self.check_read(pk).simulation.state, "待审")
        self.assertEqual(self.error_code(self.maintain, number=1, expected_round=1), "simulation_locked")
        self.replace_template()
        self.assertEqual(self.check_read(pk).current.state, "须重选")
        simulation.decide_plan_review(pk, key=simulation.prepare_plan_review(pk).latest_key,
                                      action="returned", actor=self.peer, note="请换版")
        self.assertEqual(self.check_read(pk).simulation.state, "退回")
        PlanReviewDecision._writer.filter(round=row).delete()
        self.assertEqual(self.check_read(pk).simulation.state, "最近轮次无法核实")

    def test_partial_damage(self):
        self.ready()
        InspectionCounter._writer.update(number=4)
        self.assertEqual(self.check_read(self.asset.pk).current.counts, (0, 1, 1))

    def test_same_template_additional_row_costs_no_queries(self):
        with CaptureQueriesContext(connection) as two:
            self.assertEqual(len(read(self.asset.pk).current.rows), 2)
        self.save(self.choice, expected_number=1)
        with CaptureQueriesContext(connection) as one:
            self.assertEqual(len(read(self.asset.pk).current.rows), 1)
        self.assertEqual(len(two), len(one))
