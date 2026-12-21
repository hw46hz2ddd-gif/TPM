from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.legacy_preflight import preflight_legacy_plans
from apps.maintenance.models import InspectionBatch, InspectionEntry, PlanReviewDecision, PlanReviewRound
from apps.maintenance.simulation_history import detail_once, history_once
from apps.maintenance.simulation_preparation import prepare_once
from apps.maintenance.simulation_writes import decide_plan_review, submit_plan_review
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_legacy_rows import ROW


class HistoryTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.first = self.send()

    def send(self):
        return submit_plan_review(self.asset.pk, expected=prepare_once(self.asset.pk).expected, actor=self.actor)

    def close_round(self, receipt):
        decide_plan_review(self.asset.pk, key=receipt.key, action="returned", actor=self.peer, note="交接依据")

    def detail(self, number=1):
        return detail_once(self.asset.pk, number=number)

    def another(self):
        self.close_round(self.first)
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="班尾")), number=1, expected_round=1)
        return self.send()

    def test_history(self):
        original = self.detail().snapshot
        self.another()
        history = history_once(self.asset.pk)
        self.assertEqual([e.key.number for e in history.entries], [2, 1])
        self.assertEqual([e.inspection_number for e in history.entries], [2, 1])
        self.assertEqual(history.entries[1].note, "交接依据")
        old = self.detail()
        self.assertEqual((old.snapshot, old.current.inspection_number, old.current.source_state),
                         (original, 2, "已核实"))
        self.assertNotEqual(old.snapshot, self.detail(2).snapshot)

    def test_no_fallback(self):
        other = self.make_asset("B")
        self.assertEqual(history_once(other.pk).entries, ())
        for asset_id, number in ((other.pk, 1), (self.asset.pk, True), (self.asset.pk, 2)):
            self.assertEqual(self.error_code(detail_once, asset_id, number=number), "simulation_not_found")

    def test_renamed_and_removed_template(self):
        self.close_round(self.first)
        self.save(self.extra, expected_number=2, expected_round=1)
        self.asset.asset_code, self.asset.name = "A2", "新名"
        self.asset.save()
        self.replace_template()
        old = self.detail()
        self.assertEqual((old.snapshot.header.asset.asset_code, old.current.asset.asset_code), ("A", "A2"))
        self.assertIn((self.key, 1, 2), old.current.templates)
        self.assertEqual((old.current.draft_number, old.current.source_state), (3, "已核实"))

    def test_source_damage(self):
        original = self.detail().snapshot
        self.another()
        InspectionBatch._writer.filter(number=1).update(change_reason="不同但合法")
        detail = self.detail()
        self.assertEqual((detail.snapshot, detail.current.source_state), (original, "当前来源无法核实"))
        InspectionEntry._writer.update(parameters={})
        self.assertEqual(self.detail().snapshot, original)

    def test_payload_damage(self):
        self.another()
        PlanReviewRound._writer.filter(number=1).update(payload={})
        detail = self.detail()
        self.assertEqual((detail.snapshot, detail.summary.external_count), (None, None))
        self.assertTrue(detail.problems)
        self.assertEqual(self.detail(2).summary.external_count, 4)

    def test_gap(self):
        second = self.another()
        self.close_round(second)
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="下班前")), number=2, expected_round=2)
        self.send()
        PlanReviewDecision._writer.filter(number=2).delete()
        PlanReviewRound._writer.filter(number=2).delete()
        history = history_once(self.asset.pk)
        self.assertEqual(history.missing_ranges, ((2, 2),))
        self.assertEqual([e.key.number for e in history.entries], [3, 1])
        self.assertTrue(self.detail(1).snapshot)

    def test_disputed(self):
        other = self.make_asset("B")
        PlanReviewRound._writer.update(asset_uuid=other.pk)
        for asset in (self.asset, other):
            h = history_once(asset.pk)
            self.assertTrue(h.problems)
            self.assertEqual(h.entries, ())
            self.assertEqual(self.error_code(detail_once, asset.pk, number=1), "simulation_not_found")

    def test_read_only(self):
        with CaptureQueriesContext(connection) as queries:
            detail = self.detail()
            history = history_once(self.asset.pk)
            report = read_plan_readiness(self.asset.pk)
            legacy = preflight_legacy_plans(catalog_id=self.catalog_a.pk, rows=(ROW,))
        for q in queries:
            sql = q["sql"].upper().strip()
            self.assertTrue(sql.startswith("SELECT "))
            self.assertNotIn("FOR UPDATE", sql)
            self.assertNotIn("FOR NO KEY UPDATE", sql)
        with self.assertNumQueries(0):
            self.assertEqual(detail.summary, history.entries[0])
            self.assertEqual(report.draft_number, 2)
            self.assertEqual(legacy.groups[0].header.draft_number, 2)
            self.assertIn("交接前", repr(detail.snapshot))
