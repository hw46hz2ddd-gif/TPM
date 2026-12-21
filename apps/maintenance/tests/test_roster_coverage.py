from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from apps.maintenance.roster_coverage import analyze_roster
from apps.maintenance.roster_input import ShiftRow, prepare_roster
from apps.maintenance.tests.roster_fixtures import at, jan, r1


def analyze(*rows, **kwargs):
    return analyze_roster(prepare_roster(replace(r1(), rows=rows, **kwargs)))


def utc(n, h):
    return at(n, h).astimezone(UTC)


class CoverageTests(SimpleTestCase):
    def test_union_and_counts(self):
        a, b = r1().rows
        reverse = analyze(b, a)
        self.assertEqual((reverse.ordered, reverse.counts), ((2, 1), (2, 2)))
        self.assertEqual([(s.start, s.end) for s in reverse.gaps],
                         [(utc(8, 0), utc(9, 18)), (utc(10, 10), utc(13, 0))])
        self.assertEqual([p.kind for p in reverse.pairs], ["handover"])
        empty = analyze(start=jan(12))
        self.assertEqual(empty.gaps, (empty.timed.bounds,))
        self.assertEqual(empty.issues[0].reason, "未提供班次记录")
        self.assertIsNone(analyze(start=jan(13)).gaps)

    def test_ineligible_rows_never_fill_a_gap(self):
        a, b = r1().rows
        data = analyze(replace(a, ref=""), {}, replace(b, end=None), replace(a, start=at(7, 0)))
        self.assertEqual(data.counts, (4, 2))
        self.assertEqual(data.unlocated, (2, 3))
        self.assertEqual(data.gaps, (data.timed.bounds,))
        self.assertIn("另有无法定位的记录", data.notice)
        self.assertEqual([x.row.position for x in data.for_ref("B")], [3])
        self.assertEqual(data.for_ref("b"), ())
        self.assertEqual(analyze(a).gaps, analyze(a, a, replace(a, evidence=None)).gaps)
        self.assertEqual(analyze(a).gaps, analyze(a, source=None).gaps)

    def test_folds_are_distinct(self):
        t = datetime(2027, 11, 7, 1, 10, tzinfo=ZoneInfo("America/New_York"))
        rows = [ShiftRow("A", t.replace(fold=f), t.replace(minute=20, fold=f)) for f in (0, 1)]
        data = analyze(*rows, zone=t.tzinfo.key, start=t.date(), end=t.date())
        self.assertEqual((data.groups, data.pairs, data.counts), ((), (), (2, 2)))
        self.assertEqual(len(data.gaps), 3)

    def test_duplicate_priority_in_both_orders(self):
        a, _ = r1().rows
        copies = [replace(a, number=44, sheet="乙"), replace(a, evidence="第二份"),
                  replace(a, day=jan(10)), replace(a, evidence=None)]
        variants = [analyze(a, row) for row in copies]
        self.assertEqual([c.groups[0].code for c in variants],
                         ["duplicate", "different_evidence", "day_conflict", "insufficient"])
        self.assertEqual(variants[1].groups[0].reason, "重复待核，依据不同")
        self.assertTrue(all(not c.pairs for c in variants))
        for rows in ((a, copies[3], copies[2]), (copies[2], copies[3], a), (a, copies[1], replace(copies[2], evidence=None))):
            c = analyze(*rows)
            group, = c.groups
            self.assertEqual((group.code, group.positions), ("day_conflict", (1, 2, 3)))
            self.assertTrue(any(i.field == "evidence" for i in c.timed.issues))

    def test_all_direct_overlaps(self):
        long = ShiftRow("A", at(10, 1), at(10, 10))
        data = analyze(long, ShiftRow("A", at(10, 2), at(10, 3)), ShiftRow("A", at(10, 6), at(10, 7)))
        self.assertEqual([(p.positions, p.start, p.end) for p in data.pairs], [
            ((1, 2), utc(10, 2), utc(10, 3)), ((1, 3), utc(10, 6), utc(10, 7))])
        self.assertEqual(dict(data.affected)["overlap"], (1, 2, 3))
        self.assertEqual(data.gaps, analyze(long).gaps)
        for end in (at(10, 3), long.end):
            other = analyze(long, replace(long, ref="B", end=end))
            self.assertEqual([p.kind for p in other.pairs], ["parallel"])
            self.assertNotIn("overlap", dict(other.affected))
