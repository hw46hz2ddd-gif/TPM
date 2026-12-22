from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec

from django.test import TestCase

from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_applicability import Judgment
from ..asset_plan_triggers import TriggerChange as C
from ..models import ApplicabilityItem, ExemptionCounter, InspectionCounter, TriggerCounter
from ..signal_catalog import build_catalog
from ..signal_input import prepare_signals
from .signal_fixtures import sig01
from .signal_plan_fixtures import SignalPlanFixture


class SignalReportTests(SignalPlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.signal_draft()
        self.rows = sig01().rows
        self.base, _, self.other = self.rows[:3]
        self.auto = replace(self.base, reset="自动复位")
        self.free = replace(self.base, task_id=None)

    def gaps(self):
        return read_plan_activation_gaps(self.asset.pk)

    def report(self, gaps, rows, **header):
        catalog = build_catalog(prepare_signals(replace(sig01(), rows=rows, **header)))
        self.assertIsNotNone(find_spec("apps.maintenance.signal_report"))
        from ..signal_report import build_signal_report

        with self.assertNumQueries(0):
            report = build_signal_report(catalog, gaps)
            self.assertIs(report.gaps, gaps)
            self.assertIs(report.catalog, catalog)
            self.assertEqual(deepcopy(report), report)
            if report.selection.total is not None:
                self.assertEqual(sum(report.counts), report.selection.total)
            return report

    def test_four_layers(self):
        gaps = self.gaps()
        fixed = self.rows.copy()
        fixed[5] = replace(fixed[5], reset="人工复位")
        owned = fixed.copy()
        owned[3] = replace(owned[3], task_id="O02")
        reports = [self.report(gaps, rows) for rows in (self.rows, fixed, owned)]
        self.assertEqual([r.counts for r in reports], [(2, 1, 1, 0), (3, 1, 0, 0), (4, 0, 0, 0)])
        self.assertEqual([r.rank for r in reports], [7, 9, 10])
        self.assertEqual([r.catalog.group_counts for r in reports],
                         [(2, 3, 3, 1, 1, 1, 0), (2, 3, 3, 1, 2, 0, 0), (2, 3, 4, 0, 2, 0, 0)])
        for report in reports:
            self.assertEqual(report.gaps.current.counts, (0, 5, 4))
            self.assertIn("不可派工", report.gaps.scope)
            self.assertEqual((report.catalog.quality, report.quality_conclusion), (3, "存在需核实的资料"))
        self.assertEqual([r.catalog.row_counts for r in reports], [
            (7, 6, 1, 6, 1, 1, 0, 0, 5), (7, 6, 1, 6, 1, 1, 0, 0, 5), (7, 6, 1, 6, 1, 0, 0, 0, 5)])
        self.assertTrue(all(r.selection.total == 4 for r in reports))
        first = reports[0]
        self.assertEqual(tuple(self.rows[p-1].number for p in first.catalog.problem_positions), (18, 19, 22, 23, 24))
        self.assertEqual(self.report(gaps, self.rows), first)
        reordered = self.report(gaps, list(reversed(self.rows)))
        self.assertEqual((reordered.rank, reordered.counts, reordered.affected), (7, first.counts, (1, 0, 0)))
        self.assertEqual(reordered.issues[0].positions, (2, 3))
        self.assertEqual([r.number for r in reordered.items[-1].matches.direct], [23, 22])
        without_19 = self.report(gaps, self.rows[:1] + self.rows[2:])
        self.assertEqual(without_19.counts, first.counts)
        self.assertEqual(without_19.items[0].item.gap.task_id, "M02")
        self.assertEqual([row.number for row in without_19.items[0].matches.direct], [18])
        m03 = first.items[-1]
        self.assertEqual((m03.item.gap.task_id, m03.rank), ("M03", 2))
        self.assertEqual([(r.position, r.number, r.condition, r.reset) for r in m03.matches.direct],
                         [(5, 22, "振动报警", "人工复位"), (6, 23, "振动报警", "自动复位")])
        self.assertIn("复位依据", m03.findings[0].advice)
        self.assertEqual(tuple(g.code for g in m03.item.dependencies), ("document", "signal"))

    def only(self, *tasks, round_number=0):
        fields = ("signal", "source", "condition", "reset")
        maker = ("document", "revision", "page", "model", "underlying")
        maintenance = [C(pk, "save", {"rule": "runtime"}, fields + extra)
                       for pk, extra in ((self.m02, ()), (self.m03, maker)) if pk not in tasks]
        inspections = [C(pk, "save", {"rule": "calendar"}, fields)
                       for pk in (self.o01, self.o02) if pk not in tasks]
        if maintenance:
            self.maintain(*maintenance, number=1, expected_round=round_number)
        if inspections:
            self.inspect_save(*inspections, number=1, expected_round=round_number)
        return self.gaps()

    def test_header_stops_only_item_checks(self):
        gaps = self.only(self.m02, self.o01)
        for field in ("ref", "source", "version"):
            with self.subTest(field=field):
                r = self.report(gaps, [self.base, self.auto], **{field: ""})
                self.assertEqual((r.catalog.quality, r.rank, r.counts), (1, 4, (0, 0, 0, 2)))
                self.assertEqual(len(r.catalog.conflicts), 1)
                self.assertEqual([i.code for i in r.issues], ["header_invalid"])
                self.assertEqual(r.issues[0].item_ids, (self.m02, self.o01))

    def test_one_item_many_reasons(self):
        gaps = self.only(self.m02)
        rows = [*self.rows[:2], replace(self.auto, number=20), replace(self.auto, source=None, number=21),
                replace(self.other, task_id=None, number=22)]
        r = self.report(gaps, rows)
        self.assertEqual(r.catalog.problem_positions, (1, 2, 3, 4))
        self.assertEqual(r.catalog.group_counts[-3:], (1, 1, 0))
        self.assertEqual((r.items[0].rank, r.counts), (2, (0, 0, 1, 0)))
        self.assertTrue(hasattr(r, "affected"))
        self.assertEqual(r.affected, (1, 1, 1))
        self.assertEqual({i.code: i.positions for i in r.issues}, {
            "conflict": (1, 2, 3), "reset_difference": (3, 5), "condition_difference": (5,),
            "ambiguity": (1, 2, 3, 5), "interference": (4,)})
        for issue in r.issues:
            self.assertEqual((issue.item_ids, issue.count), ((self.m02,), 1))
            self.assertTrue(getattr(issue.entries[0], "advice", ()))
        self.assertIn("触发条件", next(i for i in r.issues if i.code == "condition_difference").entries[0].advice[0])

    def test_direct_difference_and_unassigned(self):
        gaps = self.only(self.m02)
        for rows in ([self.auto, self.free], [self.auto, self.free, self.free], [self.free, self.free, self.auto]):
            with self.subTest(rows=rows):
                r = self.report(gaps, rows)
                self.assertEqual((r.items[0].rank, r.selection.total), (3, 1))
                self.assertEqual([f.rank for f in r.items[0].findings], [3, 4])
                self.assertEqual([i.code for i in r.issues], ["reset_difference", "ambiguity"])
                self.assertEqual(r.affected, (0, 0, 1))

    def test_uncertain_not_absent(self):
        gaps = self.only(self.m02)
        for source, rank, codes in ((None, 5, ["interference"]), ("T1", 13, []), ("T2", 8, ["source_difference"])):
            with self.subTest(source=source):
                r = self.report(gaps, [replace(self.base, source=source)])
                self.assertEqual(r.items[0].rank, rank)
                self.assertEqual([i.code for i in r.issues], codes)
                for issue in r.issues:
                    self.assertEqual(issue.positions, (1,))
                    self.assertIn("来源", issue.entries[0].findings[0].advice)

    def test_blind_positions(self):
        blind = replace(self.free, asset_code=None, source=None, signal=None)
        r = self.report(self.gaps(), [blind, replace(blind, task_id="O01")])
        self.assertTrue(hasattr(r, "blind_impacts"))
        self.assertEqual(r.blind_impacts, ((1, (self.m02, self.o01, self.o02, self.m03)), (2, (self.o01,))))
        self.assertEqual(r.issues[0].count, 4)
        self.assertEqual(r.issues[0].positions, (1, 2))
        self.assertEqual([f.positions for f in r.issues[0].entries[1].findings], [(1,), (2,)])


    def test_current_asset_only(self):
        def blank_asset(gaps):
            current = gaps.current
            header = replace(current.header, asset=replace(current.header.asset, asset_code=" "))
            return self.report(replace(gaps, current=replace(current, header=header)), self.rows)

        self.seed_round("returned")
        reports = []
        for code in ("A-01", " a "):
            self.asset.asset_code = code
            self.asset.save()
            r = self.report(self.gaps(), self.rows)
            self.assertEqual(r.gaps.current.header.asset.asset_code, code.strip())
            self.assertEqual(r.gaps.simulation.snapshot.header.asset.asset_code, "A")
            reports.append(r)
        self.assertEqual([r.counts for r in reports], [(0, 0, 4, 0), (2, 1, 1, 0)])
        blank = blank_asset(self.gaps())
        zero = blank_asset(self.only(round_number=1))
        self.assertEqual((blank.rank, blank.counts, blank.selection.total), (5, (0, 0, 0, 4), 4))
        self.assertEqual((zero.rank, zero.selection.total), (8, 0))

    def checked_history(self):
        self.seed_round("checked")
        frozen = self.gaps().simulation.snapshot
        self.assertEqual([row.task_key for row in frozen.rows], ["m02", "o01", "o02", "m03"])
        return frozen

    def assert_damaged_report(self, frozen, area, official_counts, ids, total):
        gaps = self.gaps()
        self.assertEqual([problem.area for problem in gaps.current.problems], [area])
        self.assertEqual(gaps.current.counts, official_counts)
        self.assertEqual(gaps.simulation.state, "模拟核对完成")
        self.assertEqual(gaps.simulation.snapshot, frozen)
        normal = [self.base, self.other, replace(self.rows[3], task_id="O02"), self.rows[4]]
        conflicts = [replace(self.base, condition="高温预警", reset=None),
                     replace(self.other, reset="人工复位")]
        for rows, conflict_count in ((normal, 0), (normal + conflicts, 2)):
            with self.subTest(catalog_conflicts=conflict_count):
                report = self.report(gaps, rows)
                self.assertEqual(len(report.catalog.conflicts), conflict_count)
                self.assertEqual(report.gaps, self.gaps())
                self.assertEqual(report.selection.total, total)
                self.assertEqual(tuple(r.item.gap.item_id for r in report.items), ids)
                if not ids:
                    self.assertEqual((report.rank, report.counts, report.issues), (1, (0, 0, 0, 0), ()))
                    continue
                self.assertEqual(report.rank, 5)
                if conflict_count:
                    self.assertEqual(report.counts, (1, 0, 1, 0))
                    self.assertEqual([r.rank for r in report.items], [2, 13])
                    self.assertEqual([i.item_ids for i in report.issues if i.code == "conflict"], [(ids[0],)])
                else:
                    self.assertEqual((report.counts, report.issues), ((2, 0, 0, 0), ()))

    def test_damaged_maintenance_keeps_inspections(self):
        frozen = self.checked_history()
        TriggerCounter._writer.update(number=3)
        self.assert_damaged_report(frozen, "configuration", (0, 2, 2), (self.o01, self.o02), None)

    def test_damaged_inspection_keeps_maintenance(self):
        frozen = self.checked_history()
        InspectionCounter._writer.update(number=3)
        self.assert_damaged_report(frozen, "inspection", (0, 3, 2), (self.m02, self.m03), None)

    def test_damaged_exemption_keeps_known_total(self):
        frozen = self.checked_history()
        self.review(Judgment(self.m02, "excluded", "无"), Judgment(self.m03, "excluded", "无"),
                    expected_number=1, draft_number=2, expected_round=1)
        self.exempt(expected_review_number=2, expected_round=1)
        ExemptionCounter._writer.update(number=2)
        self.assert_damaged_report(frozen, "exemption", (0, 2, 2), (self.o01, self.o02), 2)

    def test_damaged_shared_review_never_uses_history(self):
        frozen = self.checked_history()
        ApplicabilityItem._writer.filter(plan_item_id=self.o01).update(note="")
        self.assert_damaged_report(frozen, "review", (None, None, None), (), None)

    def test_partial_with_known_conflict(self):
        self.only(self.m02, self.o01)
        TriggerCounter._writer.update(number=3)
        gaps = self.gaps()
        r = self.report(gaps, [self.other, replace(self.other, reset="人工复位")])
        self.assertEqual((r.rank, r.selection.total, r.counts), (5, None, (0, 0, 1, 0)))
        self.assertEqual((r.items[0].rank, r.affected), (2, (1, 0, 0)))
        self.assertEqual(r.issues[0].item_ids, (self.o01,))
        self.assertEqual(r.gaps, self.gaps())

    def test_three_independent_priorities(self):
        no_draft = read_plan_activation_gaps(self.make_asset("B").pk)
        valid = self.only(self.m02)
        conflict = [self.base, self.auto]
        self.inspect_save(C(self.o01, "save", {"rule": "manufacturer"}), number=2)
        pending = self.gaps()
        TriggerCounter._writer.update(number=4)
        partial = self.gaps()
        TriggerCounter._writer.update(number=2)
        self.inspect_save(C(self.o01, "save", {"rule": "calendar"}), number=3)
        self.maintain(C(self.m02, "save", {"rule": "runtime"}, ("signal", "source", "condition", "reset")), number=2)
        zero = self.gaps()
        self.replace_template()
        changed = self.gaps()
        ApplicabilityItem._writer.filter(plan_item_id=self.o01).update(note="")
        broken = self.gaps()
        self.assertTrue(broken.current.replacements and broken.current.problems)
        reports = (
            self.report(broken, conflict), self.report(changed, conflict, ref=""),
            self.report(no_draft, [], ref=""), self.report(partial, conflict, ref=""),
            self.report(partial, conflict), self.report(pending, conflict),
            self.report(valid, conflict), self.report(zero, []),
            self.report(valid, [self.free, self.free]), self.report(valid, [self.base]),
        )
        self.assertTrue(partial.current.problems and reports[4].selection.pending)
        self.assertEqual(reports[5].affected, (1, 0, 0))
        self.assertEqual(tuple(r.rank for r in reports), tuple(range(1, 11)))
        self.assertEqual(tuple(r.conclusion for r in reports), (
            "当前资料无法核实", "须重选模板", "尚未建立计划稿", "候选清单表头无效", "仅完成部分核对",
            "仍有项目待判断", "存在待澄清问题", "无相关信号项目", "规则相符，部分或全部任务归属未明确", "本次任务规则全部相符"))
        self.assertEqual({r.catalog.quality: r.quality_conclusion for r in reports}, {
            1: "表头无效", 2: "未提供信号记录", 3: "存在需核实的资料", 4: "仅有提示", 5: "已提供记录未发现异常"})
        for r in reports[:3]:
            self.assertEqual((r.selection.total, r.items), (None, ()))

    def test_all_item_priorities(self):
        gaps = self.only(self.m02)
        values = dict(rule="condition", source="T1", signal="轴承温度", condition="高温报警")
        self.maintain(C(self.m02, "save", values, ("reset",)), number=2)
        missing = self.gaps()
        self.applicable(self.m02, expected=1)
        stale = self.gaps()
        incomplete = replace(self.base, reset=None)
        reports = (
            self.report(stale, [], ref=""), self.report(gaps, [self.base, self.auto]),
            self.report(gaps, [self.auto]), self.report(gaps, [self.free, replace(self.auto, task_id=None)]),
            self.report(gaps, [replace(self.base, source=None)]), self.report(missing, [incomplete]),
            self.report(gaps, [incomplete]), self.report(gaps, [replace(self.base, source="X"),
                                                             replace(self.base, signal="Y")]),
            self.report(gaps, [self.other]), self.report(gaps, []),
            self.report(gaps, [replace(self.auto, task_id=None)]), self.report(gaps, [self.free]),
            self.report(gaps, [self.base]),
        )
        self.assertEqual(tuple(r.items[0].rank for r in reports), tuple(range(1, 14)))
        self.assertEqual([{issue.code for issue in r.issues} for r in reports], [
            {"reconfirm", "header_invalid", "plan_missing"}, {"conflict", "reset_difference"},
            {"reset_difference"}, {"ambiguity", "reset_difference"}, {"interference"},
            {"plan_missing", "candidate_missing"}, {"candidate_missing"}, {"signal_difference", "source_difference"},
            {"task_missing"}, {"signal_missing"}, {"reset_difference"}, set(), set()])
        self.assertEqual(self.report(stale, [self.base]).rank, 7)
