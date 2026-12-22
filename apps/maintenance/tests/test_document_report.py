from dataclasses import replace
from importlib.util import find_spec

from django.test import TestCase

from ..asset_plan_activation_gaps import read_plan_activation_gaps
from ..asset_plan_triggers import TriggerChange
from ..document_input import prepare_documents
from ..document_pages import analyze_pages
from ..document_source import Ledger
from ..models import (ApplicabilityItem, InspectionBatch, InspectionCounter, PlanReviewDecision,
                      PlanReviewRound, TriggerCounter)
from .document_fixtures import doc01
from .roster_fixtures import MixedRosterFixture


class DocumentReportTests(MixedRosterFixture, TestCase):
    def report(self, candidate=None, *, gaps=None, asset=None, model="示例"):
        asset = asset or self.asset
        gaps = gaps or read_plan_activation_gaps(asset.pk)
        catalog = analyze_pages(prepare_documents(candidate or doc01()))
        ledger = Ledger(asset.pk, asset.asset_code, asset.name, model, asset.manufacturer, asset.updated_at)
        self.assertIsNotNone(find_spec("apps.maintenance.document_report"))
        from ..document_report import build_document_report

        with self.assertNumQueries(0):
            return build_document_report(catalog, gaps, ledger)

    def test_m03_counts_before_and_after(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        first, second = (self.report(gaps=gaps, model=m) for m in ("示例", "X"))
        self.assertEqual((first.lines[0].primary, second.lines[0].primary), ("inapplicable", "match"))
        self.assertIs(first.gaps, gaps)
        self.assertEqual((first.gaps.current.counts, second.gaps.current.counts), ((0, 11, 4), (0, 11, 4)))
        counts = first.catalog.counts
        self.assertEqual((first.catalog.quality.total, counts.files, counts.versions, counts.pages), (2, 1, 2, 2))
        self.assertEqual((len(first.lines[0].item.dependencies), len(gaps.formal)), (4, 4))
        self.assertEqual((first.stats.clarify, second.stats.matched), (1, 1))
        self.assertEqual(dict(first.stats.counts)["inapplicable"], 1)

    def test_one_item_many_findings(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        values = dict(next(g.values for g in gaps.current.gaps if g.code == "document"))
        values.update(revision="V2", page="12", model="Y")
        self.maintain(TriggerChange(self.maker, "save", values), number=1)
        gaps = read_plan_activation_gaps(self.asset.pk)
        candidate = doc01()
        row = replace(candidate.rows[0], models=("X",), evidence="仅列 X", revision="V2", page="12")
        rows = (row, replace(row, kind="exclude", evidence="排除 X", number=22),
                replace(row, number=23), replace(row, kind="partial", models=("Y",), evidence="", number=24))
        sample = self.report(replace(candidate, rows=rows), gaps=gaps, model="X")
        q, n = sample.catalog.quality, sample.catalog.counts
        self.assertEqual((q.total, q.located, q.valid, q.invalid, q.affected), (4, 4, 3, 1, 4))
        self.assertEqual((n.pages, n.duplicates, n.conflict_pages), (1, 1, 1))
        plus_good = self.report(replace(candidate, rows=(*rows, replace(row, page="13"))), gaps=gaps, model="X")
        self.assertEqual((plus_good.catalog.quality.affected, plus_good.catalog.quality.total), (4, 5))
        s = sample.stats
        self.assertEqual((s.total, s.matched, s.clarify, s.blocked), (1, 0, 1, 0))
        self.assertEqual(dict(s.counts).get("inapplicable", 0), 0)
        f4 = self.report(replace(candidate, rows=rows[:2]), gaps=gaps, model="X")
        self.assertEqual(dict(f4.stats.counts)["inapplicable"], 1)
        self.assertEqual(dict(f4.stats.counts)["conflict"], 1)

        self.inspect_save(TriggerChange(self.other_o, "save", dict(sample.lines[0].item.gap.values)), number=1)
        two = self.report(replace(candidate, rows=rows), model="X")
        self.assertEqual(dict(two.stats.counts)["different"], 2)
        self.assertEqual([(p, f.code) for p, f in two.index if f.code in ("conflict", "affected")],
                         [(4, "conflict"), (5, "conflict"), (4, "affected"), (5, "affected")])
        both_rows = [replace(r, models=("Y",)) for r in rows[:2]]
        both = self.report(replace(candidate, rows=both_rows), model="Y")
        self.assertEqual(dict(both.stats.counts)["conflict"], 2)
        self.assertEqual(next(f for _, f in both.index if f.code == "conflict").sides, ("ledger", "plan"))

    def test_quality_is_independent_of_project_matches(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        original = doc01()
        bad_row = replace(original.rows[1], evidence="")
        candidates = (replace(original, ref=""), replace(original, rows=[]),
                      replace(original, rows=[original.rows[0], bad_row]),
                      replace(original, rows=[*original.rows, replace(original.rows[1], number=23)]), original)
        bad, empty, unrelated, duplicate, clean = reports = [
            self.report(c, gaps=gaps, model="X") for c in candidates]
        self.assertEqual([r.quality_state for r in reports], ["invalid_header", "empty", "review", "notice", "clean"])
        self.assertEqual((bad.stats.blocked, empty.stats.clarify, unrelated.stats.matched), (1, 1, 1))
        self.assertEqual((unrelated.catalog.quality.affected, duplicate.catalog.quality.affected,
                          clean.catalog.quality.affected), (1, 2, 0))

    def test_priorities_do_not_set_unknown_to_zero(self):
        from ..activation_items import item_gaps
        from ..trigger_rules import assess

        bad = replace(doc01(), version="")
        no_draft = self.report(bad, asset=self.make_asset("B"))
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        invalid, clarify, match = self.report(bad, gaps=gaps), self.report(gaps=gaps), self.report(gaps=gaps, model="X")

        def rule(values):
            row = gaps.current.rows[4]
            verdict = assess("other", values)
            row = replace(row, values=verdict.values, missing=verdict.missing, external=verdict.external)
            current = replace(gaps.current, gaps=item_gaps(row, None))
            return self.report(gaps=replace(gaps, current=current), model="X")

        bottom = rule(dict(rule="manufacturer", document="D", revision="V", page="1", model="X"))
        other = rule({})
        none = rule(dict(rule="condition"))
        partial = self.report(gaps=gaps, model=" ")
        self.assertEqual((bottom.stats.total, bottom.stats.matched, other.stats.total), (1, 1, None))
        self.assertEqual((partial.stats.total, partial.lines[0].plan_side.state), (1, "yes"))
        self.replace_template()
        reselect = self.report(bad)
        self.assertTrue(reselect.gaps.current.reference)
        self.assertEqual((reselect.lines, reselect.stats.total), ((), None))
        ApplicabilityItem._writer.filter(plan_item_id=self.m).update(note="")
        unknown = self.report(bad)
        self.assertIsNone(unknown.stats.total)
        ranked = (unknown, reselect, no_draft, invalid, partial, bottom, clarify, none, match)
        self.assertEqual([r.overall for r in ranked],
                         ["unknown", "reselect", "no_draft", "invalid_header", "partial", "pending",
                          "clarify", "none", "match"])
        self.assertEqual((other.overall, none.stats.total), ("pending", 0))

    def test_readable_reference_findings_and_provenance(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        report = self.report(gaps=gaps)
        for phrase in ("DOC-01", "第 3 版", "计划未绑定清单版本", "位置 5", "M03", "D / V / 1",
                       "输入位置 1", "原行 21", "甲公司", "台账与计划", "计划与资料", "台账与资料",
                       "本页仅适用于 X 和 Y", "不适用", "V2", "核对铭牌", "仅供补资料，未批准、未生效、不可派工"):
            self.assertIn(phrase, report.notice)
        base = doc01().rows[0]
        for field, value, reason in (("document", "E", "未见该文件"), ("revision", "V2", "有文件但未见指定版本"),
                                     ("page", "01", "有该版本但未见指定页")):
            candidate = replace(doc01(), rows=[replace(base, **{field: value})])
            self.assertIn(reason, self.report(candidate, gaps=gaps).notice)
        huge = 10**10000
        report = self.report(replace(doc01(), rows=[replace(base, number=huge)]), gaps=gaps)
        self.assertEqual(report.catalog.data.rows[0].number, huge)
        self.assertIn("按输入位置追溯", report.notice)

    def test_partial_current_keeps_verified_maintenance(self):
        self.mixed()
        InspectionCounter._writer.update(number=4)
        partial = self.report()
        self.assertEqual(partial.gaps.current.counts, (0, 8, 3))
        self.assertEqual((partial.overall, partial.stats.total, partial.stats.clarify), ("partial", None, 1))
        self.assertEqual([line.item.gap.task_id for line in partial.lines], ["M03"])

    def test_partial_current_keeps_verified_inspection(self):
        self.mixed()
        item = self.report().lines[0].item
        self.inspect_save(TriggerChange(self.other_o, "save", dict(item.gap.values)), number=1)
        TriggerCounter._writer.update(number=4)
        partial = self.report(model="X")
        self.assertEqual((partial.overall, partial.stats.total, partial.stats.matched), ("partial", None, 1))
        self.assertEqual([line.item.gap.position for line in partial.lines], [4])

    def test_old_and_latest_round_damage_preserve_current_claims(self):
        self.mixed()
        self.seed_round("returned")
        self.seed_round(number=2)
        intact = self.report(model="X")
        PlanReviewRound._writer.filter(number=1).update(payload={})
        older = self.report(model="X")
        self.assertEqual(older.gaps.simulation, intact.gaps.simulation)
        PlanReviewRound._writer.filter(number=2).update(payload={})
        corrupt = self.report(model="X")
        self.assertIsNone(corrupt.gaps.simulation.snapshot)
        self.assertIn("待审锁定", corrupt.gaps.simulation.notice)
        PlanReviewRound._writer.filter(number=2).delete()
        broken = self.report(model="X")
        self.assertIn("停写", broken.gaps.simulation.notice)
        for report in (older, corrupt, broken):
            self.assertEqual((report.lines, report.overall), (intact.lines, "match"))

    def test_unverified_historical_source_preserves_current_claims(self):
        self.mixed()
        self.seed_round("returned")
        before = self.report()
        InspectionBatch._writer.update(change_reason="来源已变")
        limited = self.report()
        self.assertEqual(limited.gaps.simulation.source, "历史来源无法核实")
        self.assertEqual(limited.gaps.comparison.extent, "部分可比")
        self.assertIsNotNone(limited.gaps.simulation.snapshot)
        self.assertEqual(limited.lines, before.lines)

    def test_foreign_decision_is_never_reported(self):
        self.mixed()
        original = self.report()
        row = self.seed_round("returned")
        foreign = self.make_asset("B")
        PlanReviewDecision._writer.filter(round=row).update(asset_uuid=foreign.pk, note="他机专属")
        restricted = self.report()
        self.assertNotIn("他机专属", repr(restricted))
        self.assertIn("停写", restricted.gaps.simulation.notice)
        self.assertEqual(restricted.lines, original.lines)

    def test_readable_report_distinguishes_group_claims_and_counts(self):
        self.mixed()
        a = doc01().rows[0]
        b = replace(a, manufacturer="乙公司", kind="exclude", evidence="  正文  ", number=22)
        report = self.report(replace(doc01(), rows=[a, b]), model="X")
        for phrase in ("第 2 稿", "输入 2 行，可定位 2 行，必填有效 2 行",
                       "文件名 1 个，文件版本组合 1 个，页面引用组合 1 个",
                       "甲公司：支持", "乙公司：不适用", "“  正文  ”"):
            self.assertIn(phrase, report.notice)

    def test_ambiguous_sources_trace_claims_and_suspend_only_affected_group(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        first = replace(doc01().rows[0], kind="exclude", evidence="排除 X", models=("X",))
        partial = replace(first, kind="partial", evidence="", number=22)
        other = replace(doc01().rows[0], manufacturer="乙公司", number=23)
        broken = replace(first, kind="complete", models=("X", " ", "Z"), number=24)
        rows = (first, partial, other, broken)
        sample = self.report(replace(doc01(), rows=rows), gaps=gaps, model="X")
        self.assertNotIn("甲公司：不适用", sample.notice)
        self.assertRegex(sample.notice, r"甲公司.*型号“X”.*暂缓.*输入位置 2.*输入位置 4")
        self.assertRegex(sample.notice, r"排除声明.*输入位置 1，原行 21")
        self.assertRegex(sample.notice, r"乙公司：支持.*输入位置 3，原行 23")
        self.assertRegex(sample.notice, r"命中，输入位置 4.*X.*第 2 个成员无效.*Z")
        rows = (replace(first, manufacturer=None), replace(other, manufacturer=None))
        notice = self.report(replace(doc01(), rows=rows), gaps=gaps, model="X").notice
        self.assertRegex(notice, r"未署名：不适用.*输入位置 1，原行 21")
        self.assertRegex(notice, r"未署名：支持.*输入位置 2，原行 23")

    def test_invalid_header_still_counts_missing_reference(self):
        self.mixed()
        gaps = read_plan_activation_gaps(self.asset.pk)
        values = dict(next(g.values for g in gaps.current.gaps if g.code == "document"))
        del values["page"]
        self.maintain(TriggerChange(self.maker, "save", values, remove=("page",)), number=1)
        report = self.report(replace(doc01(), ref=""))
        line, = report.lines
        self.assertEqual(line.item.missing, ("page",))
        self.assertEqual((line.primary, line.location, line.ledger_side, line.plan_side),
                         ("blocked", None, None, None))
        self.assertEqual((report.stats.blocked, report.stats.clarify), (1, 0))
        self.assertEqual([f.code for f in line.findings], ["blocked", "incomplete"])
        self.assertEqual([(p, f.code) for p, f in report.index], [(5, "blocked"), (5, "incomplete")])
        self.assertEqual(dict(report.stats.counts), {"blocked": 1, "incomplete": 1})

    def test_possible_location_does_not_claim_missing_page(self):
        self.mixed()
        candidate = doc01()
        row = replace(candidate.rows[0], page="")
        report = self.report(replace(candidate, rows=[row]), model="X")
        line, = report.lines
        self.assertEqual((line.primary, line.location.missing, line.location.possible), ("affected", "page", (1,)))
        self.assertNotIn("有该版本但未见指定页", report.notice)
        self.assertIn("尚无精确命中", report.notice)
        self.assertIn("可能涉及，输入位置 1", report.notice)
        self.assertNotIn("；", line.findings[0].reason + line.findings[0].advice)

    def test_distinct_duplicate_groups_count_the_item_once(self):
        self.mixed()
        candidate = doc01()
        first = replace(candidate.rows[0], models=("X",), evidence="只列 X")
        other = replace(first, manufacturer="乙公司", models=("Y",), evidence="只列 Y", number=22)
        rows = (first, other, replace(first, number=23), replace(other, number=24))
        report = self.report(replace(candidate, rows=rows), model="X")
        self.assertEqual(report.catalog.counts.duplicates, 2)
        self.assertEqual(dict(report.stats.counts)["duplicate"], 1)
        duplicate, = [f for _, f in report.index if f.code == "duplicate"]
        self.assertEqual(duplicate.positions, (1, 2, 3, 4))
        self.assertEqual(report.notice.count("声明重复待核"), 1)
        self.assertRegex(report.notice, r"第 1 组.*输入位置 1，原行 21、输入位置 3，原行 23")
        self.assertRegex(report.notice, r"第 2 组.*输入位置 2，原行 22、输入位置 4，原行 24")
        self.assertEqual(duplicate.position_groups, ((1, 3), (2, 4)))
