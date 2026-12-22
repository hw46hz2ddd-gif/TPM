from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict, replace
from importlib.util import find_spec
from inspect import Parameter, signature
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, transaction
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from .. import activation_consistency
from .. import asset_plan_simulation as simulation
from ..asset_plan_activation_gaps import GapReport, read_plan_activation_gaps
from ..asset_plan_calendar import CalendarReport, preflight_plan_calendar
from ..asset_plan_documents import DocumentReport, preflight_plan_documents
from ..asset_plan_inspections import InspectionResult, read_inspections
from ..asset_plan_roster import RosterReport, preflight_plan_roster
from ..asset_plan_triggers import TriggerChange as C, TriggerResult, read_triggers
from ..models import InspectionBatch, PlanReviewDecision, PlanReviewRound
from ..simulation_snapshot import pack, unpack
from . import test_asset_plan_selection as selection
from .calendar_fixtures import sample
from .document_fixtures import doc01
from .roster_fixtures import r1
from .signal_fixtures import sig01
from .signal_plan_fixtures import SignalPlanFixture, legacy_signal_payload
from .test_activation_service import ReadOnly


class LegacySignalSnapshotTests(SimpleTestCase):
    def test_archived_v1_round_trip(self):
        payload = legacy_signal_payload()
        digest = "f2b7162e3428a6163cfb4b58d7d44530dde3600e58308b09ae92cff489cb454f"
        snapshot = unpack(payload, digest)
        row, = snapshot.rows
        self.assertEqual(row.task_key, "m02")
        self.assertEqual(dict(row.config.values), {
            "rule": "condition", "signal": "轴承温度", "source": "T1",
            "condition": "高温报警", "reset": "人工复位",
        })
        self.assertEqual(pack(snapshot), (payload, digest))


class SignalServiceTests(ReadOnly, SignalPlanFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(find_spec("apps.maintenance.asset_plan_signals"))
        from .. import asset_plan_signals

        self.service = asset_plan_signals
        self.signal_draft()
        self.pk = self.asset.pk
        self.candidate = sig01()

    def test_public_contract(self):
        read = self.service.preflight_plan_signals

        codes = tuple(self.error_code(read, pk, candidate=self.candidate) for pk in ("bad", uuid4()))
        self.assertEqual(codes, ("asset_not_found", "asset_not_found"))
        for kwargs in ({}, {"candidate": None}, {"candidate": replace(self.candidate, rows=set())},
                       {"candidate": replace(self.candidate, rows=None)}):
            with self.subTest(kwargs=kwargs), self.assertNumQueries(0), self.assertRaises(TypeError):
                read(self.pk, **kwargs)
        with self.assertRaises(TypeError):
            read(self.pk, self.candidate)

        fields = ("signal", "source", "condition", "reset")
        self.inspect_save(*(C(pk, "save", {"rule": "calendar"}, fields)
                            for pk in (self.o01, self.o02)), number=1)
        maker = ("document", "revision", "page", "model", "underlying")
        self.maintain(C(self.m03, "save", {"rule": "runtime"}, fields + maker), number=1)
        empty = read(self.pk, candidate=replace(self.candidate, rows=[]))
        self.assertEqual((empty.catalog.quality, empty.quality_conclusion), (2, "未提供信号记录"))
        self.assertEqual((empty.items[0].rank, empty.counts), (10, (0, 0, 1, 0)))

    def read(self):
        return self.service.preflight_plan_signals(self.pk, candidate=self.candidate)

    def test_public_example_and_corrections(self):
        original = read_plan_activation_gaps(self.pk)
        first = self.read()
        self.assertEqual(first.catalog.row_counts, (7, 6, 1, 6, 1, 1, 0, 0, 5))
        self.assertEqual(first.catalog.group_counts, (2, 3, 3, 1, 1, 1, 0))
        self.assertEqual(first.catalog.problem_positions, (1, 2, 5, 6, 7))
        self.assertEqual([(i.item.gap.task_id, i.rank) for i in first.items],
                         [("M02", 13), ("O01", 13), ("O02", 12), ("M03", 2)])
        self.assertEqual(first.conclusion, "存在待澄清问题")
        header = first.catalog.prepared.header
        self.assertEqual((header.ref, header.version, header.source), ("SIG-01", "2", "设备工程部合成资料"))
        m03 = first.items[-1]
        plan = dict(m03.item.gap.values)
        self.assertEqual((plan["rule"], plan["underlying"], plan["condition"], plan["reset"]),
                         ("manufacturer", "condition", "振动报警", "人工复位"))
        self.assertEqual(m03.conclusion, "指定任务规则冲突")
        self.assertEqual([(r.position, r.number, r.task_id, r.source, r.signal, r.condition, r.reset)
                          for r in m03.matches.direct], [
            (5, 22, "M03", "T3", "振动", "振动报警", "人工复位"),
            (6, 23, "M03", "T3", "振动", "振动报警", "自动复位")])
        self.assertIn("复位依据", m03.findings[0].advice)
        self.assertEqual([g.code for g in m03.item.dependencies], ["document", "signal"])

        self.candidate.rows[5].reset = "人工复位"
        corrected = self.read()
        self.candidate.rows[3].task_id = "O02"
        owned = self.read()
        reports = (first, corrected, owned)
        self.assertEqual([r.counts for r in reports], [(2, 1, 1, 0), (3, 1, 0, 0), (4, 0, 0, 0)])
        self.assertEqual([r.rank for r in reports], [7, 9, 10])
        self.assertEqual(corrected.catalog.group_counts, (2, 3, 3, 1, 2, 0, 0))
        for r in reports:
            self.assertEqual(r.quality_conclusion, "存在需核实的资料")
            self.assertEqual(r.gaps, original)
            self.assertEqual(r.gaps.current.counts, (0, 5, 4))
            self.assertIn("未批准、未生效、不可派工", r.gaps.scope)

    def submit_review(self):
        preparation = simulation.prepare_plan_review(self.pk)
        self.assertIsNotNone(preparation.expected, preparation.blockers)
        return simulation.submit_plan_review(self.pk, actor=self.actor, expected=preparation.expected).key

    def decide_review(self, key, action="returned", note="请修改"):
        return simulation.decide_plan_review(self.pk, key=key, actor=self.peer, action=action, note=note)

    def change_reset(self, number, key, value):
        values = dict(rule="condition", signal="轴承温度", source="T1", condition="高温报警", reset=value)
        return self.maintain(C(self.m02, "save", values), number=number, expected_round=key.number)

    def test_simulation_never_unlocks(self):
        def observe(state, locked, can_submit, blocker=None, *, reselect=False):
            before = simulation.prepare_plan_review(self.pk)
            result = self.read()
            self.assertEqual(before, simulation.prepare_plan_review(self.pk))
            self.assertEqual((before.locked, before.expected is not None), (locked, can_submit))
            if blocker:
                self.assertIn(blocker, before.blockers)
            self.assertEqual(result.gaps.simulation.state, state)
            self.assertIn("未批准、未生效、不可派工", result.gaps.scope)
            self.assertEqual(len(result.items), 0 if reselect else 4)
            return result

        observe("未模拟送审", False, True)
        first = self.submit_review()
        observe("待审", True, False, "simulation_locked")
        self.assertEqual(self.error_code(self.change_reset, 1, first, "自动复位"), "simulation_locked")
        self.decide_review(first)
        returned = observe("退回", False, False, "simulation_unchanged")
        self.assertIn("不可原样重送", returned.gaps.simulation.notice)
        self.change_reset(1, first, "自动复位")
        self.assertEqual(observe("退回", False, True).items[0].rank, 3)
        second = self.submit_review()
        self.decide_review(second, "checked")
        checked = observe("模拟核对完成", False, False, "simulation_unchanged")
        self.assertIn("不可原样重送", checked.gaps.simulation.notice)
        self.change_reset(2, second, "人工复位")
        self.assertEqual(observe("模拟核对完成", False, True).items[0].rank, 13)
        third = self.submit_review()
        self.replace_template()
        replaced = observe("待审", True, False, "simulation_locked", reselect=True)
        self.assertEqual((replaced.rank, replaced.items), (2, ()))
        self.assertIn("有理由退回", replaced.gaps.simulation.notice)
        self.assertEqual(self.error_code(self.decide_review, third, "checked"), "simulation_return_only")
        self.assertEqual(self.error_code(self.decide_review, third, "returned", ""), "invalid_simulation_decision")
        self.decide_review(third, note="模板换版")

    def test_frozen_history_and_damage(self):
        key = self.submit_review()
        self.decide_review(key, "checked")
        frozen = simulation.read_plan_review(self.pk, number=1).snapshot
        self.change_reset(1, key, "自动复位")
        for row in self.candidate.rows[:2]:
            row.reset = "自动复位"
        current = self.read()
        self.assertEqual(current.items[0].rank, 13)
        history = current.gaps.simulation.snapshot
        self.assertEqual(history, frozen)
        self.assertEqual(dict(history.rows[0].config.values)["reset"], "人工复位")
        change, = current.gaps.comparison.business.changes
        self.assertEqual((change.key, change.path, change.old.value, change.new.value),
                         ("m02", "reset", "人工复位", "自动复位"))

        with transaction.atomic():
            PlanReviewRound._writer.filter(number=1).update(payload={})
            bad = self.read()
            self.assertEqual((bad.items[0].rank, bad.gaps.simulation.snapshot), (13, None))
            self.assertEqual(bad.gaps.comparison.extent, "无法对照")
            transaction.set_rollback(True)

        with transaction.atomic():
            InspectionBatch._writer.filter(number=1).update(change_reason="已变化")
            partial = self.read()
            self.assertEqual((partial.items[0].rank, partial.gaps.simulation.snapshot), (13, frozen))
            self.assertEqual(partial.gaps.simulation.source, "历史来源无法核实")
            self.assertEqual(partial.gaps.comparison.extent, "部分可比")
            transaction.set_rollback(True)

        second = self.submit_review()
        self.decide_review(second)
        other = self.make_asset("B")
        PlanReviewDecision._writer.filter(number=2).update(asset_uuid=other.pk, note="他机专属")
        for pk in (self.pk, other.pk):
            with self.subTest(pk=pk):
                damaged = self.service.preflight_plan_signals(pk, candidate=self.candidate)
                latest = damaged.gaps.simulation
                self.assertEqual((latest.number, latest.snapshot, latest.state),
                                 (None, None, "最近轮次无法核实"))
                self.assertIn("停写", latest.notice)
                self.assertNotIn("他机专属", repr(damaged))
                self.assertEqual([i.item.gap.item_id for i in damaged.items],
                                 [self.m02, self.o01, self.o02, self.m03] if pk == self.pk else [])

    def test_candidate_cannot_clear_gaps(self):
        key = self.submit_review()
        self.decide_review(key, "checked")
        original = read_plan_activation_gaps(self.pk)
        self.candidate.rows[3].task_id = "O02"
        matching = self.candidate.rows[:5]
        for rows, version, counts in (
            (matching, "2", (4, 0, 0, 0)),
            (self.candidate.rows, "2", (3, 0, 1, 0)),
            ([], "2", (0, 0, 4, 0)),
            (matching, "3", (4, 0, 0, 0)),
        ):
            with self.subTest(size=len(rows), version=version):
                candidate = replace(self.candidate, rows=rows, version=version)
                report = self.service.preflight_plan_signals(self.pk, candidate=candidate)
                self.assertEqual(report.counts, counts)
                self.assertEqual(report.gaps, original)
                self.assertEqual(report.catalog.prepared.header.version, version)

        removed = ("signal", "source", "condition", "reset")
        self.maintain(C(self.m02, "save", {"rule": "runtime"}, removed), number=1, expected_round=key.number)
        updated = self.read()
        self.assertEqual([i.item.gap.item_id for i in updated.items], [self.o01, self.o02, self.m03])
        self.assertEqual(updated.gaps, read_plan_activation_gaps(self.pk))
        self.assertNotIn((self.m02, "signal"), [(g.item_id, g.code) for g in updated.gaps.current.gaps])
        self.assertIn((self.m02, "mes_mapping"), [(g.item_id, g.code) for g in updated.gaps.current.gaps])
        self.assertIn("未批准、未生效、不可派工", updated.gaps.scope)

    def test_no_side_effects(self):
        def evidence():
            return (selection.SelectionQueryTests.business_rows(), simulation.prepare_plan_review(self.pk),
                    simulation.plan_review_history(self.pk), read_plan_activation_gaps(self.pk),
                    connection.get_autocommit(), connection.in_atomic_block)

        key = self.submit_review()
        for pending in (True, False):
            with self.subTest(pending=pending):
                if not pending:
                    self.decide_review(key)
                before = evidence()
                self.assertEqual(before[1].locked, pending)
                with (ExitStack() as stack, self.assertNoLogs("apps", level="DEBUG"),
                      self.captureOnCommitCallbacks() as callbacks, CaptureQueriesContext(connection) as queries):
                    boundaries = (
                        "builtins.open", "io.open", "os.open", "socket.socket.connect", "socket.create_connection",
                        "subprocess.Popen", "django.core.cache.cache.set", "django.core.cache.cache.add",
                        "django.core.cache.cache.set_many", "threading.Timer.start", "sched.scheduler.enterabs",
                        "django.core.mail.send_mail", "django.core.mail.message.EmailMessage.send",
                    )
                    actions = {path: stack.enter_context(patch(path)) for path in boundaries}
                    result = self.read()
                self.assertEqual(result.gaps, before[3])
                self.assertEqual(evidence(), before)
                self.assertFalse(callbacks)
                self.assertEqual([path for path, action in actions.items() if action.called], [])
                self.assertGreater(len(queries), 0)
                for query in queries:
                    sql = " ".join(query["sql"].upper().split())
                    self.assertTrue(sql.startswith("SELECT "), sql)
                    self.assertNotRegex(sql, r"FOR (NO KEY UPDATE|KEY SHARE|UPDATE|SHARE)\b")

    def test_constant_query_cost(self):
        with CaptureQueriesContext(connection) as direct:
            original = read_plan_activation_gaps(self.pk)
        self.assertGreater(len(direct), 0)
        query_counts, calls_per_read = [], []
        pattern = self.candidate.rows
        for size in (10, 100, 1000):
            with self.subTest(size=size):
                self.candidate.rows = (pattern * (size // 7 + 1))[:size]
                observed = []

                def capture(pk):
                    gaps = read_plan_activation_gaps(pk)
                    observed.append(gaps)
                    return gaps

                with (patch.object(self.service, "prepare_signals", wraps=self.service.prepare_signals) as prepare,
                      patch.object(self.service, "read_plan_activation_gaps", side_effect=capture) as gaps,
                      patch.object(activation_consistency, "read_ledger",
                                   wraps=activation_consistency.read_ledger) as ledger,
                      CaptureQueriesContext(connection) as queries):
                    result = self.read()
                query_counts.append(len(queries))
                calls_per_read.append((prepare.call_count, gaps.call_count, ledger.call_count))
                with self.assertNumQueries(0):
                    self.assertIs(result.gaps, observed[0])
                    self.assertEqual(result.gaps, original)
                    self.assertEqual(len(result.catalog.prepared.rows), size)
                    self.assertEqual(result.counts, (2, 1, 1, 0))
                    self.assert_frozen(result)
                    self.assertEqual(deepcopy(result), result)
                    asdict(result)
        self.assertEqual(query_counts, [len(direct)] * 3)
        self.assertEqual(calls_per_read, [(1, 1, 0)] * 3)

    def test_no_overrides_or_mutable_state(self):
        for key in ("draft_number", "snapshot", "selected_rows", "force", "verified", "clear_gaps"):
            with self.subTest(key=key), self.assertNumQueries(0), self.assertRaises(TypeError):
                self.service.preflight_plan_signals(self.pk, candidate=self.candidate, **{key: True})
        self.submit_review()
        first = self.read()
        saved = asdict(first)
        second = self.read()
        self.assert_frozen(first)
        self.candidate.rows[0].reset = "自动复位"
        self.candidate.rows.pop()
        self.candidate.version = "3"
        fresh = self.read()
        self.assertEqual(first, second)
        self.assertEqual(asdict(first), saved)
        self.assertNotEqual(first, fresh)
        self.assertEqual((fresh.catalog.prepared.header.version, len(fresh.catalog.prepared.rows)), ("3", 6))
        self.assertEqual((first.items[0].rank, fresh.items[0].rank), (13, 2))

    def test_legacy_contract_and_v1(self):
        self.submit_review()
        row = PlanReviewRound.objects.get(number=1)
        payload, digest = row.payload, row.digest
        self.assertEqual(payload["format"], 1)
        self.assertEqual(set(payload), {"format", "header", "rows", "exemption", "external"})
        self.assertEqual(set(payload["header"]["asset"]), {"id", "asset_code", "name"})
        with self.assertNumQueries(0):
            original = unpack(payload, digest)
            self.assertEqual(pack(original), (payload, digest))
            self.assertEqual(self.error_code(unpack, payload, "broken"), "simulation_snapshot_invalid")

        legacy = (
            (read_plan_activation_gaps, (), {}, GapReport),
            (preflight_plan_calendar, ("candidate",), {"candidate": sample()}, CalendarReport),
            (preflight_plan_roster, ("roster", "calendar"), {"roster": r1()}, RosterReport),
            (preflight_plan_documents, ("candidate",), {"candidate": doc01()}, DocumentReport),
            (read_triggers, ("draft_number", "number"), {}, TriggerResult),
            (read_inspections, ("draft_number", "number"), {}, InspectionResult),
            (simulation.prepare_plan_review, (), {}, simulation.Preparation),
            (simulation.plan_review_history, (), {}, simulation.ReviewHistory),
            (simulation.read_plan_review, ("number",), {"number": 1}, simulation.ReviewDetail),
        )
        reports = []
        with (patch.object(self.service, "preflight_plan_signals",
                           wraps=self.service.preflight_plan_signals) as signals,
              patch.object(self.service, "prepare_signals", wraps=self.service.prepare_signals) as prepare,
              patch.object(activation_consistency, "read_ledger", wraps=activation_consistency.read_ledger) as ledger):
            for fn, keywords, options, result_type in legacy:
                with self.subTest(service=fn.__name__):
                    params = signature(fn).parameters
                    self.assertEqual(tuple(params), ("asset_id", *keywords))
                    for name in keywords:
                        self.assertEqual(params[name].kind, Parameter.KEYWORD_ONLY)
                    ledger.reset_mock()
                    with CaptureQueriesContext(connection) as queries:
                        result = fn(self.pk, **options)
                    self.assertGreater(len(queries), 0)
                    self.assertEqual(ledger.called, fn is preflight_plan_documents)
                    self.assertIsInstance(result, result_type)
                    self.assertEqual(self.error_code(fn, uuid4(), **options), "asset_not_found")
                    reports.append(result)
        self.assertEqual((signals.call_count, prepare.call_count), (0, 0))
        gaps, calendar, roster, docs, triggers, inspections, preparation, history, detail = reports
        self.assertEqual(gaps.current.counts, (0, 5, 4))
        for report in (calendar, roster):
            self.assertEqual((report.current, report.formal, report.lines), (gaps.current, gaps.formal, ()))
        self.assertEqual((docs.gaps, len(docs.lines)), (gaps, 1))
        for edit in (triggers, inspections):
            self.assertEqual((edit.number, edit.review_number, len(edit.items)), (1, 1, 2))
        self.assertEqual((preparation.locked, preparation.blockers), (True, ("simulation_locked",)))
        self.assertEqual(history.entries, (detail.summary,))
        self.assertEqual((detail.snapshot, detail.problems), (original, ()))
        report = self.read()
        self.assertEqual(report.gaps, gaps)
        self.assertEqual(report.gaps.simulation.snapshot, original)
        self.assertEqual(report.gaps.comparison.message, "无业务字段变化")
        row.refresh_from_db()
        self.assertEqual((row.payload, row.digest), (payload, digest))
