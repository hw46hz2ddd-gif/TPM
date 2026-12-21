from dataclasses import replace
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.test import TestCase

from apps.maintenance.activation_baseline import read_baseline
from apps.maintenance.activation_fields import compare_fields
from apps.maintenance.asset_plan_applicability import Judgment
from apps.maintenance.asset_plan_readiness import _read_facts
from apps.maintenance.asset_plan_triggers import TriggerChange as C
from apps.maintenance.tests.simulation_fixtures import SimulationFixture
from apps.maintenance.tests.test_trigger_rules import FIRST, TIME


def edit_source(source, **fields):
    catalog = source.source
    return replace(source, source=replace(catalog, item=replace(catalog.item, **fields)))


class FieldTests(SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.seed_round("returned")
        self.base = read_baseline(self.asset.pk)
        self.facts = _read_facts(self.asset.pk)
        self.week, self.day, self.shift = self.facts.report.rows

    def compare(self, *rows, base=None):
        facts = replace(self.facts, report=replace(self.facts.report, rows=rows))
        return compare_fields(facts, base or self.base)

    def test_keys_steps_and_missing(self):
        old, old_second, _ = self.base.snapshot.rows
        old = replace(old, task_key="m01", source=edit_source(old.source, task_id=" M01 "))
        other = replace(old_second, task_key="01", source=edit_source(old_second.source, task_id="01"))
        base = replace(self.base, snapshot=replace(self.base.snapshot, rows=(old, other)))
        src = edit_source(old.source, task_id="m01", description_cn="换油", responsible="operator", cadence="daily")
        step = replace(src.steps[0], standard="新标准", result_requirement="新结果")
        src = replace(src, number=3, acceptance="新要求", steps=(step,))
        current = replace(self.week, item=replace(self.week.item, source=src, plan_item_id=999))
        added = replace(self.day, item=replace(self.day.item, source=edit_source(self.day.item.source, task_id="1")))
        result = self.compare(current, added, base=base)
        self.assertEqual(result.pairs, ((" M01 ", "m01"), (None, "1"), ("01", None)))
        paths = {d.path: d for d in result.changes}
        self.assertTrue({"steps[1].standard", "steps[2].action", "steps[2].pass_criteria",
                         "description_cn", "responsible", "cadence", "acceptance", "steps[1].result_requirement"} <= paths.keys())
        self.assertEqual(paths["added"].old.status, "无对应项")
        self.assertEqual(paths["removed"].new.status, "无对应项")
        self.assertEqual(paths["steps[2].action"].new.status, "无对应项")
        self.assertFalse(result.complete)

    def test_identity_and_reordering(self):
        self.assertEqual(self.compare(self.day, self.week, self.shift).changes, ())
        collision = self.compare(self.week, self.week)
        self.assertFalse(collision.complete)
        self.assertTrue(collision.issues)
        self.assertFalse(collision.changes)
        facts = replace(self.facts, report=replace(self.facts.report, asset=replace(self.facts.report.asset, id=uuid4())))
        self.assertFalse(compare_fields(facts, self.base).changes)
        src = self.week.item.source
        switched = replace(src, steps=src.steps[::-1])
        new = replace(self.week, item=replace(self.week.item, source=switched))
        back = self.compare(new, self.day, self.shift)
        self.assertIn("steps[1].action", [d.path for d in back.changes])
        added = replace(self.week, item=replace(self.week.item, source=replace(src, steps=src.steps + src.steps[:1])))
        self.assertIn("steps[3].action", [d.path for d in self.compare(added, self.day, self.shift).changes])

    def test_incomplete_rows_do_not_inherit(self):
        for state, judgment, status in ((None, "pending", "待判断"), (None, "excluded", "不适用"),
                                        ("unverified", "applicable", "来源损坏")):
            current = replace(self.week, state=state, item=replace(self.week.item, status=judgment, note=""),
                              values=(), external=())
            result = self.compare(current, self.day, self.shift)
            cell = next(d.new for d in result.changes if d.path == "calendar")
            self.assertEqual((cell.value, cell.status), (None, status))
            if state == "unverified":
                self.assertFalse(result.impacts)
        self.assertFalse(self.compare().changes)

    def test_changed_branch_and_external_impact(self):
        values = dict(TIME, rule="calendar", frequency="monthly")
        now = replace(self.shift, values=tuple(values.items()), external=("calendar",))
        result = self.compare(self.week, self.day, now)
        self.assertEqual([d.path for d in result.impacts], ["schedule", "overnight"])
        self.assertFalse(next(d for d in result.changes if d.path == "shift").comparable)
        self.assertFalse(any(d.path == "calendar" for d in result.changes))

    def test_meaning_and_precision(self):
        old, *tail = self.base.snapshot.rows
        values = dict(old.config.values, rule="dual", threshold=Decimal("12.500"), baseline=Decimal("0.00"),
                      unit="hours", sampled_at=FIRST, source="A")
        old = replace(old, config=replace(old.config, values=tuple(values.items())))
        base = replace(self.base, snapshot=replace(self.base.snapshot, rows=(old, *tail)))

        def compare(v):
            return self.compare(replace(self.week, values=tuple(v.items())), self.day, self.shift, base=base)

        equivalent = dict(values, threshold=Decimal("12.5"))
        self.assertEqual(compare(equivalent).changes, ())
        self.assertEqual(str(dict(old.config.values)["threshold"]), "12.500")
        zone = dict(values, first_due=FIRST.replace(tzinfo=ZoneInfo("Asia/Taipei")))
        self.assertEqual([d.path for d in compare(zone).changes], ["first_due"])
        changed = compare(dict(values, unit="starts", threshold=Decimal(15)))
        self.assertFalse(next(d for d in changed.changes if d.path == "threshold").comparable)
        del values["baseline"]
        delta, = compare(values).changes
        self.assertEqual((delta.old.value, delta.new.status), (Decimal("0.00"), "未填"))

    def test_rule_switch_lists_new_required_but_empty_fields(self):
        values = {"rule": "manufacturer", "document": "D1"}
        change = C(self.other_o, "save", values, ("calendar", "basis", "first_due", "shift", "shift_basis"))
        self.inspect_save(change, number=1, expected_round=1)
        result = compare_fields(_read_facts(self.asset.pk), self.base)
        missing = [(d.path, d.old.status, d.new.status, d.comparable)
                   for d in result.changes if d.new.status == "未填"]
        self.assertEqual(missing, [(field, "不适用", "未填", False)
                                   for field in ("model", "revision", "page", "underlying")])
        document = next(d for d in result.changes if d.path == "document")
        self.assertEqual((document.new.value, document.new.status), ("D1", "已填"))
        self.assertFalse(result.complete)
        self.assertNotIn("signal", [d.path for d in result.changes])

    def test_clear(self):
        self.maintain(C(self.m, "clear", {}), number=1, expected_round=1)
        result = compare_fields(_read_facts(self.asset.pk), self.base)
        self.assertEqual(next(d for d in result.changes if d.path == "calendar").new.status, "已清空")
        self.assertFalse(result.complete)


class ExemptionFieldTests(SimulationFixture, TestCase):
    def test_exemption_scope(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        self.seed_round("checked")
        base = read_baseline(self.asset.pk)
        self.exempt(action="correct", reason="新理由", reference="X2", expected_number=1, expected_round=1)
        facts = _read_facts(self.asset.pk)
        record = facts.exemption.current
        one, = record.excluded
        extra = replace(one, source=edit_source(one.source, task_id="M02"), plan_item_id=999)
        record = replace(record, excluded=(one, extra))
        result = compare_fields(replace(facts, exemption=replace(facts.exemption, current=record)), base)
        self.assertEqual([d.path for d in result.changes],
                         ["exemption.reason", "exemption.reference", "exemption.excluded"])
        delta = result.changes[-1]
        self.assertEqual(set(delta.new.value) - set(delta.old.value), {"m02"})
