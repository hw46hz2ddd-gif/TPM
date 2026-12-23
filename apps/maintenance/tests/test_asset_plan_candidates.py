from contextlib import ExitStack
from copy import deepcopy
from dataclasses import replace
from inspect import Parameter, signature
from itertools import combinations
from unittest.mock import Mock, patch
from uuid import uuid4

from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from .. import activation_consistency as consistency
from .. import asset_plan_simulation as simulation
from .. import calendar_input, calendar_report, document_input, joint_sources, roster_input, signal_input
from ..asset_plan_activation_gaps import GapReport, read_plan_activation_gaps
from ..asset_plan_calendar import CalendarReport, preflight_plan_calendar
from ..asset_plan_candidates import preflight_plan_candidates as read
from ..asset_plan_documents import DocumentReport, preflight_plan_documents
from ..asset_plan_roster import RosterReport, preflight_plan_roster
from ..asset_plan_signals import SignalReport, preflight_plan_signals
from ..asset_plan_triggers import TriggerChange
from ..joint_sources import Sections
from ..models import InspectionBatch, PlanReviewDecision, PlanReviewRound
from ..simulation_snapshot import pack, unpack
from .calendar_fixtures import jan
from .joint_fixtures import candidates
from .joint_plan_fixtures import RUNTIME, SIGNAL, JointPlanFixture
from .signal_plan_fixtures import legacy_signal_payload

D, B, W, S = "calendar", "roster", "documents", "signals"
ALL = (D, B, W, S)


class AssetPlanCandidatesTests(JointPlanFixture, TestCase):
    def test_invalid_and_unknown_asset(self):
        documents = candidates()["documents"]
        for asset_id in ("bad-uuid", uuid4()):
            for supplied in ({}, {"documents": documents}):
                with self.subTest(asset=asset_id, documents=bool(supplied)):
                    self.assertEqual(self.error_code(read, asset_id, **supplied), "asset_not_found")

    def test_no_candidates(self):
        with transaction.atomic():
            self.device_a()
            gaps = read_plan_activation_gaps(self.asset.pk)
            omitted = read(self.asset.pk)
            explicit = read(self.asset.pk, calendar=None, roster=None, documents=None, signals=None)
            self.assertEqual(omitted, explicit)
            self.assertEqual(omitted.gaps, gaps)
            self.assertEqual(omitted.sections, Sections(None, None, None, None))
            self.assertEqual((omitted.rank, omitted.summary.demand.missing), (7, 7))
            transaction.set_rollback(True)

        item, = self.joint_draft("M04")
        self.applicable(item)
        self.maintain(TriggerChange(item, "save", RUNTIME))
        runtime = read(self.asset.pk)
        self.assertEqual(runtime.gaps, read_plan_activation_gaps(self.asset.pk))
        self.assertEqual((runtime.rank, runtime.summary.demand.total, runtime.summary.formal), (10, 0, (0, 3, 1)))

    def standalone(self, supplied):
        pk = self.asset.pk
        return Sections(
            preflight_plan_calendar(pk, candidate=supplied[D]) if D in supplied else None,
            preflight_plan_roster(pk, roster=supplied[B], calendar=supplied.get(D)) if B in supplied else None,
            preflight_plan_documents(pk, candidate=supplied[W]) if W in supplied else None,
            preflight_plan_signals(pk, candidate=supplied[S]) if S in supplied else None,
        )

    def test_all_six_regions(self):
        self.device_a()
        supplied = candidates()
        gaps = read_plan_activation_gaps(self.asset.pk)
        expected = self.standalone(supplied)
        calls = Mock()
        with ExitStack() as stack:
            for module, name in (
                (calendar_input, "prepare"), (roster_input, "prepare_roster"),
                (document_input, "prepare_documents"), (signal_input, "prepare_signals"),
                (joint_sources, "consistent_document_source"), (calendar_report, "summarize"),
            ):
                spy = stack.enter_context(patch.object(module, name, wraps=getattr(module, name)))
                calls.attach_mock(spy, name)
            report = read(self.asset.pk, **supplied)
        self.assertEqual([name for name, _, _ in calls.mock_calls], [
            "prepare", "prepare_roster", "prepare_documents", "prepare_signals",
            "consistent_document_source", "summarize",
        ])
        self.assertEqual(report.gaps, gaps)
        self.assertEqual(report.sections, expected)
        self.assertIs(report.sections.calendar.current, report.gaps.current)
        self.assertIs(report.sections.roster.current, report.gaps.current)
        self.assertIs(report.sections.documents.gaps, report.gaps)
        self.assertIs(report.sections.signals.gaps, report.gaps)
        self.assertEqual((report.rank, report.summary.formal), (6, (0, 12, 5)))
        self.assertEqual(report.summary.quality.provided, ALL)
        self.assertEqual([i.item_id for i in report.items], [self.m01, self.m02, self.m03, self.m04, self.o01])
        maker = report.items[2]
        self.assertEqual(maker.cross.links, ((W, D), (W, B)))
        self.assertIs(maker.cross.days, report.sections.roster.lines[0].days)
        self.assertEqual((maker.cross.days.natural.day, maker.cross.days.attributed.day), (jan(11), jan(10)))
        issue = report.summary.index.cross[0]
        self.assertIn(issue, maker.issues)
        self.assertEqual((issue.code, issue.target, issue.positions),
                         ("rest_on_shift", jan(10), ((D, (2,)), (B, (4,)))))
        self.assertEqual(report.notice, "仅供资料核对，正式依据仍须现场核实，未批准、未生效、不可派工")

    def test_reject_invalid_envelopes_before_io(self):
        supplied = candidates()
        for kind, candidate in supplied.items():
            for reason, invalid in (
                ("versions", [candidate, replace(candidate, version="V9")]),
                ("container", {}), ("missing", replace(candidate, rows=None)),
                ("unordered", replace(candidate, rows=set())),
            ):
                for pk in (self.asset.pk, "bad-uuid"):
                    with (self.subTest(kind=kind, reason=reason, pk=pk),
                          self.assertNumQueries(0), self.assertRaises(TypeError)):
                        read(pk, **{**supplied, kind: invalid})
        with self.assertNumQueries(0), self.assertRaises(TypeError):
            read(self.asset.pk, supplied[D])
        for key in ("draft_number", "number", "expected_round"):
            with self.subTest(key=key), self.assertNumQueries(0), self.assertRaises(TypeError):
                read(self.asset.pk, **{key: 1})

    def submit_review(self):
        prepared = simulation.prepare_plan_review(self.asset.pk)
        self.assertIsNotNone(prepared.expected, prepared.blockers)
        return simulation.submit_plan_review(self.asset.pk, actor=self.actor, expected=prepared.expected).key

    def change_reset(self, key, number, reset):
        change = TriggerChange(self.m02, "save", dict(SIGNAL, reset=reset))
        self.maintain(change, number=number, expected_round=key.number)

    def persisted_reviews(self):
        return (tuple(PlanReviewRound.objects.order_by("pk").values()),
                tuple(PlanReviewDecision.objects.order_by("pk").values()))

    def test_lifecycle_does_not_mutate(self):
        self.device_a()
        pk = self.asset.pk

        def observe(state, signal_rank, blocker=None, note=""):
            before = simulation.prepare_plan_review(pk), self.persisted_reviews()
            gaps = read_plan_activation_gaps(pk)
            report = read(pk, **candidates())
            self.assertEqual(before, (simulation.prepare_plan_review(pk), self.persisted_reviews()))
            self.assertEqual(report.gaps, gaps)
            history = report.gaps.simulation
            self.assertEqual((history.state, history.note), (state, note))
            prepared = before[0]
            self.assertEqual(prepared.locked, state == "待审")
            self.assertEqual(prepared.blockers, (blocker,) if blocker else ())
            self.assertEqual(prepared.expected is None, bool(blocker))
            if blocker == "simulation_unchanged":
                self.assertIn("不可原样重送", history.notice)
            signal, = report.sections.signals.items
            self.assertEqual((signal.item.gap.item_id, signal.rank), (self.m02, signal_rank))

        observe("未模拟送审", 13)
        first = self.submit_review()
        observe("待审", 13, "simulation_locked")
        self.assertEqual(self.error_code(self.change_reset, first, 1, "自动复位"), "simulation_locked")
        reason = "请修改复位条件"
        simulation.decide_plan_review(pk, key=first, actor=self.peer, action="returned", note=reason)
        observe("退回", 13, "simulation_unchanged", reason)
        self.change_reset(first, 1, "自动复位")
        observe("退回", 3, note=reason)
        second = self.submit_review()
        simulation.decide_plan_review(pk, key=second, actor=self.peer, action="checked")
        observe("模拟核对完成", 3, "simulation_unchanged")
        self.change_reset(second, 2, "人工复位")
        observe("模拟核对完成", 13)

    def test_untrusted_history_isolated(self):
        self.device_a()
        pk = self.asset.pk
        key = self.submit_review()
        simulation.decide_plan_review(pk, key=key, action="checked", actor=self.peer)
        frozen = simulation.read_plan_review(pk, number=1).snapshot
        self.change_reset(key, 1, "自动复位")
        self.asset.asset_code = "A2"
        self.asset.save(update_fields=["asset_code"])
        supplied = candidates()
        signal = supplied[S].rows[0]
        signal.asset_code, signal.reset = "A2", "自动复位"

        def observe():
            original = read_plan_activation_gaps(pk)
            report = read(pk, **supplied)
            self.assertEqual(report.gaps, original)
            self.assertEqual(report.sections.documents.ledger.asset_code, "A2")
            line, = report.sections.signals.items
            self.assertEqual((line.rank, line.item.gap.item_id), (13, self.m02))
            self.assertEqual(dict(line.item.gap.values)["reset"], "自动复位")
            self.assertEqual(report.items[1].rank, 5)
            return report

        live = observe()
        self.assertEqual(live.gaps.simulation.snapshot, frozen)
        self.assertEqual(frozen.header.asset.asset_code, "A")
        self.assertEqual(dict(frozen.rows[1].config.values)["reset"], "人工复位")
        delta, = live.gaps.comparison.business.changes
        self.assertEqual((delta.key, delta.path, delta.old.value, delta.new.value),
                         ("m02", "reset", "人工复位", "自动复位"))
        with transaction.atomic():
            PlanReviewRound._writer.filter(pk=key.round_id).update(payload={})
            broken = observe().gaps
            self.assertEqual((broken.simulation.source, broken.simulation.snapshot, broken.comparison.extent),
                             ("快照无法核实", None, "无法对照"))
            transaction.set_rollback(True)
        with transaction.atomic():
            InspectionBatch._writer.filter(version=self.version).update(change_reason="来源已改变")
            unverifiable = observe().gaps
            self.assertEqual((unverifiable.simulation.source, unverifiable.simulation.snapshot,
                              unverifiable.comparison.extent), ("历史来源无法核实", frozen, "部分可比"))
            transaction.set_rollback(True)

        other = self.make_asset("B")
        decision = PlanReviewDecision._writer.filter(round_id=key.round_id)
        decision.update(note="他机专属")
        for rows in (PlanReviewRound._writer.filter(pk=key.round_id), decision):
            with self.subTest(wrong_owner=rows.model.__name__), transaction.atomic():
                rows.update(asset_uuid=other.pk)
                for report in (observe(), read(other.pk)):
                    history = report.gaps.simulation
                    self.assertEqual((history.state, history.snapshot, history.number),
                                     ("最近轮次无法核实", None, None))
                    self.assertIn("停写", history.notice)
                    self.assertNotIn("他机专属", repr(report))
                transaction.set_rollback(True)

    def test_v1_and_candidate_changes(self):
        payload = legacy_signal_payload()
        digest = "f2b7162e3428a6163cfb4b58d7d44530dde3600e58308b09ae92cff489cb454f"
        with self.assertNumQueries(0):
            self.assertEqual(pack(unpack(payload, digest)), (payload, digest))
            self.assertEqual(self.error_code(unpack, payload, "broken"), "simulation_snapshot_invalid")

        self.device_a()
        pk = self.asset.pk
        key = self.submit_review()
        simulation.decide_plan_review(pk, key=key, actor=self.peer, action="returned", note="请核对机型")
        before = self.persisted_reviews()
        supplied = candidates()
        old = read(pk, **supplied)
        with self.assertNumQueries(0):
            saved = deepcopy(old)
        supplied[W].rows[0].models[0] = "X"
        supplied[S].rows[0].reset = "自动复位"
        revised = {kind: replace(value, version="V01") for kind, value in supplied.items()}
        latest = read(pk, **revised)
        quality = latest.summary.quality
        self.assertEqual((quality.calendar.data.header.version, quality.roster.timed.data.header.version,
                          quality.documents.data.header.version, quality.signals.prepared.header.version),
                         ("V01",) * 4)
        self.assertEqual((old.sections.documents.lines[0].primary, latest.sections.documents.lines[0].primary),
                         ("inapplicable", "match"))
        self.assertEqual((old.sections.signals.items[0].rank, latest.sections.signals.items[0].rank), (13, 3))
        self.assertEqual(old, saved)
        self.assertEqual(latest.gaps, old.gaps)
        self.assertEqual(self.persisted_reviews(), before)
        row, = before[0]
        self.assertEqual(row["payload"]["format"], 1)
        with self.assertNumQueries(0):
            self.assertEqual(pack(latest.gaps.simulation.snapshot), (row["payload"], row["digest"]))

    def test_native_reports_equal(self):
        self.device_a()
        self.submit_review()
        available = candidates()
        invalid = {kind: replace(value, ref="") for kind, value in available.items()}
        gaps = read_plan_activation_gaps(self.asset.pk)
        for kinds in ((), (D,), (B,), (W,), (S,), (D, B), ALL):
            cases = (("valid", available), ("blocked", invalid)) if kinds else (("omitted", {}),)
            for label, inputs in cases:
                with self.subTest(kinds=kinds, variant=label):
                    supplied = {kind: inputs[kind] for kind in kinds}
                    report = read(self.asset.pk, **supplied)
                    self.assertEqual(report.gaps, gaps)
                    self.assertEqual(report.sections, self.standalone(supplied))
                    self.assertEqual(report.summary.quality.absent, tuple(k for k in ALL if k not in kinds))
                    if label == "blocked":
                        self.assertEqual(report.summary.demand.blocked, report.summary.demand.supplied)

    def test_all_sixteen_combinations(self):
        self.device_a()
        available = candidates()
        expected = [
            (0, 7, 4), (3, 4, 3), (2, 5, 4), (1, 6, 4), (1, 6, 3),
            (5, 2, 2), (4, 3, 3), (4, 3, 2), (3, 4, 4), (3, 4, 3), (2, 5, 3),
            (6, 1, 1), (6, 1, 1), (5, 2, 2), (4, 3, 3), (7, 0, 0),
        ]
        groups = [kinds for n in range(5) for kinds in combinations(ALL, n)]
        for number, (kinds, counts) in enumerate(zip(groups, expected, strict=True), 1):
            with self.subTest(number=number, kinds=kinds):
                supplied = {kind: available[kind] for kind in kinds}
                with (patch.object(joint_sources, "read_plan_activation_gaps", wraps=read_plan_activation_gaps) as gaps,
                      patch.object(joint_sources, "consistent_document_source",
                                   wraps=joint_sources.consistent_document_source) as pair):
                    report = read(self.asset.pk, **supplied)

                self.assertEqual((gaps.call_count, pair.call_count), (0, 1) if W in kinds else (1, 0))
                self.assertEqual(tuple(k for k in ALL if getattr(report.sections, k) is not None), kinds)
                summary = report.summary
                self.assertEqual(summary.quality.provided, kinds)
                self.assertEqual(summary.demand.total, 7)
                missing_items = {check.item_id for check in summary.index.missing}
                self.assertEqual((summary.demand.supplied, summary.demand.missing, len(missing_items)), counts)
                self.assertEqual(summary.formal, (0, 12, 5))
                for item in report.items:
                    days = item.cross.days
                    if B not in kinds or item.item_id not in (self.m03, self.o01):
                        self.assertIsNone(days)
                    elif D not in kinds:
                        self.assertEqual((days.state, days.natural, days.attributed), ("not_provided", None, None))
                    else:
                        self.assertEqual((days.state, days.natural.day, days.attributed.day),
                                         ("compared", jan(11), jan(10)))
                if number == 12:
                    self.assertEqual(summary.index.affected_ids, (self.m02, self.m03, self.o01))
                    self.assertEqual([(i.item_id, i.code) for i in summary.index.cross],
                                     [(self.m03, "rest_on_shift"), (self.o01, "rest_on_shift")])
                    self.assertEqual(summary.detail.counts, (2, 1, 0, 0, 1))

        wrong = replace(available[D], ref="CAL-2026")
        blocked = read(self.asset.pk, calendar=wrong, roster=available[B])
        for item in (blocked.items[2], blocked.items[4]):
            days = item.cross.days
            self.assertEqual((days.reasons, days.natural, days.attributed), (("ref_mismatch",), None, None))

    def legacy_calls(self):
        data = candidates()
        return (
            (read_plan_activation_gaps, {}, GapReport),
            (preflight_plan_calendar, {"candidate": data[D]}, CalendarReport),
            (preflight_plan_roster, {"roster": data[B], "calendar": data[D]}, RosterReport),
            (preflight_plan_documents, {"candidate": data[W]}, DocumentReport),
            (preflight_plan_signals, {"candidate": data[S]}, SignalReport),
        )

    def test_legacy_interfaces(self):
        self.device_a()
        self.submit_review()
        pk = self.asset.pk
        row, = PlanReviewRound.objects.values("payload", "digest")
        self.assertEqual(row["payload"]["format"], 1)
        results = []
        previous_name = self.asset.name
        with transaction.atomic():
            self.asset.name = "调用方未提交的名称"
            self.asset.save(update_fields=["name"])
            for fn, options, result_type in self.legacy_calls():
                with self.subTest(service=fn.__name__):
                    params = signature(fn).parameters
                    self.assertEqual(tuple(params), ("asset_id", *options))
                    for name in options:
                        self.assertEqual(params[name].kind, Parameter.KEYWORD_ONLY)
                        if name == "calendar":
                            self.assertIsNone(params[name].default)
                        else:
                            self.assertIs(params[name].default, Parameter.empty)
                        with self.assertNumQueries(0), self.assertRaises(TypeError):
                            fn(pk, **{**options, name: {}})
                    with self.assertNumQueries(0), self.assertRaises(TypeError):
                        fn(pk, draft_number=1, **options)
                    result = fn(pk, **options)
                    self.assertIsInstance(result, result_type)
                    results.append(result)
                    for invalid in ("bad-uuid", uuid4()):
                        self.assertEqual(self.error_code(fn, invalid, **options), "asset_not_found")
                    self.assertTrue(connection.in_atomic_block)
                    self.assertFalse(connection.get_autocommit())
                    self.asset.refresh_from_db()
                    self.assertEqual(self.asset.name, "调用方未提交的名称")
            transaction.set_rollback(True)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.name, previous_name)
        gaps, calendar, roster, documents, signals = results
        self.assertEqual(gaps.current.header.asset.name, "调用方未提交的名称")
        self.assertEqual(gaps.current.counts, (0, 12, 5))
        self.assertEqual(calendar.coverage.counts, (4, 3, 0, 0, 0, 1))
        self.assertEqual(roster.coverage.counts, (7, 7))
        stats = documents.stats
        self.assertEqual((stats.total, stats.matched, stats.clarify, stats.blocked), (1, 0, 1, 0))
        self.assertEqual(signals.counts, (1, 0, 0, 0))
        for section in (calendar, roster):
            self.assertEqual((section.current, section.formal, section.scope), (gaps.current, gaps.formal, gaps.scope))
        self.assertEqual((documents.gaps, signals.gaps), (gaps, gaps))
        self.assertEqual(pack(gaps.simulation.snapshot), (row["payload"], row["digest"]))
        self.assertEqual(PlanReviewRound.objects.values("payload", "digest").get(), row)

    def error_calls(self):
        for fn, options, _ in self.legacy_calls():
            yield fn, options, fn is preflight_plan_documents
        yield read, {}, False
        yield read, candidates(), True

    def test_two_changes_preserve_error_codes(self):
        self.device_a()
        original = consistency._read_once

        def change_name(pk):
            self.asset.name += "改"
            self.asset.save(update_fields=["name"])
            return original(pk)

        # Exercise the existing transaction check on both backends. The ORM
        # connection stays real and the test changes the observed row twice.
        with patch.object(consistency, "connection", vendor="postgresql", in_atomic_block=True):
            for fn, options, documents in self.error_calls():
                with (self.subTest(service=fn.__name__, documents=documents),
                      patch.object(consistency, "_read_once", side_effect=change_name) as attempts):
                    code = self.error_code(fn, self.asset.pk, **options)
                    self.assertEqual(code, "documents_changed" if documents else "activation_gaps_changed")
                    self.assertEqual(attempts.call_count, 2)

    def test_database_errors_propagate_once(self):
        for fn, options, documents in self.error_calls():
            with self.subTest(service=fn.__name__, documents=documents):
                failure = DatabaseError("读取失败")
                attempted = []

                def fail_read(execute, sql, params, many, context):
                    if sql.lstrip().upper().startswith("SELECT "):
                        attempted.append(sql)
                        raise failure
                    return execute(sql, params, many, context)

                with connection.execute_wrapper(fail_read), self.assertRaises(DatabaseError) as caught:
                    fn(self.asset.pk, **options)
                self.assertIs(caught.exception, failure)
                self.assertEqual(len(attempted), 1)
