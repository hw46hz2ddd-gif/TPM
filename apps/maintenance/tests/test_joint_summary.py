from dataclasses import replace

from django.test import TestCase

from ..asset_plan_applicability import Judgment
from ..asset_plan_triggers import TriggerChange
from ..joint_evidence import collect_checks
from ..joint_input import prepare_candidates
from ..joint_items import build_items
from ..joint_scope import select_requirements
from ..joint_sources import build_sections, read_sources
from ..joint_summary import summarize_joint
from ..models import TriggerCounter
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, DOCUMENT, SHIFT, SIGNAL, JointPlanFixture

D, B, W, S = "calendar", "roster", "documents", "signals"


class JointSummaryTests(JointPlanFixture, TestCase):
    def summary(self, asset_id=None, **provided):
        inputs = prepare_candidates(**provided)
        sources = read_sources(asset_id or self.asset.pk, inputs)
        current = sources.gaps.current
        scope = select_requirements(current)
        sections = build_sections(inputs, sources)
        items = build_items(scope, collect_checks(scope, sections))
        with self.assertNumQueries(0):
            result = summarize_joint(scope, sections, items, current)
        quality, demand, detail = result.quality, result.demand, result.detail
        self.assertEqual(len(quality.provided) + len(quality.absent), 4)
        self.assertIs(result.formal, current.counts)
        if scope.known is not None:
            self.assertEqual(demand.known, demand.supplied + demand.missing)
            self.assertEqual(demand.supplied, demand.done + demand.partial + demand.blocked)
            required = {r.row.item.plan_item_id for r in scope.rows if r.kinds}
            self.assertEqual(sum(detail.counts), len(required))
            self.assertEqual(len(result.index.affected_ids), len(set(result.index.affected_ids)))
        return result

    def test_one_calendar_conflict_four_items(self):
        ids = self.joint_draft("M02", "M03", "M04", "O01")
        self.applicable(*ids)
        self.maintain(*(TriggerChange(pk, "save", SHIFT) for pk in ids[:-1]))
        self.inspect_save(TriggerChange(ids[-1], "save", SHIFT))
        supplied = candidates()
        days = supplied[D].rows
        days[-1] = replace(days[1], work=True)
        result = self.summary(calendar=supplied[D], roster=supplied[B])
        quality, index = result.quality, result.index
        self.assertEqual(quality.ranks, (3, 6, None, None))
        self.assertEqual((quality.calendar.counts[3], len(index.affected_ids), len(index.cross)), (1, 4, 0))
        self.assertEqual(index.affected_ids, ids)
        self.assertEqual([(i.item_id, i.code, i.targets, i.positions) for i in index.single],
                         [(pk, "conflict", (jan(10),), ((D, (2, 5)),)) for pk in ids])

    def test_shared_day_two_items(self):
        ids = self.joint_draft("M02", "M03")
        self.applicable(*ids)
        self.maintain(*(TriggerChange(pk, "save", SHIFT) for pk in ids))
        supplied = candidates()
        index = self.summary(calendar=supplied[D], roster=supplied[B]).index
        days = {i.target for i in index.cross}
        self.assertEqual((len(days), len(index.cross), len(index.affected_ids)), (1, 2, 2))
        self.assertEqual(days, {jan(10)})
        self.assertEqual([(i.item_id, i.code, i.positions) for i in index.cross],
                         [(pk, "rest_on_shift", ((D, (2,)), (B, (4,)))) for pk in ids])
        self.assertEqual(index.affected_ids, ids)
        self.assertEqual(index.single, ())

    def test_supplied_but_not_required(self):
        pk, = self.joint_draft("M02")
        self.applicable(pk)
        self.maintain(TriggerChange(pk, "save", SIGNAL))
        supplied = candidates()
        del supplied[S]
        result = self.summary(**supplied)
        demand = result.demand
        self.assertEqual((len(result.quality.provided), demand.supplied, demand.missing), (3, 0, 1))
        self.assertEqual(result.index.affected_ids, (pk,))
        self.assertEqual((result.quality.provided, result.quality.absent), ((D, B, W), (S,)))
        self.assertEqual(demand.required_kinds, (S,))
        self.assertEqual(result.detail.counts, (0, 1, 0, 0, 0))

    def test_collect_one_roster_for_three_shifts(self):
        ids = self.joint_draft("M02", "M03", "M04")
        self.applicable(*ids)
        self.maintain(*(TriggerChange(pk, "save", SHIFT) for pk in ids))
        result = self.summary(calendar=candidates()[D])
        index = result.index
        self.assertEqual(index.affected_ids, ids)
        self.assertEqual(result.demand.required_kinds, (D, B))
        self.assertEqual((len(index.collect), len(index.missing)), (1, 3))
        self.assertEqual([(c.item_id, c.kind) for c in index.missing], [(pk, B) for pk in ids])
        action, = index.collect
        self.assertEqual((action.kind, action.item_ids), (B, ids))
        self.assertIn("班表", action.advice)

    def test_unrelated_quality_problems(self):
        day, signal = self.joint_draft("M01", "M02")
        self.applicable(day, signal)
        self.maintain(TriggerChange(day, "save", CALENDAR), TriggerChange(signal, "save", SIGNAL))
        supplied = candidates()
        signals = supplied[S]
        row, = signals.rows
        other_device = replace(row, asset_code="B", signal=None)
        other_task = replace(row, task_id="M03", signal=None)
        signals.rows.extend((other_device, other_task))
        unrelated = self.summary(calendar=supplied[D], signals=signals)
        self.assertEqual(unrelated.quality.ranks, (4, None, None, 3))
        self.assertEqual(unrelated.detail.counts, (0, 0, 0, 0, 2))
        signals.rows.append(replace(other_device, asset_code=None))
        interference = self.summary(calendar=supplied[D], signals=signals)
        self.assertEqual((len(unrelated.index.affected_ids), len(interference.index.affected_ids)), (0, 1))
        self.assertEqual((interference.demand.done, interference.demand.partial, interference.demand.blocked),
                         (1, 1, 0))
        finding, = interference.index.single
        self.assertEqual((finding.item_id, finding.code, finding.positions), (signal, "interference", ((S, (4,)),)))

    def test_six_quality_levels(self):
        supplied = candidates()
        signals = supplied[S]
        row, = signals.rows
        invalid = replace(signals, source="")
        empty = replace(signals, rows=[])
        conflict = replace(signals, rows=[row, replace(row, condition="低温报警")])
        duplicate = replace(signals, rows=[row, row])
        qualities = [self.summary(signals=candidate).quality for candidate in
                     (invalid, empty, conflict, duplicate, signals)]
        ranks = [q.ranks[3] for q in qualities]
        ranks.insert(3, self.summary(calendar=supplied[D]).quality.ranks[0])
        self.assertEqual(tuple(ranks), (1, 2, 3, 4, 5, 6))
        self.assertEqual(qualities[2].signals.group_counts[5], 1)
        self.assertEqual(qualities[3].signals.group_counts[4], 1)

    def test_quality_problems_and_warnings_can_overlap(self):
        supplied = candidates()
        signals = supplied[S]
        row, = signals.rows
        signals.rows.extend([replace(row, reset="自动复位", number=0), replace(row, condition="低温报警", sheet="")])
        roster = supplied[B]
        roster.rows[0] = replace(roster.rows[0], number=0)
        quality = self.summary(**supplied).quality
        self.assertEqual(quality.ranks, (4, 5, 6, 3))
        self.assertEqual(quality.titles, ("存在覆盖或完整性问题", "仅有提示", "已提供记录未发现异常", "存在需核实的资料"))
        self.assertEqual(quality.problems, (D, S))
        self.assertEqual(quality.warnings, (B, S))
        self.assertEqual(set(quality.problems).intersection(quality.warnings), {S})

    def test_duplicate_model_members_warn_once_even_with_a_required_field_error(self):
        docs = candidates()[W]
        page, = docs.rows
        duplicate = replace(page, models=["X", " X "], evidence="仅限 X")
        invalid = replace(page, page="13", number=3, evidence="")
        for rows, rank, problems in (
            ([duplicate], 5, ()),
            ([duplicate, invalid], 3, (W,)),
        ):
            with self.subTest(rank=rank):
                quality = self.summary(documents=replace(docs, rows=rows)).quality
                catalog = quality.documents
                self.assertEqual((catalog.notices, catalog.quality.auxiliary), ((), 0))
                members = [(i.position, i.member) for i in catalog.data.issues if i.code == "duplicate_member"]
                self.assertEqual(members, [(1, 1), (1, 2)])
                self.assertEqual((quality.ranks[2], quality.problems, quality.warnings), (rank, problems, (W,)))

    def test_reconcile_device_a(self):
        self.device_a()
        supplied = candidates()
        del supplied[S]
        result = self.summary(**supplied)
        quality, demand, detail, index = result.quality, result.demand, result.detail, result.index
        problems = (len(index.single), len(index.cross), len(index.missing))
        self.assertEqual((
            len(quality.provided), demand.known, demand.supplied, demand.missing,
            detail.rows, detail.required, detail.counts,
            problems, set(index.affected_ids), result.formal,
        ), (3, 7, 6, 1, 5, 4, (2, 1, 0, 0, 1), (1, 2, 1), {self.m02, self.m03, self.o01}, (0, 12, 5)))
        self.assertEqual((detail.none, demand.total, demand.required_kinds), ((self.m04,), 7, (D, B, W, S)))
        self.assertEqual((demand.done, demand.partial, demand.blocked), (6, 0, 0))
        self.assertEqual((quality.ranks, quality.problems, quality.warnings), ((4, 6, 6, None), (D,), ()))
        self.assertEqual(quality.calendar.at(jan(12)).positions, (4, 5))
        self.assertEqual(quality.calendar.counts, (4, 3, 0, 0, 0, 1))
        self.assertEqual(quality.roster.counts, (7, 7))
        self.assertEqual(quality.documents.counts.pages, 1)
        missing, = index.missing
        action, = index.collect
        self.assertEqual((missing.item_id, missing.kind), (self.m02, S))
        self.assertEqual((action.kind, action.item_ids), (S, (self.m02,)))
        self.assertIn("信号", action.advice)
        document, = index.single
        self.assertEqual((document.item_id, document.code, document.positions),
                         (self.m03, "inapplicable", ((W, (1,)),)))
        self.assertTrue(document.advice)
        self.assertEqual([f.item_id for f in index.cross], [self.m03, self.o01])
        for finding in index.cross:
            self.assertEqual((finding.code, finding.targets, finding.positions),
                             ("rest_on_shift", (jan(10),), ((D, (2,)), (B, (4,)))))
            self.assertIn("休息日排班", finding.advice)

    def test_blocked_checks_need_action_without_creating_issues(self):
        signal, shift = self.joint_draft("M02", "M03")
        self.applicable(signal, shift)
        self.maintain(TriggerChange(signal, "save", SIGNAL), TriggerChange(shift, "save", SHIFT))
        supplied = candidates()
        supplied[S].source = ""
        calendar = supplied[D]
        supplied[D] = replace(calendar, start=jan(11), rows=calendar.rows[2:4])
        result = self.summary(**supplied)
        index = result.index
        self.assertEqual(index.affected_ids, (signal, shift))
        self.assertEqual((index.single, index.cross, index.missing, index.collect), ((), (), (), ()))
        self.assertEqual(result.detail.counts, (0, 0, 1, 1, 0))
        demand = result.demand
        self.assertEqual((demand.done, demand.partial, demand.blocked), (2, 0, 1))
        header, coverage = index.restore
        self.assertEqual((header.item_id, header.kinds, header.blockers), (signal, (S,), ("header_invalid",)))
        self.assertIn("来源", header.advice)
        self.assertEqual((coverage.item_id, coverage.kinds, coverage.blockers),
                         (shift, (D, B), ("attributed_outside",)))
        self.assertIn("覆盖", coverage.advice)

    def test_pending_is_a_marker_and_partial_counts_keep_their_scope(self):
        maker, excluded, inspection = self.joint_draft("M02", "M03", "O01")
        self.review(Judgment(maker, "applicable", "手册"), Judgment(excluded, "excluded", "无此部件"),
                    Judgment(inspection, "applicable", "点检"), draft_number=2)
        self.maintain(TriggerChange(maker, "save", DOCUMENT))
        self.inspect_save(TriggerChange(inspection, "save", SIGNAL))
        result = self.summary()
        self.assertEqual((result.demand.known, result.demand.total, result.demand.missing), (2, None, 2))
        self.assertEqual((result.detail.rows, result.detail.required), (3, 2))
        self.assertEqual(result.detail.pending, (maker,))
        self.assertEqual(result.detail.excluded, (excluded,))
        self.assertEqual(result.detail.status, "pending")
        TriggerCounter._writer.filter(version=self.version).update(number=3)
        partial = self.summary()
        self.assertEqual((partial.demand.known, partial.demand.total, partial.demand.missing), (1, None, 1))
        self.assertEqual((partial.detail.status, partial.detail.required), ("partial", 1))
        self.assertEqual(partial.detail.unverified, (maker,))
        self.assertEqual(partial.index.affected_ids, (inspection,))

    def test_no_draft_and_references_are_not_known_zero(self):
        result = self.summary(asset_id=self.make_asset("B").pk, **candidates())
        self.assertEqual(result.formal, (1, None, None))
        self.assertEqual(result.detail.status, "no_draft")
        self.assertEqual([g.code for g in result.detail.device], ["create_draft"])
        self.device_a()
        self.replace_template()
        replaced = self.summary(**candidates())
        self.assertEqual(replaced.detail.status, "reselect")
        self.assertEqual(len(replaced.detail.reference), 12)
        for summary in (result, replaced):
            demand, detail = summary.demand, summary.detail
            self.assertEqual((demand.known, demand.total, demand.supplied, demand.missing), (None,) * 4)
            self.assertEqual((demand.done, demand.partial, demand.blocked), (None,) * 3)
            self.assertEqual((detail.rows, detail.required, detail.counts), (None,) * 3)
            self.assertEqual(summary.index.affected_ids, ())
            self.assertEqual(summary.quality.ranks, (4, 6, 6, 6))

    def test_unreferenced_roster_gap_and_document_page_diagnostics(self):
        supplied = candidates()
        roster, docs = supplied[B], supplied[W]
        roster = replace(roster, rows=roster.rows[1:])
        page, = docs.rows
        clean = self.summary(roster=roster, documents=docs).quality
        self.assertEqual(clean.ranks, (None, 6, 6, None))
        self.assertEqual((len(clean.roster.gaps), clean.problems, clean.warnings), (1, (), ()))
        docs.rows.append(replace(page, models=["X"], evidence="仅限 X", number=0))
        roster = replace(roster, rows=roster.rows + roster.rows[:1])
        conflict = self.summary(roster=roster, documents=docs).quality
        self.assertEqual(conflict.ranks, (None, 4, 3, None))
        self.assertEqual((conflict.problems, conflict.warnings), ((B, W), (W,)))
        self.assertEqual(conflict.documents.counts.conflict_pages, 1)
        self.assertEqual(conflict.roster.groups[0].positions, (1, 7))

    def test_exclusions_and_device_gap_are_known_zero(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        result = self.summary()
        self.assertEqual((result.demand.known, result.demand.total, result.demand.required_kinds), (0, 0, ()))
        self.assertEqual((result.detail.required, result.detail.counts), (0, (0, 0, 0, 0, 0)))
        self.assertEqual(result.detail.excluded, (self.m, self.o))
        self.assertEqual([g.code for g in result.detail.device], ["record"])
        self.assertEqual((result.formal, result.index.affected_ids), ((1, 0, 0), ()))

    def test_empty_or_conflicting_records_below_invalid_headers(self):
        self.device_a()
        supplied = candidates()
        row, = supplied[S].rows
        supplied[S].rows.append(replace(row, condition="低温报警"))
        supplied[W] = replace(supplied[W], rows=[])
        for kind, candidate in supplied.items():
            supplied[kind] = replace(candidate, source="")
        result = self.summary(**supplied)
        self.assertEqual(result.quality.ranks, (1, 1, 1, 1))
        self.assertEqual(result.quality.signals.group_counts[5], 1)
        self.assertEqual(result.detail.counts, (0, 0, 0, 4, 0))
        self.assertEqual((result.demand.supplied, result.demand.blocked), (7, 7))
        index = result.index
        self.assertEqual((index.single, index.cross, index.missing), ((), (), ()))
        self.assertEqual(index.affected_ids, (self.m01, self.m02, self.m03, self.o01))
        self.assertEqual(len(index.restore), 7)
        self.assertTrue(all(action.advice for action in index.restore))
