from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase

from apps.maintenance.activation_baseline import read_baseline
from apps.maintenance.activation_comparison import build_report
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import _read_facts, read_plan_readiness
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.models import ApplicabilityItem, AssetPlanVersion, InspectionBatch, PlanReviewRound, TemplateDecision
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME


class ComparisonTests(SimulationFixture, TestCase):
    def report(self):
        return build_report(_read_facts(self.asset.pk), read_baseline(self.asset.pk))

    def test_scope_and_history(self):
        self.ready()
        self.assertEqual(self.report().comparison.extent, "无历史")
        self.seed_round("checked")
        same = self.report()
        self.assertEqual((same.comparison.extent, same.comparison.message), ("完整", "无业务字段变化"))
        self.assertIn("不可原样重送", same.simulation.notice)
        self.assertEqual(same.simulation.number, 1)
        PlanReviewRound._writer.update(payload={})
        corrupt = self.report()
        self.assertEqual(corrupt.comparison.extent, "无法对照")
        self.assertIsNone(corrupt.simulation.snapshot)
        self.assertEqual(corrupt.current, same.current)
        self.assertEqual(corrupt.formal, same.formal)

    def test_new_draft_and_lost_old_source(self):
        self.ready()
        self.seed_round("returned")
        self.save(self.publish(self.draft, self.weekly, self.daily), self.extra, expected_number=2, expected_round=1)
        self.version = AssetPlanVersion.objects.get(number=3)
        self.m, self.o, self.other_o = self.version.items.order_by("position").values_list("pk", flat=True)
        pending = self.report()
        self.assertEqual(pending.comparison.extent, "部分可比")
        self.assertTrue(all(r.item.status == "pending" and not r.values for r in pending.current.rows))
        self.review(Judgment(self.m, "applicable", "手册"), Judgment(self.o, "excluded", "无此部件"),
                    Judgment(self.other_o, "applicable", "班前"), draft_number=3, expected_round=1)
        self.maintain(expected_round=1)
        self.inspect_save(C(self.other_o, "save", SHIFT), expected_round=1)
        self.asset.asset_code, self.asset.name = "B2", "新名"
        self.asset.save()
        live = self.report()
        self.assertEqual(live.comparison.message, "无业务字段变化")
        paths = {d.path for d in live.comparison.provenance}
        self.assertTrue({"asset_code", "name", "template_id", "draft_number"} <= paths)
        batch = next(d for d in live.comparison.provenance if d.path == "batch" and d.key == "o-1")
        self.assertEqual((batch.old.value, batch.new.value), ((2, "operator", 1), (3, "operator", 1)))
        facts = _read_facts(self.asset.pk)
        moved = replace(facts, report=replace(facts.report, catalog_id=uuid4(), round_no=7))
        compared = build_report(moved, read_baseline(self.asset.pk)).comparison
        self.assertTrue({"catalog_id", "round_no"} <= {d.path for d in compared.provenance})
        InspectionBatch._writer.filter(version__number=2).update(change_reason="另一个说明")
        damaged = self.report()
        self.assertEqual(damaged.current, live.current)
        self.assertEqual(damaged.comparison.message, "部分可比，历史来源无法核实")
        self.assertNotIn("无业务字段变化", repr(damaged))
        self.assertFalse(damaged.comparison.business.changes)
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="交接后")), number=1, expected_round=1)
        changed = self.report()
        self.assertEqual(changed.comparison.extent, "部分可比")
        delta, = changed.comparison.business.changes
        self.assertEqual((delta.old.value, delta.new.value), ("交接前", "交接后"))

    def test_actual_sources(self):
        self.add_other()
        self.applicable(self.m, self.o, self.other_o)
        self.maintain()
        self.inspect_save(C(self.o, "save", TIME), C(self.other_o, "save", SHIFT))
        self.seed_round("returned")
        self.inspect_save(C(self.other_o, "save", dict(SHIFT, shift_basis="班末")), number=1, expected_round=1)
        result = self.report()
        self.assertEqual(([r.last_number for r in result.current.rows], result.current.header.inspection_number),
                         ([1, 1, 2], 2))
        self.assertEqual([d.key for d in result.comparison.provenance if d.path == "batch"], ["o-1"])

    def test_same_value_reconfirmed(self):
        self.applicable(self.m, self.o)
        params = dict(TIME, rule="dual", threshold=Decimal("12.500"), baseline=0,
                      unit="hours", sampled_at=FIRST, source="M")
        self.maintain(C(self.m, "save", params))
        self.inspect_save(C(self.o, "save", TIME))
        self.seed_round("returned")
        self.review(Judgment(self.m, "applicable", "手册"), expected_number=1, expected_round=1)
        waiting = self.report().comparison
        self.assertEqual(waiting.business.statuses[0].new.value, "待重确认")
        origin = next(d for d in waiting.provenance if d.path == "origin")
        self.assertEqual((origin.old.value[-1], origin.new.value[-1]), (1, 2))
        self.maintain(C(self.m, "reconfirm", dict(params, threshold=Decimal("12.5"))),
                      number=1, review=2, expected_round=1, actor=self.actor, change_reason="再确认")
        done = self.report()
        self.assertEqual(done.comparison.message, "无业务字段变化")
        self.assertTrue(done.comparison.provenance)
        self.assertEqual(str(dict(done.current.rows[0].values)["threshold"]), "12.5")
        self.assertEqual(str(dict(done.simulation.snapshot.rows[0].config.values)["threshold"]), "12.500")

    def test_edit_notice(self):
        self.ready()
        self.seed_round()
        self.replace_template()
        pending = self.report()
        self.assertIn("有理由退回", pending.simulation.notice)
        self.assertEqual((pending.current.state, pending.current.gaps), ("须重选", ()))
        self.assertIn("未批准、未生效、不可派工", pending.scope)
        self.assertIn((self.key, 1, 2), pending.simulation.templates)
        self.assertTrue(any(d.path == "current_number" for d in pending.comparison.provenance))
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        broken = self.report()
        self.assertEqual(broken.comparison.extent, "无法对照")
        self.assertFalse(any(d.path == "removed" for d in broken.comparison.business.changes))

    def test_conflicting_device_hides_every_history_projection(self):
        self.ready()
        self.seed_round("checked")
        other = _read_facts(self.make_asset("B").pk)
        result = build_report(other, read_baseline(self.asset.pk))
        self.assertEqual(result.comparison.extent, "无法对照")
        self.assertEqual(result.comparison.provenance, ())
        self.assertIsNone(result.simulation.number)
        self.assertNotIn("请修订", repr(result))

    def test_shared_review_damage_preserves_verified_replacement(self):
        self.ready()
        self.seed_round()
        self.replace_template()
        intact = self.report()
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        result = self.report()
        r = result.current
        self.assertEqual((r.state, r.rows, r.gaps, r.counts), ("无法核实", (), (), (None, None, None)))
        self.assertEqual(r.problems[0].code, "review_inconsistent")
        self.assertIsNone(r.header.review_number)
        self.assertEqual((r.header.catalog_id, r.header.round_no, r.header.templates),
                         (intact.current.header.catalog_id, intact.current.header.round_no, intact.current.header.templates))
        replaced, = r.replacements
        self.assertEqual((replaced.template.number, replaced.template.current_number, replaced.positions),
                         (1, 2, (1, 2)))
        self.assertIn("有理由退回", result.simulation.notice)
        self.assertEqual(read_plan_readiness(self.asset.pk).templates, ())
        TemplateDecision._writer.update(reference="")
        invalid = self.report().current
        self.assertEqual((invalid.header.templates, invalid.replacements), ((), ()))
