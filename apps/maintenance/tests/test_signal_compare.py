from dataclasses import replace
from importlib.util import find_spec

from django.test import TestCase

from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_triggers import TriggerChange as C
from ..signal_catalog import build_catalog
from ..signal_input import prepare_signals
from ..signal_items import select_signals
from .signal_fixtures import sig01
from .signal_plan_fixtures import SignalPlanFixture


def catalog(*rows, ref="SIG-01"):
    return build_catalog(prepare_signals(replace(sig01(), rows=rows, ref=ref)))


class SignalCompareTests(SignalPlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.signal_draft()
        self.m, self.o = self.items()[:2]
        self.base, _, self.other = sig01().rows[:3]
        self.free = replace(self.base, task_id=None)
        self.auto = replace(self.free, reset="自动复位")
        self.hint = replace(self.base, source="T2")

    def items(self):
        return select_signals(read_plan_activation_gaps(self.asset.pk).current).items

    def compare(self, c, item=None):
        self.assertIsNotNone(find_spec("apps.maintenance.signal_compare"))
        from ..signal_compare import compare_signal

        with self.assertNumQueries(0):
            result = compare_signal(item or self.m, c)
        self.assertTrue(all(f.reason and f.advice for f in result.findings))
        return result

    def ranks(self, *catalogs):
        return tuple(self.compare(c).rank for c in catalogs)

    def test_direct_and_consistent_extra(self):
        c = catalog(self.base, self.free)
        r = self.compare(c)
        self.assertEqual((r.rank, r.conclusion), (13, "任务规则相符"))
        self.assertEqual((len(r.matches.direct), len(r.matches.untagged), c.duplicates), (1, 1, ()))
        self.assertEqual([f.state for f in r.fields], ["same"] * 8)
        pair = catalog(self.base, self.other)
        self.assertEqual([self.compare(pair, item).rank for item in (self.m, self.o)], [13, 13])

    def test_one_untagged_rule(self):
        c = catalog(self.free, self.free)
        self.assertEqual(self.ranks(catalog(self.free), c), (12, 12))
        self.assertEqual((len(c.duplicates), c.ambiguous), (1, ()))
        result = self.compare(c)
        self.assertEqual(result.conclusion, "规则相符，任务归属未明确")
        self.assertEqual(result.findings, ())
        self.assertIn("核实", getattr(result, "ownership_advice", ""))
        self.assertIn("M02", result.ownership_advice)
        self.assertIsNone(self.compare(catalog(self.base, self.free)).ownership_advice)

    def test_reuse_without_consumption(self):
        c = catalog(self.free)
        for items in ((self.m, self.o), (self.o, self.m)):
            results = [self.compare(c, item) for item in items]
            self.assertEqual({r.item.gap.task_id: r.rank for r in results}, {"M02": 12, "O01": 11})
            self.assertEqual([tuple(x.position for x in r.matches.untagged) for r in results], [(1,), (1,)])

            paired = catalog(self.free, self.base)
            results = [self.compare(paired, item) for item in items]
            self.assertEqual({r.item.gap.task_id: r.rank for r in results}, {"M02": 13, "O01": 11})
            self.assertEqual([r.matches.untagged[0].position for r in results], [1, 1])

    def test_unassigned_can_affect_owner(self):
        self.inspect_save(C(self.o01, "save", dict(self.o.gap.values) | {"condition": "高温报警"}), number=1)
        c = catalog(self.base, self.auto, replace(self.auto, task_id="O01"))
        r = self.compare(c)
        self.assertEqual((self.compare(catalog(self.base, self.auto)).rank, r.rank,
                          self.compare(c, self.items()[1]).rank), (4, 4, 13))
        self.assertEqual([f.state for f in r.fields if f.position == 1], ["same"] * 4)
        self.assertEqual(r.findings[0].positions, (1, 2))
        self.assertFalse(c.ambiguous)

    def test_direct_difference_first(self):
        r = self.compare(catalog(replace(self.base, reset=" 自动复位 "), self.free))
        self.assertEqual((r.rank, [f.rank for f in r.findings]), (3, [3, 4]))
        self.assertEqual((r.fields[3].state, r.fields[3].plan, r.fields[3].candidate),
                         ("different", "人工复位", " 自动复位 "))
        self.assertEqual(r.fields[-1].state, "same")

    def test_two_unassigned_rules(self):
        c = catalog(self.free, self.auto)
        r = self.compare(c)
        self.assertEqual((r.rank, len(c.ambiguous), c.conflicts, r.findings[0].positions),
                         (4, 1, (), (1, 2)))

    def test_conflict_beats_votes(self):
        variants = (replace(self.base, reset="自动复位"), replace(self.other, task_id="M02"),
                    replace(self.other, task_id="M02", reset=None))
        for row in variants:
            with self.subTest(row=row):
                c = catalog(self.base, row, self.free)
                r = self.compare(c)
                self.assertEqual((r.rank, len(c.conflicts)), (2, 1))
                self.assertTrue({2, 3, 4} <= {f.rank for f in r.findings})
                self.assertEqual(r.findings[0].positions, (1, 2))
                if row.reset is None:
                    self.assertIn(7, [f.rank for f in r.findings])
                    self.assertEqual([(f.field, f.position) for f in r.fields if f.state == "candidate_missing"],
                                     [("reset", 2)])

    def test_never_join_fragments(self):
        left = replace(self.base, reset=None)
        right = replace(self.base, condition=None)
        first = catalog(left)
        self.assertEqual((first.group_counts[2], first.groups[0].rules), (1, ()))
        self.assertEqual(self.compare(catalog(right)).rank, 7)
        partial = catalog(self.base, self.free, replace(self.free, condition="高温预警", reset=None))
        complete = catalog(self.base, self.free, replace(self.free, condition="高温预警"))
        self.assertEqual(self.ranks(first, catalog(left, right), catalog(left, right, self.base),
                                    catalog(replace(self.base, number=False)), partial, complete),
                         (7, 7, 7, 13, 7, 4))
        self.assertEqual((len(partial.ambiguous), len(complete.ambiguous)), (0, 1))
        self.assertEqual(self.compare(partial).fields[-2].state, "different")
        self.assertEqual(self.compare(catalog(self.free, replace(left, condition="高温预警"))).rank, 3)
        self.assertEqual(self.compare(catalog(self.auto, left)).rank, 7)

    def test_other_owner_only(self):
        c = catalog(self.other, self.hint)
        self.assertEqual(self.ranks(catalog(self.other), c), (9, 9))
        r = self.compare(c)
        self.assertEqual((r.matches.direct, r.matches.near_source[0].position), ((), 2))
        self.assertEqual(r.findings[0].positions, (1,))
        self.assertFalse(any(f.field in ("condition", "reset") for f in r.fields))

    def test_unique_unassigned_difference(self):
        self.assertEqual(self.ranks(catalog(self.auto, self.hint), catalog(self.auto),
                                    catalog(replace(self.base, asset_code="B")), catalog(self.hint)),
                         (11, 11, 10, 8))
        self.assertEqual(self.compare(catalog(self.auto)).findings[0].code, "reset_difference")

    def test_lookup_outcomes(self):
        b = self.base
        hints = self.hint, replace(b, signal="温度"), replace(b, asset_code="B")
        joint = self.ranks(catalog(*hints), catalog(*hints, b))
        bad = replace(b, source=None, reset="自动复位")
        interference = self.ranks(*(catalog(b, row) for row in (
            bad, replace(bad, source="T1"), replace(bad, source="T2"), replace(bad, asset_code="B"))))
        incomplete = self.ranks(catalog(replace(b, asset_code=None, source=None, signal=None)),
                                catalog(replace(b, task_id=" ")))
        partial = replace(b, condition="高温预警", reset=None)
        conflicts = self.ranks(catalog(b, partial), catalog(b, replace(partial, condition=b.condition)),
                               catalog(b, replace(partial, source=None)))
        self.assertEqual((joint, interference, incomplete, conflicts),
                         ((8, 13), (5, 2, 13, 13), (5, 5), (2, 7, 5)))
        self.assertEqual([(f.field, f.position, f.state) for f in self.compare(catalog(*hints)).fields
                          if f.state == "different"], [("source", 1, "different"), ("signal", 2, "different")])
        self.assertEqual([f.rank for f in self.compare(catalog(bad)).findings], [5])

    def test_literal_fields(self):
        for field, rank in (("signal", 8), ("source", 8), ("condition", 3), ("reset", 3)):
            with self.subTest(field=field):
                text = getattr(self.base, field)
                padded = replace(self.base, **{field: " " + text + " "})
                changed = replace(self.base, **{field: text + "X"})
                self.assertEqual(self.ranks(catalog(padded), catalog(changed)), (13, rank))
                self.assertEqual(self.compare(catalog(changed)).findings[0].code, field + "_difference")

    def test_plan_missing_fields(self):
        for number, field in enumerate(("signal", "source", "condition", "reset"), 1):
            with self.subTest(field=field):
                values = dict(self.m.gap.values)
                del values[field]
                self.maintain(C(self.m02, "save", values, (field,)), number=number)
                item = self.items()[0]
                result = self.compare(catalog(replace(self.base, **{field: None})), item)
                self.assertEqual(result.rank, 6)
                if field in ("signal", "source"):
                    self.assertIsNone(result.matches)
                    self.assertEqual([f.rank for f in result.findings], [6])
                else:
                    self.assertIsNotNone(result.matches)
                    self.assertEqual([f.rank for f in result.findings], [6, 7])
                    self.assertEqual([f.state for f in result.fields if f.field == field], ["both_missing"])
                    full = self.compare(catalog(self.base), item)
                    self.assertEqual([f.state for f in full.fields if f.field == field], ["plan_missing"])
        maker = dict(self.items()[-1].gap.values)
        del maker["page"]
        self.maintain(C(self.m02, "save", dict(self.m.gap.values)),
                      C(self.m03, "save", maker, ("page",)), number=5)
        current = read_plan_activation_gaps(self.asset.pk).current
        self.assertEqual(current.counts, (1, 5, 4))
        result = self.compare(catalog(sig01().rows[4]), select_signals(current).items[-1])
        self.assertEqual(result.rank, 13)
        self.assertEqual(result.matches.direct[0].number, 22)

    def test_all_blockers(self):
        values = dict(self.m.gap.values)
        del values["source"]
        self.maintain(C(self.m02, "save", values, ("source",)), number=1)
        self.applicable(self.m02, expected=1)
        stale = self.items()[0]
        self.assertTrue(stale.reconfirm)
        first = self.compare(catalog(self.base, ref=""), stale)
        second = self.compare(catalog(self.base), stale)
        self.maintain(C(self.m02, "reconfirm", values), number=2, review=2)
        last = self.compare(catalog(self.base), self.items()[0])
        self.assertEqual((first.rank, second.rank, last.rank), (1, 1, 6))
        self.assertEqual([f.rank for f in first.findings], [1, 1, 6])
        self.assertIn("source", first.item.missing)
        self.assertIsNone(first.matches)
        self.assertIsNone(second.matches)
        blank = self.compare(catalog(self.base), replace(self.m, asset_valid=False, key=None))
        self.assertEqual((blank.rank, blank.matches), (1, None))

    def test_invalid_header_blocks_complete_item(self):
        r = self.compare(catalog(self.base, replace(self.base, reset="自动复位"), ref=""))
        self.assertEqual((r.rank, r.matches, r.fields), (1, None, ()))
        self.assertEqual([f.rank for f in r.findings], [1])
