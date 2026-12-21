from dataclasses import replace

from django.test import TestCase

from apps.maintenance.asset_maintenance_exemption import save_exemption
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_inspections import TriggerChange as C
from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.models import ApplicabilityItem, AssetPlanVersion, ExemptionCounter, InspectionCounter, InspectionEntry
from apps.maintenance.template_reviews import copy_template_draft
from apps.maintenance.tests.inspection_fixtures import InspectionFixture
from apps.maintenance.tests.test_trigger_rules import TIME


class InspectionReadinessTests(InspectionFixture, TestCase):
    def report(self):
        return read_plan_readiness(self.asset.pk)

    def exempt(self):
        save_exemption(self.asset.pk, draft_number=self.version.number, expected_review_number=1,
                       expected_number=0, action="record", actor=self.actor, change_reason="核对",
                       reason="仅点检", reference="ref")

    def filled(self):
        self.review(Judgment(self.m, "excluded", "排除"), Judgment(self.o, "applicable", "日检"))
        self.exempt()
        self.inspect_save(C(self.o, "save", TIME))

    def test_judged_not_filled(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        self.version = AssetPlanVersion.objects.get(number=2)
        self.o = self.version.items.get().pk
        self.applicable(self.o)
        self.assertEqual(self.report().exemption.action, "record")
        self.exempt()
        r = self.report()
        self.assertEqual((r.maintenance, r.operator, r.inspection_state, r.state),
                         ("已齐", "判断已齐", "仍需补录", "仍需补录"))
        self.assertEqual((r.configuration_ids, r.inspection_configuration_ids), ((), (self.o,)))
        self.assertEqual((r.inspection_number, r.config_number), (0, 0))

    def test_no_operator(self):
        self.save(self.choice, expected_number=1)
        self.assertEqual(self.report().inspection_state, "无点检项")

    def test_excluded_hides_parameters(self):
        self.filled()
        self.review(Judgment(self.o, "excluded", "免点检"), expected_number=1)
        r = self.report()
        self.assertEqual((r.state, r.inspection_state, r.external), ("本阶段资料已齐", "无适用点检项", ()))
        self.assertFalse(r.rows[1].values)
        self.assertEqual((r.exemption.reason, r.inspection_number), ("仅点检", 1))

    def test_shift_complete(self):
        self.add_other()
        self.review(Judgment(self.m, "excluded", "无维护"), Judgment(self.o, "excluded", "无日检"),
                    Judgment(self.other_o, "applicable", "每班"), draft_number=2)
        self.exempt()
        shift = dict(TIME, rule="shift", shift="A")
        self.inspect_save(C(self.other_o, "save", shift))
        r = self.report()
        self.assertEqual((r.state, r.rows[2].missing), ("仍需补录", ("shift_basis",)))
        self.inspect_save(C(self.other_o, "save", dict(shift, shift_basis="交接前")), number=1)
        r = self.report()
        self.assertEqual((r.inspection_state, r.state), ("已齐", "本阶段资料已齐"))
        self.assertEqual(r.external, tuple((self.other_o, k) for k in ("calendar", "schedule", "overnight")))

    def test_reconfirm_once(self):
        self.add_other()
        self.applicable(self.o)
        self.inspect_save(C(self.o, "save", {"basis": "手册"}))
        self.applicable(self.o, expected=1)
        r = self.report()
        self.assertEqual((r.inspection_reconfirm_ids, r.incomplete_ids.count(self.o)), ((self.o,), 1))
        self.assertEqual((r.rows[1].state, r.rows[1].missing), ("reconfirm_required", ("first_due", "calendar")))
        self.assertEqual((r.reconfirm_ids, r.pending_ids), ((), (self.m, self.other_o)))
        self.assertEqual(r.incomplete_ids, (self.m, self.o, self.other_o))
        self.assertEqual((r.operator, r.external), ("待判断", ((self.o, "calendar"),)))

    def test_inspection_damage(self):
        self.filled()
        InspectionCounter._writer.update(number=2)
        r = self.report()
        self.assertEqual((r.state, r.maintenance, r.inspection_number), ("无法核实", "已齐", None))
        self.assertEqual((r.inspection_state, r.problems[0].area), ("无法核实", "inspection"))
        self.assertEqual((r.rows[1].values, r.inspection_configuration_ids), ((), ()))

    def test_damaged_parameters(self):
        self.filled()
        InspectionEntry._writer.update(parameters={"rule": "dual"})
        r = self.report()
        self.assertEqual((r.inspection_state, r.maintenance, r.inspection_number), ("无法核实", "已齐", 1))
        self.assertEqual((r.problems[0].area, r.problems[0].position), ("inspection", 2))

    def test_other_side_damage(self):
        self.filled()
        ExemptionCounter._writer.update(number=2)
        r = self.report()
        self.assertEqual((r.maintenance, r.inspection_state, r.state), ("无法核实", "已齐", "无法核实"))

    def test_common_damage(self):
        self.filled()
        ApplicabilityItem._writer.filter(plan_item_id=self.o).update(note="")
        r = self.report()
        self.assertEqual((r.rows, r.maintenance, r.inspection_state), ((), "无法核实", "无法核实"))

    def test_replacement(self):
        self.review(Judgment(self.m, "excluded", "排除"), Judgment(self.o, "applicable", "日检"))
        copy_template_draft(self.key, number=1, actor=self.actor, reason="修订")
        self.submit(2)
        self.assertEqual(self.report().inspection_configuration_ids, (self.o,))
        self.resolve(2)
        r = self.report()
        self.assertEqual((r.state, r.inspection_state), ("须重选", "须重选"))
        self.assertEqual((r.inspection_configuration_ids, r.incomplete_ids, r.exemption.action), ((), (), None))
