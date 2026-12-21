from dataclasses import replace
from datetime import UTC, timedelta

from django.test import SimpleTestCase

from apps.maintenance.roster_input import ShiftRow
from apps.maintenance.roster_match import match_shift
from apps.maintenance.tests.roster_fixtures import at, jan, r1
from apps.maintenance.tests.test_roster_coverage import analyze


EPS = timedelta(microseconds=1)


def trial(*rows, due=at(10, 2), ref="A"):
    return match_shift(analyze(*rows), ref, due.astimezone(UTC))


class MatchTests(SimpleTestCase):
    def setUp(self):
        self.a, self.b = r1().rows

    def test_handover_and_exact_reference(self):
        a, b = self.a, self.b
        moments = (a.start - EPS, a.start, a.start + EPS, a.end, a.end + EPS)
        relations = [tuple(f.relation for f in trial(a, due=t).facts) for t in moments]
        self.assertEqual(relations, [(), ("start",), ("inside",), ("end",), ()])
        r = trial(a, b)
        self.assertEqual([(x.position, x.ref, x.relation) for x in r.facts], [(1, "A", "end"), (2, "B", "start")])
        self.assertEqual((r.day, r.basis), (jan(9), "样例乙第 4 条"))
        early = trial(a, replace(b, start=at(10, 1)))
        self.assertEqual((early.day, early.facts[1].relation), (jan(9), "inside"))
        same = trial(a, replace(b, ref="A"))
        self.assertEqual((same.related, same.day), ((1, 2), None))
        self.assertEqual(trial(a, replace(b, ref="A"), due=a.end - EPS).day, jan(9))

    def test_absent_reference_and_unusable_period(self):
        a, b = self.a, self.b
        only_b = trial(b)
        self.assertEqual((only_b.facts[0].ref, only_b.day), ("B", None))
        other = trial(b, replace(a, end=at(10, 1)))
        states = [x.state for x in (only_b, other, trial(replace(a, end=None)), trial(replace(a, ref="a")),
                                    trial(replace(a, ref="A01")))]
        self.assertEqual(states, ["no_ref", "no_period", "unlocated", "no_ref", "no_ref"])
        self.assertIn("覆盖", trial(replace(a, start=at(7, 22))).advice)

    def test_single_endpoint_and_exact_contact(self):
        a = self.a
        starts = [replace(a, start=t, end=None) for t in (at(11, 0), a.end, a.end - EPS)]
        ends = [replace(a, start=None, end=t) for t in (at(8, 0), a.start, a.start + EPS)]
        for rows, instant, inside in ((starts, a.end, a.end - EPS), (ends, a.start, a.start + EPS)):
            outcomes = [trial(a, x, due=instant) for x in rows]
            self.assertEqual([x.day for x in outcomes], [jan(9), None, None])
            self.assertEqual([x.related for x in outcomes], [(1,), (1, 2), (1, 2)])
            self.assertEqual(trial(a, rows[1], due=inside).day, jan(9))
        bad = replace(a, start=None, end=None)
        others = (bad, replace(a, start=a.end, end=a.start), replace(bad, ref="B"), replace(bad, ref=""))
        self.assertEqual([trial(a, x).day for x in others], [None, None, jan(9), jan(9)])
        self.assertEqual(trial(replace(a, number=True, sheet="")).day, jan(9))

    def test_outside_interference(self):
        rows = [ShiftRow("A", at(7, 18), at(8, 2)), ShiftRow("A", at(7, 18), at(9, 19)),
                ShiftRow("A", at(10, 2), at(13, 1))]
        self.assertEqual([trial(self.a, x).day for x in rows], [jan(9), None, None])
        self.assertEqual(trial(self.a, rows[2], due=self.a.end - EPS).day, jan(9))

    def test_full_shift_is_affected(self):
        long = trial(ShiftRow("A", at(10, 1), at(10, 10)), ShiftRow("A", at(10, 2), at(10, 3)),
                     ShiftRow("A", at(10, 6), at(10, 7)), due=at(10, 9))
        self.assertEqual((long.related, long.day, len(long.facts)), ((1, 2, 3), None, 1))
        a = self.a
        for row, reason in ((a, "duplicate"), (replace(a, evidence="乙"), "different_evidence"),
                            (replace(a, day=jan(10)), "day_conflict"), (replace(a, day=None), "insufficient")):
            result = trial(a, row)
            self.assertEqual((result.day, len(result.facts)), (None, 2))
            self.assertIn(reason, result.blockers)
        missing = trial(replace(a, evidence=None), self.b)
        self.assertEqual((missing.day, len(missing.facts)), (None, 2))
        self.assertIn("请补 A 班本次跨夜归属依据", missing.advice)

    def test_later_shift_does_not_hide_an_outside_record_touching_due(self):
        outside = replace(self.a, start=at(7, 18))
        later = ShiftRow("A", at(11, 18), at(12, 2), jan(11), "样例")
        for rows, position in (((outside, later), 1), ((later, outside), 2)):
            r = trial(*rows)
            self.assertEqual((r.state, r.day, r.facts), ("no_period", None, ()))
            self.assertEqual(r.related, (position,))
            self.assertIn("扩大覆盖期", r.advice)
            self.assertNotIn("补首期", r.advice)
            self.assertIn("补首期", trial(*rows, due=outside.end + EPS).advice)

    def test_only_inferences_depending_on_uncertain_midnight_stop(self):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        for zone, begin, day, last in (
            ("America/Havana", date(2020, 11, 1), date(2020, 11, 3), date(2020, 11, 4)),
            ("Pacific/Apia", date(2011, 12, 30), date(2011, 12, 31), date(2012, 1, 2)),
            ("UTC", jan(8), jan(10), date.max),
        ):
            t = datetime.combine(day, at(10, 9).time(), ZoneInfo(zone))
            row = ShiftRow("A", t, t.replace(hour=15))
            coverage = analyze(row, zone=zone, start=begin, end=last)
            self.assertIsNone(coverage.gaps)
            self.assertTrue(coverage.issues)
            result = match_shift(coverage, "A", t.astimezone(UTC))
            self.assertEqual((result.state, result.day), ("matched", day))
            self.assertEqual([f.relation for f in result.facts], ["start"])

    def test_unresolved_edge_is_not_a_missing_or_broken_shift(self):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/Havana")
        edge = datetime(2020, 11, 1, 0, 15, fold=0, tzinfo=zone)
        middle = edge.replace(day=3, hour=4)
        uncertain = ShiftRow("A", edge, edge.replace(hour=2))
        certain = ShiftRow("A", middle, middle.replace(hour=7))
        c = analyze(uncertain, certain, zone=zone.key, start=edge.date(), end=date(2020, 11, 7))
        self.assertEqual((c.counts, c.unlocated), ((2, 2), ()))
        blocked = match_shift(c, "A", edge.astimezone(UTC))
        self.assertEqual((blocked.related, blocked.day, blocked.facts), ((1,), None, ()))
        self.assertIn("边界", blocked.advice)
        self.assertNotIn("无法定位", blocked.advice)
        self.assertEqual(match_shift(c, "A", middle.astimezone(UTC)).day, middle.date())

        # An ambiguous closing midnight must not be selected to admit an edge shift.
        closing = ShiftRow("A", edge.replace(month=10, day=31, hour=22), edge, date(2020, 10, 31), "样例")
        c = analyze(closing, zone=zone.key, start=date(2020, 10, 30), end=date(2020, 10, 31))
        blocked = match_shift(c, "A", closing.start.astimezone(UTC))
        self.assertIsNone(blocked.day)
        self.assertIn("边界", blocked.advice)
