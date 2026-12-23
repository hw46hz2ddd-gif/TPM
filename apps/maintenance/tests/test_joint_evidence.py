from dataclasses import replace
from unittest.mock import patch

from django.test import TestCase

from ..asset_plan_triggers import TriggerChange
from ..joint_evidence import collect_checks
from ..joint_input import prepare_candidates
from ..joint_scope import select_requirements
from ..joint_sources import build_sections, read_sources
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, DOCUMENT, SHIFT, SIGNAL, JointPlanFixture
from .roster_fixtures import at

D, B, W, S = "calendar", "roster", "documents", "signals"
MAKER_SIGNAL = dict(SIGNAL, **DOCUMENT, underlying="condition")


class JointEvidenceTests(JointPlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        supplied = candidates()
        self.page = replace(supplied[W].rows[0], models=("X",), evidence="适用型号 X")
        self.docs = replace(supplied[W], rows=(self.page,))
        self.signals = supplied[S]
        self.signal = self.signals.rows[0]

    def plan_source(self, values=MAKER_SIGNAL):
        self.pk, = self.joint_draft("M02")
        self.applicable(self.pk)
        self.maintain(TriggerChange(self.pk, "save", values))
        return self.sources()

    def sources(self):
        return read_sources(self.asset.pk, prepare_candidates(documents=self.docs))

    def checks(self, src, **supplied):
        scope = select_requirements(src.gaps.current)
        reports = build_sections(prepare_candidates(**supplied), src)
        with self.assertNumQueries(0):
            return collect_checks(scope, reports)

    def test_keep_needs_on_missing_fields(self):
        src = self.plan_source()
        header = src.gaps.current.header
        blank = replace(header, asset=replace(header.asset, asset_code=" "))
        no_id = replace(src, gaps=replace(src.gaps, current=replace(src.gaps.current, header=blank)))
        no_model = replace(src, ledger=replace(src.ledger, model=" "))
        for index, field in enumerate(("source", "reset"), 1):
            values = MAKER_SIGNAL.copy()
            del values[field]
            self.maintain(TriggerChange(self.pk, "save", values, (field,)), number=index)
            current = self.sources()
            doc, sig = self.checks(current, documents=self.docs, signals=self.signals)
            self.assertEqual((doc.item_id, doc.kind, sig.item_id, sig.kind), (self.pk, W, self.pk, S))
            self.assertEqual(doc.native.primary, "match")
            self.assertEqual([g.field for g in sig.native.item.dependencies if g.code == "missing"], [field])
            self.assertEqual(sig.progress, "blocked" if field == "source" else "partial")
        doc, sig = self.checks(no_id, documents=self.docs, signals=self.signals)
        self.assertEqual((doc.native.primary, sig.progress, sig.issues), ("match", "blocked", ()))
        self.assertIn("asset_invalid", sig.blockers)
        doc, sig = self.checks(no_model, documents=self.docs, signals=self.signals)
        self.assertEqual((doc.progress, doc.native.plan_side.state, sig.native.rank), ("partial", "yes", 13))
        self.assertIsNone(doc.native.ledger_side)
        self.applicable(self.pk, expected=1)
        doc, sig = self.checks(self.sources(), documents=self.docs, signals=self.signals)
        self.assertEqual((doc.native.primary, sig.native.rank), ("blocked", 1))
        for check in (doc, sig):
            self.assertEqual((check.progress, check.issues), ("blocked", ()))
            self.assertIn("reconfirm", check.blockers)

    def test_both_sides_match(self):
        src = self.plan_source()
        doc, sig = self.checks(src, documents=self.docs, signals=self.signals)
        self.assertEqual((doc.native.primary, sig.native.rank, src.gaps.current.counts), ("match", 13, (0, 2, 1)))
        self.assertEqual(doc.native.location.key, ("D", "V3", "12"))
        self.assertEqual((doc.native.plan_side.state, doc.native.ledger_side.state, doc.native.makers),
                         ("yes", "yes", ("same",)))
        self.assertEqual(sig.native.matches.direct[0].position, 1)
        for check in (doc, sig):
            self.assertEqual((check.provided, check.progress, check.issues, check.blockers), (True, "done", (), ()))

    def test_strict_condition_and_reset(self):
        text = "T > 01 C!"
        src = self.plan_source(dict(MAKER_SIGNAL, condition=text, reset=text))
        row = replace(self.signal, condition=f" {text}", reset=f"{text} ")
        _, sig = self.checks(src, documents=self.docs, signals=replace(self.signals, rows=(row,)))
        self.assertEqual((sig.native.rank, sig.issues), (13, ()))
        for field in ("condition", "reset"):
            for changed in ("T  > 01 C!", "t > 01 C!", "T > 01 C.", "Ｔ > 01 C!", "T > 01 ℃!", "T > 1 C!"):
                with self.subTest(field=field, candidate=changed):
                    signals = replace(self.signals, rows=(replace(row, **{field: changed}),))
                    doc, sig = self.checks(src, documents=self.docs, signals=signals)
                    self.assertEqual(doc.native.primary, "match")
                    diff, = [f for f in sig.native.fields if f.state == "different"]
                    self.assertEqual((diff.field, diff.plan, diff.candidate), (field, text, changed))
                    self.assertEqual([(i.code, i.cause, i.positions, i.native_order) for i in sig.issues],
                                     [(field + "_difference", 2, ((S, (1,)),), 3)])
                    self.assertEqual(sig.issues[0].advice, sig.native.findings[0].advice)

    def test_exclude_register_model(self):
        src = self.plan_source()
        exclude = replace(self.page, kind="exclude", evidence="明确排除 X")
        only_ledger = replace(self.docs, rows=(replace(exclude, models=("Y",), evidence="明确排除 Y"),
                                               replace(self.page, kind="partial")))
        variants = (
            ("Y", only_ledger, ("ledger",), ["inapplicable", "different"]),
            ("X", replace(self.docs, rows=(exclude,)), ("ledger", "plan"), ["inapplicable"]),
        )
        for model, docs, excluded, codes in variants:
            with self.subTest(ledger=model):
                current = replace(src, ledger=replace(src.ledger, model=model))
                doc, sig = self.checks(current, documents=docs, signals=self.signals)
                self.assertEqual((doc.kind, sig.native.rank, sig.issues), (W, 13, ()))
                self.assertEqual(doc.native.findings[0].sides, excluded)
                self.assertEqual((doc.native.ledger_side.model, doc.native.ledger_side.state), (model, "no"))
                self.assertEqual(doc.native.plan_side.state, "yes" if model == "Y" else "no")
                self.assertEqual([(i.code, i.cause) for i in doc.issues], [(code, 2) for code in codes])
                self.assertEqual(doc.issues[0].positions, ((W, (1,)),))
                self.assertEqual([i.advice for i in doc.issues], [f.advice for f in doc.native.findings])

    def test_page_identity_and_claims(self):
        src = self.plan_source()
        page = self.page
        other = replace(page, manufacturer="乙公司")
        variants = (
            ((replace(page, revision="V4"),), "revision", "absent", 6),
            ((replace(page, page="012"),), "page", "absent", 6),
            ((replace(page, kind="partial", models=("Y",)), replace(page, page="13")),
             None, "insufficient", 7),
            ((page, other, replace(other, kind="exclude")), None, "ambiguous", 3),
            ((page, replace(page, kind="exclude")), None, "conflict", 1),
            ((replace(page, evidence=""),), None, "affected", 4),
            ((other,), None, "maker", 2),
        )
        for rows, missing, primary, cause in variants:
            with self.subTest(primary=primary, missing=missing):
                doc, sig = self.checks(src, documents=replace(self.docs, rows=rows), signals=self.signals)
                line = doc.native
                self.assertEqual((line.primary, line.location.missing, sig.native.rank), (primary, missing, 13))
                if primary == "insufficient":
                    self.assertEqual((line.plan_side.state, line.location.related), ("unknown", (2,)))
                if primary == "ambiguous":
                    self.assertEqual([g.state for g in line.plan_side.groups], ["yes", "conflict"])
                    self.assertEqual([f.code for f in line.findings], ["ambiguous", "conflict", "maker"])
                self.assertEqual([(i.code, i.cause) for i in doc.issues], [(primary, cause)])
                self.assertEqual(doc.issues[0].positions, ((W, line.findings[0].positions),))

    def test_two_real_problems(self):
        signals = replace(self.signals, rows=(self.signal, replace(self.signal, reset="自动复位")))
        doc, sig = self.checks(self.plan_source(), documents=replace(self.docs, rows=()), signals=signals)
        self.assertEqual((doc.native.primary, sig.native.rank), ("absent", 2))
        self.assertEqual([(i.kinds, i.code, i.cause) for i in doc.issues + sig.issues],
                         [((W,), "absent", 6), ((S,), "conflict", 1), ((S,), "reset_difference", 2)])
        self.assertEqual([i.positions for i in sig.issues], [((S, (1, 2)),), ((S, (2,)),)])

    def test_single_side_still_compares(self):
        src = self.plan_source()
        submissions = (
            (W, candidates()[W], "inapplicable"),
            (S, replace(self.signals, rows=(replace(self.signal, condition="低温报警"),)), "condition_difference"),
        )
        for kind, supplied, code in submissions:
            with self.subTest(kind=kind):
                doc, sig = self.checks(src, **{kind: supplied})
                present, absent = (doc, sig) if kind == W else (sig, doc)
                self.assertEqual((present.provided, present.progress, present.issues[0].code), (True, "done", code))
                self.assertEqual((absent.provided, absent.progress, absent.native, absent.issues),
                                 (False, "na", None, ()))

    def test_ownership_is_not_ambiguity(self):
        src = self.plan_source()
        direct = self.signal
        free = replace(direct, task_id=None)
        auto = replace(free, reset="自动复位")
        invalid = replace(direct, task_id=42)
        other = replace(auto, task_id="O01")
        fragment = replace(direct, condition="", reset="自动复位")
        variants = (
            ((free,), 12, [(12, 7, (1,))]),
            ((free, free), 12, [(12, 7, (1, 2))]),
            ((direct, free, other), 13, []),
            ((free, auto), 4, [(4, 3, (1, 2))]),
            ((invalid,), 5, [(5, 4, (1,))]),
            ((direct, fragment), 2, [(2, 1, (1, 2)), (3, 2, (2,)), (7, 7, (2,))]),
            ((direct, free, invalid, fragment), 2,
             [(2, 1, (1, 4)), (3, 2, (4,)), (4, 3, (2, 4)), (5, 4, (3,)), (7, 7, (4,))]),
            ((auto,), 11, [(11, 2, (1,))]),
            ((other,), 9, [(9, 6, (1,))]),
            ((replace(direct, source="T2"),), 8, [(8, 6, (1,))]),
        )
        for rows, rank, expected in variants:
            with self.subTest(rank=rank, count=len(rows)):
                _, sig = self.checks(src, signals=replace(self.signals, rows=rows))
                self.assertEqual(sig.native.rank, rank)
                self.assertEqual([(i.native_order, i.cause, i.positions) for i in sig.issues],
                                 [(order, cause, ((S, positions),)) for order, cause, positions in expected])
                if rank == 12:
                    self.assertEqual(sig.issues[0].advice, sig.native.ownership_advice)
                    self.assertEqual(sig.native.findings, ())
                if rank == 8:
                    self.assertEqual(sig.native.matches.near_source[0].source, "T2")

    def test_technical_text_is_inert(self):
        src = self.plan_source()
        original = '=HYPERLINK("https://example.invalid/reset", "触发时自动复位")'
        page = replace(self.page, evidence=original, summary=original, source_ref=original)
        row = replace(self.signal, note=original, reference=original)
        control = self.checks(src, documents=self.docs, signals=self.signals)
        with patch("socket.socket.connect") as connect, patch("webbrowser.open") as browse:
            reports = build_sections(prepare_candidates(documents=replace(self.docs, rows=(page,)),
                                                        signals=replace(self.signals, rows=(row,))), src)
            result = collect_checks(select_requirements(src.gaps.current), reports)
        self.assertEqual(connect.mock_calls + browse.mock_calls, [])
        raw = reports.documents.catalog.data.rows[0].raw
        signal = dict(result[1].native.matches.direct[0].raw)
        self.assertEqual((raw.evidence, raw.summary, raw.source_ref, signal["reference"], signal["note"]),
                         (original,) * 5)
        for actual, baseline in zip(result, control, strict=True):
            self.assertEqual((actual.progress, actual.issues), (baseline.progress, baseline.issues))
        self.assertEqual((result[0].native.primary, result[1].native.rank), ("match", 13))

    def test_separate_supply_progress_and_result(self):
        src = self.plan_source()
        changed = replace(self.signal, reset="自动复位")
        bad = replace(self.signals, ref="", rows=(self.signal, changed))
        _, empty = self.checks(src, signals=replace(self.signals, rows=()))
        document, invalid = self.checks(src, documents=self.docs, signals=bad)
        self.assertEqual((document.progress, invalid.native.matches), ("done", None))
        model = replace(src, ledger=replace(src.ledger, model=""))
        one_side, _ = self.checks(model, documents=self.docs)
        _, difference = self.checks(src, signals=replace(self.signals, rows=(changed,)))
        values = MAKER_SIGNAL.copy()
        del values["reset"]
        self.maintain(TriggerChange(self.pk, "save", values, ("reset",)), number=1)
        partial = self.sources()
        _, missing = self.checks(partial, signals=self.signals)
        _, blocked = self.checks(partial, signals=bad)
        self.assertEqual([f.code for f in blocked.native.findings], ["header_invalid", "plan_missing"])
        self.assertEqual(blocked.issues, ())
        checks = empty, invalid, one_side, difference, missing, blocked
        self.assertEqual([(c.provided, c.progress, min((i.cause for i in c.issues), default=None)) for c in checks],
                         [(True, "done", 6), (True, "blocked", None), (True, "partial", 7),
                          (True, "done", 2), (True, "partial", 7), (True, "blocked", None)])

    def test_calendar_requires_current_reference_and_valid_header(self):
        item, = self.joint_draft("M01")
        self.applicable(item)
        self.maintain(TriggerChange(item, "save", dict(CALENDAR, calendar="C1")))
        src = self.sources()
        calendar = replace(candidates()[D], ref="C2")
        mismatch, = self.checks(src, calendar=calendar)
        self.assertEqual([(i.code, i.cause) for i in mismatch.issues], [("ref_mismatch", 2)])
        invalid, = self.checks(src, calendar=replace(calendar, source=""))
        self.applicable(item, expected=1)
        stale, = self.checks(self.sources(), calendar=calendar)
        for check, reason in ((invalid, "invalid_header"), (stale, "reconfirm")):
            self.assertEqual((check.provided, check.progress, check.issues), (True, "blocked", ()))
            self.assertIn(reason, check.blockers)
            self.assertIn("ref_mismatch", check.native.item.blockers)
            self.assertIsNone(check.native.first)

    def test_calendar_day_issues_are_distinct_from_coverage_blockers(self):
        item, = self.joint_draft("M01")
        self.applicable(item)
        self.maintain(TriggerChange(item, "save", CALENDAR))
        src = self.sources()
        calendar = candidates()[D]
        row = calendar.rows[0]
        for rows, code, cause, positions in (
            ((), "missing", 6, ()),
            ((row, row), "duplicate", 7, (1, 2)),
            ((row, replace(row, work=False)), "conflict", 1, (1, 2)),
            ((replace(row, work=None),), "insufficient", 7, (1,)),
        ):
            with self.subTest(code=code):
                day, = self.checks(src, calendar=replace(calendar, rows=rows))
                self.assertEqual([(i.code, i.cause, i.positions, i.target) for i in day.issues],
                                 [(code, cause, ((D, positions),), jan(9))])
                if not rows:
                    self.assertEqual(day.progress, "done")
        outside, = self.checks(src, calendar=replace(calendar, start=jan(10)))
        self.assertEqual((outside.progress, outside.blockers, outside.issues), ("blocked", ("outside",), ()))

    def test_shift_progress_is_independent_of_cross_comparison(self):
        src = self.plan_source(SHIFT)
        supplied = candidates()
        calendar, roster = supplied[D], supplied[B]
        bad = replace(calendar, source="", zone="Asia/Tokyo")
        day, shift = self.checks(src, calendar=bad, roster=roster)
        self.assertEqual((day.progress, day.blockers, day.issues), ("blocked", ("invalid_header",), ()))
        self.assertEqual((shift.progress, shift.issues), ("done", ()))
        self.assertEqual(shift.native.match.day, jan(10))
        self.assertIn("zone_mismatch", shift.native.days.reasons)
        for start, state in ((11, "outside"), (10, "missing")):
            with self.subTest(start=start):
                reduced = replace(calendar, start=jan(start), rows=(calendar.rows[2],))
                day, shift = self.checks(src, calendar=reduced, roster=roster)
                self.assertEqual((day.progress, shift.progress, day.issues, shift.issues), ("done", "done", (), ()))
                self.assertEqual(shift.native.days.attributed.state, state)
        _, invalid = self.checks(src, roster=replace(roster, source="", end=jan(10)))
        self.assertEqual((invalid.progress, invalid.issues), ("blocked", ()))
        self.assertEqual(invalid.blockers, ("invalid_header", "outside"))

    def test_shift_lookup_and_attribution(self):
        src = self.plan_source(SHIFT)
        roster = candidates()[B]
        row = roster.rows[3]
        variants = (
            ((), "done", [("no_ref", 6, ())]),
            ((replace(row, end=at(11, 1)),), "done", [("no_period", 6, (1,))]),
            ((replace(row, start=at(9, 22)),), "blocked", []),
            ((replace(row, evidence=None),), "partial", [("missing_evidence", 7, (1,))]),
            ((row, replace(row, start=None)), "partial", [("interference", 4, (1, 2))]),
            ((row, replace(row, day=jan(11))), "partial", [("multiple", 3, (1, 2)), ("day_conflict", 1, (1, 2))]),
            ((row, replace(row, start=at(11, 0), day=jan(11))), "partial",
             [("multiple", 3, (1, 2)), ("overlap", 1, (1, 2))]),
        )
        for rows, progress, expected in variants:
            with self.subTest(progress=progress, expected=expected):
                _, shift = self.checks(src, roster=replace(roster, rows=rows))
                self.assertEqual([(i.code, i.cause, i.positions) for i in shift.issues],
                                 [(code, cause, ((B, positions),)) for code, cause, positions in expected])
                self.assertEqual(shift.progress, progress)
                self.assertIsNone(shift.native.match.day)
                self.assertTrue(all(i.advice for i in shift.issues))

    def test_only_independent_model_facts_survive_incomplete_citation(self):
        values = MAKER_SIGNAL.copy()
        del values["model"]
        src = self.plan_source(values)
        doc, _ = self.checks(src, documents=self.docs)
        self.assertEqual((doc.progress, doc.native.ledger_side.state, doc.native.plan_side),
                         ("partial", "yes", None))
        self.assertEqual([(i.code, i.cause) for i in doc.issues], [("incomplete", 7)])
        invalid, _ = self.checks(src, documents=replace(self.docs, ref=""))
        self.assertEqual((invalid.progress, invalid.issues), ("blocked", ()))
        self.assertEqual([f.code for f in invalid.native.findings], ["blocked", "incomplete"])
        del values["page"]
        self.maintain(TriggerChange(self.pk, "save", values, ("page",)), number=1)
        unlocated, _ = self.checks(self.sources(), documents=self.docs)
        self.assertEqual((unlocated.progress, unlocated.issues), ("blocked", ()))
        self.assertIn("incomplete", unlocated.blockers)

    def test_incomplete_candidate_retains_comparisons_and_unrelated_notices(self):
        src = self.plan_source()
        pages = (replace(self.page, models=("X", "Y")), replace(self.page, models=("X", "Z")))
        signals = replace(self.signals, rows=(replace(self.signal, condition="预警", reset=""),))
        doc, sig = self.checks(src, documents=replace(self.docs, rows=pages), signals=signals)
        self.assertIn("other_conflict", [f.code for f in doc.native.findings])
        self.assertEqual((doc.native.primary, doc.issues, doc.progress), ("match", (), "done"))
        self.assertEqual([(i.code, i.cause) for i in sig.issues], [("condition_difference", 2),
                                                                 ("candidate_missing", 7)])
        self.assertEqual(sig.progress, "partial")
        for rows in ((self.page, replace(self.page, manufacturer="乙公司")), (replace(self.page, evidence=""),)):
            with self.subTest(count=len(rows)):
                doc, _ = self.checks(src, documents=replace(self.docs, rows=rows))
                self.assertEqual(doc.progress, "partial")

    def test_near_signal_is_only_a_clue_when_a_row_might_match(self):
        near = replace(self.signal, source="T2")
        uncertain = replace(self.signal, source=None)
        _, sig = self.checks(self.plan_source(), signals=replace(self.signals, rows=(near, uncertain)))
        self.assertEqual([f.rank for f in sig.native.findings], [5, 8])
        self.assertEqual([(i.cause, i.positions) for i in sig.issues], [(4, ((S, (2,)),))])
        self.assertEqual(sig.progress, "partial")

    def test_align_by_draft_item_in_requirement_order(self):
        self.device_a()
        src = self.sources()
        reports = build_sections(prepare_candidates(**candidates()), src)
        days, shifts = reports.calendar.lines, reports.roster.lines
        reversed_lines = replace(reports, calendar=replace(reports.calendar, lines=days[::-1]),
                                 roster=replace(reports.roster, lines=shifts[::-1]))
        scope = select_requirements(src.gaps.current)
        with self.assertNumQueries(0):
            checks = collect_checks(scope, reversed_lines)
        self.assertEqual([(c.item_id, c.kind) for c in checks],
                         [(self.m01, D), (self.m02, S), (self.m03, D), (self.m03, B), (self.m03, W),
                          (self.o01, D), (self.o01, B)])
        expected = (days[0], reports.signals.items[0], days[1], shifts[0], reports.documents.lines[0],
                    days[2], shifts[1])
        for check, original in zip(checks, expected, strict=True):
            self.assertIs(check.native, original)

    def test_shift_issues_cite_only_their_own_evidence(self):
        src = self.plan_source(SHIFT)
        roster = candidates()[B]
        row = roster.rows[3]
        incomplete = replace(row, start=None)
        earlier = replace(row, start=at(10, 21), end=at(11, 1))
        variants = (
            ((row, replace(row, day=jan(11)), incomplete),
             {"multiple": (1, 2), "day_conflict": (1, 2), "interference": (1, 2, 3)}),
            ((row, replace(row, day=jan(11)), replace(row, day=None)),
             {"multiple": (1, 2, 3), "day_conflict": (1, 2), "missing_day": (3,)}),
            ((replace(row, evidence=None), earlier, incomplete),
             {"overlap": (1, 2), "missing_evidence": (1,), "interference": (1, 3)}),
        )
        for rows, expected in variants:
            with self.subTest(expected=expected):
                _, shift = self.checks(src, roster=replace(roster, rows=rows))
                self.assertEqual(shift.native.match.related, (1, 2, 3))
                self.assertEqual({i.code: i.positions for i in shift.issues},
                                 {code: ((B, positions),) for code, positions in expected.items()})
                self.assertEqual(len({i.advice for i in shift.issues}), len(expected))
