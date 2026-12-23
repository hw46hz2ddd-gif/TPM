from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from django.test import TestCase

from ..asset_plan_triggers import TriggerChange
from ..calendar_input import DayRow
from ..joint_cross import compare_related
from ..joint_evidence import collect_checks
from ..joint_input import prepare_candidates
from ..joint_scope import select_requirements
from ..joint_sources import build_sections, read_sources
from ..roster_input import ShiftRow
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, DOCUMENT, SHIFT, SIGNAL, JointPlanFixture
from .roster_fixtures import at

D, B, W, S = "calendar", "roster", "documents", "signals"


def rests(cross):
    return tuple(i.target for i in cross.issues if i.code == "rest_on_shift")


class JointCrossTests(JointPlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        supplied = candidates()
        self.calendar, self.roster = supplied[D], supplied[B]
        self.night = self.roster.rows[3]
        self.pk, = self.joint_draft("M02")
        self.applicable(self.pk)

    def configure(self, values=SHIFT, remove=(), number=0):
        self.maintain(TriggerChange(self.pk, "save", values, remove), number=number)
        return self.sources()

    def sources(self):
        return read_sources(self.asset.pk, prepare_candidates(documents=candidates()[W]))

    def compare(self, src, **supplied):
        scope = select_requirements(src.gaps.current)
        req, = scope.rows
        sections = build_sections(prepare_candidates(**supplied), src)
        checks = collect_checks(scope, sections)
        with self.assertNumQueries(0):
            cross = compare_related(req, checks)
        return checks, cross

    def test_independent_ranges(self):
        src = self.configure()
        year = replace(self.calendar, start=jan(1), end=date(2027, 12, 31))
        quarter = replace(self.roster, start=jan(1), end=date(2027, 3, 31))
        in_range = []
        for cal, roster in (
            (year, quarter),
            (year, replace(quarter, start=date(2027, 4, 1), end=date(2027, 6, 30), rows=())),
            (replace(year, start=date(2026, 1, 1), end=date(2026, 12, 31), rows=()),
             replace(quarter, start=date(2026, 1, 1), end=date(2026, 3, 31), rows=())),
        ):
            (day, shift), cross = self.compare(src, calendar=cal, roster=roster)
            in_range.append((day.native.first.day.state != "outside", "outside" not in shift.native.item.blockers))
            self.assertIs(cross.days, shift.native.days)
            if shift.blockers:
                self.assertIn("item_blocked", cross.blockers)
                self.assertIsNone(cross.days.natural)
                self.assertFalse(cross.issues)
        self.assertEqual(in_range, [(True, True), (True, False), (False, False)])

        attributed_states = []
        for start in (11, 10):
            reduced = replace(self.calendar, start=jan(start), rows=(self.calendar.rows[2],))
            (day, shift), cross = self.compare(src, calendar=reduced, roster=self.roster)
            self.assertEqual((day.progress, shift.progress, day.issues, shift.issues), ("done", "done", (), ()))
            attributed_states.append(cross.days.attributed.state)
            if start == 11:
                self.assertEqual(cross.blockers, ("attributed_outside",))
                self.assertFalse(cross.issues)
            else:
                issue, = cross.issues
                self.assertEqual((issue.item_id, issue.kinds, issue.code, issue.cause, issue.target),
                                 (self.pk, (D,), "missing", 6, jan(10)))
                self.assertEqual(issue.positions, ((D, ()),))
        self.assertEqual(attributed_states, ["outside", "missing"])

    def test_trust_each_reference(self):
        blank = SHIFT.copy()
        del blank["calendar"]
        missing = self.configure(blank)
        current = self.configure(dict(SHIFT, calendar="C1"), number=1)
        self.applicable(self.pk, expected=1)
        stale = self.sources()
        other = replace(self.calendar, ref="C01")
        invalid = replace(other, source="", zone="Asia/Singapore")
        mismatches = []
        for src, calendar, ref, reason, diagnostic in (
            (missing, other, None, "missing_ref", "missing_calendar"),
            (current, other, "C1", "ref_mismatch", "ref_mismatch"),
            (current, invalid, "C1", "invalid_header", "invalid_calendar"),
            (stale, other, "C1", "reconfirm", "item_blocked"),
        ):
            with self.subTest(reason=reason):
                (day, shift), cross = self.compare(src, calendar=calendar, roster=self.roster)
                self.assertEqual((day.native.item.ref, shift.native.item.calendar_ref), (ref, ref))
                self.assertIn(reason, day.blockers)
                self.assertIn(diagnostic, shift.native.days.reasons)
                self.assertIs(cross.days, shift.native.days)
                self.assertEqual(cross.blockers, cross.days.reasons)
                self.assertIsNone(cross.days.natural)
                self.assertIsNone(cross.days.attributed)
                self.assertFalse(cross.issues)
                if src is stale:
                    self.assertIsNone(shift.native.match)
                else:
                    self.assertEqual(shift.native.match.day, jan(10))
                if ref:
                    self.assertIn("C01", day.native.message)
                mismatches.append(any(i.code == "ref_mismatch" for i in day.issues))
        self.assertEqual(mismatches, [False, True, False, False])

    def test_different_iana_names(self):
        src = self.configure()
        other = replace(self.calendar, zone="Asia/Singapore")
        (day, shift), cross = self.compare(src, calendar=other, roster=self.roster)
        self.assertEqual(day.native.first.local.utcoffset(), shift.native.item.due.local.utcoffset())
        self.assertEqual((day.progress, shift.progress, shift.native.match.day), ("done", "done", jan(10)))
        self.assertEqual(shift.native.days.reasons, ("zone_mismatch",))
        self.assertIsNone(cross.days.natural)
        self.assertIsNone(cross.days.attributed)
        self.assertEqual(cross.blockers, ("zone_mismatch",))
        self.assertEqual([(i.kinds, i.code, i.cause, i.target, i.positions) for i in cross.issues],
                         [((D, B), "zone_mismatch", 2, (D, B), ((D, ()), (B, ())))])
        for zone in ("Asia/Singapore", "Asia/Shanghai"):
            self.assertIn(zone, cross.issues[0].advice)

        for cal, roster in ((replace(other, source=""), self.roster), (other, replace(self.roster, version=""))):
            with self.subTest(source=cal.source, version=roster.version):
                _, invalid = self.compare(src, calendar=cal, roster=roster)
                self.assertIn("zone_mismatch", invalid.days.reasons)
                self.assertFalse(invalid.issues)

    def test_two_valid_zones_are_independent_of_plan_references(self):
        src = self.configure()
        other = replace(self.calendar, zone="Asia/Singapore", ref="C01")
        self.applicable(self.pk, expected=1)
        for plan, expected in ((src, ["ref_mismatch"]), (self.sources(), [])):
            (day, shift), cross = self.compare(plan, calendar=other, roster=self.roster)
            self.assertEqual([i.code for i in day.issues], expected)
            self.assertIn("ref_mismatch", shift.native.days.reasons)
            self.assertEqual([i.code for i in cross.issues], ["zone_mismatch"])
            self.assertNotIn("CAL-2027", cross.issues[0].advice)
            self.assertNotIn("C01", cross.issues[0].advice)

    def test_each_night_date(self):
        src = self.configure()
        a, b = jan(11), jan(10)
        work = (True, False, None)
        rest = (False, False, None)
        moved = (True, True, "调班通知")
        off = (False, True, "调休通知")
        absent = (None, None, None)
        for first, other, expected_rests in (
            (work, rest, (b,)), (rest, work, (a,)), (moved, off, (b,)), (off, moved, (a,)),
            (absent, rest, (b,)), (rest, absent, (a,)),
        ):
            with self.subTest(first=first, other=other):
                rows = tuple(DayRow(d, *values) for d, values in ((a, first), (b, other)) if values != absent)
                cal = replace(self.calendar, rows=rows)
                (day, shift), cross = self.compare(src, calendar=cal, roster=self.roster)
                self.assertEqual((day.native.first.day.day, shift.native.match.day), (a, b))
                natural, attributed = cross.days.natural, cross.days.attributed
                self.assertEqual((natural.day, attributed.day), (a, b))
                self.assertEqual([(d.work, d.adjusted, d.evidence) for d in (natural, attributed)], [first, other])
                self.assertEqual(rests(cross), expected_rests)
                self.assertEqual([i.target for i in day.issues + cross.issues if i.code == "missing"],
                                 [d for d, values in ((a, first), (b, other)) if values == absent])

    def test_one_fact_two_uses(self):
        src = self.configure()
        first = DayRow(jan(11), False, False)
        other = DayRow(jan(10), False, False)
        rest = replace(self.calendar, rows=(other, first))
        same = replace(self.roster, rows=(replace(self.night, day=jan(11)),))
        (_, shift), one = self.compare(src, calendar=rest, roster=same)
        self.assertEqual(shift.native.match.day, jan(11))
        self.assertIsNotNone(one.days.natural)
        self.assertIs(one.days.natural, one.days.attributed)
        self.assertEqual(rests(one), (jan(11),))
        self.assertEqual(one.issues[0].positions, ((D, (2,)), (B, (1,))))

        _, two = self.compare(src, calendar=rest, roster=self.roster)
        self.assertEqual(rests(two), (jan(11), jan(10)))
        self.assertEqual([(i.item_id, i.kinds, i.cause, i.positions) for i in two.issues], [
            (self.pk, (D, B), 5, ((D, (2,)), (B, (4,)))),
            (self.pk, (D, B), 5, ((D, (1,)), (B, (4,)))),
        ])

        conflicts = replace(rest, rows=(*rest.rows, replace(first, work=True), replace(other, work=True)))
        for roster, expected in (
            (same, [(jan(11), ((D, (2, 3)),))]),
            (self.roster, [(jan(11), ((D, (2, 3)),)), (jan(10), ((D, (1, 4)),))]),
        ):
            with self.subTest(expected=expected):
                (day, _), cross = self.compare(src, calendar=conflicts, roster=roster)
                problems = day.issues + cross.issues
                self.assertEqual({(i.kinds, i.code, i.cause) for i in problems}, {((D,), "conflict", 1)})
                self.assertEqual([(i.target, i.positions) for i in problems], expected)

    def test_handoff_and_interference(self):
        src = self.configure()
        start = replace(self.night, start=at(11, 2), day=jan(11))
        end = replace(self.night, end=at(11, 2))
        overlap = replace(self.night, start=at(10, 21))
        possible = replace(self.night, start=None)
        excluded = replace(possible, end=at(10, 20))
        cal = replace(self.calendar, rows=(DayRow(jan(11), False, False),))
        for rows, blocker, hits in (
            ((start, end), "multiple", (1, 2)),
            ((self.night, self.night), "duplicate", (1, 2)),
            ((self.night, overlap), "overlap", (1, 2)),
            ((replace(self.night, evidence=None),), "missing_evidence", (1,)),
            ((self.night, possible), "interference", (1,)),
            ((self.night, excluded), None, (1,)),
        ):
            with self.subTest(blocker=blocker):
                (_, shift), cross = self.compare(src, calendar=cal, roster=replace(self.roster, rows=rows))
                match = shift.native.match
                if rows == (start, end):
                    self.assertEqual([(f.relation, f.position) for f in match.facts], [("end", 2), ("start", 1)])
                if blocker:
                    self.assertIn(blocker, match.blockers)
                    self.assertIsNone(match.day)
                    self.assertIsNone(cross.days.attributed)
                    self.assertIn("attribution_unconfirmed", cross.blockers)
                else:
                    self.assertEqual((match.day, cross.days.attributed.day), (jan(10), jan(10)))
                    self.assertFalse(match.blockers)
                self.assertEqual(rests(cross), (jan(11),))
                warning, = [i for i in cross.issues if i.code == "rest_on_shift"]
                self.assertEqual(warning.positions, ((D, (1,)), (B, hits)))

    def test_only_target_shift_counts(self):
        no_ref = SHIFT.copy()
        del no_ref["shift"]
        missing = self.configure(no_ref)
        src = self.configure(number=1)
        cal = replace(self.calendar, rows=(DayRow(jan(11), False, False), DayRow(jan(10), True, False)))
        other = replace(self.night, ref="a")
        for row, relation in (
            (replace(self.night, start=at(11, 2), day=jan(11)), "start"),
            (self.night, "inside"),
            (replace(self.night, end=at(11, 2)), "end"),
        ):
            with self.subTest(relation=relation):
                roster = replace(self.roster, rows=(other, row))
                (_, shift), target = self.compare(src, calendar=cal, roster=roster)
                self.assertIn(("A", relation), [(f.ref, f.relation) for f in shift.native.match.facts])
                self.assertEqual(rests(target), (jan(11),))
                self.assertEqual([i.positions for i in target.issues], [((D, (1,)), (B, (2,)))])
        (_, blocked), no_target = self.compare(missing, calendar=cal, roster=self.roster)
        self.assertIn("missing_ref", blocked.blockers)
        self.assertIsNone(blocked.native.match)
        (_, shift), different = self.compare(src, calendar=cal, roster=replace(self.roster, rows=(other,)))
        self.assertEqual([(f.position, f.ref) for f in shift.native.match.facts], [(1, "a")])
        self.assertEqual(shift.native.match.state, "no_ref")
        self.assertIs(different.days.natural.work, False)
        self.assertIsNone(different.days.attributed)

        (_, shift), only_shift = self.compare(src, roster=self.roster)
        self.assertEqual(shift.native.match.day, jan(10))
        self.assertIs(only_shift.days, shift.native.days)
        self.assertEqual(only_shift.blockers, ("calendar_not_provided",))
        self.assertFalse(only_shift.issues)

        (day, shift), only_day = self.compare(src, calendar=cal)
        self.assertEqual((day.native.first.day.work, shift.provided), (False, False))
        self.assertIsNone(only_day.days)
        self.assertEqual(only_day.blockers, ("roster_not_provided",))
        self.assertEqual([len(rests(c)) for c in (no_target, different, only_day)], [0, 0, 0])
        _, neither = self.compare(src)
        self.assertEqual(neither.blockers, ("calendar_not_provided", "roster_not_provided"))
        self.assertIsNone(neither.days)
        self.assertFalse(neither.issues)

    def test_zone_conversion_and_bad_days(self):
        original = datetime(2027, 1, 10, 18, tzinfo=UTC)
        src = self.configure(dict(SHIFT, first_due=original))
        rest = DayRow(jan(11), False, False)
        work = DayRow(jan(10), True, False)
        for rows, end, state in (
            ((), 11, "missing"),
            ((rest, rest), 11, "duplicate"),
            ((rest, replace(rest, work=True)), 11, "conflict"),
            ((rest,), 10, "outside"),
            ((replace(rest, adjusted=True),), 11, "insufficient"),
        ):
            with self.subTest(state=state):
                cal = replace(self.calendar, rows=(work, *rows), end=jan(end))
                (day, shift), cross = self.compare(src, calendar=cal, roster=self.roster)
                first, due = day.native.first, shift.native.item.due
                self.assertEqual((first.original_iso, due.original_iso), (original.isoformat(),) * 2)
                self.assertEqual((first.day_delta, due.day_delta, due.local.isoformat()), (1, 1, at(11, 2).isoformat()))
                self.assertEqual((first.day.state, cross.days.natural.state), (state, state))
                self.assertIsNone(cross.days.natural.work)
                self.assertIs(cross.days.attributed.work, True)
                self.assertFalse(cross.issues)
                if state == "outside":
                    self.assertEqual(day.blockers, ("outside",))
                    self.assertIn("natural_outside", cross.blockers)
                else:
                    self.assertEqual([i.code for i in day.issues], [state])

        overflow = self.configure(dict(SHIFT, first_due=datetime.max.replace(tzinfo=UTC)), number=1)
        (day, shift), blocked = self.compare(overflow, calendar=self.calendar, roster=self.roster)
        self.assertEqual((day.blockers, shift.blockers), (("conversion_failed",),) * 2)
        self.assertIsNone(blocked.days.natural)
        self.assertIsNone(blocked.days.attributed)
        self.assertIn("item_blocked", blocked.blockers)
        self.assertFalse(blocked.issues)

    def test_fold_and_missing_hour(self):
        zone = ZoneInfo("America/New_York")
        fold = datetime(2027, 11, 7, 1, 30, tzinfo=zone)
        rows = tuple(ShiftRow("A", fold.replace(minute=0, fold=n), fold.replace(minute=45, fold=n))
                     for n in (0, 1))

        def compare(due, periods, number):
            source = self.configure(dict(SHIFT, first_due=due), number=number)
            header = dict(zone=zone.key, start=due.date(), end=due.date())
            calendar = replace(self.calendar, **header, rows=(DayRow(due.date(), False, False),))
            roster = replace(self.roster, **header, rows=periods)
            return self.compare(source, calendar=calendar, roster=roster)

        offsets = []
        for n in (0, 1):
            stamp = fold.replace(fold=n)
            (day, shift), cross = compare(stamp, rows, n)
            self.assertEqual((day.native.first.original_iso, shift.native.item.due.original_iso),
                             (stamp.isoformat(), stamp.isoformat()))
            offsets.append(shift.native.item.due.local.utcoffset())
            self.assertEqual(shift.native.match.related, (n + 1,))
            self.assertEqual(rests(cross), (stamp.date(),))
            self.assertEqual(cross.issues[0].positions, ((D, (1,)), (B, (n + 1,))))
        self.assertNotEqual(offsets[0], offsets[1])

        spring = datetime(2027, 3, 14, 3, 30, tzinfo=zone)
        invalid = ShiftRow("A", spring.replace(hour=2), spring.replace(hour=4))
        (_, shift), cross = compare(spring, (invalid,), 2)
        self.assertEqual(shift.native.match.state, "unlocated")
        self.assertEqual(shift.blockers, ("unlocated",))
        self.assertIsNone(cross.days.attributed)
        self.assertEqual(cross.days.natural.day, spring.date())
        self.assertFalse(cross.issues)

    def test_natural_rest_without_attribution(self):
        cal = replace(self.calendar, rows=(DayRow(jan(11), False, False), DayRow(jan(10), False, False)))
        roster = replace(self.roster, rows=(replace(self.night, evidence=None),))
        (_, shift), cross = self.compare(self.configure(), calendar=cal, roster=roster)
        self.assertEqual(shift.native.match.blockers, ("missing_evidence",))
        self.assertEqual(shift.native.match.facts[0].ref, "A")
        self.assertEqual(cross.days.natural.day, jan(11))
        self.assertIsNone(cross.days.attributed)
        self.assertEqual(cross.blockers, ("attribution_unconfirmed",))
        self.assertEqual(rests(cross), (jan(11),))

    def test_manufacturer_shift_keeps_all_three_checks(self):
        src = self.configure(dict(SHIFT, **DOCUMENT, underlying="shift"))
        (day, shift, doc), cross = self.compare(src, **candidates())
        self.assertEqual((day.kind, shift.kind, doc.kind), (D, B, W))
        self.assertEqual(doc.native.primary, "inapplicable")
        self.assertEqual(cross.links, ((W, D), (W, B)))
        self.assertIs(cross.days, shift.native.days)
        self.assertEqual(rests(cross), (jan(10),))
        _, partial = self.compare(src, calendar=self.calendar)
        self.assertEqual(partial.links, ((W, D), (W, B)))
        self.assertEqual(partial.blockers, ("roster_not_provided",))

    def test_manufacturer_signal_problems_stay_independent(self):
        src = self.configure(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        supplied = candidates()
        signals = supplied[S]
        changed = replace(signals.rows[0], reset="自动复位")
        supplied[S] = replace(signals, rows=(*signals.rows, changed))
        for omitted in (None, W, S):
            with self.subTest(omitted=omitted):
                (doc, signal), cross = self.compare(src, **{k: v for k, v in supplied.items() if k != omitted})
                self.assertEqual((doc.provided, signal.provided), (omitted != W, omitted != S))
                if doc.provided:
                    self.assertEqual(doc.native.primary, "inapplicable")
                if signal.provided:
                    self.assertEqual(signal.native.rank, 2)
                self.assertEqual(cross.links, ((W, S),))
                self.assertEqual((cross.days, cross.issues, cross.blockers), (None, (), ()))

    def test_only_chosen_underlying_rules_create_links(self):
        calendar = dict(CALENDAR, frequency="daily", rule="calendar")
        maker = dict(calendar, **DOCUMENT, underlying="calendar")
        supplied = candidates()
        supplied[B] = replace(self.roster, zone="Asia/Singapore")
        previous = {}
        for n, (values, expected) in enumerate((
            (DOCUMENT, ()),
            (maker, ((W, D),)),
            (calendar, ()),
            (SIGNAL, ()),
        )):
            with self.subTest(rule=values["rule"], underlying=values.get("underlying")):
                src = self.configure(values, tuple(sorted(previous.keys() - values.keys())), number=n)
                previous = values
                _, cross = self.compare(src, **supplied)
                self.assertEqual(cross.links, expected)
                self.assertEqual((cross.days, cross.issues, cross.blockers), (None, (), ()))
