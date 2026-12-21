from dataclasses import asdict, replace

from django.test import TestCase

from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.asset_plan_triggers import TriggerChange
from apps.maintenance.calendar_coverage import summarize
from apps.maintenance.calendar_input import prepare
from apps.maintenance.models import ApplicabilityItem, InspectionCounter, PlanReviewRound, TriggerCounter
from apps.maintenance.roster_coverage import analyze_roster
from apps.maintenance.roster_input import prepare_roster
from apps.maintenance.roster_report import build_roster_report
from apps.maintenance.tests.calendar_fixtures import CalendarFixture, jan, sample
from apps.maintenance.tests.roster_fixtures import MixedRosterFixture, at, r1
from apps.maintenance.tests.simulation_fixtures import SHIFT, SimulationFixture


class ReportMixin:
    def gaps(self):
        return read_plan_activation_gaps(self.asset.pk)

    def trial(self, gaps=None, roster=None, calendar=sample()):
        source = gaps or self.gaps()
        with self.assertNumQueries(0):
            coverage = analyze_roster(prepare_roster(roster or r1()))
            days = summarize(prepare(calendar)) if calendar else None
            result = build_roster_report(coverage, source, days)
            asdict(result)
            self.assertEqual((result.current, result.formal, result.scope), (source.current, source.formal, source.scope))
            return result


class ExampleTests(ReportMixin, CalendarFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.calendar_p100()

    def test_p100_one_line_with_or_without_calendar(self):
        gaps = self.gaps()
        without, attached = self.trial(gaps, calendar=None), self.trial(gaps)
        for r in (without, attached):
            o, = r.lines
            h = r.current.header
            self.assertEqual((h.asset.asset_code, h.draft_number, h.review_number, h.config_number, h.inspection_number),
                             ("P-100", 3, 5, 3, 6))
            self.assertEqual((o.item.schedule.task_id, o.item.ref, o.item.shift_basis), ("O01", "A", "班末"))
            self.assertEqual(o.item.due.original_iso, "2027-01-09T18:00:00+00:00")
            self.assertEqual((o.item.due.local.isoformat(), o.item.due.day_delta), ("2027-01-10T02:00:00+08:00", 1))
            self.assertEqual([(f.ref, f.relation) for f in o.match.facts], [("A", "end"), ("B", "start")])
            self.assertTrue(all(v in o.message for v in ("班末", "A 班结束", "B 班开始", "跨日", "人工核对")))
            self.assertEqual((o.match.day, r.current.counts), (jan(9), (0, 4, 2)))
            self.assertEqual([(g.task_id, g.code) for g in r.current.gaps], [
                ("M01", "calendar"), ("O01", "calendar"), ("O01", "schedule"), ("O01", "overnight")])
            self.assertIn("未批准、未生效、不可派工", r.scope)
            self.assertIn("适用性", r.notice)
        self.assertEqual(without.lines[0].days.state, "not_provided")
        self.assertIsNone(without.calendar_header)
        self.assertEqual(attached.lines[0].days.natural.state, "missing")
        self.assertTrue(attached.lines[0].days.attributed.adjusted)
        self.assertIn("计划未指定日历版本", attached.notice)

    def test_only_the_unresolved_date_is_withheld(self):
        a, b = r1().rows
        gaps = self.gaps()
        variants = [[replace(a, evidence=None), b], [b], [a, replace(a, evidence="乙"), b],
                    [a, replace(b, ref="A")], [replace(a, end=None), b], [a, a], [a, replace(a, day=jan(10))]]
        for rows in variants:
            with self.subTest(rows=rows):
                line, = self.trial(gaps, replace(r1(), rows=rows)).lines
                self.assertEqual((line.days.natural.day, line.days.attributed), (jan(10), None))
                self.assertIsNone(line.match.day)
                self.assertTrue(line.match.facts)
                if len(rows) == 3:
                    self.assertEqual(len(line.match.facts), 3)
                    self.assertIn("重复待核，依据不同", line.advice)

    def test_unconfirmed_calendar_never_hides_the_match(self):
        for calendar in (replace(sample(), source=""), replace(sample(), ref="C2"), replace(sample(), zone="Asia/Singapore")):
            r = self.trial(calendar=calendar)
            self.assertEqual((r.lines[0].days.state, r.lines[0].match.day), ("blocked", jan(9)))
            if not calendar.source:
                self.assertEqual([i.field for i in r.calendar_issues], ["source"])

    def test_missing_execution_basis(self):
        values = dict(self.gaps().current.gaps[-1].values)
        del values["shift_basis"]
        self.inspect_save(TriggerChange(self.o, "save", values, remove=("shift_basis",)),
                          number=6, review=5, expected_round=2)
        result = self.trial()
        self.assertEqual(result.lines[0].match.day, jan(9))
        self.assertTrue(any(g.field == "shift_basis" for g in result.current.gaps))

    def test_blocked(self):
        for roster in (replace(r1(), source=""), replace(r1(), end=jan(9))):
            line, = self.trial(roster=roster).lines
            self.assertEqual((line.message, line.match, line.days.natural), ("未试核", None, None))
            self.assertTrue(line.advice)

    def test_large_source_number_does_not_hide_handover(self):
        a, b = r1().rows
        number = 10 ** 4500
        r = self.trial(roster=replace(r1(), rows=(replace(a, number=number), b)))
        self.assertEqual(r.coverage.timed.data.rows[0].number, number)
        self.assertEqual(r.lines[0].match.day, jan(9))
        self.assertIn("输入位置 1", r.lines[0].message)
        self.assertIn("B 班开始", r.lines[0].message)

class IntegrityTests(ReportMixin, SimulationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.inspect_save(TriggerChange(self.other_o, "save", dict(SHIFT, first_due=at(10, 2))), number=1)

    def test_shared_review_damage_without_template_replacement(self):
        before = self.trial()
        self.assertEqual(before.current.counts, (0, 4, 2))
        self.assertEqual(before.lines[0].match.day, jan(9))
        self.assertEqual(ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note=""), 1)
        broken = self.trial()
        c = broken.current
        self.assertFalse(c.replacements)
        self.assertEqual([(p.area, p.code) for p in c.problems], [("review", "review_inconsistent")])
        self.assertIsNone(c.header.review_number)
        self.assertEqual(c.counts, (None, None, None))
        self.assertEqual((c.rows, c.gaps, broken.lines, broken.selection_state), ((), (), (), "unknown"))

    def test_partial_scope(self):
        TriggerCounter._writer.update(number=3)
        partial = self.trial()
        self.assertEqual((partial.current.coverage, partial.current.counts), ("仅统计已核实部分", (0, 3, 1)))
        self.assertEqual([x.item.schedule.item_id for x in partial.lines], [self.other_o])
        self.assertEqual(partial.lines[0].match.day, jan(9))

    def test_inspection_damage(self):
        InspectionCounter._writer.update(number=4)
        r = self.trial()
        self.assertEqual((r.current.counts, r.lines, r.selection_state), ((0, 1, 1), (), "unknown"))

    def test_reselection(self):
        self.replace_template()
        stale = self.trial()
        self.assertEqual((stale.current.state, stale.lines), ("须重选", ()))
        self.assertTrue(stale.current.reference)

    def test_only_older_round_damaged(self):
        self.seed_round("returned")
        self.seed_round("checked", number=2)
        before = self.trial()
        PlanReviewRound._writer.filter(number=1).update(payload={})
        history = self.gaps()
        self.assertEqual((history.simulation.number, history.simulation.state), (2, "模拟核对完成"))
        self.assertEqual(self.trial(history), before)

    def test_only_latest_snapshot_damaged(self):
        self.seed_round("checked")
        before = self.trial()
        PlanReviewRound._writer.update(payload={})
        history = self.gaps()
        self.assertEqual(history.simulation.source, "快照无法核实")
        self.assertEqual(self.trial(history), before)


class MixedTests(ReportMixin, MixedRosterFixture, TestCase):
    def test_mixed_draft_keeps_maintenance_after_inspection_damage(self):
        self.mixed()
        lines = self.trial().lines
        self.assertEqual([x.match.day for x in lines], [jan(9)] * 3)
        InspectionCounter._writer.update(number=4)
        partial = self.trial()
        self.assertEqual(partial.current.counts, (0, 8, 3))
        self.assertEqual([x.item.schedule.task_id for x in partial.lines], ["M02", "M03"])
