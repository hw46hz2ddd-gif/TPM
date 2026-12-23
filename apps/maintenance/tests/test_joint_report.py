from dataclasses import replace

from django.db import transaction
from django.test import TestCase

from .. import joint_report
from ..asset_plan_applicability import Judgment
from ..asset_plan_triggers import TriggerChange
from ..joint_input import prepare_candidates
from ..joint_sources import build_sections, read_sources
from ..models import ApplicabilityItem, ExemptionCounter, PlanItem, TriggerCounter
from ..template_reviews import copy_template_draft
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, DOCUMENT, RUNTIME, SHIFT, SIGNAL, JointPlanFixture

D, B, W, S = "calendar", "roster", "documents", "signals"
OVERALL = (
    "当前计划资料无法核实", "须重选模板", "尚未建立计划稿", "仅能核实部分计划范围", "仍有项目待判断",
    "存在待澄清问题", "所需候选资料均未提供", "部分候选资料未提供", "候选资料核对受阻",
    "无本阶段候选资料需求", "本次联合核对未发现差异",
)
ITEM = (None, "存在待澄清问题", "资料未提供", "仅完成部分核对", "未具备试核条件", "核对未发现差异")
QUALITY = ("未提供", "表头无效", "已提供空清单", "存在需核实的资料",
           "存在覆盖或完整性问题", "仅有提示", "已提供记录未发现异常")
UNKNOWN = (None, None, None)


class JointReportTests(JointPlanFixture, TestCase):
    def report(self, rank, item_ranks, quality, formal, *, asset_id=None, **provided):
        inputs = prepare_candidates(**provided)
        src = read_sources(asset_id or self.asset.pk, inputs)
        sections = build_sections(inputs, src)
        with self.assertNumQueries(0):
            result = joint_report.assemble(src, sections)
        self.assertIs(result.gaps, src.gaps)
        self.assertIs(result.sections, sections)
        self.assertEqual(result.notice, "仅供资料核对，正式依据仍须现场核实，未批准、未生效、不可派工")
        self.assertEqual((result.rank, result.title), (rank, OVERALL[rank - 1]))
        self.assertEqual([(i.rank, i.title) for i in result.items], [(n, ITEM[n or 0]) for n in item_ranks])
        if item_ranks:
            self.assertEqual(tuple(i.requirement.row for i in result.items), src.gaps.current.rows)
        summary = result.summary
        self.assertEqual(summary.quality.ranks, quality)
        self.assertEqual(summary.quality.titles, tuple(QUALITY[n or 0] for n in quality))
        self.assertEqual(summary.formal, formal)
        self.assertEqual(summary.detail.device, tuple(g for g in src.gaps.current.gaps if g.item_id is None))
        self.assertEqual(summary.detail.reference, src.gaps.current.reference)
        index = summary.index
        expected = tuple(i.item_id for i, n in zip(result.items, item_ranks, strict=True) if n in (1, 2, 3, 4))
        self.assertEqual(index.affected_ids, expected)
        for action in index.single + index.cross + index.collect + index.restore:
            self.assertTrue(action.advice)
        return result

    def test_local_and_shared_damage(self):
        self.review(Judgment(self.m, "excluded", "无"), Judgment(self.o, "excluded", "无"))
        self.exempt()
        excluded = (None, None)
        empty = (None,) * 4
        intact = self.report(10, excluded, empty, (0, 0, 0))
        ExemptionCounter._writer.filter(version=self.version).update(number=2)
        exemption = self.report(4, excluded, empty, (None, 0, 0))
        self.assertEqual((exemption.summary.demand.total, exemption.summary.detail.excluded),
                         (0, (self.m, self.o)))
        self.assertEqual(exemption.gaps.current.exemption.state, "damaged")
        self.assertEqual(intact.summary.demand.total, 0)

        self.device_a()
        for model, query, changes, area in (
            (TriggerCounter, {"version": self.version}, {"number": 3}, "configuration"),
            (ApplicabilityItem, {"plan_item_id": self.m01}, {"note": ""}, "review"),
            (PlanItem, {"pk": self.m01}, {"position": 99}, "draft"),
        ):
            with self.subTest(area=area), transaction.atomic():
                model._writer.filter(**query).update(**changes)
                if area == "configuration":
                    result = self.report(4, (None,) * 4 + (1,), (4, 6, 6, 6), (0, 3, 1), **candidates())
                    self.assertEqual(result.summary.detail.unverified, (self.m01, self.m02, self.m03, self.m04))
                    self.assertEqual(result.summary.index.cross[0].item_id, self.o01)
                else:
                    result = self.report(1, (), (4, 6, 6, 6), UNKNOWN, **candidates())
                    self.assertIsNone(result.summary.demand.known)
                self.assertEqual(result.gaps.current.problems[0].area, area)
                self.assertEqual(result.gaps.current.header.draft_number, 2)
                self.assertIsNone(result.summary.demand.total)
                transaction.set_rollback(True)

    def test_damaged_and_replaced(self):
        maintenance, inspection = self.joint_draft("M01", "O01")
        self.applicable(maintenance, inspection)
        self.maintain(TriggerChange(maintenance, "save", CALENDAR))
        self.inspect_save(TriggerChange(inspection, "save", dict(CALENDAR, rule="calendar", frequency="weekly")))
        self.seed_round()
        calendar = candidates()[D]
        quality = (4, None, None, None)
        copy_template_draft(self.key, number=1, actor=self.actor, reason="换版")
        for state in ("draft", "pending", "rejected"):
            with self.subTest(state=state):
                if state == "pending":
                    self.submit(2)
                if state == "rejected":
                    self.resolve(2, passed=False)
                live = self.report(11, (5, 5), quality, (0, 2, 2), calendar=calendar)
                self.assertEqual(live.gaps.current.replacements, ())
                self.assertEqual(live.summary.demand.done, 2)
        copy_template_draft(self.key, number=2, actor=self.actor, reason="修订")
        self.submit(3)
        self.resolve(3)
        stale = self.report(2, (), quality, UNKNOWN, calendar=calendar)
        self.assertEqual(len(stale.scope.reference), 2)
        self.assertIn("先按原流程有理由退回，再重选建稿", stale.gaps.simulation.notice)

        TriggerCounter._writer.filter(version=self.version).update(number=3)
        damaged = self.report(1, (), quality, UNKNOWN, calendar=calendar)
        current = damaged.gaps.current
        self.assertEqual(current.problems[0].area, "configuration")
        change, = current.replacements
        self.assertEqual((change.template.number, change.template.current_number, change.positions), (1, 3, (1, 2)))
        reference, = damaged.scope.reference
        self.assertEqual((reference.item_id, reference.next_step), (inspection, "原稿参考"))
        self.assertEqual(damaged.sections.calendar.lines, ())
        self.assertIsNone(damaged.summary.demand.total)
        self.assertIn("先按原流程有理由退回", damaged.gaps.simulation.notice)

    def conflicting_signals(self, task="M02"):
        signals = candidates()[S]
        direct = replace(signals.rows[0], task_id=task)
        return replace(signals, rows=(direct, replace(direct, reset="自动复位")))

    def test_review_damage_signal_conflict(self):
        self.device_a()
        ApplicabilityItem._writer.filter(plan_item_id=self.m01).update(note="")
        result = self.report(1, (), (None, None, None, 3), UNKNOWN, signals=self.conflicting_signals())
        self.assertEqual(result.gaps.current.problems[0].area, "review")
        self.assertEqual(result.sections.signals.items, ())
        conflict, = result.summary.quality.signals.conflicts
        self.assertEqual(conflict.positions, (1, 2))
        self.assertEqual(result.summary.index.single, ())

    def test_reselection_and_header(self):
        self.device_a()
        self.replace_template()
        result = self.report(2, (), (1, None, None, None), UNKNOWN, calendar=replace(candidates()[D], source=""))
        self.assertFalse(result.sections.calendar.coverage.data.header.valid)
        self.assertEqual(result.sections.calendar.lines, ())
        self.assertEqual(len(result.summary.detail.reference), 12)
        self.assertEqual(result.gaps.current.replacements[0].positions, (1, 2, 3, 4, 5))
        self.assertIsNone(result.summary.demand.total)

    def test_no_draft_all_lists(self):
        result = self.report(3, (), (4, 6, 6, 6), (1, None, None), asset_id=self.make_asset("B").pk, **candidates())
        self.assertEqual(result.summary.quality.provided, (D, B, W, S))
        action, = result.summary.detail.device
        self.assertEqual((action.code, action.item_id, action.next_step), ("create_draft", None, "建立设备计划稿"))
        self.assertIsNone(result.summary.demand.total)
        self.assertIsNone(result.summary.detail.rows)

    def test_maintenance_damage_inspection_conflict(self):
        maintenance, inspection = self.joint_draft("M02", "O01")
        self.applicable(maintenance, inspection)
        self.maintain(TriggerChange(maintenance, "save", SHIFT))
        self.inspect_save(TriggerChange(inspection, "save", SIGNAL))
        TriggerCounter._writer.filter(version=self.version).update(number=3)
        result = self.report(4, (None, 1), (None, None, None, 3), (0, 1, 1), signals=self.conflicting_signals("O01"))
        self.assertEqual(result.summary.detail.unverified, (maintenance,))
        self.assertEqual((result.summary.demand.known, result.summary.demand.total), (1, None))
        self.assertEqual(result.items[1].cause, 1)
        self.assertEqual(result.sections.signals.items[0].rank, 2)
        self.assertEqual([(f.item_id, f.code, f.positions) for f in result.summary.index.single],
                         [(inspection, "conflict", ((S, (1, 2)),)), (inspection, "reset_difference", ((S, (2,)),))])

    def single(self, values, task="M02"):
        pk, = self.joint_draft(task)
        self.applicable(pk)
        self.maintain(TriggerChange(pk, "save", values))
        return pk

    def matching_documents(self):
        documents = candidates()[W]
        page = replace(documents.rows[0], models=("X",), evidence="适用型号 X")
        return replace(documents, rows=(page,))

    def test_pending_and_model_difference(self):
        with transaction.atomic():
            known, pending = self.joint_draft("M02", "M03")
            self.applicable(known)
            self.maintain(TriggerChange(known, "save", dict(SIGNAL, **DOCUMENT, underlying="condition")))
            self.asset.model = "Y"
            self.asset.save(update_fields=["model"])
            supplied = candidates()
            result = self.report(5, (1, None), (None, None, 6, 6), (1, 2, 2),
                                 documents=supplied[W], signals=supplied[S])
            self.assertEqual(result.summary.detail.pending, (pending,))
            self.assertEqual(result.items[0].cause, 2)
            self.assertEqual(result.sections.signals.items[0].rank, 13)
            self.assertEqual(result.sections.documents.lines[0].relation, "different")
            self.assertEqual([(f.item_id, f.code) for f in result.summary.index.single],
                             [(known, "inapplicable"), (known, "different")])
            transaction.set_rollback(True)

        maker = self.single(DOCUMENT)
        control = self.report(5, (5,), (None, None, 6, None), (1, 1, 1), documents=self.matching_documents())
        demand, detail = control.summary.demand, control.summary.detail
        self.assertEqual((demand.known, demand.required_kinds, demand.done, demand.total), (1, (W,), 1, None))
        self.assertEqual((detail.pending, detail.required), ((maker,), 1))
        self.assertEqual(control.sections.documents.lines[0].primary, "match")
        self.assertEqual([g.field for g in control.gaps.current.gaps if g.kind == "internal"], ["underlying"])

    def test_conflict_plus_missing_roster(self):
        signal, shift = self.joint_draft("M02", "M03")
        self.applicable(signal, shift)
        self.maintain(TriggerChange(signal, "save", SIGNAL), TriggerChange(shift, "save", SHIFT))
        calendar = candidates()[D]
        calendar = replace(calendar, rows=calendar.rows[:-1])
        for signals, quality, item_rank, rank in ((self.conflicting_signals(), 3, 1, 6), (candidates()[S], 6, 5, 8)):
            with self.subTest(conflict=rank == 6):
                result = self.report(rank, (item_rank, 2), (6, None, None, quality), (0, 4, 2),
                                     signals=signals, calendar=calendar)
                self.assertEqual(result.items[1].missing, (B,))
                self.assertEqual(result.items[1].checks[0].progress, "done")
                index = result.summary.index
                action, = index.collect
                self.assertEqual((action.kind, action.item_ids), (B, (shift,)))
                self.assertEqual([(c.kind, c.item_id) for c in index.missing], [(B, shift)])
                self.assertEqual([f.code for f in index.single], ["conflict", "reset_difference"] if rank == 6 else [])
                self.assertEqual(result.sections.signals.items[0].rank, 2 if rank == 6 else 13)

    def test_bad_document_and_wrong_reset(self):
        pk = self.single(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        signals = candidates()[S]
        wrong = replace(signals.rows[0], reset="自动复位")
        result = self.report(6, (1,), (None, None, 1, 6), (0, 2, 1),
                             documents=replace(self.matching_documents(), source=""),
                             signals=replace(signals, rows=(wrong,)))
        item, = result.items
        document, signal = item.checks
        self.assertEqual((item.cause, document.progress, signal.progress), (2, "blocked", "done"))
        self.assertEqual((document.native.primary, signal.native.rank), ("blocked", 3))
        issue, = result.summary.index.single
        self.assertEqual((issue.code, issue.positions), ("reset_difference", ((S, (1,)),)))
        restore, = result.summary.index.restore
        self.assertEqual((restore.item_id, restore.kinds, restore.blockers), (pk, (W,), ("invalid_header",)))

    def test_zone_difference_and_document_match(self):
        pk = self.single(dict(SHIFT, **DOCUMENT, underlying="shift"))
        calendar = replace(candidates()[D], zone="Asia/Singapore")
        others = dict(roster=candidates()[B], documents=self.matching_documents())
        result = self.report(6, (1,), (4, 6, 6, None), (0, 4, 1), calendar=calendar, **others)
        issue, = result.summary.index.cross
        self.assertEqual((issue.item_id, issue.code, issue.kinds), (pk, "zone_mismatch", (D, B)))
        self.assertEqual(result.summary.demand.done, 3)
        control = self.report(9, (3,), (1, 6, 6, None), (0, 4, 1), calendar=replace(calendar, source=""), **others)
        self.assertEqual(control.summary.index.cross, ())
        self.assertEqual(control.summary.index.restore[0].kinds, (D,))
        for report in (result, control):
            self.assertEqual(report.sections.documents.lines[0].primary, "match")
            self.assertEqual(report.sections.roster.lines[0].match.day, jan(10))
            days = report.items[0].cross.days
            self.assertIn("zone_mismatch", days.reasons)
            self.assertEqual((days.natural, days.attributed), (None, None))

    def test_no_required_list(self):
        with transaction.atomic():
            pk = self.single(dict(SHIFT, **DOCUMENT, underlying="shift"))
            result = self.report(7, (2,), (None,) * 4, (0, 4, 1))
            self.assertEqual(result.items[0].missing, (D, B, W))
            self.assertEqual((result.summary.demand.missing, result.summary.demand.done), (3, 0))
            self.assertEqual([(a.kind, a.item_ids) for a in result.summary.index.collect],
                             [(D, (pk,)), (B, (pk,)), (W, (pk,))])
            transaction.set_rollback(True)

        signal = self.single(SIGNAL)
        supplied = candidates()
        del supplied[S]
        unrelated = self.report(7, (2,), (4, 6, 6, None), (0, 1, 1), **supplied)
        demand = unrelated.summary.demand
        self.assertEqual((demand.supplied, demand.missing, demand.required_kinds), (0, 1, (S,)))
        action, = unrelated.summary.index.collect
        self.assertEqual((action.kind, action.item_ids), (S, (signal,)))

    def test_one_then_both_headers_invalid(self):
        self.single(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        docs = self.matching_documents()
        signals = replace(self.conflicting_signals(), source="")
        for candidate, quality, rank, actions in (
            (docs, 6, 3, [(S,)]),
            (replace(docs, source=""), 1, 4, [(W,), (S,)]),
        ):
            with self.subTest(rank=rank):
                result = self.report(9, (rank,), (None, None, quality, 1), (0, 2, 1),
                                     documents=candidate, signals=signals)
                index = result.summary.index
                self.assertEqual([a.kinds for a in index.restore], actions)
                self.assertEqual((index.single, index.missing), ((), ()))
                self.assertEqual(len(result.sections.signals.catalog.conflicts), 1)
                self.assertIsNone(result.sections.signals.items[0].matches)
                self.assertEqual(result.sections.documents.lines[0].primary, "match" if rank == 3 else "blocked")
                self.assertEqual(result.summary.demand.blocked, len(actions))
                self.assertEqual(result.summary.demand.done, 1 if rank == 3 else 0)

    def test_runtime_with_extra_bad_signals(self):
        pk = self.single(RUNTIME)
        result = self.report(10, (None,), (None, None, None, 3), (0, 3, 1), signals=self.conflicting_signals())
        self.assertEqual((result.summary.demand.total, result.summary.detail.none), (0, (pk,)))
        self.assertEqual([g.code for g in result.gaps.current.gaps], ["mes_mapping", "freshness", "counter_reset"])
        self.assertEqual(result.sections.signals.items, ())
        self.assertEqual(result.sections.signals.catalog.conflicts[0].positions, (1, 2))
        self.assertEqual(result.summary.index.single, ())

    def test_move_duplicate_to_target(self):
        pk = self.single(CALENDAR, "M01")
        calendar = candidates()[D]
        quality = (4, None, None, None)
        unrelated = self.report(11, (5,), quality, (0, 1, 1), calendar=calendar)
        self.assertEqual(unrelated.summary.quality.calendar.at(jan(12)).positions, (4, 5))
        self.assertEqual(unrelated.summary.index.single, ())
        self.assertEqual(unrelated.sections.calendar.lines[0].first.day.state, "usable")
        calendar.rows[-1] = replace(calendar.rows[-1], day=jan(9))
        target = self.report(6, (1,), quality, (0, 1, 1), calendar=calendar)
        issue, = target.summary.index.single
        self.assertEqual((issue.item_id, issue.code, issue.target, issue.positions),
                         (pk, "duplicate", jan(9), ((D, (1, 5)),)))
        self.assertEqual(target.sections.calendar.lines[0].first.day.state, "duplicate")

    def test_untagged_match_needs_ownership(self):
        pk = self.single(SIGNAL)
        signals = candidates()[S]
        signals.rows[0] = replace(signals.rows[0], task_id=None)
        result = self.report(6, (1,), (None, None, None, 6), (0, 1, 1), signals=signals)
        native, = result.sections.signals.items
        self.assertEqual((native.rank, native.conclusion), (12, "规则相符，任务归属未明确"))
        self.assertEqual(result.sections.signals.affected, (0, 0, 0))
        self.assertEqual(result.items[0].cause, 7)
        issue, = result.summary.index.single
        self.assertEqual((issue.item_id, issue.code, issue.advice), (pk, "ownership", native.ownership_advice))

    def test_missing_reset_with_and_without_a_valid_header(self):
        values = SIGNAL.copy()
        del values["reset"]
        self.single(values)
        signals = candidates()[S]
        valid = self.report(6, (1,), (None, None, None, 6), (1, 1, 1), signals=signals)
        check, = valid.items[0].checks
        self.assertEqual((check.progress, check.native.rank, valid.items[0].cause), ("partial", 6, 7))
        self.assertEqual([issue.code for issue in valid.summary.index.single], ["plan_missing"])
        blocked = self.report(9, (4,), (None, None, None, 1), (1, 1, 1), signals=replace(signals, source=""))
        self.assertEqual(blocked.summary.demand.blocked, 1)
        self.assertEqual(blocked.summary.index.single, ())
        self.assertEqual(blocked.summary.index.restore[0].blockers, ("header_invalid", "plan_missing"))
        self.assertEqual(blocked.gaps.current.gaps[0].field, "reset")

    def test_missing_ledger_model_keeps_other_checks(self):
        self.single(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        self.asset.model = ""
        self.asset.save(update_fields=["model"])
        result = self.report(6, (1,), (None, None, 6, 6), (0, 2, 1),
                             documents=self.matching_documents(), signals=candidates()[S])
        item, = result.items
        document, signal = item.checks
        self.assertEqual((item.cause, document.progress, signal.progress), (7, "partial", "done"))
        self.assertEqual((document.native.plan_side.state, document.native.ledger_side, signal.native.rank),
                         ("yes", None, 13))
        self.assertEqual([issue.code for issue in result.summary.index.single], ["insufficient"])

    def test_empty_signal_lookup_and_blocked_lookup(self):
        pk = self.single(SIGNAL)
        signals = candidates()[S]
        empty = self.report(6, (1,), (None, None, None, 2), (0, 1, 1), signals=replace(signals, rows=()))
        self.assertEqual((empty.summary.demand.supplied, empty.summary.demand.done, empty.items[0].cause), (1, 1, 6))
        self.assertIsNotNone(empty.sections.signals.items[0].matches)
        self.applicable(pk, expected=1)
        stale = self.report(9, (4,), (None, None, None, 6), (1, 1, 1), signals=signals)
        self.assertEqual(stale.summary.demand.blocked, 1)
        self.assertEqual(stale.summary.index.restore[0].blockers, ("reconfirm",))
        self.assertIsNone(stale.sections.signals.items[0].matches)
        self.assertEqual(stale.summary.index.single, ())

    def test_obsolete_calendar_reference_keeps_diagnostics(self):
        pk = self.single(dict(CALENDAR, calendar="C1"), "M01")
        self.applicable(pk, expected=1)
        result = self.report(9, (4,), (4, None, None, None), (1, 1, 1), calendar=replace(candidates()[D], ref="C2"))
        line, = result.sections.calendar.lines
        self.assertIsNone(line.first)
        self.assertEqual(set(line.item.blockers), {"reconfirm", "ref_mismatch"})
        self.assertEqual(result.summary.index.single, ())
        self.assertEqual(result.summary.index.restore[0].item_id, pk)

    def test_calendar_blocked_or_missing_for_overnight_shift(self):
        self.single(SHIFT)
        supplied = candidates()
        calendar = supplied[D]
        invalid = replace(calendar, source="", zone="Asia/Singapore")
        result = self.report(9, (3,), (1, 6, None, None), (0, 3, 1), calendar=invalid, roster=supplied[B])
        self.assertEqual([c.progress for c in result.items[0].checks], ["blocked", "done"])
        self.assertIn("zone_mismatch", result.items[0].cross.days.reasons)
        self.assertEqual(result.sections.roster.lines[0].match.day, jan(10))
        self.assertEqual(result.summary.index.cross, ())

        for start, state, quality, item_rank, rank in ((11, "outside", 6, 3, 9), (10, "missing", 4, 1, 6)):
            with self.subTest(state=state):
                reduced = replace(calendar, start=jan(start), end=jan(11), rows=(calendar.rows[2],))
                result = self.report(rank, (item_rank,), (quality, 6, None, None), (0, 3, 1),
                                     calendar=reduced, roster=supplied[B])
                item, = result.items
                self.assertEqual([c.progress for c in item.checks], ["done", "done"])
                self.assertEqual((item.cross.days.natural.day, item.cross.days.attributed.day), (jan(11), jan(10)))
                self.assertEqual(item.cross.days.attributed.state, state)
                index = result.summary.index
                self.assertEqual(index.cross, ())
                if start == 11:
                    self.assertEqual(index.single, ())
                    self.assertEqual(index.restore[0].blockers, ("attributed_outside",))
                else:
                    issue, = index.single
                    self.assertEqual((issue.kinds, issue.code, issue.cause, issue.target), ((D,), "missing", 6, jan(10)))
                    self.assertEqual(index.restore, ())
