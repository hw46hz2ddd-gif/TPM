from dataclasses import replace

from django.test import TestCase

from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_inspections import save_inspections
from apps.maintenance.asset_plan_readiness import read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange, save_triggers
from apps.maintenance.tests.test_exemption_writes import ExemptionFixture
from apps.maintenance.tests.test_trigger_rules import TIME


class ExemptionTests(ExemptionFixture, TestCase):
    def report(self):
        return read_plan_readiness(self.asset.pk)

    def fill_daily(self, review):
        save_inspections(self.asset.pk, draft_number=1, expected_review_number=review, expected_number=0,
                         actor=self.peer, changes=(TriggerChange(self.o, "save", TIME),), change_reason="补点检")

    def require_plan(self, *, fill=False):
        self.write()
        self.review(Judgment(self.m, "applicable", "恢复"), expected_number=1)
        if fill:
            save_triggers(self.asset.pk, draft_number=1, expected_review_number=2, expected_number=0,
                          actor=self.peer, changes=(TriggerChange(self.m, "save", TIME),), change_reason="补齐")

    def test_operator_only(self):
        self.save(replace(self.choice, item_ids=(self.daily,)), expected_number=1)
        before = self.report()
        self.assertEqual((before.exemption.action, before.maintenance), ("record", "仍需补录"))
        self.assertEqual(len(before.pending_ids), 1)
        self.write(draft_number=2, review=0)
        r = self.report()
        self.assertEqual((r.maintenance, r.operator, r.state), ("已齐", "待判断", "仍需补录"))
        self.assertEqual((r.maintenance_basis, r.exemption.reference), ("exemption", "X-17"))
        self.assertEqual(r.incomplete_ids, before.pending_ids)

    def test_exemption_lifecycle(self):
        self.write()
        reports = [self.report()]
        self.review(self.exclude, expected_number=1)
        reports.append(self.report())
        self.write("reconfirm", 1, 2)
        reports.append(self.report())
        self.write("withdraw", 2, 2)
        reports.append(self.report())
        self.assertEqual(tuple(r.exemption.action for r in reports), (None, "reconfirm", None, "record"))
        self.assertEqual([r.maintenance for r in reports], ["已齐", "仍需补录", "已齐", "仍需补录"])
        self.assertEqual((reports[-1].exemption.reason, reports[-1].exemption.history_number), ("", 3))

    def test_operator_keeps_reason(self):
        self.write()
        self.review(Judgment(self.o, "applicable", "操作卡"), expected_number=1)
        r = self.report()
        self.assertEqual(r.exemption.reason, "仅需点检")
        self.assertEqual((r.maintenance, r.operator, r.state), ("已齐", "判断已齐", "仍需补录"))
        self.assertEqual(r.operator_note, "仅核对点检草稿，尚未批准执行")
        self.assertEqual(r.inspection_configuration_ids, (self.o,))
        self.fill_daily(2)
        r = self.report()
        self.assertEqual((r.exemption.reason, r.inspection_state, r.state), ("仅需点检", "已齐", "本阶段资料已齐"))
        self.assertEqual(r.configuration_ids, ())

    def test_obsolete(self):
        self.require_plan()
        r = self.report()
        self.assertEqual((r.exemption.history_number, r.exemption.action, r.exemption.reason), (1, None, ""))
        self.assertEqual((r.exemption.state, r.exemption.eligible), ("obsolete", False))
        self.assertNotIn("X-17", repr(r))

    def test_parameters_still_needed(self):
        self.require_plan()
        r = self.report()
        self.assertEqual(r.configuration_ids, (self.m,))
        self.assertEqual((r.maintenance_basis, r.maintenance), ("plan", "仍需补录"))

    def test_only_operator_pending(self):
        self.require_plan(fill=True)
        r = self.report()
        self.assertEqual((r.maintenance, r.incomplete_ids), ("已齐", (self.o,)))
        self.assertEqual((r.operator, r.state, r.exemption.action), ("待判断", "仍需补录", None))

    def test_external_only(self):
        self.require_plan(fill=True)
        self.review(Judgment(self.o, "applicable", "操作卡"), expected_number=2)
        self.fill_daily(3)
        r = self.report()
        self.assertEqual(r.state, "本阶段资料已齐")
        self.assertEqual(r.external, ((self.m, "calendar"), (self.o, "calendar")))
        self.assertEqual(r.incomplete_ids, ())

    def test_pending_maintenance_does_not_inherit_exemption(self):
        self.write()
        self.save(self.choice, expected_number=1)
        r = self.report()
        self.assertEqual((r.operator, r.operator_note), ("无点检项", ""))
        self.assertEqual((r.maintenance_basis, r.maintenance), ("pending", "仍需补录"))
        self.assertEqual((r.exemption_number, r.exemption.action, r.exemption.history_number), (0, None, None))
