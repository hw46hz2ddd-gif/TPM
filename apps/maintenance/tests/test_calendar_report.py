from dataclasses import asdict, replace
from datetime import datetime

from django.test import TestCase

from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.calendar_input import DayRow, prepare
from apps.maintenance.calendar_report import build_calendar_report
from apps.maintenance.models import InspectionCounter, PlanReviewRound
from apps.maintenance.tests.calendar_fixtures import CalendarFixture, jan, sample
from apps.maintenance.tests.simulation_fixtures import SimulationFixture


class ExampleTests(CalendarFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.calendar_p100()
        self.gaps = read_plan_activation_gaps(self.asset.pk)

    def trial(self, **kwargs):
        with self.assertNumQueries(0):
            result = build_calendar_report(prepare(replace(sample(), **kwargs)), self.gaps)
            asdict(result)
            return result

    def test_p100(self):
        r = self.trial()
        self.assertEqual((r.current, r.formal, r.scope), (self.gaps.current, self.gaps.formal, self.gaps.scope))
        self.assertEqual((r.current.header.config_number, r.current.header.inspection_number), (3, 6))
        self.assertEqual(r.current.counts, (0, 4, 2))
        self.assertEqual(r.coverage.counts, (5, 3, 1, 1, 0, 0))
        m, o = r.lines
        self.assertEqual((m.item.gap.task_id, m.hint.target.day, m.hint.target.positions), ("M01", jan(9), (2,)))
        self.assertEqual(o.item.gap.task_id, "O01")
        self.assertEqual(o.first.local.isoformat(), "2027-01-10T02:00:00+08:00")
        self.assertEqual(o.first.day_delta, 1)
        self.assertIn("跨日", o.message)
        self.assertIn("首期缺日", o.message)
        self.assertIsNone(o.hint)
        self.assertEqual([g.code for g in r.current.gaps], ["calendar", "calendar", "schedule", "overnight"])

    def test_local_fact_survives(self):
        m, o = self.trial(end=jan(9)).lines
        self.assertIn("首期有记录", m.message)
        self.assertIn("休息", m.message)
        self.assertIn("首期超出覆盖期", o.message)
        self.assertIn("覆盖", o.advice)
        self.assertIn("仅供参考", m.advice)

    def test_system_zone_is_not_factory_evidence(self):
        for key in ("Factory", "posixrules"):
            with self.subTest(zone=key):
                report = self.trial(zone=key)
                self.assertEqual(report.coverage.counts, (5, 3, 1, 1, 0, 0))
                self.assertTrue(all("invalid_header" in line.item.blockers for line in report.lines))
                self.assertTrue(all(line.first is None and line.hint is None for line in report.lines))

    def test_blocked_and_mismatched(self):
        for change in ({"zone": ""}, {"version": None}, {"ref": "C2"}):
            lines = self.trial(**change).lines
            self.assertTrue(all(x.first is None and x.hint is None and x.advice for x in lines))
        mismatch = self.trial(ref="C2").lines[0]
        self.assertIn("C1", mismatch.message)
        self.assertIn("C2", mismatch.message)

    def test_show_each_uncertain_state(self):
        a = DayRow(jan(8), True, False)
        for rows, state in (([a, a], "重复待核"), ([a, replace(a, work=False)], "冲突"),
                            ([replace(a, adjusted=True)], "资料不足")):
            m, _ = self.trial(rows=rows).lines
            self.assertIn(state, m.message)
            self.assertEqual(len(m.first.day.positions), len(rows))
            self.assertIsNone(m.hint)

    def test_stop_and_shift(self):
        m, o = self.trial(rows=[DayRow(jan(8), False, False), DayRow(jan(10), False, False)]).lines
        self.assertIsNone(m.hint.target)
        self.assertIn("无法确定下一工作日", m.advice)
        self.assertIn("2027-01-09", m.advice)
        self.assertIsNone(o.hint)
        self.assertIn("休息", o.message)
        self.assertIn("排班", o.advice)
        self.assertIn("跨夜", o.advice)


class IntegrityTests(SimulationFixture, TestCase):
    def trial(self):
        gaps = read_plan_activation_gaps(self.asset.pk)
        with self.assertNumQueries(0):
            return build_calendar_report(prepare(sample()), gaps)

    def test_partial_and_history(self):
        self.ready()
        self.seed_round("checked")
        before = self.trial()
        PlanReviewRound._writer.update(payload={})
        self.assertEqual(self.trial().lines, before.lines)
        InspectionCounter._writer.update(number=4)
        partial = self.trial()
        self.assertEqual(partial.current.coverage, "仅统计已核实部分")
        self.assertEqual([x.item.gap.item_id for x in partial.lines], [self.m])
        self.replace_template()
        self.assertEqual(self.trial().lines, ())

    def test_other_missing_and_ordinary_inspection(self):
        values = dict(first_due=datetime.fromisoformat("2027-01-08T08:00:00+08:00"), calendar="C1")
        self.applicable(self.m, self.o)
        self.maintain(TriggerChange(self.m, "save", values))
        self.inspect_save(TriggerChange(self.o, "save", values))
        result = self.trial()
        self.assertGreater(result.current.counts[0], 0)
        m, o = result.lines
        self.assertEqual(m.first.day.state, "usable")
        self.assertIsNotNone(m.hint)
        self.assertIsNone(o.hint)
        self.assertEqual(o.first.day.day, jan(8))
