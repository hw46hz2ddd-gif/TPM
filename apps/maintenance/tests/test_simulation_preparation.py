from dataclasses import replace
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import AssetPlanVersion, InspectionEntry, PlanReviewRound
from apps.maintenance.simulation_preparation import prepare_once
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME


class PreparationTests(SimulationFixture, TestCase):
    def prepare(self):
        return prepare_once(self.asset.pk)

    def test_blocked(self):
        self.assertIsNone(prepare_once(self.make_asset("B").pk).expected)
        self.assertIsNone(self.prepare().expected)
        self.applicable(self.m)
        self.maintain(C(self.m, "save", {"basis": "手册", "first_due": FIRST}))
        self.assertIsNone(self.prepare().expected)
        self.review(Judgment(self.o, "excluded", "免检"), expected_number=1)
        self.assertEqual(self.prepare().report.rows[0].missing, ("calendar",))
        self.maintain(number=1, review=2)
        self.assertIsNotNone(self.prepare().expected)
        self.save(self.choice, expected_number=1)
        AssetPlanVersion._writer.filter(number=2).update(item_count=9)
        p = self.prepare()
        self.assertEqual((p.expected, p.report.state, p.report.draft_number), (None, "无法核实", 2))

    def test_external_only(self):
        self.ready()
        p = self.prepare()
        with self.assertNumQueries(0):
            self.assertEqual((len(p.external), p.blockers, p.edit_round), (4, (), 0))
            self.assertEqual(p.expected.coordinates.inspection_number, 1)
        self.replace_template()
        self.assertEqual((self.prepare().expected, self.prepare().report.state), (None, "须重选"))

    def test_pending(self):
        self.ready()
        self.seed_round()
        p = self.prepare()
        self.assertEqual((p.locked, p.edit_round, p.expected), (True, None, None))

    def test_exemption(self):
        self.review(Judgment(self.m, "excluded", "免维护"), Judgment(self.o, "excluded", "免检"))
        self.exempt()
        can = [bool(self.prepare().expected)]
        self.review(Judgment(self.m, "excluded", "复查"), expected_number=1)
        can.append(bool(self.prepare().expected))
        self.exempt(action="withdraw", reason="", reference="", expected_review_number=2, expected_number=1)
        can.append(bool(self.prepare().expected))
        self.applicable(self.m, expected=2)
        self.maintain(review=3)
        can.append(bool(self.prepare().expected))
        self.assertEqual(can, [True, False, False, True])

    def test_exemption_reference(self):
        self.review(Judgment(self.m, "excluded", "免维护"), Judgment(self.o, "applicable", "检"))
        self.exempt()
        self.inspect_save(C(self.o, "save", TIME))
        self.seed_round("checked")
        self.assertIsNone(self.prepare().expected)
        self.exempt(action="correct", reference="X2", expected_number=1, expected_round=1)
        self.assertTrue(self.prepare().changed)

    def test_reverted(self):
        self.ready()
        self.seed_round("returned")
        self.asset.name = "设备改名"
        self.asset.save()
        self.assertIn("simulation_unchanged", self.prepare().blockers)
        for n, basis, changed in [(1, "交接后", True), (2, "交接前", False)]:
            self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis=basis)), number=n, expected_round=1)
            self.assertEqual(bool(self.prepare().expected), changed)
        self.review(Judgment(self.o, "excluded", "修改依据"), expected_number=1, draft_number=2, expected_round=1)
        self.assertTrue(self.prepare().changed)

    def test_reconfirm_same_value(self):
        self.applicable(self.m, self.o)
        params = dict(TIME, rule="dual", threshold=Decimal("12.500"), baseline=0, unit="hours",
                      sampled_at=FIRST, source="M")
        self.maintain(C(self.m, "save", params))
        self.inspect_save(C(self.o, "save", TIME))
        self.seed_round("returned")
        self.review(Judgment(self.m, "applicable", "手册"), expected_number=1, expected_round=1)
        self.assertIsNone(self.prepare().expected)
        self.maintain(C(self.m, "reconfirm", dict(params, threshold=Decimal("12.5"))), number=1, review=2,
                      expected_round=1, actor=self.actor, change_reason="再核实")
        self.assertIn("simulation_unchanged", self.prepare().blockers)

    def test_damaged_prior(self):
        self.ready()
        self.seed_round("returned")
        PlanReviewRound._writer.update(payload={})
        self.assertIsNone(self.prepare().expected)
        self.save(self.choice, expected_number=2, expected_round=1)
        self.version = AssetPlanVersion.objects.get(number=3)
        self.m = self.version.items.get().pk
        self.review(Judgment(self.m, "applicable", "继续"), draft_number=3, expected_round=1)
        self.maintain(expected_round=1)
        self.assertTrue(self.prepare().changed)
        self.assertIsNotNone(self.prepare().expected)

    def test_damaged_current(self):
        self.ready()
        InspectionEntry._writer.update(parameters={"rule": "dual"})
        self.assertIsNone(self.prepare().expected)

    def test_just_inspection_and_limit(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.o = self.version.items.get().pk
        self.applicable(self.o)
        self.inspect_save(C(self.o, "save", TIME))
        self.assertIsNone(self.prepare().expected)
        self.exempt()
        self.assertIsNotNone(self.prepare().expected)
        with patch("apps.maintenance.simulation_chain.MAX_ROUND", 0):
            self.assertIn("simulation_exhausted", self.prepare().blockers)
