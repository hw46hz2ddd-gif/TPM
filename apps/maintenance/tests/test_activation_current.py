from dataclasses import replace

from django.test import TestCase

from apps.maintenance.activation_current import assess_current
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import _read_facts
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import ApplicabilityItem, ExemptionCounter, InspectionCounter, PlanItem, TriggerCounter
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST


class CurrentTests(SimulationFixture, TestCase):
    def current(self):
        return assess_current(_read_facts(self.asset.pk))

    def test_draft_and_exemption(self):
        empty = assess_current(_read_facts(self.make_asset("B").pk))
        self.assertEqual((empty.state, empty.gaps[0].code, empty.counts), ("尚未建稿", "create_draft", (1, None, None)))
        self.assertIsNone(self.current().exemption.action)
        exclude = Judgment(self.m, "excluded", "不需要")
        self.review(exclude, Judgment(self.o, "excluded", "无此项"))
        self.assertEqual([g.code for g in self.current().gaps], ["record"])
        self.exempt()
        both = self.current()
        self.assertEqual((both.state, both.counts), ("本稿未发现资料缺口", (0, 0, 0)))
        self.review(exclude, expected_number=1)
        again, = self.current().gaps
        self.assertEqual((again.code, dict(again.values)["reference"]), ("reconfirm", "X1"))
        self.exempt(action="withdraw", reason="", reference="", expected_review_number=2, expected_number=1)
        self.assertEqual([g.code for g in self.current().gaps], ["record"])

    def test_obsolete_is_not_a_conflict(self):
        self.review(Judgment(self.m, "excluded", "无"))
        self.exempt()
        old = _read_facts(self.asset.pk).exemption.current
        self.applicable(self.m, expected=1)
        facts = _read_facts(self.asset.pk)
        restored = assess_current(facts)
        self.assertEqual(restored.exemption.state, "obsolete")
        self.assertFalse(any(g.item_id is None for g in restored.gaps))
        conflict = assess_current(replace(facts, exemption=replace(facts.exemption, current=old)))
        self.assertEqual(conflict.state, "无法核实")
        self.assertEqual(conflict.problems[0].code, "maintenance_conflict")

    def test_operator_only(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        r = self.current()
        self.assertEqual(r.exemption.action, "record")
        self.assertEqual([g.code for g in r.gaps], ["record", "judgment"])

    def test_counts_after_supplement(self):
        self.review(Judgment(self.m, "applicable", "依据"), Judgment(self.o, "excluded", "无"))
        self.maintain(C(self.m, "save", dict(first_due=FIRST, basis="手册")))
        self.assertEqual(self.current().counts, (1, 1, 1))
        self.maintain(number=1)
        self.assertEqual(self.current().counts, (0, 1, 1))
        TriggerCounter._writer.update(number=5)
        self.assertEqual(self.current().counts, (None, None, None))

    def test_order_and_counts(self):
        self.expanded()
        self.applicable(self.m, self.other)
        self.maintain(C(self.m, "save", dict(first_due=FIRST, basis="手册")))
        self.review(Judgment(self.m, "applicable", "变更"), Judgment(self.month, "excluded", "无"),
                    expected_number=1, draft_number=2)
        r = self.current()
        self.assertEqual([(g.position, g.code) for g in r.gaps],
                         [(1, "reconfirm"), (1, "missing"), (1, "calendar"), (2, "judgment"), (4, "missing")])
        self.assertEqual(r.counts, (4, 1, 3))

    def test_isolate_damage_and_replacement(self):
        self.ready()
        self.assertEqual(self.current().counts, (0, 4, 2))
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        self.assertEqual(self.current().state, "外部依据待核")
        self.submit(2)
        self.assertEqual(self.current().state, "外部依据待核")
        self.resolve(2, passed=False)
        self.assertEqual(self.current().state, "外部依据待核")
        copy_template_draft(self.key, number=2, actor=self.actor, reason="修订")
        self.submit(3)
        self.resolve(3)
        stale = self.current()
        self.assertEqual((stale.state, stale.gaps, len(stale.reference)), ("须重选", (), 4))
        self.assertEqual(stale.replacements[0].positions, (1, 2))
        TriggerCounter._writer.update(number=3)
        broken = self.current()
        self.assertEqual((broken.state, len(broken.replacements), broken.gaps), ("无法核实", 1, ()))
        self.assertEqual(broken.counts, (None, None, None))

    def test_local_and_shared_damage(self):
        self.ready()
        TriggerCounter._writer.update(number=3)
        partial = self.current()
        self.assertEqual((partial.coverage, partial.counts), ("仅统计已核实部分", (0, 3, 1)))
        TriggerCounter._writer.update(number=1)
        InspectionCounter._writer.update(number=3)
        self.assertEqual(self.current().counts, (0, 1, 1))
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        shared = self.current()
        self.assertEqual((shared.gaps, shared.counts), ((), (None, None, None)))

    def test_missing_rows_do_not_revive_old_draft(self):
        self.ready()
        self.save(self.both, expected_number=2)
        PlanItem._writer.filter(version__number=3).delete()
        r = self.current()
        self.assertEqual((r.header.draft_number, r.state, r.rows), (3, "无法核实", ()))

    def test_damaged_exemption(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "applicable", "需点检"))
        self.exempt()
        ExemptionCounter._writer.update(number=2)
        r = self.current()
        self.assertEqual((r.exemption.state, r.state), ("damaged", "无法核实"))
        self.assertTrue(r.gaps and all(g.item_id == self.o for g in r.gaps))

    def test_unverifiable_only_device_requirement_is_not_zero(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        ExemptionCounter._writer.update(number=2)
        self.assertEqual(self.current().counts, (None, 0, 0))
