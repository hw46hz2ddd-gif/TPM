from dataclasses import replace
from unittest import skipUnless

from django.db import connection
from django.test import TransactionTestCase

from ..asset_maintenance_exemption import read_exemption
from ..asset_plan_applicability import Judgment
from ..asset_plan_simulation import decide_plan_review, prepare_plan_review, submit_plan_review
from ..asset_plan_triggers import TriggerChange
from ..models import AssetPlanVersion
from ..simulation_snapshot import capture_candidate
from ..template_reviews import copy_template_draft
from .signal_race_fixtures import SignalRaceFixture
from .test_trigger_rules import TIME


ALARM = dict(rule="condition", signal="轴承温度", source="T1", condition="高温报警", reset="人工复位")
WARNING = dict(ALARM, condition="高温预警", reset="自动复位")
MAKER = dict(rule="manufacturer", model="示例", document="D", revision="V", page="1")


def tasks(report):
    return tuple(result.item.gap.task_id for result in report.items)


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent signal reads")
class SignalRaces(SignalRaceFixture, TransactionTestCase):
    mode = "standalone"

    def test_code_change(self):
        self.signal_draft()

        def rename():
            self.asset.asset_code = "A-01"
            self.asset.save(update_fields=["asset_code"])

        before, _, fresh = self.check_change(rename)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.asset_code_key, "a-01")
        self.assertEqual(before.gaps.current.header.asset.asset_code, "A")
        self.assertEqual(before.counts, (2, 1, 1, 0))
        self.assertEqual(fresh.gaps.current.header.asset.asset_code, "A-01")
        self.assertEqual(fresh.catalog, before.catalog)
        self.assertEqual(fresh.counts, (0, 0, 4, 0))
        self.assertEqual([r.rank for r in fresh.items], [10] * 4)
        self.assertEqual({r.item.key[0] for r in fresh.items}, {"a-01"})

    def test_name_change(self):
        self.signal_draft()
        pk = self.asset.pk

        def rename():
            self.asset.name = "新名称"
            self.asset.save(update_fields=["name"])

        before, _, fresh = self.check_change(rename)
        asset = fresh.gaps.current.header.asset
        self.assertEqual((asset.id, asset.name, asset.asset_code), (pk, "新名称", "A"))
        self.assertEqual(asset, prepare_plan_review(pk).report.asset)
        self.assertEqual(fresh.counts, (2, 1, 1, 0))
        self.assertEqual(fresh.items, before.items)
        self.assertEqual(fresh.counts, before.counts)

    def check_draft(self, before, fresh, number, batches):
        current = fresh.gaps.current
        header = current.header
        version = AssetPlanVersion.objects.get(number=number)
        ids = tuple(version.items.order_by("position").values_list("pk", flat=True))
        self.assertEqual(before.gaps.current.header.draft_number, number - 1)
        self.assertNotEqual(before.gaps.current.header.version_id, version.pk)
        self.assertEqual((header.draft_number, header.version_id), (number, version.pk))
        self.assertEqual(tuple(row.item.plan_item_id for row in current.rows), ids)
        self.assertEqual((header.review_number, header.config_number, header.inspection_number), batches)
        return ids

    def new_choice(self):
        # Publish before the race so the only change is the new plan draft.
        ids = [self.catalog_a.items.get(task_id=k).pk for k in ("M02", "O01", "O02", "M03")]
        items = tuple(replace(self.draft.items[i], catalog_item_id=pk)
                      for i, pk in zip((0, 1, 1, 0), ids, strict=True))
        return self.publish(replace(self.draft, items=items), *ids)

    def test_new_draft(self):
        choice = self.new_choice()
        before, _, pending = self.check_change(lambda: self.save(choice, expected_number=1))
        ids = self.check_draft(before, pending, 2, (0, 0, 0))
        self.assertEqual(len(ids), 4)
        self.assertTrue(pending.selection.pending)
        self.assertFalse(pending.items)
        self.assertEqual(pending.counts, (0, 0, 0, 0))
        self.assertEqual([g.code for g in pending.gaps.current.gaps], ["judgment"] * 4)

    def test_new_draft_configured(self):
        choice = self.new_choice()

        def configure():
            self.save(choice, expected_number=1)
            self.version = AssetPlanVersion.objects.get(number=2)
            m02, o01, o02, m03 = self.version.items.order_by("position").values_list("pk", flat=True)
            self.applicable(m02, o01, o02, m03)
            self.maintain(
                TriggerChange(m02, "save", ALARM),
                TriggerChange(m03, "save", dict(MAKER, underlying="condition", signal="振动", source="T3",
                                                condition="振动报警", reset="人工复位")),
            )
            self.inspect_save(
                TriggerChange(o01, "save", WARNING),
                TriggerChange(o02, "save", dict(rule="condition", signal="油压", source="T2",
                                                condition="低压报警", reset="自动复位")),
            )

        before, _, configured = self.check_change(configure)
        ids = self.check_draft(before, configured, 2, (1, 1, 1))
        self.assertEqual(tuple(r.item.gap.item_id for r in configured.items), ids)
        self.assertEqual(tasks(configured), ("M02", "O01", "O02", "M03"))
        self.assertEqual(configured.counts, (2, 1, 1, 0))

    def test_new_draft_removes_signal(self):
        self.signal_draft()
        choice = replace(self.signal_choice, item_ids=self.signal_choice.item_ids[1:])
        before, _, fresh = self.check_change(lambda: self.save(choice, expected_number=2))
        ids = self.check_draft(before, fresh, 3, (0, 0, 0))
        self.assertNotIn(self.m02, ids)
        self.assertEqual(tuple(g.task_id for g in fresh.gaps.current.gaps), ("O01", "O02", "M03"))
        self.assertTrue(fresh.selection.pending)
        self.assertFalse(fresh.items)

    def change_judgment(self, pk, status):
        change = Judgment(pk, status, "现场重核")
        _, _, fresh = self.check_change(lambda: self.review(change, draft_number=2, expected_number=1))
        self.assertEqual(fresh.gaps.current.header.review_number, 2)
        return fresh

    def test_judgment_change(self):
        self.signal_draft()
        excluded = self.change_judgment(self.m02, "excluded")
        self.assertEqual(tasks(excluded), ("O01", "O02", "M03"))
        self.assertEqual(excluded.counts, (1, 1, 1, 0))

    def test_judgment_change_reconfirm(self):
        self.signal_draft()
        fresh = self.change_judgment(self.m02, "applicable")
        m02 = fresh.items[0]
        self.assertEqual((m02.item.gap.item_id, m02.rank), (self.m02, 1))
        self.assertTrue(m02.item.reconfirm)
        self.assertEqual(fresh.counts, (1, 1, 1, 1))

    def test_judgment_change_retains_other(self):
        self.signal_draft()
        fresh = self.change_judgment(self.o01, "applicable")
        m02, o01 = fresh.items[:2]
        self.assertEqual((m02.item.gap.item_id, m02.item.gap.review_number, m02.rank), (self.m02, 1, 13))
        self.assertEqual(o01.rank, 1)
        self.assertEqual(fresh.counts, (1, 1, 1, 1))

    def test_maintenance_batch(self):
        self.signal_draft()
        change = TriggerChange(self.m02, "save", WARNING)
        _, _, fresh = self.check_change(lambda: self.maintain(change, number=1, review=1))
        header = fresh.gaps.current.header
        m02 = fresh.items[0]
        self.assertEqual((header.config_number, header.inspection_number), (2, 1))
        self.assertEqual((m02.item.gap.item_id, m02.item.gap.batch, m02.rank), (self.m02, 2, 3))
        self.assertEqual(dict(m02.item.gap.values), WARNING)
        self.assertEqual(fresh.counts, (1, 1, 2, 0))

    def test_inspection_batch(self):
        self.signal_draft()
        change = TriggerChange(self.o01, "save", ALARM)
        before, _, fresh = self.check_change(lambda: self.inspect_save(change, number=1, review=1))
        header = fresh.gaps.current.header
        m02, o01 = fresh.items[:2]
        self.assertEqual((header.inspection_number, header.config_number), (2, 1))
        self.assertEqual((o01.item.gap.item_id, o01.item.gap.batch, o01.rank), (self.o01, 2, 3))
        self.assertEqual(dict(o01.item.gap.values), ALARM)
        self.assertEqual((m02.rank, m02), (13, before.items[0]))
        self.assertEqual(fresh.counts, (1, 1, 2, 0))

    def manufacturer_branch(self, underlying, fields, expected):
        self.signal_draft()
        change = TriggerChange(self.m03, "save", dict(MAKER, **TIME, underlying=underlying, **fields),
                               remove=("signal", "source", "condition", "reset"))
        _, _, fresh = self.check_change(lambda: self.maintain(change, number=1, review=1))
        self.assertEqual(tasks(fresh), ("M02", "O01", "O02"))
        self.assertEqual(fresh.counts, (2, 1, 0, 0))
        gaps = [g for g in fresh.gaps.current.gaps if g.item_id == self.m03]
        self.assertEqual({g.code for g in gaps}, expected)
        self.assertEqual({g.batch for g in gaps}, {2})
        self.assertEqual(dict(gaps[0].values), dict(MAKER, **TIME, underlying=underlying, **fields))

    def test_manufacturer_branch(self):
        self.manufacturer_branch("calendar", dict(frequency="daily"), {"document", "calendar"})

    def test_manufacturer_branch_shift(self):
        self.manufacturer_branch("shift", dict(shift="A", shift_basis="交接前"),
                                 {"document", "calendar", "schedule", "overnight"})

    def inspection_only(self):
        self.signal_draft(configure=False)
        self.review(Judgment(self.o01, "applicable", "班前"), Judgment(self.o02, "excluded", "不涉及"),
                    Judgment(self.m02, "excluded", "无部件"), Judgment(self.m03, "excluded", "无部件"),
                    draft_number=2)
        self.inspect_save(TriggerChange(self.o01, "save", WARNING))

    def check_exemption(self, report, number, action, reference):
        current = report.gaps.current
        self.assertEqual(current.header.exemption_number, number)
        self.assertEqual((current.exemption.state, current.exemption.reference), ("recorded", reference))
        self.assertIsNone(current.exemption.action)
        self.assertEqual(read_exemption(self.asset.pk).latest.action, action)
        self.assertFalse(any(g.kind == "internal" for g in current.gaps))
        self.assertEqual(tasks(report), ("O01",))
        self.assertEqual(report.items[0].rank, 13)
        self.assertEqual(report.counts, (1, 0, 0, 0))

    def test_inspection_exemption(self):
        self.inspection_only()
        before, _, fresh = self.check_change(self.exempt)
        current = before.gaps.current
        self.assertEqual((current.header.exemption_number, current.exemption.action), (0, "record"))
        self.assertEqual([g.code for g in current.gaps if g.kind == "internal"], ["record"])
        self.check_exemption(fresh, 1, "record", "X1")

    def test_inspection_exemption_corrected(self):
        self.inspection_only()
        self.exempt()
        before, _, fresh = self.check_change(lambda: self.exempt(action="correct", reference="X2", expected_number=1))
        current = before.gaps.current
        self.assertEqual((current.header.exemption_number, current.exemption.reference), (1, "X1"))
        self.check_exemption(fresh, 2, "correct", "X2")

    def approve_next(self, template_id):
        self.assertEqual(self.key, template_id)
        copy_template_draft(template_id, number=1, actor=self.actor, reason="换版")
        self.submit(2)
        return self.check_change(lambda: self.resolve(2))

    def test_current_template(self):
        self.signal_draft()
        before, _, fresh = self.approve_next(self.signal_choice.template_id)
        self.assertEqual((fresh.rank, fresh.items, fresh.selection.scope), (2, (), "reselect"))
        self.assertEqual(fresh.counts, (0, 0, 0, 0))
        current = fresh.gaps.current
        replacement, = current.replacements
        template = replacement.template
        self.assertEqual((template.template_id, template.number, template.current_number), (self.key, 1, 2))
        self.assertEqual(replacement.positions, (1, 2, 3, 4))
        self.assertEqual(current.reference, tuple(replace(g, next_step="原稿参考") for g in before.gaps.current.gaps))
        self.assertFalse(current.gaps)

    def test_submission(self):
        self.signal_draft()
        pk = self.asset.pk
        expected = prepare_plan_review(pk).expected
        self.assertIsNotNone(expected)
        snapshot = capture_candidate(pk).snapshot
        self.assertIsNotNone(snapshot)
        before, _, fresh = self.check_change(lambda: submit_plan_review(pk, actor=self.actor, expected=expected))
        self.assertEqual(before.gaps.simulation.state, "未模拟送审")
        sim = fresh.gaps.simulation
        self.assertEqual((sim.number, sim.draft_number, sim.state), (1, 2, "待审"))
        self.assertEqual(sim.snapshot, snapshot)
        self.assertIsNotNone(sim.submitted_at)
        self.assertIn("待审锁定", sim.notice)
        prepared = prepare_plan_review(pk)
        self.assertTrue(prepared.locked)
        self.assertIsNone(prepared.expected)
        self.assertEqual((prepared.latest_key.number, prepared.state), (1, "pending"))
        self.assertEqual(before.items, fresh.items)
        self.assertEqual(fresh.counts, (2, 1, 1, 0))

    def decision(self, action, note, state):
        self.signal_draft()
        pk = self.asset.pk
        receipt = submit_plan_review(pk, actor=self.actor, expected=prepare_plan_review(pk).expected)
        self.assertTrue(prepare_plan_review(pk).locked)
        before, _, fresh = self.check_change(
            lambda: decide_plan_review(pk, key=receipt.key, action=action, actor=self.peer, note=note))
        sim = fresh.gaps.simulation
        self.assertEqual((sim.number, sim.state, sim.note), (1, state, note))
        self.assertIsNotNone(sim.decided_at)
        self.assertGreaterEqual(sim.decided_at, sim.submitted_at)
        self.assertEqual(sim.snapshot, before.gaps.simulation.snapshot)
        self.assertIn("不可原样重送", sim.notice)
        self.assertIn("已解锁", sim.notice)
        prepared = prepare_plan_review(pk)
        self.assertEqual((prepared.latest_key, prepared.state, prepared.edit_round), (receipt.key, action, 1))
        self.assertFalse(prepared.locked)
        self.assertIn("simulation_unchanged", prepared.blockers)
        self.assertEqual(before.items, fresh.items)
        self.assertEqual(fresh.counts, (2, 1, 1, 0))

    def test_decision(self):
        self.decision("checked", "", "模拟核对完成")

    def test_decision_returned(self):
        self.decision("returned", "补核依据", "退回")

    def test_history_only_template(self):
        self.ready()
        self.seed_round("checked")
        self.save(self.extra, expected_number=2, expected_round=1)
        self.version = AssetPlanVersion.objects.get(number=3)
        pk = self.version.items.get().pk
        self.review(Judgment(pk, "applicable", "班前"), draft_number=3, expected_round=1)
        self.inspect_save(TriggerChange(pk, "save", WARNING), expected_round=1)
        before, _, fresh = self.approve_next(self.key)
        self.assertIn((self.key, 1, 1), before.gaps.simulation.templates)
        self.assertIn((self.key, 1, 2), fresh.gaps.simulation.templates)
        self.assertEqual(fresh.gaps.simulation.source, "已核实")
        self.assertEqual(fresh.gaps.simulation.snapshot, before.gaps.simulation.snapshot)
        self.assertFalse(any(d.path == "current_number" for d in before.gaps.comparison.provenance))
        changes = [d for d in fresh.gaps.comparison.provenance if d.path == "current_number"]
        self.assertEqual([(d.old.value, d.new.value) for d in changes], [((self.key, 1), (self.key, 2))])
        self.assertFalse(fresh.gaps.current.replacements)
        self.assertEqual(fresh.gaps.current, before.gaps.current)
        self.assertEqual(tasks(fresh), ("O-1",))
        self.assertEqual(fresh.items, before.items)
        self.assertEqual(fresh.items[0].item.gap.item_id, pk)
        self.assertEqual(fresh.counts, (0, 0, 1, 0))


class OuterSignalRaces(SignalRaces):
    mode = "outer"


class ManualSignalRaces(SignalRaces):
    mode = "manual"
