from dataclasses import replace
from decimal import Decimal

from django.test import TestCase

from apps.maintenance.activation_items import item_gaps
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import _read_facts
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.inspection_rules import assess_inspection
from apps.maintenance.models import InspectionEntry
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME
from apps.maintenance.trigger_rules import assess


class ItemTests(SimulationFixture, TestCase):
    def gaps(self):
        facts = _read_facts(self.asset.pk)
        action = facts.last[0].action if facts.last else None
        return item_gaps(facts.report.rows[0], action)

    def test_calendar_missing_then_filled(self):
        self.applicable(self.m)
        self.maintain(C(self.m, "save", dict(first_due=FIRST, basis="手册")))
        before = self.gaps()
        self.assertEqual([(g.code, g.field) for g in before], [("missing", "calendar"), ("calendar", "calendar")])
        self.assertEqual(before[1].status, "未填")
        self.maintain(number=1)
        after, = self.gaps()
        self.assertEqual((after.item_id, after.batch, dict(after.values)["calendar"]), (self.m, 2, "C1"))
        self.assertIn("覆盖期", after.materials)
        self.maintain(C(self.m, "clear", {}), number=2)
        self.assertEqual(self.gaps()[-1].status, "已清空")

    def test_reconfirm_and_exclusion(self):
        pending, = self.gaps()
        self.assertEqual(pending.code, "judgment")
        self.applicable(self.m)
        self.maintain(C(self.m, "save", dict(first_due=FIRST, basis="手册")))
        self.review(Judgment(self.m, "applicable", "新依据"), expected_number=1)
        gaps = self.gaps()
        self.assertEqual([g.code for g in gaps], ["reconfirm", "missing", "calendar"])
        self.assertTrue(all(g.status == "待重确认" and g.note == "新依据" for g in gaps))
        self.review(Judgment(self.m, "excluded", "不适用"), expected_number=2)
        self.assertEqual(self.gaps(), ())

    def check_rule(self, row, result, expected):
        row = replace(row, values=result.values, missing=result.missing, external=result.external)
        gaps = item_gaps(row, None)
        external = [g for g in gaps if g.kind == "external"]
        self.assertEqual(tuple(g.code for g in external), expected)
        self.assertTrue(all(g.why and g.next_step and g.materials for g in gaps))
        return tuple(g.field for g in gaps if g.kind == "internal")

    def test_shift_and_nested_rules(self):
        self.ready()
        row = _read_facts(self.asset.pk).report.rows[-1]
        shift = ("calendar", "schedule", "overnight")
        self.assertEqual(self.check_rule(row, assess_inspection("other", {}), ()), ("rule",))
        self.assertEqual(tuple(g.code for g in item_gaps(row, "save")), shift)
        for branch, keys in ((None, ()), ("shift", shift), ("calendar", ("calendar",)), ("condition", ("signal",))):
            values = {"rule": "manufacturer"}
            if branch:
                values["underlying"] = branch
            self.check_rule(row, assess_inspection("other", values), ("document", *keys))

    def test_runtime_and_dual(self):
        self.expanded()
        self.applicable(self.other)
        row = _read_facts(self.asset.pk).report.rows[-1]
        mes = ("mes_mapping", "freshness", "counter_reset")
        values = dict(rule="runtime", unit="hours", threshold=Decimal("1.00"))
        self.assertIn("baseline", self.check_rule(row, assess("other", values), mes))
        self.assertNotIn("baseline", self.check_rule(row, assess("other", dict(values, baseline=0)), mes))
        dual = assess("other", dict(TIME, rule="dual", frequency="monthly"))
        self.assertEqual(self.check_rule(row, dual, ("calendar", *mes)),
                         ("unit", "threshold", "baseline", "sampled_at", "source"))

    def test_invalid_inspection(self):
        self.ready()
        for rule in ("runtime", "dual", "unknown"):
            InspectionEntry._writer.update(parameters={"rule": rule})
            report = _read_facts(self.asset.pk).report
            self.assertEqual(report.inspection_state, "无法核实")
            self.assertEqual(item_gaps(report.rows[-1], None), ())

    def test_partial_document_retains_reference_and_missing_fields(self):
        self.ready()
        self.seed_round("returned")
        values = {"rule": "manufacturer", "document": "D1"}
        change = C(self.other_o, "save", values, ("calendar", "basis", "first_due", "shift", "shift_basis"))
        self.inspect_save(change, number=1, expected_round=1)
        row = _read_facts(self.asset.pk).report.rows[-1]
        gaps = item_gaps(row, "save")
        self.assertEqual([g.field for g in gaps[:-1]], ["model", "revision", "page", "underlying"])
        self.assertEqual((gaps[-1].code, dict(gaps[-1].values)["document"], gaps[-1].status),
                         ("document", "D1", "部分已填，待核"))

    def test_partial_references_across_rule_families(self):
        self.expanded()
        self.applicable(self.other)
        row = _read_facts(self.asset.pk).report.rows[-1]
        for rule, values, codes in (
            ("shift", {"shift": "A"}, ("schedule", "overnight")),
            ("condition", {"signal": "S1"}, ("signal",)),
            ("runtime", {"source": "表1"}, ("mes_mapping", "freshness", "counter_reset")),
        ):
            with self.subTest(rule=rule):
                result = assess("other", dict(values, rule=rule))
                current = replace(row, state="partial", values=result.values,
                                  missing=result.missing, external=result.external)
                refs = [g for g in item_gaps(current, "save") if g.code in codes]
                self.assertEqual([g.status for g in refs], ["部分已填，待核"] * len(codes))
                pending = item_gaps(replace(current, state="reconfirm_required"), "save")
                self.assertTrue(all(g.status == "待重确认" for g in pending))
