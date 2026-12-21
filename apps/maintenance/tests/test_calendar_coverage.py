from dataclasses import replace
from datetime import date

from django.test import SimpleTestCase

from apps.maintenance.calendar_coverage import Span, summarize
from apps.maintenance.calendar_input import DayRow, prepare
from apps.maintenance.tests.calendar_fixtures import jan, sample


class CoverageTests(SimpleTestCase):
    def check(self, **changes):
        report = summarize(prepare(replace(sample(), **changes)))
        if report.counts is not None:
            self.assertEqual(sum(report.counts[1:]), report.counts[0])
        return report

    def test_five_days(self):
        report = self.check()
        self.assertEqual(report.counts, (5, 3, 1, 1, 0, 0))
        self.assertEqual(report.status, "资料不完整")
        self.assertEqual(report.at(jan(11)).positions, (3, 4))
        self.assertEqual(report.at(jan(10)).state, "missing")
        self.assertEqual(report.missing, (Span(jan(10), jan(10), 1),))
        self.assertFalse(report.at(jan(8)).work)
        self.assertTrue(report.at(jan(9)).work)
        self.assertEqual([i.code for i in report.issues], ["missing", "conflict"])
        self.assertTrue(all(i.reason and i.advice for i in report.issues))

    def test_group_precedence(self):
        a = DayRow(jan(8), True, True, "甲", number=5)
        for other in (replace(a, work=False), replace(a, evidence="乙"), replace(a, adjusted=False)):
            report = self.check(rows=[a, a, other], end=jan(8))
            triple = report.at(jan(8))
            self.assertEqual((triple.state, triple.positions, triple.work), ("conflict", (1, 2, 3), None))
            self.assertEqual(report.counts, (1, 0, 0, 1, 0, 0))
        for other, state in ((replace(a, number=6), "duplicate"), (replace(a, evidence=None), "insufficient"),
                             (replace(a, evidence="乙"), "conflict")):
            group = self.check(rows=[a, other]).at(jan(8))
            self.assertEqual((group.state, group.positions, group.work), (state, (1, 2), None))

    def test_missing_values_cannot_vote_or_hide_conflicts(self):
        a = DayRow(jan(8), False, False, "普通备注1")
        b = replace(a, evidence="另一备注")
        self.assertEqual(self.check(rows=[a, b]).at(jan(8)).state, "duplicate")
        bad = replace(a, work=0)
        self.assertEqual(self.check(rows=[a, bad]).at(jan(8)).state, "insufficient")
        r = self.check(rows=[bad, a, replace(b, work=True)])
        self.assertEqual(r.at(jan(8)).state, "conflict")
        self.assertTrue(any(i.field == "work" and i.positions == (1,) for i in r.issues))

    def test_range_and_missing(self):
        empty = self.check(rows=[])
        self.assertEqual(empty.missing, (Span(jan(8), jan(12), 5),))
        invalid = self.check(start=jan(13))
        self.assertIsNone(invalid.counts)
        self.assertEqual(invalid.at(jan(9)).state, "unknown")
        self.assertIn("覆盖期无法确定", [p.reason for p in invalid.issues])
        self.assertIn("conflict", [p.code for p in invalid.issues])
        leap = self.check(start=date(2028, 2, 28), end=date(2028, 3, 1),
                          rows=[DayRow(date(2028, 3, 1), True, False), DayRow(date(2028, 2, 28), True, False)])
        self.assertEqual(leap.counts, (3, 2, 1, 0, 0, 0))
        self.assertEqual(leap.missing[0].start, date(2028, 2, 29))

    def test_sparse_and_complete(self):
        sparse = self.check(start=date.min, end=date.max, rows=[])
        self.assertEqual(sparse.missing, (Span(date.min, date.max, date.max.toordinal()),))
        a, b = date(2027, 12, 31), date(2028, 1, 1)
        rows = [DayRow(b, False, False), DayRow(a, True, False)]
        clean = self.check(start=a, end=b, rows=rows)
        self.assertEqual(clean.status, "本次逐日资料齐全，正式日历仍待核")
        self.assertEqual(clean.counts, (2, 2, 0, 0, 0, 0))
        self.assertEqual(clean.at(a).positions, (2,))
        invalid = self.check(start=a, end=b, rows=rows, zone="Mars/Base")
        self.assertEqual(invalid.counts, clean.counts)
        self.assertEqual(invalid.status, "资料不完整")

    def test_bad_rows_do_not_fill_holes(self):
        a, b = DayRow(jan(8), True, False), DayRow(jan(9), True, False)
        report = self.check(rows=[a, replace(a, day="8日"), b, replace(a, day=jan(7))])
        self.assertEqual(report.counts, (5, 2, 3, 0, 0, 0))
        self.assertEqual(report.at(jan(7)).state, "outside")
        self.assertEqual([(p.code, p.positions) for p in report.issues],
                         [("outside", (4,)), ("missing", ()), ("invalid_field", (2,))])
        single = self.check(end=jan(8), rows=[b, b])
        self.assertEqual(single.counts, (1, 0, 1, 0, 0, 0))
        self.assertEqual(single.issues[-1].positions, (1, 2))
