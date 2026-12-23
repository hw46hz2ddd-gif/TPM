"""Observed changes, bounded retries and detached candidate evidence (F1–F12)."""

from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from unittest import skipUnless

from django.db import connection
from django.test import TransactionTestCase

from apps.assets.models import Asset

from ..asset_plan_candidates import preflight_plan_candidates as read
from ..asset_plan_simulation import (
    decide_plan_review, plan_review_history, prepare_plan_review, read_plan_review, submit_plan_review,
)
from ..asset_plan_triggers import TriggerChange
from ..models import PlanReviewRound, TriggerCounter
from ..simulation_snapshot import capture_candidate
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import CALENDAR, SIGNAL
from .joint_race_fixtures import JointRaceFixture


D, B, W, S = "calendar", "roster", "documents", "signals"
ALL = (D, B, W, S)
WITHOUT_DOCUMENTS = (D, B, S)
WARNING = dict(SIGNAL, condition="高温预警", reset="自动复位")
WEEKLY = dict(CALENDAR, rule="calendar", frequency="weekly")


def supplied(kinds):
    available = candidates()
    return {kind: available[kind] for kind in kinds}


def prepared(report):
    quality = report.summary.quality
    return {
        D: quality.calendar.data if quality.calendar else None,
        B: quality.roster.timed.data if quality.roster else None,
        W: quality.documents.data if quality.documents else None,
        S: quality.signals.prepared if quality.signals else None,
    }


def mutate_dates(inputs):
    # Change the original lists and the attribution of the matching overnight shift.
    days, shifts = inputs[D].rows, inputs[B].rows
    days[1] = replace(days[1], work=True)
    days[2] = replace(days[2], work=False)
    shifts[3] = replace(shifts[3], day=jan(11), evidence="夜班按结束日归属")


def mutate_all(inputs):
    mutate_dates(inputs)
    inputs[W].rows[0].models[0] = "X"
    inputs[S].rows[0].reset = "自动复位"
    for candidate in inputs.values():
        # Retain caller object identity even for the three frozen envelopes.
        object.__setattr__(candidate, "version", "V9")
        row = candidate.rows[0]
        candidate.rows.insert(0, replace(row, number=99, sheet="补充页"))


def coordinates(report):
    return report.asset.asset_code, report.draft_number, report.config_number, report.inspection_number


class StableJointRetries(JointRaceFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.device_a()

    def stable(self, inputs):
        trace = self.observe(inputs=inputs, writes=(), schedule="stable")
        self.assertIsNone(trace.error)
        self.assertEqual(len(trace.attempts), 1)
        self.assertEqual(trace.commits, ())
        self.assertEqual(trace.before, trace.during)
        self.assertEqual(trace.fresh, trace.during)
        return trace

    def test_persistent_partial_damage(self):
        controls = {kinds: read(self.asset.pk, **supplied(kinds)).items[-1] for kinds in (ALL, WITHOUT_DOCUMENTS)}
        self.assertEqual(TriggerCounter._writer.filter(version=self.version).update(number=3), 1)
        for self.mode in ("standalone", "outer", "manual"):
            for kinds, control in controls.items():
                with self.subTest(mode=self.mode, kinds=kinds):
                    trace = self.stable(supplied(kinds))
                    checked = connection.vendor == "postgresql" and self.mode != "standalone"
                    self.assertEqual(len(trace.supplements), int(checked))
                    if checked:
                        self.assertEqual(trace.supplements[0], trace.attempts[0][0])
                    result = trace.during
                    self.assertEqual((result.rank, result.scope.status), (4, "partial"))
                    self.assertEqual(result.summary.formal, (0, 3, 1))
                    self.assertEqual(result.gaps.current.problems[0].area, "configuration")
                    self.assertEqual(result.summary.detail.unverified, (self.m01, self.m02, self.m03, self.m04))
                    self.assertEqual((result.items[-1].item_id, result.items[-1]), (self.o01, control))

    def test_old_reports_remain_detached(self):
        self.mode = "standalone"
        inputs = candidates()
        one = self.stable(inputs).during
        saved = deepcopy(one)
        two = self.stable(inputs).during
        self.assertEqual(two, saved)
        mutate_all(inputs)
        self.maintain(TriggerChange(self.m02, "save", WARNING), number=1)
        self.assertEqual(Asset.objects.filter(pk=self.asset.pk).update(model="Y", manufacturer="乙公司"), 1)
        new = self.stable(inputs).during
        self.assertNotEqual(new, saved)
        self.assertEqual((one.gaps.current.header.config_number, new.gaps.current.header.config_number), (1, 2))
        self.assertEqual(dict(new.items[1].requirement.row.values), WARNING)
        old_ledger = saved.sections.documents.ledger
        self.assertEqual(new.sections.documents.ledger, replace(old_ledger, model="Y", manufacturer="乙公司"))
        self.assertEqual(prepared(new)[W].rows[1].models, ("X",))
        self.assertEqual(prepared(new)[S].rows[1].reset, "自动复位")
        with self.assertNumQueries(0):
            for report in (one, two):
                self.assertEqual(deepcopy(report), saved)
                self.assertEqual(report, saved)
                self.assertEqual(prepared(report)[W].rows[0].models, ("Y",))
                self.assertEqual(prepared(report)[S].rows[0].reset, "人工复位")


@skipUnless(connection.vendor == "postgresql", "PostgreSQL concurrent joint retries")
class JointRetries(JointRaceFixture, TransactionTestCase):
    mode = "standalone"

    def setUp(self):
        super().setUp()
        self.device_a()
        self.assets = Asset.objects.filter(pk=self.asset.pk)
        self.snapshot = self.mode == "standalone"

    def update(self, **fields):
        self.assertEqual(self.assets.update(**fields), 1)

    def rename(self, code):
        self.asset.asset_code = code
        stamp = self.asset.updated_at
        self.asset.save(update_fields=["asset_code"])
        # Let save maintain the normalized key. Isolate the code from the timestamp.
        self.update(updated_at=stamp)
        self.asset.updated_at = stamp

    def maintenance(self):
        self.maintain(TriggerChange(self.m02, "save", WARNING), number=1)

    def success(self, inputs, writes, schedule, *, retry=True, frozen=None):
        trace = self.observe(inputs=inputs, writes=writes, schedule=schedule)
        self.assertIsNone(trace.error)
        self.assertEqual(len(trace.commits), len(writes))
        tries = 1 if self.snapshot or not retry else 2
        self.assertEqual(len(trace.attempts), tries)
        self.assertEqual(trace.supplements, ())
        expected = read(self.asset.pk, **frozen) if frozen is not None else trace.fresh
        self.assertEqual(trace.during, trace.before if self.snapshot else expected)
        if frozen is not None:
            self.assertEqual(expected.gaps, trace.fresh.gaps)
            self.assertNotEqual(expected, trace.fresh)
            self.assertEqual(prepared(expected), prepared(trace.before))
            self.assertEqual([coordinates(f.report) for f, _ in trace.attempts],
                             [("A", 2, 1, 1), ("A", 2, 2, 1)][:tries])
        return trace

    def test_observed_code_aba(self):
        for kinds in (ALL, WITHOUT_DOCUMENTS):
            with self.subTest(kinds=kinds):
                trace = self.success(supplied(kinds), (lambda: self.rename("B"), lambda: self.rename("A")),
                                     "asset_aba")
                self.assertEqual([f.report.asset.asset_code for f, _ in trace.attempts],
                                 ["A"] if self.snapshot else ["B", "A"])
                self.assertEqual([p.coordinates.draft.asset.asset_code for p in trace.pre_points],
                                 [] if self.snapshot else ["A", "A"])
                self.assertEqual([p.coordinates.draft.asset.asset_code for p in trace.committed], ["B", "A"])
                self.assertEqual(trace.fresh.gaps.current.header.asset.asset_code, "A")
                self.assertEqual(trace.before, trace.fresh)
                self.assertEqual(trace.during.sections.signals.items[0].item.key[0], "a")

    def ledger_aba(self, field, old_value, changed):
        writes = (lambda: self.update(**{field: changed}), lambda: self.update(**{field: old_value}))
        trace = self.success(candidates(), writes, "ledger_aba")
        first = trace.before.sections.documents.ledger
        self.assertEqual(getattr(first, field), old_value)
        other = replace(first, **{field: changed})
        self.assertEqual(trace.committed_ledgers, (other, first))
        self.assertEqual(trace.ledgers, (first,) if self.snapshot else (first, other) + (first,) * 4)
        self.assertEqual(trace.before, trace.fresh)
        self.assertEqual(trace.during.sections.documents.lines[0].makers, ("same",))
        # Only the timestamp moves in this control. Both field values stay unchanged.
        stamp = first.updated_at + timedelta(seconds=1)
        control = self.success(candidates(), (lambda: self.update(updated_at=stamp),), "once")
        last = replace(first, updated_at=stamp)
        self.assertEqual(control.ledgers, (first,) if self.snapshot else (first,) + (last,) * 5)
        self.assertEqual(control.fresh.sections.documents.ledger, last)
        self.assertEqual(control.fresh.gaps, trace.fresh.gaps)

    def test_model_aba_and_timestamp(self):
        self.ledger_aba("model", "X", "Y")

    def test_maker_aba_and_timestamp(self):
        self.ledger_aba("manufacturer", "甲公司", "乙公司")

    def history(self, kinds, action=None):
        pk = self.asset.pk
        frozen = capture_candidate(pk).snapshot
        self.assertIsNotNone(frozen)
        expected = prepare_plan_review(pk).expected

        def submit():
            return submit_plan_review(pk, actor=self.actor, expected=expected)

        if action:
            key = submit().key
            note = "补充依据" if action == "returned" else ""

            def write():
                decide_plan_review(pk, key=key, actor=self.peer, action=action, note=note)
        else:
            write = submit
        trace = self.success(supplied(kinds), (write,), "mutate")
        self.assertEqual(trace.before.items, trace.fresh.items)
        self.assertEqual(trace.before.gaps.current, trace.fresh.gaps.current)
        self.assertNotEqual(trace.before.gaps.simulation, trace.fresh.gaps.simulation)
        record, = plan_review_history(pk).entries
        detail = read_plan_review(pk, number=1)
        self.assertEqual((detail.summary, detail.snapshot, detail.problems), (record, frozen, ()))
        self.assertEqual((record.state, record.actor_id), (action or "pending", self.peer.pk if action else None))
        tail, = trace.committed
        self.assertEqual(tail.payload, PlanReviewRound.objects.get(pk=record.key.round_id).payload)
        self.assertEqual(tail.baseline.summary, record)
        first = trace.attempts[0][1]
        self.assertEqual(first.snapshot, frozen if action else None)
        if not self.snapshot:
            self.assertEqual(trace.attempts[1][1], tail.baseline)
            self.assertEqual(trace.points[1:], (tail,) * 3)
            self.assertNotEqual(trace.points[0].coordinates.chain, tail.coordinates.chain)
        sim = trace.fresh.gaps.simulation
        state = {None: "待审", "checked": "模拟核对完成", "returned": "退回"}[action]
        self.assertEqual((sim.number, sim.state, sim.source, sim.snapshot), (1, state, "已核实", frozen))
        self.assertEqual((sim.submitted_at, sim.decided_at, sim.note),
                         (record.submitted_at, record.decided_at, record.note))
        self.assertEqual(prepare_plan_review(pk).locked, action is None)
        self.assertIn("已解锁" if action else "待审锁定", sim.notice)

    def test_tail_without_task_change(self):
        self.history(ALL)

    def test_tail_decision(self):
        self.history(ALL, "checked")

    def test_tail_without_documents(self):
        self.history(WITHOUT_DOCUMENTS)

    def test_tail_decision_without_documents(self):
        self.history(WITHOUT_DOCUMENTS, "returned")

    def test_tail_without_candidates(self):
        self.history(())

    def test_tail_decision_without_candidates(self):
        self.history((), "checked")

    def test_mutate_all_inputs_during_retry(self):
        inputs = candidates()
        frozen = deepcopy(inputs)

        def write():
            mutate_all(inputs)
            self.maintenance()

        trace = self.success(inputs, (write,), "mutate", frozen=frozen)
        self.assertEqual(trace.prepares, (1, 1, 1, 1))
        old, new = prepared(trace.during), prepared(trace.fresh)
        for kind, version in zip(ALL, ("V3", "V5", "V2", "V7"), strict=True):
            self.assertEqual((old[kind].header.version, new[kind].header.version), (version, "V9"))
            self.assertEqual([(r.position, r.number) for r in new[kind].rows],
                             [(1, 99)] + [(r.position + 1, r.number) for r in old[kind].rows])
        self.assertEqual((old[W].rows[0].models, new[W].rows[1].models), (("Y",), ("X",)))
        self.assertEqual((old[S].rows[0].reset, new[S].rows[1].reset), ("人工复位", "自动复位"))
        self.assertEqual(dict(trace.fresh.items[1].requirement.row.values), WARNING)

    def test_optional_ledger_controls_retry(self):
        documents = candidates()[W]
        cases = (None, replace(documents, rows=()), replace(documents, ref=""))
        for field, old, new in (("model", "X", "Y"), ("manufacturer", "甲公司", "乙公司")):
            counts = []
            for candidate, rank in zip(cases, (None, 2, 1), strict=True):
                with self.subTest(field=field, rank=rank):
                    self.update(**{field: old})
                    inputs = supplied(WITHOUT_DOCUMENTS)
                    if candidate is not None:
                        inputs[W] = candidate
                    trace = self.success(inputs, (lambda: self.update(**{field: new}),), "once",
                                         retry=candidate is not None)
                    counts.append((len(trace.ledgers), len(trace.attempts)))
                    self.assertEqual(getattr(self.assets.get(), field), new)
                    self.assertEqual(trace.fresh.summary.quality.ranks[2], rank)
                    if candidate is None:
                        self.assertEqual(trace.before, trace.fresh)
                        asset_queries = [q for q in trace.queries if '"assets_asset"' in q]
                        self.assertTrue(asset_queries)
                        for sql in asset_queries:
                            self.assertNotRegex(sql, r'"(manufacturer|model)"')
                    else:
                        first = trace.before.sections.documents.ledger
                        last = replace(first, **{field: new})
                        self.assertEqual(trace.fresh.sections.documents.ledger, last)
                        self.assertEqual(trace.ledgers, (first,) if self.snapshot else (first,) + (last,) * 5)
            self.assertEqual(counts, [(0, 1), (1, 1), (1, 1)] if self.snapshot else [(0, 1), (6, 2), (6, 2)])

    def date_pair(self, kinds):
        inputs = supplied(kinds)
        frozen = deepcopy(inputs)

        def write():
            mutate_dates(inputs)
            self.maintenance()

        trace = self.success(inputs, (write,), "mutate", frozen=frozen)
        self.assertEqual((*trace.prepares[:2], trace.summaries), (1, 1, 1))
        for report, work, day, basis in (
            (trace.during, True, jan(10), "夜班按开班日归属"),
            (trace.fresh, False, jan(11), "夜班按结束日归属"),
        ):
            sections = report.sections
            self.assertEqual(len(sections.roster.lines), 2)
            for item, calendar, shift in zip((report.items[2], report.items[-1]), sections.calendar.lines[1:],
                                             sections.roster.lines, strict=True):
                days = item.cross.days
                self.assertIs(days, shift.days)
                self.assertEqual((calendar.first.day.day, calendar.first.day.work), (jan(11), work))
                self.assertEqual((days.natural.day, days.natural.work), (jan(11), work))
                self.assertEqual((days.attributed.day, days.attributed.work), (day, False))
                self.assertEqual((shift.match.day, shift.match.basis), (day, basis))
                self.assertEqual([(fact.ref, fact.position) for fact in shift.match.facts], [("A", 4)])

    def test_calendar_and_roster_frozen_together(self):
        self.date_pair((D, B))

    def test_calendar_and_roster_frozen_with_documents(self):
        self.date_pair(ALL)


class CheckedRetries:
    def failed(self, kinds, writes):
        trace = self.observe(inputs=supplied(kinds), writes=writes, schedule="twice")
        self.assertEqual((len(trace.attempts), len(trace.commits)), (2, 2))
        self.assertIsNone(trace.during)
        self.assertIsNotNone(trace.error)
        self.assertEqual(trace.supplements, ())
        if W in kinds:
            self.assertEqual(trace.error.code, "documents_changed")
            self.assertEqual(trace.error.messages, ["读取期间设备台账或计划资料已发生变化，请刷新后重新预检。"])
            first, last = trace.committed_ledgers
            self.assertEqual(trace.ledgers, (trace.before.sections.documents.ledger,) + (first,) * 3 + (last,) * 2)
        else:
            self.assertEqual(trace.error.code, "activation_gaps_changed")
            self.assertEqual(trace.error.messages, ["读取期间设备计划资料已变化，请刷新后重试。"])
        self.assertEqual(trace.pre_points[1], trace.committed[0])
        return trace

    def check_maintenance(self, kinds, model_only=False):
        change = (lambda: self.update(model="Y")) if model_only else (lambda: self.rename("B"))
        trace = self.failed(kinds, (change, self.maintenance))
        code = "A" if model_only else "B"
        self.assertEqual([coordinates(p.coordinates.draft) for p in trace.pre_points],
                         [("A", 2, 1, 1), (code, 2, 1, 1)])
        self.assertEqual([coordinates(f.report) for f, _ in trace.attempts],
                         [(code, 2, 1, 1), (code, 2, 2, 1)])
        if model_only:
            self.assertEqual(trace.ledgers[1:], (replace(trace.ledgers[0], model="Y"),) * 5)
        self.assertEqual([dict(f.last[1].values) for f, _ in trace.attempts], [SIGNAL, WARNING])
        self.assertEqual(dict(trace.fresh.items[1].requirement.row.values), WARNING)

    def test_code_then_maintenance(self):
        self.check_maintenance(ALL)

    def test_code_then_maintenance_without_documents(self):
        self.check_maintenance(WITHOUT_DOCUMENTS)

    def test_model_then_maintenance(self):
        self.check_maintenance(ALL, model_only=True)

    def check_draft(self, kinds):
        def inspection():
            change = TriggerChange(self.o01, "save", WEEKLY, remove=("shift", "shift_basis"))
            self.inspect_save(change, number=1)

        choice = replace(self.joint_choice, item_ids=self.joint_choice.item_ids[1:])
        trace = self.failed(kinds, (inspection, lambda: self.save(choice, expected_number=2)))
        self.assertEqual([coordinates(p.coordinates.draft) for p in trace.pre_points],
                         [("A", 2, 1, 1), ("A", 2, 1, 2)])
        self.assertEqual([coordinates(f.report) for f, _ in trace.attempts],
                         [("A", 2, 1, 2), ("A", 3, 0, 0)])
        (first, _), (last, _) = trace.attempts
        self.assertNotEqual(first.version_id, last.version_id)
        self.assertEqual(dict(first.last[-1].values), WEEKLY)
        self.assertFalse(last.last)
        self.assertEqual(trace.fresh.gaps.current.header.version_id, last.version_id)

    def test_inspection_then_draft(self):
        self.check_draft(ALL)

    def test_inspection_then_draft_without_documents(self):
        self.check_draft(WITHOUT_DOCUMENTS)

    def retry_size(self, kinds, size):
        inputs = supplied(kinds)
        for kind, candidate in inputs.items():
            row = candidate.rows[3 if kind == B else 0]
            inputs[kind] = replace(candidate, rows=[row] * size)
        original = self.asset.name
        # Repeat the same change from the same baseline, including the ledger timestamp.
        self.update(name=original)
        trace = self.success(inputs, (lambda: self.update(name="新名称"),), "mutate")
        self.assertEqual([f.report.asset.name for f, _ in trace.attempts], [original, "新名称"])
        self.assertEqual(trace.fresh.gaps.current.header.asset.name, "新名称")
        self.assertEqual(trace.during.summary.quality.provided, kinds)
        for kind, data in prepared(trace.during).items():
            if kind in kinds:
                self.assertEqual(len(data.rows), size)
        self.assertTrue(trace.queries)
        return trace.attempts, trace.ledgers, len(trace.queries)

    def test_one_retry_for_all_sections(self):
        for kinds in ((D,), (B,), (W,), (S,), WITHOUT_DOCUMENTS, ALL):
            with self.subTest(kinds=kinds):
                self.assertEqual(self.retry_size(kinds, 1), self.retry_size(kinds, 1000))
        codes = []
        for kinds in (WITHOUT_DOCUMENTS, ALL):
            trace = self.failed(kinds, (lambda: self.rename("B"), lambda: self.rename("A")))
            codes.append(trace.error.code)
        self.assertEqual(tuple(codes), ("activation_gaps_changed", "documents_changed"))


class OuterJointRetries(CheckedRetries, JointRetries):
    mode = "outer"


class ManualJointRetries(CheckedRetries, JointRetries):
    mode = "manual"
