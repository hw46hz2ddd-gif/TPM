from dataclasses import replace

from django.test import TestCase

from apps.maintenance.asset_plan_activation_gaps import read_plan_activation_gaps
from apps.maintenance.calendar_coverage import summarize
from apps.maintenance.calendar_input import DayRow, prepare
from apps.maintenance.roster_calendar import compare_days
from apps.maintenance.roster_input import prepare_roster
from apps.maintenance.roster_items import select_shifts
from apps.maintenance.tests.calendar_fixtures import CalendarFixture, jan, sample
from apps.maintenance.tests.roster_fixtures import r1


class DayTests(CalendarFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.calendar_p100()
        gaps = read_plan_activation_gaps(self.asset.pk)
        self.item, = select_shifts(gaps.current, prepare_roster(r1()).header).items

    def compare(self, day=jan(9), item=None, **changes):
        coverage = summarize(prepare(replace(sample(), **changes)))
        with self.assertNumQueries(0):
            return compare_days(item or self.item, r1().zone, day, coverage)

    def test_calendar_provenance(self):
        c = self.compare(ref=" C1 ")
        self.assertEqual((c.natural.day, c.natural.state), (jan(10), "missing"))
        d = c.attributed
        self.assertEqual((d.day, d.positions, d.rows[0].number, d.work, d.adjusted, d.evidence),
                         (jan(9), (2,), 9, True, True, "通知甲第 1 条"))
        unresolved = self.compare(None)
        self.assertEqual((unresolved.natural, unresolved.attributed), (c.natural, None))
        self.assertIn("未定", unresolved.advice)
        same = self.compare(jan(10))
        self.assertIs(same.natural, same.attributed)
        self.assertEqual(same.natural.day, jan(10))

    def test_each_calendar_problem_is_local(self):
        rest = DayRow(jan(10), False, False)
        rows = sample().rows
        cases = [self.compare(end=jan(9)), self.compare(rows=rows + (rest,)),
                 self.compare(rows=rows + (rest, rest)), self.compare(rows=rows + (rest, replace(rest, work=True))),
                 self.compare(rows=rows + (replace(rest, adjusted=True),))]
        self.assertEqual([x.natural.state for x in cases], ["outside", "usable", "duplicate", "conflict", "insufficient"])
        self.assertTrue(all(x.attributed == self.compare().attributed for x in cases))
        other = self.compare(start=jan(10))
        self.assertEqual((other.attributed.state, other.natural.state), ("outside", "missing"))
        self.assertIs(cases[1].natural.work, False)
        self.assertIn("核对", cases[1].advice)
        for case in cases[2:]:
            d = case.natural
            self.assertEqual((d.work, d.adjusted, d.evidence), (None, None, None))
            self.assertTrue(d.reason and d.advice and d.rows)
        self.assertEqual(cases[3].natural.positions, (6, 7))
        self.assertIn("核对", self.compare(rows=[DayRow(jan(9), False, False)]).advice)

    def test_valid_calendar_header_and_equal_zone_names_required(self):
        absent = compare_days(self.item, r1().zone, jan(9), None)
        self.assertEqual(absent.state, "not_provided")
        zone_error, ref_error = self.compare(zone="Asia/Singapore"), self.compare(ref="C2")
        for x in (zone_error, ref_error, self.compare(source=""), self.compare(item=replace(self.item, calendar_ref=None)),
                  self.compare(item=replace(self.item, blockers=("reconfirm",)))):
            self.assertEqual((x.state, x.natural, x.attributed), ("blocked", None, None))
            self.assertTrue(x.reasons and x.advice)
        self.assertTrue(all(v in zone_error.advice for v in ("Asia/Shanghai", "Asia/Singapore")))
        self.assertTrue(all(v in ref_error.advice for v in ("C1", "C2")))
        self.assertEqual(len(self.compare(zone="Asia/Singapore", ref="C2", version="").reasons), 3)

    def test_outside_retains_all_and_only_the_relevant_day_sources(self):
        extra = DayRow(jan(9), False, False, number=91)
        c = self.compare(start=jan(10), rows=sample().rows + (extra,))
        d = c.attributed
        self.assertEqual((d.state, d.positions), ("outside", (2, 6)))
        self.assertEqual([(r.number, r.work) for r in d.rows], [(9, True), (91, False)])
        self.assertEqual((d.work, d.adjusted, d.evidence), (None, None, None))
        self.assertEqual(c.natural.state, "missing")
        other = self.compare(end=jan(9), rows=sample().rows + (replace(extra, day=jan(10)),))
        self.assertEqual((other.natural.state, other.natural.positions), ("outside", (6,)))
        self.assertEqual(other.attributed.state, "usable")
