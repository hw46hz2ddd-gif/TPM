from dataclasses import replace

from django.test import TestCase

from ..asset_plan_applicability import Judgment
from ..asset_plan_triggers import TriggerChange
from ..calendar_input import DayRow
from ..joint_evidence import collect_checks
from ..joint_input import prepare_candidates
from ..joint_items import build_items
from ..joint_scope import select_requirements
from ..joint_sources import build_sections, read_sources
from ..models import TriggerCounter
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import DOCUMENT, SHIFT, SIGNAL, JointPlanFixture

D, B, W, S = "calendar", "roster", "documents", "signals"
ALL = (D, B, W, S)


class JointItemsTests(JointPlanFixture, TestCase):
    def items(self, **provided):
        inputs = prepare_candidates(**provided)
        sources = read_sources(self.asset.pk, inputs)
        scope = select_requirements(sources.gaps.current)
        checks = collect_checks(scope, build_sections(inputs, sources))
        with self.assertNumQueries(0):
            return build_items(scope, checks)

    def test_one_subject_for_three_needs(self):
        self.device_a()
        supplied = candidates()
        del supplied[S]
        items = self.items(**supplied)
        self.assertEqual([i.item_id for i in items], [self.m01, self.m02, self.m03, self.m04, self.o01])
        runtime = items[3]
        self.assertEqual((runtime.rank, runtime.cause, runtime.title, runtime.checks), (None, None, None, ()))
        self.assertEqual(runtime.cells, tuple((kind, "na") for kind in ALL))
        self.assertEqual({g.code for g in runtime.requirement.gaps}, {"mes_mapping", "freshness", "counter_reset"})
        subjects = [i for i in items if i.item_id == self.m03]
        self.assertEqual(len(subjects), 1)
        item, = subjects
        row = item.requirement.row
        task = row.item.source.source.item
        self.assertEqual((row.position, task.task_id, task.description_cn, task.responsible),
                         (3, "M03", "核查M03", "maintenance"))
        self.assertEqual((row.item.status, row.last_number, dict(row.values)["underlying"]),
                         ("applicable", 1, "shift"))
        self.assertEqual(item.cells, ((D, "required"), (B, "required"), (W, "required"), (S, "na")))
        self.assertFalse(item.requirement.pending)
        self.assertEqual([(c.kind, c.provided, c.progress) for c in item.checks],
                         [(D, True, "done"), (B, True, "done"), (W, True, "done")])
        day, shift, doc = item.checks
        self.assertEqual((day.native.first.day.positions, shift.native.match.day), ((3,), jan(10)))
        self.assertEqual((doc.native.location.key, doc.native.primary), (("D", "V3", "12"), "inapplicable"))
        self.assertEqual(item.cross.links, ((W, D), (W, B)))
        self.assertIs(item.cross.days, shift.native.days)
        self.assertEqual((item.rank, item.cause, item.missing), (1, 2, ()))
        self.assertEqual([(i.code, i.cause, i.positions) for i in item.issues], [
            ("inapplicable", 2, ((W, (1,)),)), ("rest_on_shift", 5, ((D, (2,)), (B, (4,)))),
        ])
        self.assertEqual([i.advice for i in item.issues], [doc.native.findings[0].advice, item.cross.issues[0].advice])
        self.assertEqual({g.code for g in item.requirement.gaps if g.kind == "external"},
                         {"calendar", "schedule", "overnight", "document"})
        self.assertEqual(len(item.requirement.gaps), 4)

    def test_shared_evidence_distinct_items(self):
        tasks = ("M03", "M02")
        ids = self.joint_draft(*tasks)
        self.applicable(*ids)
        supplied = candidates()
        supplied[S].rows[0].task_id = None
        previous = {}
        for number, (values, positions) in enumerate((
            (dict(SHIFT, **DOCUMENT, underlying="shift"), [((W, (1,)),), ((D, (2,)), (B, (4,)))]),
            (SIGNAL, [((S, (1,)),)]),
        )):
            with self.subTest(rule=values["rule"]):
                remove = tuple(sorted(previous.keys() - values.keys()))
                self.maintain(*(TriggerChange(pk, "save", values, remove) for pk in ids), number=number)
                items = self.items(**supplied)
                self.assertEqual(tuple(i.item_id for i in items), ids)
                self.assertEqual(tuple(i.requirement.row.item.source.source.item.task_id for i in items), tasks)
                for item in items:
                    self.assertEqual([i.positions for i in item.issues], positions)
                    self.assertEqual({i.item_id for i in item.issues}, {item.item_id})
                previous = values

    def configure(self, values):
        pk, = self.joint_draft("M02")
        self.applicable(pk)
        self.maintain(TriggerChange(pk, "save", values))
        return pk

    def test_one_issue_many_positions(self):
        pk = self.configure(SIGNAL)
        signals = candidates()[S]
        rows = tuple(replace(signals.rows[0], number=n, condition=f"报警{n}") for n in (90, 2, 3))
        item, = self.items(signals=replace(signals, rows=rows))
        self.assertEqual((item.rank, item.cause), (1, 1))
        self.assertEqual([i.code for i in item.issues], ["conflict", "condition_difference"])
        self.assertEqual({i.item_id for i in item.issues}, {pk})
        for issue in item.issues:
            self.assertEqual(issue.positions, ((S, (1, 2, 3)),))
            self.assertTrue(issue.advice)
        native = item.checks[0].native
        self.assertEqual([(r.position, r.sheet, r.number) for r in native.matches.direct],
                         [(1, "测点清单", 90), (2, "测点清单", 2), (3, "测点清单", 3)])
        self.assertEqual(item.issues[0].advice, native.findings[0].advice)

    def test_two_different_fields(self):
        pk = self.configure(SIGNAL)
        signals = candidates()[S]
        row = replace(signals.rows[0], condition="低温报警", reset="自动复位")
        item, = self.items(signals=replace(signals, rows=(row,)))
        self.assertEqual([(i.item_id, i.code) for i in item.issues],
                         [(pk, "condition_difference"), (pk, "reset_difference")])
        self.assertEqual([i.positions for i in item.issues], [((S, (1,)),)] * 2)
        fields = item.checks[0].native.fields
        self.assertEqual([(f.plan, f.candidate) for f in fields if f.state == "different"],
                         [("高温报警", "低温报警"), ("人工复位", "自动复位")])

    def test_ties_follow_input_order(self):
        self.configure(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        supplied = candidates()
        signals = supplied[S]
        signals.rows = tuple(replace(signals.rows[0], number=n, reset="自动复位") for n in (90, 2))
        first, = self.items(**supplied)
        second, = self.items(**supplied)
        self.assertEqual(first, second)
        self.assertEqual([(i.kinds, i.cause) for i in first.issues], [((W,), 2), ((S,), 2)])
        self.assertEqual(first.issues[1].positions, ((S, (1, 2)),))
        self.assertEqual([i.positions for i in first.issues[1].evidence], [((S, (1,)),), ((S, (2,)),)])
        self.assertEqual([r.number for r in first.checks[1].native.matches.direct], [90, 2])

    def test_cause_precedes_source_and_native_priority(self):
        self.configure(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        supplied = candidates()
        signals = supplied[S]
        signals.rows.append(replace(signals.rows[0], condition="低温报警"))
        docs = supplied[W]
        docs.rows[0] = replace(docs.rows[0], manufacturer="乙公司")
        item, = self.items(**supplied)
        self.assertEqual((item.rank, item.cause), (1, 1))
        self.assertEqual([(i.code, i.cause) for i in item.issues], [
            ("conflict", 1), ("inapplicable", 2), ("maker", 2), ("condition_difference", 2),
        ])

    def test_calendar_problem_keeps_each_date_and_positions(self):
        self.configure(SHIFT)
        supplied = candidates()
        rows = tuple(DayRow(jan(n), work, False) for work in (False, True) for n in (10, 11))
        supplied[D] = replace(supplied[D], rows=rows)
        item, = self.items(**supplied)
        both, = item.issues
        self.assertEqual((both.kinds, both.code, both.positions), ((D,), "conflict", ((D, (1, 2, 3, 4)),)))
        self.assertIsNone(both.target)
        self.assertEqual(both.targets, (jan(10), jan(11)))
        self.assertEqual([(i.target, i.positions) for i in both.evidence], [
            (jan(10), ((D, (1, 3)),)), (jan(11), ((D, (2, 4)),)),
        ])
        self.assertEqual((item.checks[0].issues[0].target, item.cross.issues[0].target), (jan(11), jan(10)))
        for i in both.evidence:
            self.assertIn(i.advice, both.advice)

    def test_cross_issues_count_each_target_date(self):
        self.configure(SHIFT)
        supplied = candidates()
        rows = tuple(DayRow(jan(n), False, False) for n in (10, 11))
        supplied[D] = replace(supplied[D], rows=rows)
        item, = self.items(**supplied)
        self.assertEqual([(i.target, i.code, i.positions) for i in item.issues], [
            (jan(10), "rest_on_shift", ((D, (1,)), (B, (4,)))),
            (jan(11), "rest_on_shift", ((D, (2,)), (B, (4,)))),
        ])

    def test_unresolved_and_excluded_cells(self):
        excluded, maker, pending = self.joint_draft("M01", "M02", "M03")
        self.review(Judgment(excluded, "excluded", "无此部件"), Judgment(maker, "applicable", "手册"),
                    Judgment(pending, "applicable", "待选规则"), draft_number=2)
        self.maintain(TriggerChange(maker, "save", DOCUMENT))
        docs = candidates()[W]
        page = replace(docs.rows[0], models=("X",), evidence="适用型号 X")
        skipped, known, unknown = self.items(documents=replace(docs, rows=(page,)))
        self.assertEqual(skipped.cells, tuple((kind, "excluded") for kind in ALL))
        self.assertEqual(unknown.cells, tuple((kind, "pending") for kind in ALL))
        self.assertEqual(known.cells, ((D, "pending"), (B, "pending"), (W, "required"), (S, "pending")))
        self.assertEqual([i.requirement.pending for i in (skipped, known, unknown)], [False, True, True])
        self.assertEqual([(i.rank, i.cause) for i in (skipped, unknown)], [(None, None)] * 2)
        self.assertEqual((known.rank, known.cause), (5, None))
        self.assertEqual([g.field for g in known.requirement.gaps if g.kind == "internal"], ["underlying"])
        TriggerCounter._writer.filter(version=self.version).update(number=3)
        damaged = self.items()
        self.assertEqual(damaged[1].cells, tuple((kind, "unverified") for kind in ALL))
        self.assertIsNone(damaged[1].rank)

    def test_rank_depends_on_completed_work_and_missing_requirements(self):
        self.configure(dict(SIGNAL, **DOCUMENT, underlying="condition"))
        supplied = candidates()
        docs, signals = supplied[W], supplied[S]
        yes = replace(docs, rows=(replace(docs.rows[0], models=("X",), evidence="适用型号 X"),))
        invalid = replace(signals, source="")
        duplicate = replace(signals, rows=signals.rows * 2)
        for document, signal, rank, title, missing in (
            (docs, None, 1, "存在待澄清问题", (S,)),
            (None, None, 2, "资料未提供", (W, S)),
            (yes, None, 2, "资料未提供", (S,)),
            (yes, invalid, 3, "仅完成部分核对", ()),
            (replace(yes, source=""), invalid, 4, "未具备试核条件", ()),
            (yes, duplicate, 5, "核对未发现差异", ()),
        ):
            with self.subTest(rank=rank, missing=missing):
                item, = self.items(documents=document, signals=signal)
                self.assertEqual((item.rank, item.missing), (rank, missing))
                self.assertEqual(item.cause, 2 if rank == 1 else None)
                self.assertEqual(item.title, title)

    def test_independent_checks_done_but_attributed_date_outside(self):
        self.configure(SHIFT)
        supplied = candidates()
        day = supplied[D]
        supplied[D] = replace(day, start=jan(11), rows=(day.rows[2],))
        item, = self.items(**supplied)
        self.assertEqual([c.progress for c in item.checks], ["done", "done"])
        self.assertEqual(item.cross.blockers, ("attributed_outside",))
        self.assertEqual((item.rank, item.issues, item.cause), (3, (), None))
