from django.test import TestCase

from apps.maintenance.activation_baseline import read_baseline
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import AssetPlanVersion, InspectionBatch, PlanReviewDecision, PlanReviewRound
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import TIME


class BaselineTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()

    def baseline(self):
        return read_baseline(self.asset.pk)

    def test_latest_round_only(self):
        self.assertEqual(self.baseline().state, "未模拟送审")
        self.seed_round("returned")
        self.assertEqual(self.baseline().state, "退回")
        self.seed_round("checked", number=2)
        PlanReviewRound._writer.filter(number=1).update(payload={})
        last = self.baseline()
        self.assertEqual((last.summary.key.number, last.summary.note, last.state), (2, "请修订", "模拟核对完成"))
        self.assertEqual(last.source, "已核实")
        self.assertIsNotNone(last.summary.decided_at)

    def test_bad_payload_keeps_lock_and_header(self):
        self.seed_round()
        PlanReviewRound._writer.update(payload={})
        current = self.baseline()
        self.assertEqual((current.state, current.notice), ("待审", "待审锁定，暂不能编辑"))
        self.assertEqual((current.summary.state, current.snapshot, current.templates), ("pending", None, ()))

    def test_missing_latest_never_uses_previous(self):
        self.seed_round("returned")
        last = self.seed_round(number=2)
        PlanReviewRound._writer.filter(pk=last.pk).delete()
        b = self.baseline()
        self.assertEqual((b.state, b.summary, b.snapshot), ("最近轮次无法核实", None, None))
        self.assertIn("停写", b.notice)

    def test_other_device_decision_and_inconsistent_state(self):
        a = self.asset.pk
        self.seed_round("checked")
        self.asset = self.make_asset("B")
        self.save(self.both)
        self.version = AssetPlanVersion.objects.get(plan__asset=self.asset)
        self.m, self.o = self.version.items.order_by("position").values_list("pk", flat=True)
        self.applicable(self.m, self.o)
        self.maintain()
        self.inspect_save(C(self.o, "save", TIME))
        row = self.seed_round("returned")
        decision = PlanReviewDecision._writer.filter(round=row)
        decision.update(action="checked")
        self.assertIsNone(self.baseline().summary)
        decision.update(action="returned", asset_uuid=a, note="他机专属")
        for pk in (a, self.asset.pk):
            b = read_baseline(pk)
            self.assertEqual((b.state, b.summary), ("最近轮次无法核实", None))
            self.assertNotIn("他机专属", repr(b))

    def test_removed_template_and_lost_source(self):
        self.seed_round("returned")
        original = self.baseline().snapshot
        self.save(self.extra, expected_number=2, expected_round=1)
        self.replace_template()
        self.assertIn((self.key, 1, 2), self.baseline().templates)
        InspectionBatch._writer.update(change_reason="变化")
        b = self.baseline()
        self.assertEqual((b.snapshot, b.source), (original, "历史来源无法核实"))
